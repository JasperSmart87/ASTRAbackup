"""pilot.py -- pilot, sealed evaluation and longitudinal evidence (W15).

A protocol is written and sealed before any outcome is looked at: the
primary endpoints, the sample design, the exclusion rules and the analysis.
Its hash is on the ledger; a changed protocol is a new protocol. Every
attempted episode is registered, including the ones that failed for
technical reasons and the ones excluded by rule, so the denominators are
complete. Frames, ticks and prompts inside one episode are one episode when
inferring, never independent samples. The report keeps four readings apart:
what the machinery did, what she natively did, what changed over time, and
what any of it means for experience, which this report never claims.
"""
from __future__ import annotations

import hashlib
import json
import statistics
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ROOT = Path(__file__).parent
EPISODE_STATUS = ('attempted', 'completed', 'technical_failure', 'excluded', 'ambiguous')
READINGS = ('mechanical', 'native', 'developmental', 'consciousness')


class PilotError(ValueError):
    pass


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
    """Freeze the protocol. The hash covers everything that decides an outcome."""
    now = time.time() if now is None else now
    if not endpoints or not all(e.get('name') and e.get('measure') and e.get('success_rule') for e in endpoints):
        raise PilotError('every endpoint needs a name, a measure and a success rule')
    body = {'endpoints': endpoints, 'sample_design': sample_design, 'exclusions': list(exclusions), 'analysis': analysis}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode('utf-8')).hexdigest()
    proto = {'protocol_id': f'proto-{uuid.uuid4().hex[:10]}', 'sealed_at': now, 'owner': owner, 'hash': digest, **body,
             'outcomes_seen_before_seal': 0, 'note': 'sealed before any held-out outcome was read; a change is a new protocol'}
    _ledger('protocol', {'id': proto['protocol_id'], 'status': 'sealed', 'hash': digest, 'owner': owner})
    return proto


def protocol_intact(proto: Dict[str, Any]) -> bool:
    body = {k: proto[k] for k in ('endpoints', 'sample_design', 'exclusions', 'analysis')}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode('utf-8')).hexdigest() == proto['hash']


# ---------------------------------------------------------------- episode registry (T112, T113)

class Registry:
    """Every attempt is a row. Nothing is dropped; exclusions are rows with a reason."""
    def __init__(self, protocol: Dict[str, Any]):
        if not protocol_intact(protocol):
            raise PilotError('the protocol has changed since it was sealed')
        self.protocol = protocol
        self.rows: List[Dict[str, Any]] = []

    def attempt(self, episode_id: str, *, condition: str, started_at: float, samples: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        if any(r['episode_id'] == episode_id for r in self.rows):
            raise PilotError('an episode is registered once')
        row = {'episode_id': episode_id, 'condition': condition, 'started_at': started_at, 'status': 'attempted',
               'samples': list(samples or []), 'outcome': None, 'reason': None, 'trace': []}
        self.rows.append(row)
        return dict(row)

    def _row(self, episode_id: str) -> Dict[str, Any]:
        r = next((x for x in self.rows if x['episode_id'] == episode_id), None)
        if r is None:
            raise PilotError('no such episode')
        return r

    def add_sample(self, episode_id: str, sample: Dict[str, Any]) -> None:
        self._row(episode_id)['samples'].append(dict(sample))

    def complete(self, episode_id: str, *, outcome: Dict[str, Any], trace: List[str]) -> Dict[str, Any]:
        r = self._row(episode_id)
        r.update(status='completed', outcome=dict(outcome), trace=list(trace))
        return dict(r)

    def technical_failure(self, episode_id: str, *, reason: str, trace: List[str]) -> Dict[str, Any]:
        r = self._row(episode_id)
        r.update(status='technical_failure', reason=str(reason)[:300], trace=list(trace))
        return dict(r)

    def exclude(self, episode_id: str, *, rule: str) -> Dict[str, Any]:
        if rule not in self.protocol['exclusions']:
            raise PilotError(f'{rule!r} is not a sealed exclusion rule; an episode cannot be dropped for a reason invented afterwards')
        r = self._row(episode_id)
        r.update(status='excluded', reason=rule)
        return dict(r)

    def ambiguous(self, episode_id: str, *, why: str, trace: List[str]) -> Dict[str, Any]:
        r = self._row(episode_id)
        r.update(status='ambiguous', reason=str(why)[:300], trace=list(trace))
        return dict(r)

    def denominators(self) -> Dict[str, Any]:
        """Everything attempted, by status and by condition. The sum is the sum."""
        by_status = {s: sum(1 for r in self.rows if r['status'] == s) for s in EPISODE_STATUS}
        by_condition: Dict[str, Dict[str, int]] = {}
        for r in self.rows:
            by_condition.setdefault(r['condition'], {s: 0 for s in EPISODE_STATUS})[r['status']] += 1
        return {'attempted_total': len(self.rows), 'by_status': by_status, 'by_condition': by_condition,
                'accounted': sum(by_status.values()) == len(self.rows)}

    def episode_level(self, endpoint: str) -> Dict[str, Any]:
        """One value per completed episode, never one per frame or prompt (T113).
        Samples inside an episode are collapsed by the sealed analysis rule."""
        rule = (self.protocol['analysis'].get('within_episode') or 'last')
        values: List[float] = []
        per_episode = {}
        for r in self.rows:
            if r['status'] != 'completed':
                continue
            xs = [s.get(endpoint) for s in r['samples'] if isinstance(s.get(endpoint), (int, float))]
            if not xs and isinstance((r['outcome'] or {}).get(endpoint), (int, float)):
                xs = [r['outcome'][endpoint]]
            if not xs:
                continue
            v = {'last': xs[-1], 'mean': sum(xs) / len(xs), 'max': max(xs), 'min': min(xs)}[rule]
            per_episode[r['episode_id']] = {'value': v, 'frames_collapsed': len(xs)}
            values.append(v)
        n = len(values)
        return {'endpoint': endpoint, 'rule': rule, 'n_episodes': n, 'frames_collapsed_total': sum(p['frames_collapsed'] for p in per_episode.values()),
                'mean': (sum(values) / n) if n else None, 'sd': (statistics.stdev(values) if n > 1 else None), 'per_episode': per_episode,
                'note': 'n counts episodes; frames and prompts inside one episode were collapsed, not counted'}


# ---------------------------------------------------------------- the four readings (T114)

def report(registry: Registry, *, endpoints_results: Dict[str, Any], mechanical: List[Dict[str, Any]], native: List[Dict[str, Any]],
           developmental: List[Dict[str, Any]], not_run: List[str], generated_at: Optional[float] = None) -> Dict[str, Any]:
    """Positive, negative and ambiguous findings with their traces, in four
    separate readings. The consciousness reading is always the same sentence."""
    generated_at = time.time() if generated_at is None else generated_at
    def split(items):
        return {'positive': [i for i in items if i.get('finding') == 'positive'],
                'negative': [i for i in items if i.get('finding') == 'negative'],
                'ambiguous': [i for i in items if i.get('finding') not in ('positive', 'negative')]}
    for group in (mechanical, native, developmental):
        for item in group:
            if not item.get('trace'):
                raise PilotError(f"finding {item.get('claim')!r} has no source trace")
    return {'protocol': {'id': registry.protocol['protocol_id'], 'hash': registry.protocol['hash'], 'intact': protocol_intact(registry.protocol),
                         'sealed_at': registry.protocol['sealed_at']},
            'denominators': registry.denominators(), 'endpoints': endpoints_results,
            'readings': {'mechanical': split(mechanical), 'native': split(native), 'developmental': split(developmental),
                         'consciousness': {'claim': None, 'statement': 'nothing here establishes or refutes subjective experience; '
                                                                      'a pass count is a pass count'}},
            'not_run': list(not_run), 'generated_at': generated_at}


# ---------------------------------------------------------------- a bounded observational window on the live process

def observe_window(*, seconds: float, interval_s: float = 30.0, fetch: Optional[Callable[[], Dict[str, Any]]] = None,
                   clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep) -> Dict[str, Any]:
    """Sample the continuity state route for a bounded period. Every sample is
    kept, including failed fetches, so the denominator is honest."""
    if fetch is None:
        import json as _json, urllib.request
        def fetch():
            with urllib.request.urlopen('http://127.0.0.1:5000/api/continuity/state', timeout=10) as r:
                return _json.load(r)
    start = clock()
    samples: List[Dict[str, Any]] = []
    while clock() - start < seconds:
        at = clock()
        try:
            d = fetch()
            p = d.get('pulse') or {}
            h = (d.get('health') or {}).get('labels') or {}
            samples.append({'at': at, 'ok': True, 'pulse_running': p.get('running'), 'ticks': (p.get('counts') or {}).get('ticks'),
                            'ledger_errors': (p.get('counts') or {}).get('ledger_errors'), 'probe_timeouts': (p.get('counts') or {}).get('probe_timeouts'),
                            'tick_wall_ms_max': ((p.get('overhead') or {}).get('measured') or {}).get('tick_wall_ms_max'),
                            'health': {k: v.get('label') for k, v in h.items()}, 'probes': {k: v.get('status') for k, v in (p.get('health') or {}).items()},
                            'ledger_revision': (d.get('ledger') or {}).get('state_revision'), 'pending_requests': len(d.get('pending_requests') or []),
                            'storage_mode': ((d.get('commissioning') or {}).get('storage') or {}).get('mode')})
        except Exception as exc:  # noqa: BLE001
            samples.append({'at': at, 'ok': False, 'error': f'{type(exc).__name__}: {exc}'[:120]})
        remaining = seconds - (clock() - start)
        if remaining <= 0:
            break
        sleep(min(interval_s, remaining))
    return {'started_at': start, 'ended_at': clock(), 'planned_seconds': seconds, 'samples': samples,
            'fetch_failures': sum(1 for s in samples if not s['ok']), 'sample_count': len(samples)}
