"""predictions.py -- pre-outcome predictions, validity, held-out evaluation,
bounded learning with rollback, and a revisable self-model (W10).

A prediction is written down before its outcome and cannot be scored by an
outcome that predates it. An outcome that was never measured leaves the
prediction unresolved; it is not a success. A comparison needs the same
publisher, the same measurement version, the same scope and an outcome
inside the horizon, or it is incomparable with the reasons listed.

Learning is a small table (a running mean and variance per key, capped so a
changed world shows) fitted only to the history handed in. It is evaluated
against a declared baseline on a held-out split; if it does not beat the
baseline, that is documented and no learning is claimed. Every parameter set
is a numbered version; rollback restores an earlier version and deletes no
observation. The self-model is a set of claims about herself, each with its
evidence and version history, revised the same way.

The numeric critic that already grades her command choices is reported here,
not replaced.
"""
from __future__ import annotations

import json
import math
import sqlite3
import sqlite_conn  # sqlitewal_pkg
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

PATH = Path(__file__).with_name('predictions.sqlite3')
_LOCK = threading.RLock()
COMPARISON = ('pending', 'unknown', 'partial', 'incomparable', 'supported', 'contradicted')
CELL_N_CAP = 50           # same forgetting as the critic: a changed world shows within ~50 samples
MODEL_VERSION = 1


class PredictionError(ValueError):
    pass


def _init_schema(db):   # sqlitewal_pkg: once per process (ASTRA_SQLITE_WAL); every open when off
    db.execute('CREATE TABLE IF NOT EXISTS predictions (prediction_id TEXT PRIMARY KEY, created_at REAL, status TEXT, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS observations (id INTEGER PRIMARY KEY AUTOINCREMENT, learner TEXT, key TEXT, x REAL, at REAL, source_id TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS params (learner TEXT, version INTEGER, created_at REAL, note TEXT, data TEXT NOT NULL, PRIMARY KEY (learner, version))')
    db.execute('CREATE TABLE IF NOT EXISTS current (learner TEXT PRIMARY KEY, version INTEGER)')
    db.execute('CREATE TABLE IF NOT EXISTS self_claims (claim_id TEXT PRIMARY KEY, created_at REAL, data TEXT NOT NULL)')


def _connect():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_conn.connect(PATH, timeout=10, isolation_level=None, init=_init_schema)   # sqlitewal_pkg
    db.row_factory = sqlite3.Row
    return db


def _ledger(kind: str, payload: Dict[str, Any]) -> None:
    try:
        import continuity_ledger, evidence_contract as ec
        continuity_ledger.append(ec.envelope(kind, payload, producer_id='predictions', source_category='system',
                                             dedup_key=f"{kind}:{payload.get('id')}:{payload.get('status')}:{payload.get('revision')}"))
    except Exception:  # noqa: BLE001
        pass


def _ledger_revision() -> Optional[int]:
    try:
        import continuity_ledger
        return continuity_ledger.snapshot().get('state_revision')
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- predictions (T081-T083)

def register(*, target: str, expected: Any, horizon_s: float, condition_or_action_id: Optional[str], scope: Dict[str, Any],
             assumptions: Optional[List[str]] = None, evidence_ids: Optional[List[str]] = None, model_version: int = MODEL_VERSION,
             tolerance: Optional[float] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """Write the prediction down now, with the ledger revision it was made from."""
    now = time.time() if now is None else now
    p = {'prediction_id': f'pred-{uuid.uuid4().hex[:12]}', 'created_at': now, 'created_from_revision': _ledger_revision(),
         'condition_or_action_id': condition_or_action_id, 'target_quantity_or_event': str(target)[:80], 'horizon_s': float(horizon_s),
         'expected_outcome': expected, 'tolerance': tolerance, 'assumptions': list(assumptions or []), 'prediction_model_version': int(model_version),
         'evidence_ids': list(evidence_ids or []), 'scope': dict(scope), 'comparison_status': 'pending', 'resolution': None}
    with _LOCK, closing(_connect()) as db:
        db.execute('INSERT INTO predictions VALUES (?,?,?,?)', (p['prediction_id'], now, 'pending', json.dumps(p, default=str)))
    _ledger('prediction', {'id': p['prediction_id'], 'status': 'pending', 'target': p['target_quantity_or_event']})
    return dict(p)


def compatibility(p: Dict[str, Any], outcome: Dict[str, Any]) -> List[str]:
    """Why an outcome may not be compared with this prediction (T083)."""
    reasons = []
    scope = p.get('scope') or {}
    for key in ('publisher_id', 'measurement_version'):
        if scope.get(key) is not None and outcome.get(key) != scope.get(key):
            reasons.append(f"{key} differs: predicted for {scope.get(key)!r}, outcome from {outcome.get(key)!r}")
    if scope.get('target') and outcome.get('target') and outcome['target'] != scope['target']:
        reasons.append('different target')
    ot = outcome.get('observed_time')
    if ot is not None and ot > p['created_at'] + p['horizon_s']:
        reasons.append(f"outcome at {ot:.1f} is outside the horizon ending {p['created_at'] + p['horizon_s']:.1f}")
    return reasons


def resolve(prediction_id: str, outcome: Dict[str, Any], *, now: Optional[float] = None) -> Dict[str, Any]:
    """Score one prediction against one outcome observation.
    T081: the outcome must postdate the prediction. T082: an unmeasured
    outcome leaves it unknown. T083: incompatible scopes are incomparable."""
    now = time.time() if now is None else now
    with _LOCK, closing(_connect()) as db:
        row = db.execute('SELECT data FROM predictions WHERE prediction_id=?', (prediction_id,)).fetchone()
        if not row:
            raise PredictionError('no such prediction')
        p = json.loads(row['data'])
        if p['comparison_status'] not in ('pending', 'unknown', 'partial'):
            return dict(p)
        ot = outcome.get('observed_time')
        if ot is None:
            status, detail = 'unknown', {'reason': 'outcome has no observed time'}
        elif ot < p['created_at']:
            raise PredictionError(f"outcome observed at {ot:.3f} predates the prediction made at {p['created_at']:.3f}; not scored")
        else:
            reasons = compatibility(p, outcome)
            value = outcome.get('value')
            if reasons:
                status, detail = 'incomparable', {'reasons': reasons}
            elif value is None:
                reason = str(outcome.get('unknown_reason') or 'endpoint not measured')[:240]
                status, detail = 'unknown', {'reason': reason + '; an intermediate reading is not substituted'}
            else:
                exp = p['expected_outcome']
                if isinstance(exp, dict) and 'min' in exp and 'max' in exp:
                    hit = exp['min'] <= value <= exp['max']
                    err = 0.0 if hit else min(abs(value - exp['min']), abs(value - exp['max']))
                elif isinstance(exp, (int, float)) and isinstance(value, (int, float)):
                    tol = p.get('tolerance') if p.get('tolerance') is not None else 0.0
                    err = abs(value - exp)
                    hit = err <= tol
                else:
                    hit, err = (exp == value), None
                status, detail = ('supported' if hit else 'contradicted'), {'value': value, 'error': err, 'observed_time': ot,
                                                                            'note': 'agreement does not establish cause'}
        p['comparison_status'] = status
        p['resolution'] = {'at': now, **detail, 'outcome_event_id': outcome.get('event_id')}
        db.execute('UPDATE predictions SET status=?, data=? WHERE prediction_id=?', (status, json.dumps(p, default=str), prediction_id))
    _ledger('prediction', {'id': prediction_id, 'status': status})
    return dict(p)


def predictions(status: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    with closing(_connect()) as db:
        q = 'SELECT data FROM predictions' + (' WHERE status=?' if status else '') + ' ORDER BY created_at DESC LIMIT ?'
        return [json.loads(r['data']) for r in db.execute(q, ((status, limit) if status else (limit,)))]


# ---------------------------------------------------------------- bounded learner with versions (T084-T086)

class TableLearner:
    """A running mean and variance per key, fitted only from observations that
    were handed in and stored. Parameters are versioned; observations are
    never deleted."""
    def __init__(self, name: str):
        self.name = name

    # --- observations (kept for ever)
    def observe(self, key: str, x: float, *, at: float, source_id: str = '') -> bool:
        if not isinstance(x, (int, float)) or isinstance(x, bool) or not math.isfinite(x):
            raise PredictionError('an observation must be a finite number')
        with _LOCK, closing(_connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                if source_id and db.execute('SELECT 1 FROM observations WHERE learner=? AND source_id=?', (self.name, source_id)).fetchone():
                    db.commit()
                    return False
                db.execute('INSERT INTO observations (learner, key, x, at, source_id) VALUES (?,?,?,?,?)',
                           (self.name, key, float(x), at, source_id))
                db.commit()
                return True
            except Exception:
                db.rollback()
                raise

    def observations(self) -> List[Dict[str, Any]]:
        with closing(_connect()) as db:
            return [dict(r) for r in db.execute('SELECT id, key, x, at, source_id FROM observations WHERE learner=? ORDER BY at, id', (self.name,))]

    # --- fitting
    @staticmethod
    def fit_table(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        cells: Dict[str, Dict[str, float]] = {}
        for r in rows:
            c = cells.setdefault(r['key'], {'n': 0, 'mean': 0.0, 'm2': 0.0})
            n = min(c['n'] + 1, CELL_N_CAP)
            delta = r['x'] - c['mean']
            c['mean'] += delta / n
            c['m2'] += delta * (r['x'] - c['mean'])
            c['n'] = n
        allx = [r['x'] for r in rows]
        return {'cells': cells, 'global_mean': (sum(allx) / len(allx)) if allx else None, 'n': len(rows)}

    def fit(self, *, note: str = '', rows: Optional[Sequence[Dict[str, Any]]] = None) -> Dict[str, Any]:
        rows = self.observations() if rows is None else list(rows)
        table = self.fit_table(rows)
        with _LOCK, closing(_connect()) as db:
            cur = db.execute('SELECT MAX(version) AS v FROM params WHERE learner=?', (self.name,)).fetchone()['v'] or 0
            version = cur + 1
            db.execute('INSERT INTO params VALUES (?,?,?,?,?)', (self.name, version, time.time(), note[:200], json.dumps(table)))
            db.execute('INSERT INTO current VALUES (?,?) ON CONFLICT(learner) DO UPDATE SET version=excluded.version', (self.name, version))
        _ledger('learner', {'id': self.name, 'status': 'fitted', 'revision': version})
        return {'version': version, **table}

    def current(self) -> Optional[Dict[str, Any]]:
        with closing(_connect()) as db:
            v = db.execute('SELECT version FROM current WHERE learner=?', (self.name,)).fetchone()
            if not v:
                return None
            row = db.execute('SELECT version, note, data FROM params WHERE learner=? AND version=?', (self.name, v['version'])).fetchone()
        return {'version': row['version'], 'note': row['note'], **json.loads(row['data'])}

    def versions(self) -> List[Dict[str, Any]]:
        with closing(_connect()) as db:
            return [dict(r) for r in db.execute('SELECT version, created_at, note FROM params WHERE learner=? ORDER BY version', (self.name,))]

    def rollback(self, version: int) -> Dict[str, Any]:
        """Point `current` at an earlier version. Nothing is deleted (T086)."""
        with _LOCK, closing(_connect()) as db:
            if not db.execute('SELECT 1 FROM params WHERE learner=? AND version=?', (self.name, version)).fetchone():
                raise PredictionError('no such version')
            db.execute('INSERT INTO current VALUES (?,?) ON CONFLICT(learner) DO UPDATE SET version=excluded.version', (self.name, version))
        _ledger('learner', {'id': self.name, 'status': 'rolled_back', 'revision': version})
        return self.current()

    # --- predicting
    @staticmethod
    def predict_with(table: Dict[str, Any], key: str) -> Dict[str, Any]:
        c = (table.get('cells') or {}).get(key)
        if c and c['n'] >= 2:
            var = c['m2'] / (c['n'] - 1)
            return {'value': c['mean'], 'sd': math.sqrt(max(var, 0.0)), 'n': c['n'], 'basis': f'cell {key}'}
        if table.get('global_mean') is not None:
            return {'value': table['global_mean'], 'sd': None, 'n': table.get('n', 0), 'basis': 'global mean; cell unseen or thin'}
        return {'value': None, 'sd': None, 'n': 0, 'basis': 'no history'}

    def predict(self, key: str) -> Dict[str, Any]:
        cur = self.current()
        if not cur:
            return {'value': None, 'sd': None, 'n': 0, 'basis': 'not fitted'}
        return dict(self.predict_with(cur, key), version=cur['version'])

    # --- held-out evaluation (T084)
    def evaluate(self, *, holdout_fraction: float = 0.3, min_train: int = 4) -> Dict[str, Any]:
        """Fit on the earlier part of the history, score on the later part
        against the declared baseline (the training global mean). Improvement is
        reported with its size; if there is none, no learning is claimed."""
        if (isinstance(holdout_fraction, bool) or not isinstance(holdout_fraction, (int, float))
                or not math.isfinite(holdout_fraction) or not 0 < holdout_fraction < 1
                or type(min_train) is not int or min_train < 1):
            return {'evaluated': False, 'reason': 'invalid chronological held-out split', 'claims_learning': False}
        rows = self.observations()
        if len(rows) < min_train + 2:
            return {'evaluated': False, 'reason': f'only {len(rows)} observations; need at least {min_train + 2}', 'claims_learning': False}
        cut = max(min_train, min(len(rows) - 2, int(round(len(rows) * (1 - holdout_fraction)))))
        train, held = rows[:cut], rows[cut:]
        table = self.fit_table(train)
        base = table['global_mean']
        errs_model, errs_base = [], []
        for r in held:
            pv = self.predict_with(table, r['key'])['value']
            errs_model.append(abs(r['x'] - (pv if pv is not None else base)))
            errs_base.append(abs(r['x'] - base))
        mae_m, mae_b = sum(errs_model) / len(held), sum(errs_base) / len(held)
        improved = mae_m < mae_b
        return {'evaluated': True, 'baseline': 'constant: training global mean', 'baseline_value': base,
                'train_n': len(train), 'held_out_n': len(held), 'mae_model': round(mae_m, 5), 'mae_baseline': round(mae_b, 5),
                'improvement': round(mae_b - mae_m, 5), 'claims_learning': improved,
                'note': ('the learner beats the baseline on the held-out split' if improved
                         else 'no improvement over the baseline on the held-out split; no learning is claimed')}


# ---------------------------------------------------------------- a history-specific regularity (T085)

REST_LEARNER = 'rest_reserve_per_lying_second'


def learn_from_rest_episodes(episodes_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The regularity: how much simulated reserve returns per counted lying
    second, per starting posture. Learned from her own rest episodes only;
    nothing here is told the answer."""
    learner = TableLearner(REST_LEARNER)
    added = 0
    for ep in episodes_rows:
        if ep.get('kind') != 'timed_rest':
            continue
        cov = ep.get('coverage') or {}
        lying = cov.get('lying_counted_seconds')
        la = ep.get('last_actual_values_by_channel') or {}
        e = la.get('energy')
        comp = ep.get('comparison') or {}
        if not lying or not e or e.get('value') is None or not comp.get('energy_comparable'):
            continue
        baseline_energy = None
        # the episode keeps the endpoint; the baseline lives in the bounds' first sample via the recovery row.
        baseline_energy = ep.get('baseline_energy')
        if baseline_energy is None:
            continue
        rate = (e['value'] - baseline_energy) / lying
        key = str((ep.get('bounds') or {}).get('observed_posture', {}).get('baseline') or 'unknown')
        if learner.observe(key, rate, at=ep.get('started') or 0, source_id=ep['episode_id']):
            added += 1
    return {'learner': REST_LEARNER, 'observations_added': added, 'total': len(learner.observations())}


def predict_rest(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """At the start of a timed rest: if her own history has a rate for this
    starting posture, write down what reserve should be at the planned end.
    With no history there is no prediction, and that is recorded as such."""
    before = row.get('baseline') or {}
    if before.get('energy') is None:
        return None
    try:
        import research
        if research.ablated('rest_learner'):
            return None                     # W13: switched off; observations and versions stay
    except ImportError:
        pass
    learner = TableLearner(REST_LEARNER)
    key = str(before.get('posture') or 'unknown')
    p = learner.predict(key)
    if p.get('value') is None or not p.get('basis', '').startswith('cell'):
        return None
    planned = float(row['planned_until']) - float(row['started_at'])
    expected = before['energy'] + p['value'] * planned
    sd = p.get('sd') or abs(p['value']) * 0.5
    return register(target='energy', expected={'min': max(0.0, expected - sd * planned), 'max': min(1.0, expected + sd * planned)},
                    horizon_s=planned + 120, condition_or_action_id=f"rest:{row['id']}",
                    scope={'publisher_id': before.get('publisher_id'), 'measurement_version': before.get('measurement_version'), 'target': 'energy'},
                    assumptions=['forecast approximates the full planned time lying; comparison requires at least 90 percent counted lying and a near-end sample',
                                 f'rate from cell {key} at version {p.get("version")}'],
                    evidence_ids=[f'learner:{REST_LEARNER}:v{p.get("version")}'], model_version=2, now=float(row['started_at']))


def resolve_rest_predictions(recovery_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Score a planned-end forecast only against a comparable near-end reading.

    The renderer may stop sampling before the timer. A historical middle sample
    is useful as history, but cannot be scored as the planned endpoint. The
    coverage rule is deliberately conservative until it can be calibrated on
    more complete rest episodes.
    """
    out = []
    rows_by_id = {r['id']: r for r in recovery_rows}
    for p in predictions(status='pending') + predictions(status='unknown'):
        cid = p.get('condition_or_action_id') or ''
        if not cid.startswith('rest:'):
            continue
        row = rows_by_id.get(cid[5:])
        if not row or row.get('status') == 'observing':
            continue
        after = row.get('latest') or {}
        planned = float(row['planned_until']) - float(row['started_at'])
        observed_at = after.get('energy_at', after.get('at'))
        gap = (float(row['planned_until']) - observed_at
               if isinstance(observed_at, (int, float)) and not isinstance(observed_at, bool) else None)
        lying = row.get('lying_observed_s')
        comparison = row.get('comparison') or {}
        reasons = []
        if row.get('status') != 'timer_elapsed':
            reasons.append('planned rest was interrupted or replaced')
        if not comparison.get('energy_comparable'):
            reasons.append('baseline and later reserve readings are not comparable')
        if gap is None or not 0 <= gap <= 6:
            reasons.append('no reserve sample within six seconds before the planned endpoint')
        if not isinstance(lying, (int, float)) or planned <= 0 or lying < planned * 0.9:
            reasons.append('less than 90 percent of planned time has counted lying evidence')
        if after.get('energy') is None:
            reasons.append('endpoint reserve value unavailable')
        value = after.get('energy') if not reasons else None
        reason = '; '.join(reasons) or None
        if (value is None and p['comparison_status'] == 'unknown'
                and (p.get('resolution') or {}).get('reason') == reason + '; an intermediate reading is not substituted'):
            continue
        scope = p.get('scope') or {}
        out.append(resolve(p['prediction_id'], {'value': value, 'observed_time': observed_at if value is not None else row.get('ended_at', row['planned_until']),
                                                'publisher_id': after.get('publisher_id') if value is not None else scope.get('publisher_id'),
                                                'measurement_version': after.get('measurement_version') if value is not None else scope.get('measurement_version'),
                                                'target': 'energy', 'event_id': f"recovery_memory:{row['id']}",
                                                'unknown_reason': reason}))
    return out


def rest_learning_view() -> Dict[str, Any]:
    """Bounded read-only evidence for a later native rest decision."""
    learner = TableLearner(REST_LEARNER)
    current = learner.current()
    evaluation = learner.evaluate()
    cells = (current or {}).get('cells') or {}
    estimates = [{'starting_posture': key, 'observations': int(cell['n']),
                  'reserve_change_per_counted_lying_second': round(cell['mean'], 7),
                  'learner_version': current['version']}
                 for key, cell in sorted(cells.items()) if cell.get('n', 0) >= 2][:5]
    recent = [p for p in predictions(limit=20) if str(p.get('condition_or_action_id') or '').startswith('rest:')][:3]
    forecasts = [{'id': p['prediction_id'], 'rest_id': p['condition_or_action_id'][5:],
                  'status': p['comparison_status'] if p.get('prediction_model_version', 1) >= 2 else 'legacy_unverified',
                  'comparison_rule': ('near_endpoint_90pct_lying' if p.get('prediction_model_version', 1) >= 2
                                      else 'legacy_latest_sample_may_be_intermediate'),
                  'expected_end_reserve': p['expected_outcome'],
                  'result': p.get('resolution') if p.get('prediction_model_version', 1) >= 2 else None}
                 for p in recent]
    return {'source': 'past simulated-body rest episodes', 'estimates': estimates,
            'held_out': {key: evaluation.get(key) for key in
                         ('evaluated', 'train_n', 'held_out_n', 'mae_model', 'mae_baseline', 'claims_learning', 'reason')
                         if key in evaluation},
            'recent_forecasts': forecasts,
            'meaning': ('These are associations from measured history, not a current sensation or proof that rest caused a change. '
                        'Legacy forecast success labels may have used intermediate readings and are unverified. '
                        'Unknown forecasts are not successes. Astra chooses whether to rest or do something else.')}


# ---------------------------------------------------------------- revisable self-model

def claim(statement: str, *, parameters: Dict[str, Any], evidence_ids: List[str], author: str = 'system') -> Dict[str, Any]:
    c = {'claim_id': f'self-{uuid.uuid4().hex[:10]}', 'statement': str(statement)[:300], 'parameters': dict(parameters),
         'evidence_ids': list(evidence_ids), 'author': author, 'version': 1, 'created_at': time.time(),
         'history': [{'version': 1, 'at': time.time(), 'parameters': dict(parameters), 'evidence_ids': list(evidence_ids), 'note': 'first'}]}
    with _LOCK, closing(_connect()) as db:
        db.execute('INSERT INTO self_claims VALUES (?,?,?)', (c['claim_id'], c['created_at'], json.dumps(c)))
    _ledger('self_claim', {'id': c['claim_id'], 'status': 'claimed', 'revision': 1})
    return c


def revise_claim(claim_id: str, *, parameters: Dict[str, Any], evidence_ids: List[str], note: str) -> Dict[str, Any]:
    with _LOCK, closing(_connect()) as db:
        row = db.execute('SELECT data FROM self_claims WHERE claim_id=?', (claim_id,)).fetchone()
        if not row:
            raise PredictionError('no such claim')
        c = json.loads(row['data'])
        c['version'] += 1
        c['parameters'] = dict(parameters)
        c['evidence_ids'] = list(dict.fromkeys(c['evidence_ids'] + list(evidence_ids)))
        c['history'].append({'version': c['version'], 'at': time.time(), 'parameters': dict(parameters), 'evidence_ids': list(evidence_ids), 'note': note[:200]})
        db.execute('UPDATE self_claims SET data=? WHERE claim_id=?', (json.dumps(c), claim_id))
    _ledger('self_claim', {'id': claim_id, 'status': 'revised', 'revision': c['version']})
    return c


def rollback_claim(claim_id: str, version: int) -> Dict[str, Any]:
    """Restore an earlier version's parameters as a new version; the evidence
    and the history stay."""
    with _LOCK, closing(_connect()) as db:
        row = db.execute('SELECT data FROM self_claims WHERE claim_id=?', (claim_id,)).fetchone()
        if not row:
            raise PredictionError('no such claim')
        c = json.loads(row['data'])
        old = next((h for h in c['history'] if h['version'] == version), None)
        if not old:
            raise PredictionError('no such version')
        c['version'] += 1
        c['parameters'] = dict(old['parameters'])
        c['history'].append({'version': c['version'], 'at': time.time(), 'parameters': dict(old['parameters']), 'evidence_ids': [],
                             'note': f'rolled back to version {version}'})
        db.execute('UPDATE self_claims SET data=? WHERE claim_id=?', (json.dumps(c), claim_id))
    return c


def claims() -> List[Dict[str, Any]]:
    with closing(_connect()) as db:
        return [json.loads(r['data']) for r in db.execute('SELECT data FROM self_claims ORDER BY created_at')]


# ---------------------------------------------------------------- the critic, reported not replaced

def critic_status(state_path: str = 'critic_state.json') -> Dict[str, Any]:
    try:
        import critic
        c = critic.TableCritic(state_path=state_path)
        return {'available': True, **c.snapshot()}
    except Exception as exc:  # noqa: BLE001
        return {'available': False, 'error': f'{type(exc).__name__}: {exc}'[:120]}


def report() -> Dict[str, Any]:
    learner = TableLearner(REST_LEARNER)
    return {'predictions': predictions(limit=5), 'rest_learner': {'current': learner.current(), 'versions': learner.versions(),
                                                                 'observations': len(learner.observations())},
            'self_claims': claims()[-5:], 'critic': critic_status()}
