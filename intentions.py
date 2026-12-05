"""intentions.py -- goals and prospective memory (W06).

A goal says what is wanted and who wanted it. Storing a goal does not make it
hers: a proposal from a person or a file stays `proposed` until a native
decision adopts it, and the adoption points at that decision. An intention is
a goal with a bounded trigger: "when X, consider doing Y". When X is met, the
intention does not act; it raises a decision opportunity that reaches her on
the next free-time check. Only an intention that carries an explicit
delegation is flagged as executable, and even then this module executes
nothing.

Triggers are written in a small fixed language (time after, time at, a named
event, a body quantity in a range). They are checked against facts handed in
by the caller. There is no code, no file, no network in a trigger, and the
facts a trigger may read are whitelisted.

A restart keeps every commitment and marks its prerequisites unverified until
fresh evidence is seen. A full goal set asks for review; it never deletes.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
import sqlite_conn  # sqlitewal_pkg
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional

PATH = Path(__file__).with_name('intentions.sqlite3')
_LOCK = threading.RLock()

GOAL_STATUS = ('proposed', 'adopted', 'active', 'waiting', 'suspended', 'completed', 'abandoned', 'invalidated')
ORIGINS = ('native', 'user', 'system', 'researcher', 'retrieved')
MAX_ACTIVE = 5
MAX_WAITING = 20

TRIGGER_KINDS = {
    'time_after': {'seconds'},                 # fires once `seconds` after adoption
    'time_at': {'at'},                         # fires once at wall time `at`
    'event': {'event_type'},                   # fires when an event of that type arrives
    'quantity': {'quantity', 'below', 'above'},  # fires when a whitelisted body quantity crosses
}
FACT_QUANTITIES = frozenset(('energy', 'sleepPressure', 'muscle', 'vestibular', 'effort', 'fatigue_max'))
PREREQ_CHECKS = frozenset(('body_live', 'same_publisher', 'awake', 'not_in_conversation'))
ACTION_CLASSES = ('decision_opportunity', 'delegated_execute')
_BAD = re.compile(r'[\\/(){}\[\]<>;`$]|import|exec|eval|open|file|http|\.py|\.json', re.I)


class IntentionError(ValueError):
    pass


def _finite(value):
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except (ValueError, OverflowError):
        return False


def _init_schema(db):   # sqlitewal_pkg: once per process (ASTRA_SQLITE_WAL); every open when off
    db.execute('CREATE TABLE IF NOT EXISTS goals (goal_id TEXT PRIMARY KEY, created_at REAL, status TEXT, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS intentions (intention_id TEXT PRIMARY KEY, created_at REAL, status TEXT, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS opportunities (opportunity_id TEXT PRIMARY KEY, created_at REAL, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS boots (boot_id TEXT PRIMARY KEY, at REAL)')


def _connect():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_conn.connect(PATH, timeout=10, isolation_level=None, init=_init_schema)   # sqlitewal_pkg
    db.row_factory = sqlite3.Row
    return db


def _ledger(kind: str, payload: Dict[str, Any]) -> None:
    try:
        import continuity_ledger, evidence_contract as ec
        continuity_ledger.append(ec.envelope(kind, payload, producer_id='intentions', source_category='system',
                                             dedup_key=f"{kind}:{payload.get('id')}:{payload.get('status')}:{payload.get('revision')}"))
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- goals

def propose(desired_outcome: str, *, origin: str, evidence_ids: Optional[List[str]] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """Store a goal as proposed. Whoever proposed it, it is not native-authored
    until a native decision adopts it (T053)."""
    now = time.time() if now is None else now
    if origin not in ORIGINS:
        raise IntentionError(f'unknown origin {origin!r}')
    if _BAD.search(desired_outcome or '') and origin in ('retrieved', 'researcher'):
        raise IntentionError('a proposed outcome from retrieved or researcher text may not carry code, paths or links')
    goal = {'goal_id': f'goal-{uuid.uuid4().hex[:12]}', 'origin': origin, 'adoption_status': 'proposed',
            'adoption_decision_id': None, 'native_authored': False, 'desired_outcome': str(desired_outcome)[:300],
            'created_at': now, 'revision': 1, 'evidence_ids': list(evidence_ids or []), 'status': 'proposed', 'history': []}
    with _LOCK, closing(_connect()) as db:
        db.execute('INSERT INTO goals VALUES (?,?,?,?)', (goal['goal_id'], now, 'proposed', json.dumps(goal)))
    _ledger('goal', {'id': goal['goal_id'], 'status': 'proposed', 'origin': origin, 'revision': 1})
    return dict(goal)


def capacity(now: Optional[float] = None) -> Dict[str, Any]:
    with closing(_connect()) as db:
        active = db.execute("SELECT count(*) FROM goals WHERE status='active'").fetchone()[0]
        waiting = db.execute("SELECT count(*) FROM goals WHERE status IN ('adopted','waiting')").fetchone()[0]
    return {'active': active, 'waiting': waiting, 'max_active': MAX_ACTIVE, 'max_waiting': MAX_WAITING,
            'review_required': active >= MAX_ACTIVE or waiting >= MAX_WAITING}


def adopt(goal_id: str, *, decision_id: str, by: str = 'native', activate: bool = True, now: Optional[float] = None) -> Dict[str, Any]:
    """Adoption needs a decision id (a turn or ledger event) and says who
    decided. A full set returns review_required and changes nothing (T059)."""
    now = time.time() if now is None else now
    if not decision_id:
        raise IntentionError('adoption needs the id of the decision that adopted it')
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        cap = {'active': db.execute("SELECT count(*) FROM goals WHERE status='active'").fetchone()[0],
               'waiting': db.execute("SELECT count(*) FROM goals WHERE status IN ('adopted','waiting')").fetchone()[0],
               'max_active': MAX_ACTIVE, 'max_waiting': MAX_WAITING}
        cap['review_required'] = cap['active'] >= MAX_ACTIVE or cap['waiting'] >= MAX_WAITING
        row = db.execute('SELECT data FROM goals WHERE goal_id=?', (goal_id,)).fetchone()
        if not row:
            raise IntentionError('no such goal')
        goal = json.loads(row['data'])
        target = 'active' if activate else 'waiting'
        occupancy_statuses = ('active',) if target == 'active' else ('adopted', 'waiting')
        occupied = cap[target] - int(goal.get('status') in occupancy_statuses)
        if occupied >= (MAX_ACTIVE if target == 'active' else MAX_WAITING):
            db.rollback()
            return {**goal, 'review_required': True, 'capacity': cap,
                    'note': 'the goal set is full; nothing was adopted or deleted. Review, suspend or abandon a goal first.'}
        goal.update(adoption_status='adopted', adoption_decision_id=str(decision_id)[:80], adopted_by=by,
                    native_authored=(by == 'native'), status=target, revision=goal['revision'] + 1)
        goal['history'].append({'at': now, 'status': target, 'decision_id': decision_id, 'by': by})
        db.execute('UPDATE goals SET status=?, data=? WHERE goal_id=?', (target, json.dumps(goal), goal_id))
        db.commit()
    _ledger('goal', {'id': goal_id, 'status': target, 'decision_id': decision_id, 'by': by, 'revision': goal['revision']})
    return dict(goal)


def set_goal_status(goal_id: str, status: str, *, reason: str, evidence_ids: Optional[List[str]] = None, now: Optional[float] = None) -> Dict[str, Any]:
    now = time.time() if now is None else now
    if status not in GOAL_STATUS:
        raise IntentionError(f'unknown status {status!r}')
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT data FROM goals WHERE goal_id=?', (goal_id,)).fetchone()
        if not row:
            raise IntentionError('no such goal')
        goal = json.loads(row['data'])
        if status in ('active', 'waiting', 'adopted'):
            if goal.get('adoption_status') != 'adopted' or not goal.get('adoption_decision_id'):
                raise IntentionError('activation requires an adopted goal and its decision receipt')
            statuses = ('active',) if status == 'active' else ('adopted', 'waiting')
            occupied = sum(db.execute('SELECT count(*) FROM goals WHERE status=? AND goal_id<>?', (s, goal_id)).fetchone()[0] for s in statuses)
            if occupied >= (MAX_ACTIVE if status == 'active' else MAX_WAITING):
                raise IntentionError('the goal set is full; review or suspend a goal first')
        if status == 'completed' and not evidence_ids:
            raise IntentionError('completion requires declared evidence')
        goal.update(status=status, revision=goal['revision'] + 1)
        goal['evidence_ids'] = list(dict.fromkeys(goal['evidence_ids'] + list(evidence_ids or [])))
        goal['history'].append({'at': now, 'status': status, 'reason': str(reason)[:200], 'evidence_ids': list(evidence_ids or [])})
        db.execute('UPDATE goals SET status=?, data=? WHERE goal_id=?', (status, json.dumps(goal), goal_id))
        db.commit()
    _ledger('goal', {'id': goal_id, 'status': status, 'reason': reason, 'revision': goal['revision']})
    return dict(goal)


def goals(status: Optional[str] = None) -> List[Dict[str, Any]]:
    with closing(_connect()) as db:
        q = 'SELECT data FROM goals' + (' WHERE status=?' if status else '') + ' ORDER BY created_at'
        return [json.loads(r['data']) for r in db.execute(q, (status,) if status else ())]


# ---------------------------------------------------------------- triggers (bounded language)

def validate_trigger(trigger: Dict[str, Any]) -> Dict[str, Any]:
    """Only the fixed kinds and fields. Anything that smells of code, a path,
    a link or a name outside the whitelist is refused with the reason (T058)."""
    if not isinstance(trigger, dict):
        raise IntentionError('trigger must be a mapping')
    kind = trigger.get('kind')
    if kind not in TRIGGER_KINDS:
        raise IntentionError(f'trigger kind {kind!r} is not in the bounded language {sorted(TRIGGER_KINDS)}')
    extra = set(trigger) - {'kind', 'once'} - TRIGGER_KINDS[kind]
    if extra:
        raise IntentionError(f'trigger fields {sorted(extra)} are not allowed for {kind}')
    for k, v in trigger.items():
        if isinstance(v, str) and _BAD.search(v):
            raise IntentionError(f'trigger field {k!r} may not carry code, paths or links')
    if kind == 'quantity':
        if trigger.get('quantity') not in FACT_QUANTITIES:
            raise IntentionError(f"quantity {trigger.get('quantity')!r} is not a readable body fact {sorted(FACT_QUANTITIES)}")
        if 'below' not in trigger and 'above' not in trigger:
            raise IntentionError('a quantity trigger needs below or above')
    if kind == 'time_after' and not (isinstance(trigger.get('seconds'), (int, float)) and trigger['seconds'] > 0):
        raise IntentionError('time_after needs positive seconds')
    if kind == 'time_at' and not isinstance(trigger.get('at'), (int, float)):
        raise IntentionError('time_at needs a wall time')
    if kind == 'event' and not re.fullmatch(r'[a-z_]{1,40}', str(trigger.get('event_type', ''))):
        raise IntentionError('event_type must be a short lower-case name')
    return {**trigger, 'once': bool(trigger.get('once', True))}


def _trigger_hits(intention: Dict[str, Any], *, now: float, facts: Dict[str, Any], events: List[Dict[str, Any]]) -> Optional[str]:
    """Return the id of the thing that satisfied the trigger, or None. Reads
    only whitelisted facts and the events handed in."""
    t = intention['trigger']
    kind = t['kind']
    if kind == 'time_after':
        due = intention['adopted_at'] + t['seconds']
        return f"time:{int(due)}" if now >= due else None
    if kind == 'time_at':
        return f"time:{int(t['at'])}" if now >= t['at'] else None
    if kind == 'event':
        for e in events:
            if e.get('event_type') == t['event_type'] and e.get('event_id'):
                return str(e['event_id'])
        return None
    if kind == 'quantity':
        q = facts.get('quantities', {}).get(t['quantity'])
        if not isinstance(q, dict) or q.get('value') is None:
            return None
        v = q['value']
        if ('below' in t and v < t['below']) or ('above' in t and v > t['above']):
            return f"quantity:{t['quantity']}:{q.get('observed_time')}"
    return None


# ---------------------------------------------------------------- intentions

def commit(goal_id: str, *, trigger: Dict[str, Any], decision_id: str, allowed_action_class: str = 'decision_opportunity',
           delegation_source: Optional[str] = None, prerequisites: Optional[List[str]] = None, resource_limit: Optional[Dict[str, Any]] = None,
           review_or_expiry: Optional[float] = None, success_evidence: str = '', now: Optional[float] = None) -> Dict[str, Any]:
    """Adopt an intention on an adopted goal. Its trigger is validated here.
    Delegated execution must name its delegation source (T060, T090)."""
    now = time.time() if now is None else now
    if allowed_action_class not in ACTION_CLASSES:
        raise IntentionError(f'unknown action class {allowed_action_class!r}')
    if allowed_action_class == 'delegated_execute' and not delegation_source:
        raise IntentionError('delegated execution must name who delegated it')
    for p in prerequisites or []:
        if p not in PREREQ_CHECKS:
            raise IntentionError(f'prerequisite {p!r} is not a known check {sorted(PREREQ_CHECKS)}')
    trig = validate_trigger(trigger)
    with _LOCK, closing(_connect()) as db:
        row = db.execute('SELECT data FROM goals WHERE goal_id=?', (goal_id,)).fetchone()
        if not row:
            raise IntentionError('no such goal')
        goal = json.loads(row['data'])
        if goal['adoption_status'] != 'adopted':
            raise IntentionError('an intention needs an adopted goal; this one is only proposed')
        it = {'intention_id': f'int-{uuid.uuid4().hex[:12]}', 'goal_id': goal_id, 'origin': goal['origin'],
              'adoption_decision_id': str(decision_id)[:80], 'adopted_at': now, 'trigger': trig,
              'prerequisites': [{'check': p, 'verified': False, 'verified_at': None} for p in (prerequisites or [])],
              'allowed_action_class': allowed_action_class, 'delegation_source': delegation_source,
              'resource_limit': dict(resource_limit or {}), 'review_or_expiry': review_or_expiry,
              'success_evidence': str(success_evidence)[:200], 'status': 'active', 'consumed_trigger_ids': [],
              'revision': 1, 'boot_id': None, 'history': [{'at': now, 'status': 'active', 'decision_id': decision_id}]}
        db.execute('INSERT INTO intentions VALUES (?,?,?,?)', (it['intention_id'], now, 'active', json.dumps(it)))
    _ledger('intention', {'id': it['intention_id'], 'status': 'active', 'revision': 1, 'goal_id': goal_id})
    return dict(it)


def _save_intention(db, it: Dict[str, Any]) -> None:
    db.execute('UPDATE intentions SET status=?, data=? WHERE intention_id=?', (it['status'], json.dumps(it), it['intention_id']))


def verify_prerequisites(intention_id: str, *, facts: Dict[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
    """Fresh evidence only: a fact observed before this boot does not count."""
    now = time.time() if now is None else now
    with _LOCK, closing(_connect()) as db:
        row = db.execute('SELECT data FROM intentions WHERE intention_id=?', (intention_id,)).fetchone()
        if not row:
            raise IntentionError('no such intention')
        it = json.loads(row['data'])
        boot_at = facts.get('boot_at', 0)
        for p in it['prerequisites']:
            fact = facts.get(p['check'])
            stamp = fact.get('observed_time') if isinstance(fact, dict) else None
            fresh = (_finite(stamp) and _finite(boot_at) and _finite(now)
                     and boot_at <= stamp <= now)
            p['verified'] = bool(fresh and fact.get('value') is True)
            p['verified_at'] = now if p['verified'] else None
            p['reason'] = None if p['verified'] else ('no fresh evidence since boot' if not fresh else 'evidence says no')
        _save_intention(db, it)
    return dict(it)


def revise(intention_id: str, *, reason: str, trigger: Optional[Dict[str, Any]] = None, prerequisites: Optional[List[str]] = None,
           decision_id: str, now: Optional[float] = None) -> Dict[str, Any]:
    """A revised plan is the same intention at a new revision; the old trigger
    is kept in its history (T057)."""
    now = time.time() if now is None else now
    with _LOCK, closing(_connect()) as db:
        row = db.execute('SELECT data FROM intentions WHERE intention_id=?', (intention_id,)).fetchone()
        if not row:
            raise IntentionError('no such intention')
        it = json.loads(row['data'])
        it['history'].append({'at': now, 'status': 'revised', 'reason': str(reason)[:200], 'decision_id': decision_id,
                              'previous_trigger': it['trigger'], 'previous_prerequisites': it['prerequisites']})
        if trigger is not None:
            it['trigger'] = validate_trigger(trigger)
            it['consumed_trigger_ids'] = []
            it.pop('pending_trigger_id', None)
            it.pop('reviewed_trigger_ids', None)
        if prerequisites is not None:
            for p in prerequisites:
                if p not in PREREQ_CHECKS:
                    raise IntentionError(f'prerequisite {p!r} is not a known check')
            it['prerequisites'] = [{'check': p, 'verified': False, 'verified_at': None} for p in prerequisites]
        it['revision'] += 1
        _save_intention(db, it)
    _ledger('intention', {'id': intention_id, 'status': 'revised', 'revision': it['revision'], 'reason': reason})
    return dict(it)


def abandon(intention_id: str, *, reason: str, evidence_ids: Optional[List[str]] = None, decision_id: str, now: Optional[float] = None) -> Dict[str, Any]:
    now = time.time() if now is None else now
    with _LOCK, closing(_connect()) as db:
        row = db.execute('SELECT data FROM intentions WHERE intention_id=?', (intention_id,)).fetchone()
        if not row:
            raise IntentionError('no such intention')
        it = json.loads(row['data'])
        it.update(status='abandoned', revision=it['revision'] + 1)
        it['history'].append({'at': now, 'status': 'abandoned', 'reason': str(reason)[:200], 'decision_id': decision_id,
                              'evidence_ids': list(evidence_ids or [])})
        _save_intention(db, it)
    _ledger('intention', {'id': intention_id, 'status': 'abandoned', 'revision': it['revision'], 'reason': reason})
    return dict(it)


def intentions(status: Optional[str] = None) -> List[Dict[str, Any]]:
    with closing(_connect()) as db:
        q = 'SELECT data FROM intentions' + (' WHERE status=?' if status else '') + ' ORDER BY created_at'
        return [json.loads(r['data']) for r in db.execute(q, (status,) if status else ())]


# ---------------------------------------------------------------- restart

def on_boot(boot_id: str, *, now: Optional[float] = None) -> Dict[str, Any]:
    """Every active intention comes back with its prerequisites unverified.
    Nothing fires until fresh evidence is seen (T055)."""
    now = time.time() if now is None else now
    reset = []
    with _LOCK, closing(_connect()) as db:
        already = db.execute('SELECT 1 FROM boots WHERE boot_id=?', (boot_id,)).fetchone()
        if already:
            return {'boot_id': boot_id, 'already_handled': True, 'reset': []}
        db.execute('INSERT INTO boots VALUES (?,?)', (boot_id, now))
        for r in db.execute("SELECT data FROM intentions WHERE status='active'"):
            it = json.loads(r['data'])
            for p in it['prerequisites']:
                p.update(verified=False, verified_at=None, reason='restart: not yet re-verified')
            it['boot_id'] = boot_id
            it['history'].append({'at': now, 'status': 'restart', 'boot_id': boot_id})
            _save_intention(db, it)
            reset.append(it['intention_id'])
    return {'boot_id': boot_id, 'already_handled': False, 'reset': reset}


# ---------------------------------------------------------------- evaluation (raises opportunities, executes nothing)

def evaluate(*, now: Optional[float] = None, facts: Optional[Dict[str, Any]] = None, events: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Check every active intention. A satisfied trigger raises ONE decision
    opportunity per satisfying id (T056) and never executes (T060). Expired
    intentions are marked and raise a review opportunity instead."""
    now = time.time() if now is None else now
    facts = facts or {}
    events = events or []
    raised = []
    try:
        import research
        if research.ablated('intentions'):
            return []                       # W13: the mechanism is switched off; nothing is deleted
    except ImportError:
        pass
    with _LOCK, closing(_connect()) as db:
        for r in db.execute("SELECT data FROM intentions WHERE status='active'"):
            it = json.loads(r['data'])
            if it.get('review_or_expiry') and now >= it['review_or_expiry']:
                it['status'] = 'review_due'
                it['history'].append({'at': now, 'status': 'review_due'})
                _save_intention(db, it)
                raised.append(_opportunity(db, it, kind='review', trigger_id=f"expiry:{int(it['review_or_expiry'])}", now=now))
                continue
            # A one-shot condition already observed during prerequisite review
            # stays held by exact evidence id, even if its event is not repeated.
            hit = it.get('pending_trigger_id') or _trigger_hits(it, now=now, facts=facts, events=events)
            if not hit or hit in it['consumed_trigger_ids']:
                continue
            unverified = [p['check'] for p in it['prerequisites'] if not p['verified']]
            if unverified:
                # The trigger is real, but the plan's premises are unverified since restart:
                # raise one prerequisite review, without spending the condition.
                kind = 'prerequisite_review'
                if it['trigger'].get('once', True):
                    it['pending_trigger_id'] = hit
                reviewed = it.setdefault('reviewed_trigger_ids', [])
                if hit in reviewed:
                    continue
                reviewed.append(hit)
            else:
                kind = 'delegated_execute' if it['allowed_action_class'] == 'delegated_execute' else 'native_decision'
                it['consumed_trigger_ids'].append(hit)
                it.pop('pending_trigger_id', None)
            if it['trigger'].get('once', True) and kind != 'prerequisite_review':
                it['status'] = 'fired'
                it['history'].append({'at': now, 'status': 'fired', 'trigger_id': hit})
            _save_intention(db, it)
            raised.append(_opportunity(db, it, kind=kind, trigger_id=hit, now=now, unverified=unverified))
    return raised


def _opportunity(db, it: Dict[str, Any], *, kind: str, trigger_id: str, now: float, unverified: Optional[List[str]] = None) -> Dict[str, Any]:
    op = {'opportunity_id': f'opp-{uuid.uuid4().hex[:12]}', 'intention_id': it['intention_id'], 'goal_id': it['goal_id'],
          'kind': kind, 'trigger_id': trigger_id, 'raised_at': now, 'executed': False, 'presented_in': None,
          'delegation_source': it.get('delegation_source') if kind == 'delegated_execute' else None,
          'unverified_prerequisites': list(unverified or []), 'resource_limit': it.get('resource_limit'),
          'note': ('this is an opportunity for a native decision; nothing has been done' if kind != 'delegated_execute'
                   else 'explicitly delegated: a caller may execute within the resource limit, citing the delegation source')}
    db.execute('INSERT INTO opportunities VALUES (?,?,?)', (op['opportunity_id'], now, json.dumps(op)))
    _ledger('opportunity', {'id': op['opportunity_id'], 'status': kind, 'intention_id': it['intention_id'], 'revision': 0})
    return op


def open_opportunities() -> List[Dict[str, Any]]:
    with closing(_connect()) as db:
        rows = [json.loads(r['data']) for r in db.execute('SELECT data FROM opportunities ORDER BY created_at')]
    return [o for o in rows if o.get('presented_in') is None]


def mark_presented(opportunity_ids: List[str], turn_id: str) -> None:
    with _LOCK, closing(_connect()) as db:
        for oid in opportunity_ids:
            row = db.execute('SELECT data FROM opportunities WHERE opportunity_id=?', (oid,)).fetchone()
            if row:
                op = json.loads(row['data'])
                op['presented_in'] = turn_id
                db.execute('UPDATE opportunities SET data=? WHERE opportunity_id=?', (json.dumps(op), oid))


def describe_for_prompt(opps: List[Dict[str, Any]]) -> str:
    """Plain words for her free-time prompt. Says what was met, not what to do."""
    if not opps:
        return ''
    with closing(_connect()) as db:
        goals_by_id = {r['goal_id']: json.loads(r['data']) for r in db.execute('SELECT goal_id, data FROM goals')}
    lines = []
    for o in opps:
        g = goals_by_id.get(o['goal_id'], {})
        what = g.get('desired_outcome', '?')
        if o['kind'] == 'review':
            lines.append(f"- a commitment is due for review: {what}")
        elif o['kind'] == 'prerequisite_review':
            lines.append(f"- the condition for '{what}' was met, but since the restart these are unverified: {', '.join(o['unverified_prerequisites'])}")
        else:
            lines.append(f"- the condition for '{what}' was met")
    return ('These commitments of yours had their condition met. Meeting a condition is an invitation to decide, '
            'not an instruction; you may revise or abandon a plan whose reasons have changed.\n' + '\n'.join(lines))
