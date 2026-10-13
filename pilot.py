"""pilot.py -- pilot, sealed evaluation and longitudinal evidence (W15).

A protocol seals the primary endpoints, sample design, exclusion rules and
analysis. Its hash fixes that content; it does not prove when outcomes were
first seen. A changed protocol is a new protocol. Every
attempted episode is registered, including the ones that failed for
technical reasons and the ones excluded by rule, so the denominators are
complete. Frames, ticks and prompts inside one episode are one episode when
inferring, never independent samples. The report keeps four readings apart:
what the machinery did, what she natively did, what changed over time, and
what any of it means for experience, which this report never claims.
"""
from __future__ import annotations

import hashlib
import copy
import json
import math
import statistics
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ROOT = Path(__file__).parent
EPISODE_STATUS = ('attempted', 'completed', 'technical_failure', 'excluded', 'ambiguous')
READINGS = ('mechanical', 'native', 'developmental', 'consciousness')


class PilotError(ValueError):
    pass


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _snapshot(value):
    """Copy only finite JSON data, without coercing arbitrary objects to text."""
    def check(item):
        if item is None or isinstance(item, (str, bool)):
            return
        if isinstance(item, (int, float)) and _finite(item) is not None:
            return
        if isinstance(item, list):
            for child in item:
                check(child)
            return
        if isinstance(item, dict) and all(isinstance(k, str) for k in item):
            for child in item.values():
                check(child)
            return
        raise PilotError('pilot evidence must be finite JSON data')
    check(value)
    return copy.deepcopy(value)


def _timestamp(value):
    number = _finite(value)
    if number is None:
        raise PilotError('a timestamp must be a finite number, not a boolean')
    return number


def _protocol_body(proto):
    if not isinstance(proto, dict):
        raise PilotError('a protocol must be a mapping')
    body = _snapshot({k: proto[k] for k in ('endpoints', 'sample_design', 'exclusions', 'analysis')})
    endpoints = body['endpoints']
    if not isinstance(endpoints, list) or not endpoints or not all(
        isinstance(e, dict) and all(isinstance(e.get(k), str) and e[k].strip()
                                   for k in ('name', 'measure', 'success_rule')) for e in endpoints):
        raise PilotError('every endpoint needs a name, a measure and a success rule')
    if not isinstance(body['sample_design'], dict) or not isinstance(body['analysis'], dict):
        raise PilotError('sample design and analysis must be mappings')
    if not isinstance(body['exclusions'], list) or not all(isinstance(x, str) and x.strip() for x in body['exclusions']):
        raise PilotError('exclusions must be a list of named rules')
    rule = body['analysis'].get('within_episode', 'last')
    if rule is not None and (not isinstance(rule, str) or rule not in ('last', 'mean', 'max', 'min')):
        raise PilotError('unsupported within-episode analysis rule')
    return body


def _digest(body):
    # Keep the original serialization for valid existing JSON protocols.
    return hashlib.sha256(json.dumps(body, sort_keys=True, allow_nan=False).encode('utf-8')).hexdigest()


def _mean(values):
    if not values:
        return None
    try:
        value = math.fsum(v / len(values) for v in values)
    except (OverflowError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _trace(value):
    if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
        raise PilotError('a trace must be a list of source references')
    return _snapshot(value)


def _ledger(kind: str, payload: Dict[str, Any]) -> None:
    try:
        import continuity_ledger, evidence_contract as ec
        continuity_ledger.append(ec.envelope(kind, payload, producer_id='pilot', source_category='system',
                                             dedup_key=f"{kind}:{payload.get('id')}:{payload.get('status')}"))
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- frozen protocol (T111)

def seal_protocol(*, endpoints: List[Dict[str, Any]], sample_design: Dict[str, Any], exclusions: List[str],
                  analysis: Dict[str, Any], owner: str, now: Optional[float] = None) -> Dict[str, Any]:
    """Snapshot the decision rules. Sealing alone cannot prove preregistration."""
    now = _timestamp(time.time() if now is None else now)
    if not isinstance(owner, str) or not owner.strip():
        raise PilotError('a protocol needs an owner')
    body = _protocol_body({'endpoints': endpoints, 'sample_design': sample_design,
                           'exclusions': exclusions, 'analysis': analysis})
    digest = _digest(body)
    proto = {'protocol_id': f'proto-{uuid.uuid4().hex[:10]}', 'sealed_at': now, 'owner': owner, 'hash': digest, **body,
             'outcomes_seen_before_seal': None, 'timing_status': 'unknown',
             'note': 'decision rules sealed; prior outcome exposure and preregistration timing are unknown; a change is a new protocol'}
    _ledger('protocol', {'id': proto['protocol_id'], 'status': 'sealed', 'hash': digest, 'owner': owner})
    return proto


def protocol_intact(proto: Dict[str, Any]) -> bool:
    try:
        return _digest(_protocol_body(proto)) == proto['hash']
    except (PilotError, KeyError, TypeError, ValueError, RecursionError):
        return False


# ---------------------------------------------------------------- episode registry (T112, T113)

class Registry:
    """Every attempt is a row. Nothing is dropped; exclusions are rows with a reason."""
    def __init__(self, protocol: Dict[str, Any]):
        self._lock = threading.RLock()
        self._protocol = _snapshot(protocol)
        if not protocol_intact(self._protocol):
            raise PilotError('the protocol has changed since it was sealed')
        for field in ('protocol_id', 'owner'):
            if not isinstance(self._protocol.get(field), str) or not self._protocol[field].strip():
                raise PilotError('invalid protocol identity')
        _timestamp(self._protocol.get('sealed_at'))
        self._protocol_identity_digest = _digest(self._protocol)
        self._rows: List[Dict[str, Any]] = []

    @property
    def protocol(self):
        with self._lock:
            return copy.deepcopy(self._protocol)

    @property
    def rows(self):
        with self._lock:
            return copy.deepcopy(self._rows)

    def _assert_intact(self):
        try:
            intact = protocol_intact(self._protocol) and _digest(_snapshot(self._protocol)) == self._protocol_identity_digest
        except (PilotError, TypeError, ValueError, RecursionError):
            intact = False
        if not intact:
            raise PilotError('the protocol has changed since it was sealed')

    def attempt(self, episode_id: str, *, condition: str, started_at: float, samples: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        with self._lock:
            self._assert_intact()
            if not all(isinstance(x, str) and x.strip() for x in (episode_id, condition)):
                raise PilotError('an episode needs an identity and condition')
            if any(r['episode_id'] == episode_id for r in self._rows):
                raise PilotError('an episode is registered once')
            samples = [] if samples is None else _snapshot(samples)
            if not isinstance(samples, list) or not all(isinstance(s, dict) for s in samples):
                raise PilotError('samples must be a list of mappings')
            row = {'episode_id': episode_id, 'condition': condition, 'started_at': _timestamp(started_at),
                   'status': 'attempted', 'samples': samples, 'outcome': None, 'reason': None, 'trace': [],
                   'status_history': [{'status': 'attempted', 'outcome': None, 'reason': None, 'trace': []}]}
            self._rows.append(row)
            return copy.deepcopy(row)

    def _row(self, episode_id: str) -> Dict[str, Any]:
        r = next((x for x in self._rows if x['episode_id'] == episode_id), None)
        if r is None:
            raise PilotError('no such episode')
        return r

    def add_sample(self, episode_id: str, sample: Dict[str, Any]) -> None:
        with self._lock:
            self._assert_intact()
            sample = _snapshot(sample)
            if not isinstance(sample, dict):
                raise PilotError('a sample must be a mapping')
            row = self._row(episode_id)
            if row['status'] != 'attempted':
                raise PilotError('observations are closed after an episode assessment')
            row['samples'].append(sample)

    def _assess(self, episode_id, status, *, outcome=None, reason=None, trace=None):
        """Latest classification stays compatible; every earlier assessment survives."""
        with self._lock:
            self._assert_intact()
            row = self._row(episode_id)
            if outcome is not None:
                outcome = _snapshot(outcome)
                if not isinstance(outcome, dict):
                    raise PilotError('an outcome must be a mapping')
            trace = copy.deepcopy(row['trace']) if trace is None else _trace(trace)
            event = {'status': status, 'outcome': outcome, 'reason': reason, 'trace': trace}
            row['status_history'].append(copy.deepcopy(event))
            row.update(status=status, reason=reason, trace=trace)
            if outcome is not None:
                row['outcome'] = outcome
            return copy.deepcopy(row)

    def complete(self, episode_id: str, *, outcome: Dict[str, Any], trace: List[str]) -> Dict[str, Any]:
        if not isinstance(outcome, dict):
            raise PilotError('an outcome must be a mapping')
        return self._assess(episode_id, 'completed', outcome=outcome, trace=trace)

    def technical_failure(self, episode_id: str, *, reason: str, trace: List[str]) -> Dict[str, Any]:
        return self._assess(episode_id, 'technical_failure', reason=str(reason)[:300], trace=trace)

    def exclude(self, episode_id: str, *, rule: str) -> Dict[str, Any]:
        with self._lock:
            self._assert_intact()
            if rule not in self._protocol['exclusions']:
                raise PilotError(f'{rule!r} is not a sealed exclusion rule; an episode cannot be dropped for a reason invented afterwards')
            return self._assess(episode_id, 'excluded', reason=rule)

    def ambiguous(self, episode_id: str, *, why: str, trace: List[str]) -> Dict[str, Any]:
        return self._assess(episode_id, 'ambiguous', reason=str(why)[:300], trace=trace)

    def denominators(self) -> Dict[str, Any]:
        """Everything attempted, by status and by condition. The sum is the sum."""
        with self._lock:
            self._assert_intact()
            by_status = {s: sum(1 for r in self._rows if r['status'] == s) for s in EPISODE_STATUS}
            by_condition: Dict[str, Dict[str, int]] = {}
            for r in self._rows:
                by_condition.setdefault(r['condition'], {s: 0 for s in EPISODE_STATUS})[r['status']] += 1
            return {'attempted_total': len(self._rows), 'by_status': by_status, 'by_condition': by_condition,
                    'accounted': sum(by_status.values()) == len(self._rows)}

    def episode_level(self, endpoint: str) -> Dict[str, Any]:
        """One value per completed episode, never one per frame or prompt (T113).
        Samples inside an episode are collapsed by the sealed analysis rule."""
        with self._lock:
            self._assert_intact()
            protocol, rows = copy.deepcopy(self._protocol), copy.deepcopy(self._rows)
        rule = (protocol['analysis'].get('within_episode') or 'last')
        values: List[float] = []
        per_episode = {}
        completed = missing = invalid = 0
        for r in rows:
            if r['status'] != 'completed':
                continue
            completed += 1
            xs = []
            for sample in r['samples']:
                value = _finite(sample.get(endpoint))
                if value is None:
                    invalid += 1
                else:
                    xs.append(value)
            if not xs:
                value = _finite((r['outcome'] or {}).get(endpoint))
                if value is not None:
                    xs = [value]
            if not xs:
                missing += 1
                continue
            v = _mean(xs) if rule == 'mean' else {'last': xs[-1], 'max': max(xs), 'min': min(xs)}[rule]
            if v is None:
                missing += 1
                continue
            per_episode[r['episode_id']] = {'value': v, 'frames_collapsed': len(xs)}
            values.append(v)
        n = len(values)
        try:
            sd = statistics.stdev(values) if n > 1 else None
            sd = sd if sd is None or math.isfinite(sd) else None
        except (OverflowError, ValueError):
            sd = None
        return {'endpoint': endpoint, 'rule': rule, 'n_episodes': n, 'frames_collapsed_total': sum(p['frames_collapsed'] for p in per_episode.values()),
                'mean': _mean(values), 'sd': sd, 'per_episode': per_episode,
                'completed_episodes': completed, 'episodes_without_measurement': missing,
                'missing_or_invalid_samples': invalid,
                'note': 'n counts episodes; frames and prompts inside one episode were collapsed, not counted'}


# ---------------------------------------------------------------- the four readings (T114)

def report(registry: Registry, *, endpoints_results: Dict[str, Any], mechanical: List[Dict[str, Any]], native: List[Dict[str, Any]],
           developmental: List[Dict[str, Any]], not_run: List[str], generated_at: Optional[float] = None) -> Dict[str, Any]:
    """Positive, negative and ambiguous findings with their traces, in four
    separate readings. The consciousness reading is always the same sentence."""
    generated_at = _timestamp(time.time() if generated_at is None else generated_at)
    endpoints_results = _snapshot(endpoints_results)
    if not isinstance(endpoints_results, dict):
        raise PilotError('endpoint results must be a mapping')
    groups = _snapshot([mechanical, native, developmental])
    if not all(isinstance(group, list) and all(isinstance(item, dict) for item in group) for group in groups):
        raise PilotError('findings must be lists of mappings')
    mechanical, native, developmental = groups
    not_run = _trace(not_run)
    def split(items):
        return {'positive': [i for i in items if i.get('finding') == 'positive'],
                'negative': [i for i in items if i.get('finding') == 'negative'],
                'ambiguous': [i for i in items if i.get('finding') not in ('positive', 'negative')]}
    for group in (mechanical, native, developmental):
        for item in group:
            if not _trace(item.get('trace')):
                raise PilotError(f"finding {item.get('claim')!r} has no source trace")
    with registry._lock:
        registry._assert_intact()
        protocol = registry.protocol
        episodes = registry.rows
        denominators = registry.denominators()
    return {'protocol': {'id': protocol['protocol_id'], 'hash': protocol['hash'], 'intact': True,
                         'sealed_at': protocol['sealed_at'], 'timing_status': 'unknown',
                         'outcomes_seen_before_seal': None,
                         'note': 'content integrity does not establish preregistration or prior outcome exposure'},
            'denominators': denominators, 'endpoints': endpoints_results, 'episodes': episodes,
            'readings': {'mechanical': split(mechanical), 'native': split(native), 'developmental': split(developmental),
                         'consciousness': {'claim': None, 'statement': 'nothing here establishes or refutes subjective experience; '
                                                                      'a pass count is a pass count'}},
            'not_run': not_run, 'generated_at': generated_at}


# ---------------------------------------------------------------- a bounded observational window on the live process

def _observation(data, at):
    data = _snapshot(data)
    if not isinstance(data, dict):
        raise PilotError('an observation response must be a mapping')
    def mapping(value):
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise PilotError('observation sections must be mappings')
        return value
    data = mapping(data)
    pulse = mapping(data.get('pulse'))
    counts = mapping(pulse.get('counts'))
    measured = mapping(mapping(pulse.get('overhead')).get('measured'))
    labels = mapping(mapping(data.get('health')).get('labels'))
    probes = mapping(pulse.get('health'))
    pending = data.get('pending_requests')
    if pending is not None and not isinstance(pending, list):
        raise PilotError('pending requests must be a list')
    running = pulse.get('running')
    if running is not None and not isinstance(running, bool):
        raise PilotError('pulse running must be a boolean')
    def quantity(value, *, integer=False):
        if value is None:
            return None
        number = _finite(value)
        if number is None or number < 0 or (integer and not number.is_integer()):
            raise PilotError('observation measurements must be finite nonnegative numbers, not booleans')
        return value
    return {'at': at, 'ok': True, 'pulse_running': running,
            'ticks': quantity(counts.get('ticks'), integer=True),
            'ledger_errors': quantity(counts.get('ledger_errors'), integer=True),
            'probe_timeouts': quantity(counts.get('probe_timeouts'), integer=True),
            'tick_wall_ms_max': quantity(measured.get('tick_wall_ms_max')),
            'health': {k: mapping(v).get('label') for k, v in labels.items()},
            'probes': {k: mapping(v).get('status') for k, v in probes.items()},
            'ledger_revision': quantity(mapping(data.get('ledger')).get('state_revision'), integer=True),
            'pending_requests': len(pending) if pending is not None else None,
            'storage_mode': mapping(mapping(data.get('commissioning')).get('storage')).get('mode')}

def observe_window(*, seconds: float, interval_s: float = 30.0, fetch: Optional[Callable[[], Dict[str, Any]]] = None,
                   clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep) -> Dict[str, Any]:
    """Sample the continuity state route for a bounded period. Every sample is
    kept, including failed fetches, so the denominator is honest."""
    seconds = _timestamp(seconds)
    interval_s = _timestamp(interval_s)
    if seconds < 0 or interval_s <= 0:
        raise PilotError('observation duration must be nonnegative and interval must be positive')
    if fetch is None:
        import json as _json, urllib.request
        def fetch():
            with urllib.request.urlopen('http://127.0.0.1:5000/api/continuity/state', timeout=10) as r:
                return _json.load(r)
    start = _timestamp(clock())
    at = last = start
    termination = 'completed'
    samples: List[Dict[str, Any]] = []
    def read_clock():
        nonlocal last, termination
        try:
            now = _timestamp(clock())
        except Exception:  # noqa: BLE001
            termination = 'clock_invalid'
            return None
        if now < last:
            termination = 'clock_regressed'
            return None
        last = now
        return now
    while at - start < seconds:
        try:
            samples.append(_observation(fetch(), at))
        except Exception as exc:  # noqa: BLE001
            samples.append({'at': at, 'ok': False, 'error': f'{type(exc).__name__}: {exc}'[:120]})
        now = read_clock()
        if now is None:
            break
        remaining = seconds - (now - start)
        if remaining <= 0:
            break
        try:
            sleep(min(interval_s, remaining))
        except Exception:  # noqa: BLE001
            termination = 'sleep_failed'
            break
        at = read_clock()
        if at is None:
            break
        if at == now:
            termination = 'clock_not_advancing'
            break
    elapsed = last - start
    if not math.isfinite(elapsed):
        elapsed = None
    return {'started_at': start, 'ended_at': last, 'planned_seconds': seconds, 'samples': samples,
            'observed_seconds': elapsed, 'termination_reason': termination,
            'window_completed': termination == 'completed',
            'fetch_failures': sum(1 for s in samples if not s['ok']), 'sample_count': len(samples)}
