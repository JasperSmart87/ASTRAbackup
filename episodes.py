"""episodes.py -- episodes, beliefs and consolidation boundaries (W09).

An episode is compiled over facts that already exist (a timed rest in
recovery_memory, a command in the outbox and its receipts). It keeps the
timer, the observed posture and the sampling coverage as three separate
bounds, keeps each channel's last actual reading even when the final sample
omitted it, and says plainly that the body is simulated.

What she later makes of an episode is an interpretation: a new revision that
links to the evidence and never rewrites it. A belief is a proposition with
its supporting AND contradicting evidence side by side; retrieval always
returns both. A dreamed or planned outcome is a counterfactual tied to an
episode and can never be imported as an actual one. A false judgement by the
checker is corrected with a pointer to the old record; the native answer it
judged is untouched. Heavy consolidation runs in chunks that yield to the
foreground and checkpoint their progress.
"""
from __future__ import annotations

import json
import math
from copy import deepcopy
import re
import sqlite3
import sqlite_conn  # sqlitewal_pkg
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

PATH = Path(__file__).with_name('episodes.sqlite3')
_LOCK = threading.RLock()
ACTUAL_CATEGORIES = ('simulation', 'sensor')
NOT_ACTUAL = ('native_inference', 'retrieved_instruction', 'plan', 'dream', 'counterfactual', 'forecast', 'unknown')
BELIEF_STATUS = ('hypothesis', 'supported_in_scope', 'contested', 'unsupported', 'superseded', 'withdrawn')
SIMULATION_LABEL = 'simulated body; measurements are not human medical measurements'
_NEG = re.compile(r"\b(not|no|never|none|didn't|did not|wasn't|was not|isn't|is not|cannot|can't|without|unchanged|unreported)\b", re.I)


class EpisodeError(ValueError):
    pass


def _init_schema(db):   # sqlitewal_pkg: once per process (ASTRA_SQLITE_WAL); every open when off
    db.execute('CREATE TABLE IF NOT EXISTS episodes (episode_id TEXT PRIMARY KEY, started REAL, source TEXT, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS beliefs (belief_id TEXT PRIMARY KEY, created_at REAL, status TEXT, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS counterfactuals (id TEXT PRIMARY KEY, created_at REAL, episode_id TEXT, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS consolidation (name TEXT PRIMARY KEY, cursor INTEGER, updated_at REAL)')
    db.execute('CREATE TABLE IF NOT EXISTS observation_versions (episode_id TEXT, revision INTEGER, recorded_at REAL, data TEXT NOT NULL, PRIMARY KEY(episode_id, revision))')


def _connect():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_conn.connect(PATH, timeout=10, isolation_level=None, init=_init_schema)   # sqlitewal_pkg
    db.row_factory = sqlite3.Row
    return db


def _ledger(kind: str, payload: Dict[str, Any]) -> None:
    try:
        import continuity_ledger, evidence_contract as ec
        continuity_ledger.append(ec.envelope(kind, payload, producer_id='episodes', source_category='system',
                                             dedup_key=f"{kind}:{payload.get('id')}:{payload.get('revision')}:{payload.get('status')}:{payload.get('observation_revision')}"))
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- episodes over existing facts (T075)

def compile_rest(row: Dict[str, Any], *, action_ids: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """From a recovery_memory row (as `recent()` returns it). Three bounds, kept apart."""
    before, after = row.get('baseline') or {}, row.get('latest') or {}
    timer = {'started_at': row['started_at'], 'planned_until': row['planned_until'], 'ended_at': row.get('ended_at'),
             'status': row.get('status'), 'planned_seconds': round(row['planned_until'] - row['started_at'], 2),
             'meaning': 'the timer is elapsed time, not observed rest'}
    posture = {'baseline': before.get('posture'), 'last_observed': after.get('posture'),
               'lying_counted_seconds': row.get('lying_observed_s'),
               'meaning': 'counted lying intervals; not the plan and not proof of uninterrupted observation'}
    sampling = {'count': row.get('sample_count'), 'missing': row.get('missing_samples'),
                'first_at': before.get('at'), 'last_at': after.get('at'),
                'span_seconds': row.get('observed_span_s'), 'end_gap_seconds': row.get('end_sample_gap_s'),
                'meaning': 'samples cover part of the timer; gaps are gaps'}
    last_actual = {}
    for ch, r in (row.get('fatigue_last_observed') or {}).items():
        last_actual[ch] = {'value': r.get('value'), 'at': r.get('at'), 'in_final_sample': ch in (after.get('fatigue_reported') or {}),
                           'publisher_id': r.get('publisher_id'), 'measurement_version': r.get('measurement_version')}
    if after.get('energy') is not None:
        last_actual['energy'] = {'value': after['energy'], 'at': after.get('energy_at', after.get('at')), 'in_final_sample': True}
    elif before.get('energy') is not None:
        last_actual['energy'] = {'value': before['energy'], 'at': before.get('energy_at', before.get('at')), 'in_final_sample': False}
    ep = {'episode_id': f"ep-rest-{row['id']}", 'kind': 'timed_rest', 'source_category': 'simulation', 'simulation_label': SIMULATION_LABEL,
          'bounds': {'timer': timer, 'observed_posture': posture, 'sampling': sampling},
          'initiator': row.get('source'), 'observation_ids': [f"recovery_memory:{row['id']}"], 'action_ids': list(action_ids or []),
          'prediction_ids': [], 'coverage': {'lying_counted_seconds': row.get('lying_observed_s'), 'planned_seconds': timer['planned_seconds'],
                                             'sample_span_seconds': sampling['span_seconds']},
          'last_actual_values_by_channel': last_actual, 'comparison': row.get('comparison'),
          'baseline_energy': before.get('energy'), 'baseline_at': before.get('at'),
          'interpretation_revisions': [], 'outstanding_questions': [], 'started': row['started_at']}
    if any(not v['in_final_sample'] for v in last_actual.values()):
        ep['outstanding_questions'].append('some channels were not in the final sample; their endpoint is unknown')
    if not row.get('cause_established'):
        ep['outstanding_questions'].append('cause of the observed changes is not established')
    return ep


def compile_command(request_row: Dict[str, Any], receipts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """From an outbox request and the renderer receipts that name its delivery id."""
    mine = sorted([r for r in receipts if r.get('command_id') and r.get('command_id') == request_row.get('command_id')], key=lambda r: r.get('at', 0))
    ep = {'episode_id': f"ep-cmd-{request_row['request_id']}", 'kind': 'command', 'source_category': 'simulation', 'simulation_label': SIMULATION_LABEL,
          'bounds': {'request': {'issue_time': request_row.get('issue_time'), 'expiry': request_row.get('expiry'), 'status': request_row.get('status')},
                     'receipts': {'first_at': mine[0]['at'] if mine else None, 'last_at': mine[-1]['at'] if mine else None, 'count': len(mine)}},
          'initiator': request_row.get('source'), 'authorisation': request_row.get('authorisation'),
          'observation_ids': [r.get('event_id') for r in mine], 'action_ids': [request_row['request_id']],
          'prediction_ids': [], 'coverage': {'receipts': len(mine)},
          'last_actual_values_by_channel': {'outcome': {'value': mine[-1].get('outcome') if mine else None, 'at': mine[-1]['at'] if mine else None,
                                                        'in_final_sample': bool(mine)}},
          'interpretation_revisions': [], 'outstanding_questions': [] if mine else ['no receipt names this delivery; the outcome is unconfirmed'],
          'started': request_row.get('issue_time')}
    return ep


def save(ep: Dict[str, Any]) -> Dict[str, Any]:
    """Current observations may grow; every distinct source snapshot remains append-only."""
    ep = deepcopy(ep)
    if ep.get('source_category') not in ACTUAL_CATEGORIES:
        raise EpisodeError(f"an episode needs observed evidence; {ep.get('source_category')!r} cannot be an actual episode")
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT data FROM episodes WHERE episode_id=?', (ep['episode_id'],)).fetchone()
        old = json.loads(row['data']) if row else None
        latest = db.execute('SELECT revision FROM observation_versions WHERE episode_id=? ORDER BY revision DESC LIMIT 1', (ep['episode_id'],)).fetchone()
        revision = int(latest['revision']) if latest else 0
        if row:
            ep = dict(ep, interpretation_revisions=old.get('interpretation_revisions', []))
            if revision == 0:
                revision = 1
                db.execute('INSERT INTO observation_versions VALUES (?,?,?,?)',
                           (ep['episode_id'], revision, time.time(), json.dumps(old, default=str)))
        def observation_bytes(value):
            return json.dumps({k: v for k, v in value.items() if k not in ('interpretation_revisions', 'observation_revision')},
                              sort_keys=True, default=str)
        if old is None or observation_bytes(old) != observation_bytes(ep):
            revision += 1
            db.execute('INSERT INTO observation_versions VALUES (?,?,?,?)',
                       (ep['episode_id'], revision, time.time(), json.dumps(ep, default=str)))
        ep['observation_revision'] = revision
        db.execute('INSERT OR REPLACE INTO episodes VALUES (?,?,?,?)', (ep['episode_id'], ep.get('started') or 0, ep['kind'], json.dumps(ep, default=str)))
        db.commit()
    _ledger('episode', {'id': ep['episode_id'], 'status': ep['kind'], 'revision': len(ep['interpretation_revisions']),
                        'observation_revision': ep['observation_revision']})
    return dict(ep)


def observation_versions(episode_id):
    """All retained observed-source snapshots, ordered by their append revision."""
    with closing(_connect()) as db:
        return [{'revision': row['revision'], 'recorded_at': row['recorded_at'], 'episode': json.loads(row['data'])}
                for row in db.execute('SELECT revision, recorded_at, data FROM observation_versions WHERE episode_id=? ORDER BY revision', (episode_id,))]


def import_episode(candidate: Dict[str, Any]) -> Dict[str, Any]:
    """Anything offered as an episode from outside. Dreamed, planned, forecast
    or inferred outcomes are refused as actual and offered the counterfactual
    table instead (T078)."""
    cat = candidate.get('source_category')
    if cat in NOT_ACTUAL or cat not in ACTUAL_CATEGORIES:
        return {'imported': False, 'reason': f"{cat!r} is not observed evidence; record it as a counterfactual tied to an episode",
                'use': 'note_counterfactual'}
    if not candidate.get('observation_ids'):
        return {'imported': False, 'reason': 'an actual episode needs observation ids'}
    return {'imported': True, 'episode': save(candidate)}


def get(episode_id: str) -> Dict[str, Any]:
    with closing(_connect()) as db:
        row = db.execute('SELECT data FROM episodes WHERE episode_id=?', (episode_id,)).fetchone()
    if not row:
        raise EpisodeError('no such episode')
    return json.loads(row['data'])


def recent(limit: int = 10, kind: Optional[str] = None) -> List[Dict[str, Any]]:
    with closing(_connect()) as db:
        q = 'SELECT data FROM episodes' + (' WHERE source=?' if kind else '') + ' ORDER BY started DESC LIMIT ?'
        return [json.loads(r['data']) for r in db.execute(q, ((kind, limit) if kind else (limit,)))]


def compile_recent_rests(limit: int = 8) -> List[str]:
    """Pull recent rest records from recovery_memory and keep them as episodes. Idempotent."""
    import recovery_memory
    out = []
    for row in recovery_memory.recent(limit=limit):
        out.append(save(compile_rest(row))['episode_id'])
    return out


def compile_recent_commands(limit: int = 8, *, history: Optional[Callable[..., List[Dict[str, Any]]]] = None) -> List[str]:
    """Keep recent outbox commands that reached the renderer as command
    episodes (compile_command). Idempotent: save() only adds an observation
    revision when the receipts changed. Rows with no delivery id never reached
    the renderer and are left alone."""
    import action_outbox
    if history is None:
        import world_state
        history = world_state.body_history
    out = []
    for row in action_outbox.recent(limit=limit):
        if not row.get('command_id'):
            continue
        receipts = history(limit=40, command_id=row['command_id'], since=row.get('issue_time') or 0,
                           publisher_id=row.get('recipient_publisher'))
        out.append(save(compile_command(row, receipts))['episode_id'])
    return out


# ---------------------------------------------------------------- interpretations (T076)

def interpret(episode_id: str, text: str, *, author: str, decision_id: str, evidence_ids: Optional[List[str]] = None,
              supersedes: Optional[int] = None) -> Dict[str, Any]:
    """A new revision that points at the evidence it reads. It can supersede an
    earlier revision by number; it never rewrites observations or the earlier text."""
    with _LOCK, closing(_connect()) as db:
        row = db.execute('SELECT data FROM episodes WHERE episode_id=?', (episode_id,)).fetchone()
        if not row:
            raise EpisodeError('no such episode')
        ep = json.loads(row['data'])
        known = set(ep['observation_ids']) | set(ep['action_ids']) | set(ep['prediction_ids'])
        unknown = [e for e in (evidence_ids or []) if e not in known]
        rev = {'revision': len(ep['interpretation_revisions']) + 1, 'text': str(text)[:1000], 'author': author,
               'source_category': 'native_inference' if author == 'native' else 'system',
               'decision_id': decision_id, 'at': time.time(), 'evidence_ids': list(evidence_ids or []),
               'evidence_not_in_episode': unknown, 'supersedes': supersedes}
        ep['interpretation_revisions'].append(rev)
        db.execute('UPDATE episodes SET data=? WHERE episode_id=?', (json.dumps(ep, default=str), episode_id))
    _ledger('interpretation', {'id': episode_id, 'revision': rev['revision'], 'status': author})
    return rev


def current_interpretation(ep: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    revs = ep.get('interpretation_revisions') or []
    superseded = {r.get('supersedes') for r in revs if r.get('supersedes')}
    live = [r for r in revs if r['revision'] not in superseded]
    return live[-1] if live else None


# ---------------------------------------------------------------- counterfactuals (T078)

def note_counterfactual(episode_id: Optional[str], text: str, *, kind: str, author: str, decision_id: Optional[str] = None) -> Dict[str, Any]:
    """A dream, a plan, a forecast: kept, labelled, tied to an episode if one
    exists, and never an observation."""
    if kind not in ('dream', 'plan', 'forecast', 'counterfactual'):
        raise EpisodeError('kind must be dream, plan, forecast or counterfactual')
    row = {'id': f'cf-{uuid.uuid4().hex[:12]}', 'episode_id': episode_id, 'kind': kind, 'author': author, 'text': str(text)[:1000],
           'decision_id': decision_id, 'created_at': time.time(), 'source_category': 'counterfactual',
           'label': 'imagined or planned; not an observation and not an episode'}
    with _LOCK, closing(_connect()) as db:
        db.execute('INSERT INTO counterfactuals VALUES (?,?,?,?)', (row['id'], row['created_at'], episode_id, json.dumps(row)))
    return row


def counterfactuals(episode_id: Optional[str] = None) -> List[Dict[str, Any]]:
    with closing(_connect()) as db:
        q = 'SELECT data FROM counterfactuals' + (' WHERE episode_id=?' if episode_id else '') + ' ORDER BY created_at'
        return [json.loads(r['data']) for r in db.execute(q, (episode_id,) if episode_id else ())]


# ---------------------------------------------------------------- beliefs and contradiction retrieval (T077, T079)

def propose_belief(proposition: str, *, scope: str, author: str, supporting: Optional[List[str]] = None,
                   contradicting: Optional[List[str]] = None, confidence: Optional[float] = None, confidence_method: Optional[str] = None) -> Dict[str, Any]:
    b = {'belief_id': f'bel-{uuid.uuid4().hex[:12]}', 'proposition': str(proposition)[:500], 'scope': str(scope)[:120], 'author': author,
         'revision': 1, 'supporting_evidence': list(supporting or []), 'contradicting_evidence': list(contradicting or []),
         'status': 'hypothesis', 'confidence': confidence, 'confidence_method': confidence_method, 'created_at': time.time(), 'history': []}
    with _LOCK, closing(_connect()) as db:
        db.execute('INSERT INTO beliefs VALUES (?,?,?,?)', (b['belief_id'], b['created_at'], 'hypothesis', json.dumps(b)))
    _ledger('belief', {'id': b['belief_id'], 'status': 'hypothesis', 'revision': 1})
    return b


def validate_belief(belief_id: str, *, known_evidence: Callable[[str], bool], now: Optional[float] = None) -> Dict[str, Any]:
    """The validator checks that the references exist and the author may
    propose; it does not choose the conclusion. Status follows the evidence
    that is present, and the check itself carries a version and can be corrected."""
    now = time.time() if now is None else now
    with _LOCK, closing(_connect()) as db:
        row = db.execute('SELECT data FROM beliefs WHERE belief_id=?', (belief_id,)).fetchone()
        if not row:
            raise EpisodeError('no such belief')
        b = json.loads(row['data'])
        missing = [e for e in b['supporting_evidence'] + b['contradicting_evidence'] if not known_evidence(e)]
        sup, con = [e for e in b['supporting_evidence'] if known_evidence(e)], [e for e in b['contradicting_evidence'] if known_evidence(e)]
        if missing:
            status, why = 'unsupported', f'references not found: {missing}'
        elif sup and con:
            status, why = 'contested', 'supporting and contradicting evidence both present'
        elif sup:
            status, why = 'supported_in_scope', 'supporting evidence present, none contrary'
        elif con:
            status, why = 'unsupported', 'only contradicting evidence present'
        else:
            status, why = 'hypothesis', 'no evidence attached'
        b['status'] = status
        b['revision'] += 1
        b['history'].append({'at': now, 'status': status, 'why': why, 'checker_version': 1, 'kind': 'validation'})
        db.execute('UPDATE beliefs SET status=?, data=? WHERE belief_id=?', (status, json.dumps(b), belief_id))
    _ledger('belief', {'id': belief_id, 'status': status, 'revision': b['revision']})
    return b


def correct_validation(belief_id: str, *, revision: int, reason: str, evidence: str, corrected_status: str) -> Dict[str, Any]:
    """A false validation is corrected by a new history entry pointing at the
    exact old one; the old entry and the proposition stay as they were."""
    if corrected_status not in BELIEF_STATUS:
        raise EpisodeError('unknown status')
    with _LOCK, closing(_connect()) as db:
        row = db.execute('SELECT data FROM beliefs WHERE belief_id=?', (belief_id,)).fetchone()
        if not row:
            raise EpisodeError('no such belief')
        b = json.loads(row['data'])
        if not any(h.get('kind') == 'validation' and i + 2 == revision for i, h in enumerate(b['history'])):
            raise EpisodeError('no validation at that revision')
        b['status'] = corrected_status
        b['revision'] += 1
        b['history'].append({'at': time.time(), 'status': corrected_status, 'kind': 'correction', 'corrects_revision': revision,
                             'reason': str(reason)[:300], 'evidence': str(evidence)[:300]})
        db.execute('UPDATE beliefs SET status=?, data=? WHERE belief_id=?', (corrected_status, json.dumps(b), belief_id))
    return b


def beliefs(status: Optional[str] = None) -> List[Dict[str, Any]]:
    with closing(_connect()) as db:
        q = 'SELECT data FROM beliefs' + (' WHERE status=?' if status else '') + ' ORDER BY created_at'
        return [json.loads(r['data']) for r in db.execute(q, (status,) if status else ())]


def retrieve(proposition: str, *, search: Optional[Callable[..., List[Dict[str, Any]]]] = None, limit: int = 10) -> Dict[str, Any]:
    """Evidence for AND against, always both. Hits whose text negates the
    proposition's key terms are listed as contrary; the rest as supporting.
    Nothing is dropped for disagreeing."""
    if search is None:
        import memory_catalog
        search = memory_catalog.search
    words = [w for w in re.findall(r'[a-z]{3,}', proposition.lower()) if w not in ('the', 'and', 'that', 'this', 'with', 'was', 'were')]
    hits = search(query=' '.join(words[:6]), limit=limit) if words else []
    supporting, contradicting = [], []
    for h in hits:
        text = str(h.get('display_text') or h.get('text') or '')
        item = {'id': h.get('id'), 'source': h.get('source'), 'excerpt': text[:240], 'occurred_at': h.get('occurred_at')}
        (contradicting if _NEG.search(text) else supporting).append(item)
    with closing(_connect()) as db:
        for r in db.execute('SELECT data FROM beliefs'):
            b = json.loads(r['data'])
            if any(w in b['proposition'].lower() for w in words[:3]):
                for e in b['contradicting_evidence']:
                    contradicting.append({'id': e, 'source': 'belief', 'excerpt': f"listed against '{b['proposition'][:80]}'", 'belief_id': b['belief_id']})
                for e in b['supporting_evidence']:
                    supporting.append({'id': e, 'source': 'belief', 'excerpt': f"listed for '{b['proposition'][:80]}'", 'belief_id': b['belief_id']})
    return {'proposition': proposition, 'supporting': supporting, 'contradicting': contradicting,
            'note': 'contrary hits are classified by negation words in their text; read them, this is not a verdict'}


def correct_audit(identity: str, *, reason: str, evidence: str) -> Dict[str, Any]:
    """A false checker judgement (claim_check) is retired by a pointer to it.
    The original record and the answer it judged are untouched."""
    import claim_check
    done = claim_check.retract(identity, reason, evidence)
    _ledger('audit_correction', {'id': identity, 'status': 'retracted' if done else 'already', 'revision': 0})
    return {'retracted': bool(done), 'identity': identity}


# ---------------------------------------------------------------- consolidation that yields (T080)

class Consolidator:
    """Run heavy background work in chunks. Between chunks it checkpoints its
    cursor and yields when the foreground is busy, so foreground persistence
    never waits on it."""
    def __init__(self, name: str, *, chunk: int = 20, foreground_busy: Callable[[], bool] = lambda: False,
                 clock: Callable[[], float] = time.monotonic):
        if isinstance(chunk, bool) or not isinstance(chunk, int) or chunk <= 0:
            raise ValueError('consolidation chunk must be a positive integer')
        self.name, self.chunk, self.foreground_busy, self.clock = name, chunk, foreground_busy, clock

    def cursor(self) -> int:
        with closing(_connect()) as db:
            row = db.execute('SELECT cursor FROM consolidation WHERE name=?', (self.name,)).fetchone()
        return int(row['cursor']) if row else 0

    def _checkpoint(self, cursor: int) -> None:
        with _LOCK, closing(_connect()) as db:
            db.execute('INSERT INTO consolidation VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET cursor=excluded.cursor, updated_at=excluded.updated_at',
                       (self.name, cursor, time.time()))

    def run(self, items: List[Any], work: Callable[[Any], Any], *, budget_s: float = 1.0) -> Dict[str, Any]:
        if isinstance(budget_s, bool) or not isinstance(budget_s, (int, float)) or not math.isfinite(budget_s) or budget_s < 0:
            raise ValueError('consolidation budget must be finite and nonnegative')
        start = self.clock()
        cursor = start_cursor = self.cursor()
        done = yielded = 0
        while cursor < len(items):
            if self.foreground_busy():
                yielded += 1
                break
            if self.clock() - start >= budget_s:
                break
            for item in items[cursor:cursor + self.chunk]:
                work(item)
                done += 1
                cursor += 1
                self._checkpoint(cursor)
        return {'name': self.name, 'processed': done, 'cursor': cursor, 'total': len(items), 'finished': cursor >= len(items),
                'yielded_to_foreground': bool(yielded), 'seconds': round(self.clock() - start, 3)}
