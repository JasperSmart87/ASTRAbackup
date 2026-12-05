"""workspace.py -- candidates, one focus, explicit broadcast, cycle budgets (W07).

The workspace is where things compete for her attention in a quiet moment.
Each candidate says which policy and which event made it eligible. Stale
candidates expire with a reason; a waiting commitment never expires by
staleness. One item is focal per cycle, chosen fairly across producers with
age promotion; the losers and the reason they lost are kept.

Focus is broadcast to registered consumers. A consumer returns what changed
in it, so the broadcast has measurable effects rather than a claim.

A cycle has a budget: tool calls, generations, one repair, wall seconds. The
native loop decides: an action, a further read, a deferral, or no action.
Prose that promises is never turned into a tool call. A decision that does
not resolve ends the cycle `incomplete`, and a continuation record keeps the
real progress and the outstanding questions rather than saying DONE.

Nothing here schedules, dispatches, or speaks. The free-time check that
already exists calls it.
"""
from __future__ import annotations

import collections
import math
import re
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional
from copy import deepcopy

MAX_CANDIDATES = 8
DEFAULT_TTL_S = 6 * 3600
BUDGET = {'max_tool_calls': 4, 'max_generations': 6, 'max_repairs': 1, 'wall_seconds': 180}
OUTCOMES = ('action', 'further_read', 'defer', 'no_action', 'incomplete', 'interrupted')
_PROMISE = re.compile(r"\b(i will|i'll|let me|i am going to|i'm going to|i can|shall i|would you like me to)\b", re.I)


def _finite(value, name):
    try:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError()
        return float(value)
    except (ValueError, OverflowError):
        raise ValueError(f'{name} must be a finite number') from None


class Candidate(dict):
    """A dict with the fields the pack asks for. Provenance is never dropped."""
    def __init__(self, kind: str, ref: str, *, producer: str, policy: str, event_id: Optional[str],
                 eligible_at: float, priority: float = 0.0, ttl_s: Optional[float] = DEFAULT_TTL_S,
                 title: str = '', is_commitment: bool = False, payload: Optional[Dict[str, Any]] = None,
                 selectable: bool = True):
        eligible_at = _finite(eligible_at, 'eligible time')
        priority = _finite(priority, 'priority')
        if ttl_s is not None:
            ttl_s = _finite(ttl_s, 'expiry interval')
            if ttl_s < 0 or not math.isfinite(eligible_at + ttl_s):
                raise ValueError('expiry interval must be nonnegative and representable')
        super().__init__(candidate_id=f'cand-{uuid.uuid4().hex[:10]}', kind=kind, ref=str(ref), producer=producer,
                         policy=policy, event_id=event_id, eligible_at=float(eligible_at), priority=float(priority),
                         expires_at=(None if is_commitment or ttl_s is None else float(eligible_at) + float(ttl_s)),
                         title=str(title)[:120], is_commitment=bool(is_commitment), payload=deepcopy(dict(payload or {})),
                         selectable=bool(selectable),
                         offered_times=1, provenance=[{'policy': policy, 'event_id': event_id, 'at': float(eligible_at)}])


class Workspace:
    def __init__(self, *, max_candidates: int = MAX_CANDIDATES, clock: Callable[[], float] = time.time):
        if isinstance(max_candidates, bool) or not isinstance(max_candidates, int) or max_candidates < 1:
            raise ValueError('candidate bound must be a positive integer')
        self.max_candidates = max_candidates
        self.clock = clock
        self._lock = threading.RLock()
        self.candidates: Dict[str, Candidate] = {}          # key: kind:ref
        self.consumers: Dict[str, Callable[[Dict[str, Any]], Any]] = {}
        self.last_selection: Dict[str, Any] = {}
        self.last_broadcast: Dict[str, Any] = {}
        self.cycles: collections.deque = collections.deque(maxlen=64)
        self._served: Dict[str, int] = collections.defaultdict(int)   # per producer, for fairness

    # ------------------------------------------------------------ candidates (T061, T062)
    def offer(self, cand: Candidate) -> Dict[str, Any]:
        key = f"{cand['kind']}:{cand['ref']}"
        with self._lock:
            if key in self.candidates:
                old = self.candidates[key]
                old['offered_times'] += 1
                old['provenance'].append({'policy': cand['policy'], 'event_id': cand['event_id'], 'at': cand['eligible_at']})
                old['priority'] = max(old['priority'], cand['priority'])
                return {'accepted': True, 'merged': True, 'candidate_id': old['candidate_id']}
            if cand.get('selectable', True) and len([c for c in self.candidates.values() if not c['is_commitment'] and c.get('selectable', True)]) >= self.max_candidates and not cand['is_commitment']:
                # bounded: the oldest ordinary candidate with the lowest priority gives way, with a reason
                victim = min((c for c in self.candidates.values() if not c['is_commitment'] and c.get('selectable', True)),
                             key=lambda c: (c['priority'], c['eligible_at']))
                self.candidates.pop(f"{victim['kind']}:{victim['ref']}")
                self.last_selection.setdefault('evicted', []).append({'candidate_id': victim['candidate_id'], 'reason': 'bound reached; lowest priority, oldest'})
            self.candidates[key] = deepcopy(cand)
            return {'accepted': True, 'merged': False, 'candidate_id': cand['candidate_id']}

    def expire(self, now: Optional[float] = None) -> List[Dict[str, Any]]:
        now = self.clock() if now is None else now
        gone = []
        with self._lock:
            for key, c in list(self.candidates.items()):
                if c['expires_at'] is not None and now >= c['expires_at']:
                    gone.append({'candidate_id': c['candidate_id'], 'kind': c['kind'], 'ref': c['ref'],
                                 'reason': f"stale: eligible at {c['eligible_at']:.0f}, expired at {c['expires_at']:.0f}"})
                    self.candidates.pop(key)
        return gone

    def select(self, now: Optional[float] = None) -> Optional[Candidate]:
        """One focal item. Fairness: the producer served least recently wins
        ties; age promotes; commitments outrank ordinary items of equal
        priority. The losers are kept with why they lost."""
        now = self.clock() if now is None else now
        expired = self.expire(now)
        with self._lock:
            pool = [c for c in self.candidates.values() if c.get('selectable', True)]
            if not pool:
                self.last_selection = {'at': now, 'focal': None, 'expired': expired, 'others': []}
                return None
            def score(c):
                age_h = max(0.0, now - c['eligible_at']) / 3600.0
                return (c['priority'] + (1.0 if c['is_commitment'] else 0.0) + min(age_h, 6.0) * 0.25
                        - self._served[c['producer']] * 0.5)
            ranked = sorted(pool, key=score, reverse=True)
            focal = ranked[0]
            self._served[focal['producer']] += 1
            self.candidates.pop(f"{focal['kind']}:{focal['ref']}")
            others = [{'candidate_id': c['candidate_id'], 'kind': c['kind'], 'ref': c['ref'], 'score': round(score(c), 3),
                       'reason': 'lower score this cycle; kept'} for c in ranked[1:]]
            self.last_selection = {'at': now, 'focal': dict(focal), 'focal_score': round(score(focal), 3),
                                   'expired': expired, 'others': others,
                                   'served_by_producer': dict(self._served)}
            return focal

    # ------------------------------------------------------------ broadcast (T063)
    def subscribe(self, name: str, fn: Callable[[Dict[str, Any]], Any]) -> None:
        self.consumers[name] = fn

    def broadcast(self, focal: Dict[str, Any], evidence: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Hand the focal item and its evidence to every consumer. Each one
        reports what changed in it; a raise is recorded, not hidden."""
        effects = {}
        for name, fn in list(self.consumers.items()):
            try:
                effects[name] = {'changed': fn({'focal': dict(focal), 'evidence': dict(evidence or {})})}
            except Exception as exc:  # noqa: BLE001
                effects[name] = {'error': f'{type(exc).__name__}: {exc}'[:200]}
        self.last_broadcast = {'at': self.clock(), 'focal_id': focal.get('candidate_id'), 'effects': effects,
                               'consumers_with_effect': [n for n, e in effects.items() if e.get('changed')]}
        return self.last_broadcast

    # ------------------------------------------------------------ cycles (T064-T068)
    def record_cycle(self, cycle: Dict[str, Any]) -> Dict[str, Any]:
        with self._lock:
            self.cycles.append(cycle)
        return cycle

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return deepcopy({'candidates': [dict(c) for c in self.candidates.values()], 'last_selection': dict(self.last_selection),
                    'last_broadcast': dict(self.last_broadcast), 'consumers': sorted(self.consumers),
                    'recent_cycles': list(self.cycles)[-5:]})


class CycleBudget:
    """Counts what a cycle spends. Exhaustion is a fact to report, not a decision."""
    def __init__(self, *, clock: Callable[[], float] = time.monotonic, **limits):
        self.limits = {**BUDGET, **limits}
        self.spent = {'tool_calls': 0, 'generations': 0, 'repairs': 0}
        self.clock = clock
        self.started = clock()

    def spend(self, kind: str) -> Dict[str, Any]:
        self.spent[kind] += 1
        return self.remaining()

    def remaining(self) -> Dict[str, Any]:
        wall = self.clock() - self.started
        out = {'tool_calls': self.limits['max_tool_calls'] - self.spent['tool_calls'],
               'generations': self.limits['max_generations'] - self.spent['generations'],
               'repairs': self.limits['max_repairs'] - self.spent['repairs'],
               'wall_seconds': round(self.limits['wall_seconds'] - wall, 2)}
        out['exhausted'] = [k for k, v in out.items() if isinstance(v, (int, float)) and v <= 0]
        return out


def classify_native_output(content: str, tool_calls: List[Any]) -> Dict[str, Any]:
    """What the model handed back. A promise in prose with no tool call is a
    statement, never an invocation (T065)."""
    if tool_calls:
        return {'kind': 'tool_call', 'executable': True}
    text = (content or '').strip()
    if not text:
        return {'kind': 'empty', 'executable': False}
    if _PROMISE.search(text):
        return {'kind': 'prose_only_promise', 'executable': False,
                'note': 'a written promise is not an action; nothing is executed from it'}
    return {'kind': 'statement', 'executable': False}


def outcome_from_receipts(receipts: List[Dict[str, Any]], *, interrupted: bool = False) -> Dict[str, Any]:
    """Name the decision path a native cycle took from its receipts alone."""
    def name(r):
        return (r.get('call') or {}).get('name') or (r.get('arguments') or {}).get('action')
    names = [name(r) for r in receipts]
    if interrupted:
        return {'outcome': 'interrupted', 'reason': 'a person spoke; saved work retained'}
    if 'finish_task' in names:
        unverified = [name(r) for r in receipts if r.get('success') is not True]
        if unverified:
            return {'outcome': 'incomplete', 'reason': 'failed or unverified tool receipts remain', 'unverified': unverified}
        acted = [n for n in names if n not in ('finish_task', 'select_tools', 'read_activity', 'read_body', 'search', 'search_actions', 'read_notebook')]
        return ({'outcome': 'action', 'actions': acted} if acted else
                {'outcome': 'no_action', 'reason': 'native finish with no action; valid and not retried'})
    if names and names[-1] == 'decision_budget':
        reads = [n for n in names if n in ('read_activity', 'read_body', 'search', 'search_actions', 'read_notebook', 'select_tools')]
        return {'outcome': 'incomplete', 'reason': 'budget ended before a native stop decision', 'reads': len(reads)}
    if names and names[-1] == 'solo_decision':
        return {'outcome': 'incomplete', 'reason': 'no action or stop decision after one neutral repair', 'repairs': 1}
    if names and all(n in ('select_tools', 'read_activity', 'read_body', 'search', 'search_actions', 'read_notebook') for n in names):
        if any(r.get('success') is not True for r in receipts):
            return {'outcome': 'incomplete', 'reason': 'failed or unverified read receipts remain'}
        return {'outcome': 'further_read', 'reads': len(names)}
    return {'outcome': 'incomplete', 'reason': 'the cycle ended without a native decision'}


def recheck(focal: Dict[str, Any], events_since: List[Dict[str, Any]]) -> Dict[str, Any]:
    """After new events, is the focal item's premise still what it was? A
    touching event marks it stale; the caller must re-read before acting (T067)."""
    touching = [e for e in events_since if e.get('ref') == focal.get('ref') or e.get('kind') == focal.get('kind')
                and e.get('ref') is None]
    return {'stale': bool(touching), 'touching_events': [e.get('event_id') for e in touching],
            'action': 'reread_before_dispatch' if touching else 'proceed'}


def continuation(*, progress: List[str], outstanding: List[str], native_finished: bool) -> Dict[str, Any]:
    """Longer work ends with what was done and what is still open. DONE only
    when nothing is outstanding and she said finish (T068)."""
    return {'progress': list(progress), 'outstanding_questions': list(outstanding),
            'done': bool(native_finished and not outstanding),
            'status': 'done' if (native_finished and not outstanding) else ('paused_with_questions' if outstanding else 'in_progress')}


_DEFAULT: Optional[Workspace] = None


def default() -> Workspace:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = Workspace()
    return _DEFAULT
