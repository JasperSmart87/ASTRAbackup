"""shadow_pulse.py -- an effect-free continuity pulse (W04).

A worker thread that keeps functional time and state without any way to act.
It takes admitted evidence through a bounded queue, coalesces bursts, appends
to the continuity ledger, takes checkpoints, probes the model and memory
services with hard timeouts, compares its own projection with the live
authoritative state, and measures its own overhead against declared targets.

What it cannot do, by construction: dispatch a command, speak, touch the
network on her behalf, or write to any store but the ledger. There is no
actuator here; `act()` exists only to refuse. A stalled probe runs in its own
thread and is abandoned at its timeout, so a hung model or a hung Chroma
cannot hold the pulse or the ledger transaction. `submit()` and `stop()` never
wait on a probe.

Rollback: `stop()`; nothing about her action history changes.
"""
from __future__ import annotations

import collections
import json
import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional

import evidence_contract as ec

CRITICAL_CATEGORIES = ('user', 'system')
CRITICAL_TYPES = ('stop', 'action_status', 'action_request', 'correction')

# Declared commissioning targets. Measured numbers are reported next to these;
# they are not proof of anything until W14 commissions them.
TARGETS = {'cpu_fraction_idle': 0.02, 'rss_growth_mb': 25.0, 'tick_wall_ms': 50.0}


class NoActuator(PermissionError):
    pass


class ShadowPulse:
    def __init__(self, *, ledger=None, period_s: float = 5.0, queue_limit: int = 64,
                 checkpoint_every: int = 24, probes: Optional[Dict[str, Callable[[], Any]]] = None,
                 probe_timeout_s: float = 0.5, live_state: Optional[Callable[[], Dict[str, Any]]] = None,
                 clock: Callable[[], float] = time.monotonic):
        import continuity_ledger
        self.ledger = ledger or continuity_ledger
        self.period_s = float(period_s)
        self.queue_limit = int(queue_limit)
        self.checkpoint_every = int(checkpoint_every)
        self.probes = dict(probes or {})
        self.probe_timeout_s = float(probe_timeout_s)
        self.live_state = live_state
        self.clock = clock
        self.capabilities = frozenset()            # nothing. Ever.
        self._lock = threading.Lock()
        self._queue: 'collections.OrderedDict[str, Dict[str, Any]]' = collections.OrderedDict()
        self._critical: List[Dict[str, Any]] = []
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._probe_threads: Dict[str, threading.Thread] = {}
        self.health: Dict[str, Any] = {name: {'status': 'unprobed'} for name in self.probes}
        self.counts = {'submitted': 0, 'coalesced': 0, 'rejected': 0, 'appended': 0, 'duplicates': 0,
                       'critical': 0, 'ticks': 0, 'checkpoints': 0, 'probe_timeouts': 0, 'ledger_errors': 0}
        self.by_source: Dict[str, int] = {}
        self.last_tick: Dict[str, Any] = {}
        self.last_compare: Dict[str, Any] = {}
        self._cpu0 = time.process_time()
        self._wall0 = self.clock()
        self._rss0 = self._rss_mb()
        self._tick_wall: collections.deque = collections.deque(maxlen=64)
        self._phase_max: Dict[str, float] = {}
        self._probe_runs: Dict[str, Dict[str, Any]] = {}

    # ------------------------------------------------------------ no actuator
    def act(self, *_args, **_kwargs):
        raise NoActuator('the shadow pulse has no production command capability')

    # ------------------------------------------------------------ ingress (bounded, coalescing)
    def submit(self, event: Dict[str, Any]) -> Dict[str, Any]:
        """Accept one envelope for the next tick. Equivalent events (same
        producer, type and coalesce key) collapse to the newest; the collapse
        is counted, never silent. Critical events bypass the bound. Over the
        bound, an ordinary event is rejected with the count kept."""
        check = ec.validate_event(event)
        if not check['valid']:
            return {'accepted': False, 'reason': 'invalid: ' + '; '.join(check['problems'])}
        payload = event.get('payload') or {}
        key = f"{event.get('producer_id')}|{event.get('event_type')}|{payload.get('coalesce_key') or payload.get('quantity') or ''}"
        critical = event.get('event_type') in CRITICAL_TYPES or event.get('source_category') in CRITICAL_CATEGORIES
        with self._lock:
            self.counts['submitted'] += 1
            src = str(event.get('producer_id'))
            self.by_source[src] = self.by_source.get(src, 0) + 1
            if critical:
                self._critical.append(event)
                self.counts['critical'] += 1
                return {'accepted': True, 'coalesced': False, 'critical': True}
            if key in self._queue:
                old = self._queue.pop(key)
                newest = event if (event.get('observed_time') or 0) >= (old.get('observed_time') or 0) else old
                # The newest reading stands; the ones it stands in for are
                # counted and spanned, so observation density is not fabricated.
                prior = (old.get('payload') or {}).get('coalesced') or {'count': 1, 'observed_from': old.get('observed_time'),
                                                                        'observed_to': old.get('observed_time')}
                times = [t for t in (prior.get('observed_from'), prior.get('observed_to'), event.get('observed_time')) if t is not None]
                merged = {'count': int(prior.get('count', 1)) + 1,
                          'observed_from': min(times) if times else None, 'observed_to': max(times) if times else None}
                keep = dict(newest, payload=dict(newest.get('payload') or {}, coalesced=merged))
                keep['payload_hash'] = ec.payload_hash(keep['payload'])
                self._queue[key] = keep
                self.counts['coalesced'] += 1
                return {'accepted': True, 'coalesced': True, 'kept': keep['event_id'], 'stands_for': merged['count']}
            if len(self._queue) >= self.queue_limit:
                self.counts['rejected'] += 1
                return {'accepted': False, 'reason': f'ingress bound {self.queue_limit} reached; event counted and dropped'}
            self._queue[key] = event
            return {'accepted': True, 'coalesced': False}

    def _drain(self) -> List[Dict[str, Any]]:
        with self._lock:
            critical, self._critical = self._critical, []
            ordinary = list(self._queue.values())
            self._queue.clear()
        # per-source fairness: round-robin across producers, oldest observed first within a producer
        buckets: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
        for e in sorted(ordinary, key=lambda x: (x.get('observed_time') or 0, x.get('received_time_utc') or 0)):
            buckets[str(e.get('producer_id'))].append(e)
        fair: List[Dict[str, Any]] = []
        while any(buckets.values()):
            for name in list(buckets):
                if buckets[name]:
                    fair.append(buckets[name].pop(0))
        return critical + fair

    # ------------------------------------------------------------ one tick (pure bookkeeping)
    def tick(self) -> Dict[str, Any]:
        """One tick, with each phase timed so a slow tick can be attributed.
        Probes never block a tick: they are started here and read on a later tick."""
        t0 = self.clock()
        phases: Dict[str, float] = {}
        batch = self._drain()
        phases['drain_ms'] = (self.clock() - t0) * 1000
        t1 = self.clock()
        appended = dupes = errors = 0
        for e in batch:
            try:
                r = self.ledger.append(e)
                appended += int(bool(r.get('accepted')))
                dupes += int(bool(r.get('duplicate')))
            except Exception:  # noqa: BLE001
                errors += 1
        phases['append_ms'] = (self.clock() - t1) * 1000
        with self._lock:
            self.counts['appended'] += appended
            self.counts['duplicates'] += dupes
            self.counts['ledger_errors'] += errors
            self.counts['ticks'] += 1
            ticks = self.counts['ticks']
        t2 = self.clock()
        if self.checkpoint_every and ticks % self.checkpoint_every == 0:
            try:
                self.ledger.checkpoint()
                self.counts['checkpoints'] += 1
            except Exception:  # noqa: BLE001
                self.counts['ledger_errors'] += 1
        phases['checkpoint_ms'] = (self.clock() - t2) * 1000
        t3 = self.clock()
        self._probe_all()
        phases['probes_ms'] = (self.clock() - t3) * 1000
        t4 = self.clock()
        self._compare()
        phases['compare_ms'] = (self.clock() - t4) * 1000
        wall_ms = (self.clock() - t0) * 1000
        self._tick_wall.append(wall_ms)
        phases = {k: round(v, 2) for k, v in phases.items()}
        for k, v in phases.items():
            self._phase_max[k] = max(self._phase_max.get(k, 0.0), v)
        self.last_tick = {'at': time.time(), 'batch': len(batch), 'appended': appended, 'duplicates': dupes,
                          'errors': errors, 'wall_ms': round(wall_ms, 2), 'phases': phases,
                          'slowest_phase': max(phases, key=phases.get) if phases else None}
        return self.last_tick

    # ------------------------------------------------------------ probes with hard timeouts
    def _probe_all(self) -> None:
        """Start each probe in its own daemon thread and READ it on a later tick.
        The tick never waits on a probe: a probe that has run past its timeout is
        marked stalled and abandoned; one that finished reports its own latency,
        so probe time is never counted as tick time."""
        now_m = self.clock()
        for name, fn in self.probes.items():
            run = self._probe_runs.get(name)
            if run is not None:
                t = run['thread']
                if t.is_alive():
                    if now_m - run['started'] > self.probe_timeout_s:
                        if not run.get('counted'):
                            self.counts['probe_timeouts'] += 1
                            run['counted'] = True
                        self.health[name] = {'status': 'stalled', 'since': run['started_wall'],
                                             'note': f'no answer within {self.probe_timeout_s}s; abandoned, not awaited; the pulse went on without it'}
                    else:
                        self.health[name] = dict(self.health.get(name) or {}, status=(self.health.get(name) or {}).get('status', 'pending'),
                                                 pending_since=run['started_wall'])
                    continue
                res = run['result']
                latency = round((run.get('finished', now_m) - run['started']) * 1000, 2)
                if 'error' in res:
                    self.health[name] = {'status': 'error', 'error': res['error'], 'at': time.time(), 'latency_ms': latency}
                else:
                    self.health[name] = {'status': 'ok', 'value': res.get('value'), 'at': time.time(), 'latency_ms': latency}
            result: Dict[str, Any] = {}
            rec: Dict[str, Any] = {'result': result, 'started': self.clock(), 'started_wall': time.time()}
            def runner(fn=fn, result=result, rec=rec):
                try:
                    result['value'] = fn()
                except Exception as exc:  # noqa: BLE001
                    result['error'] = f'{type(exc).__name__}: {exc}'[:200]
                rec['finished'] = self.clock()
            t = threading.Thread(target=runner, daemon=True, name=f'shadow-probe-{name}')
            rec['thread'] = t
            self._probe_runs[name] = rec
            self._probe_threads[name] = t
            t.start()
            if name not in self.health or self.health[name].get('status') == 'unprobed':
                self.health[name] = {'status': 'pending', 'pending_since': rec['started_wall']}

    # ------------------------------------------------------------ shadow vs live
    def _compare(self) -> None:
        if self.live_state is None:
            return
        try:
            live = self.live_state() or {}
            snap = self.ledger.snapshot()
            shadow_keys = set(snap.get('current_observations', {}))
            live_keys = set(live.get('current_observations', {})) if isinstance(live.get('current_observations'), dict) else set()
            diffs = []
            for k in shadow_keys & live_keys:
                a = (snap['current_observations'][k] or {}).get('value_or_null')
                b = (live['current_observations'][k] or {}).get('value_or_null')
                if a != b:
                    diffs.append({'key': k, 'shadow': a, 'live': b})
            self.last_compare = {'at': time.time(), 'shadow_revision': snap.get('state_revision'),
                                 'only_in_shadow': sorted(shadow_keys - live_keys)[:20],
                                 'only_in_live': sorted(live_keys - shadow_keys)[:20],
                                 'value_differences': diffs[:20],
                                 'note': 'a difference is a finding, not a correction; the live store stays authoritative'}
        except Exception as exc:  # noqa: BLE001
            self.last_compare = {'at': time.time(), 'error': f'{type(exc).__name__}: {exc}'[:200]}

    # ------------------------------------------------------------ overhead
    @staticmethod
    def _rss_mb() -> Optional[float]:
        try:
            import psutil
            return psutil.Process(os.getpid()).memory_info().rss / 1e6
        except Exception:  # noqa: BLE001
            return None

    def overhead(self) -> Dict[str, Any]:
        cpu = time.process_time() - self._cpu0
        wall = max(1e-9, self.clock() - self._wall0)
        rss = self._rss_mb()
        measured = {'cpu_seconds': round(cpu, 4), 'wall_seconds': round(wall, 3),
                    'cpu_fraction': round(cpu / wall, 4),
                    'rss_growth_mb': round(rss - self._rss0, 2) if rss is not None and self._rss0 is not None else None,
                    'tick_wall_ms_max': round(max(self._tick_wall), 2) if self._tick_wall else None,
                    'tick_wall_ms_mean': round(sum(self._tick_wall) / len(self._tick_wall), 2) if self._tick_wall else None,
                    'phase_ms_max': dict(self._phase_max),
                    'probe_latency_ms': {k: v.get('latency_ms') for k, v in self.health.items()},
                    'ticks': self.counts['ticks']}
        within = {'cpu_fraction_idle': measured['cpu_fraction'] <= TARGETS['cpu_fraction_idle'],
                  'rss_growth_mb': (measured['rss_growth_mb'] is not None and measured['rss_growth_mb'] <= TARGETS['rss_growth_mb']),
                  'tick_wall_ms': (measured['tick_wall_ms_max'] is not None and measured['tick_wall_ms_max'] <= TARGETS['tick_wall_ms'])}
        return {'measured': measured, 'targets': dict(TARGETS), 'within_targets': within,
                'note': 'cpu_fraction covers the whole process since the pulse started, so it is an upper bound on the pulse alone'}

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name='astra-shadow-pulse')
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                self.counts['ledger_errors'] += 1
            self._stop.wait(self.period_s)

    def stop(self, timeout_s: float = 2.0) -> Dict[str, Any]:
        """Direct stop admission: sets the flag and returns. Never waits on a
        probe; a stalled probe thread is a daemon and is simply left behind."""
        t0 = self.clock()
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout_s)
        return {'stopped': not (self._thread and self._thread.is_alive()), 'took_s': round(self.clock() - t0, 3)}

    def status(self) -> Dict[str, Any]:
        with self._lock:
            queued = len(self._queue) + len(self._critical)
        return {'running': bool(self._thread and self._thread.is_alive()), 'period_s': self.period_s,
                'capabilities': sorted(self.capabilities), 'queued': queued, 'queue_limit': self.queue_limit,
                'counts': dict(self.counts), 'by_source': dict(self.by_source), 'health': dict(self.health),
                'last_tick': dict(self.last_tick), 'last_compare': dict(self.last_compare),
                'overhead': self.overhead(), 'identity': ec.identity()}


# ---------------------------------------------------------------- default probes (cheap, non-loading)

def chroma_probe() -> Dict[str, Any]:
    """Hit the heartbeat of any Chroma service this process started. Never starts one."""
    import urllib.request
    try:
        import chroma_runtime
    except Exception as exc:  # noqa: BLE001
        return {'service': 'unavailable', 'error': str(exc)[:100]}
    out = {}
    for key, rt in list(getattr(chroma_runtime, '_runtimes', {}).items()):
        port = getattr(rt, 'port', None)
        if not port:
            out[key] = 'no port'
            continue
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(f'http://127.0.0.1:{port}/api/v2/heartbeat', timeout=0.4) as r:
                out[key] = r.status
        except OSError as exc:
            out[key] = f'error: {exc}'[:100]
    return out or {'service': 'none started'}


def model_probe(brain_getter: Callable[[], Any]) -> Callable[[], Any]:
    """Read the model's online flag. Reads a flag; never generates or loads."""
    def probe():
        b = brain_getter()
        llm = getattr(b, 'llm', None)
        online = getattr(llm, 'online', None)
        return {'online': online if isinstance(online, bool) else (online() if callable(online) else None)}
    return probe


_PULSE: Optional[ShadowPulse] = None


def get() -> Optional[ShadowPulse]:
    return _PULSE


def start_default(*, brain_getter=None, live_state=None) -> ShadowPulse:
    global _PULSE
    if _PULSE is not None:
        return _PULSE
    period = float(os.environ.get('ASTRA_SHADOW_PULSE_PERIOD', '5'))
    probes = {'chroma': chroma_probe}
    if brain_getter is not None:
        probes['model'] = model_probe(brain_getter)
    _PULSE = ShadowPulse(period_s=period, probes=probes, live_state=live_state)
    _PULSE.start()
    return _PULSE


def body_admission_events(packet: Dict[str, Any], admission: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Turn one admitted body packet into the few small events the pulse keeps:
    the envelope itself (coalesced per publisher per tick) and an energy reserve
    observation if the packet carries one. The full packet stays where it is."""
    env = admission.get('envelope')
    if not isinstance(env, dict):
        return []
    # Each packet is its own event: the envelope's dedup key came from a payload
    # that was the same every time (the key list), so every packet after the
    # first read as a duplicate of the first (seen live 2026-09-14: 53 of 54).
    # The vessel clock reading makes the payload, and so the key, per packet.
    packet_payload = dict(env.get('payload') or {}, coalesce_key='body_packet', observed_time=env.get('observed_time'))
    packet_event = dict(env, payload=packet_payload, payload_hash=ec.payload_hash(packet_payload),
                        producer_dedup_key=f"body_packet:{env.get('publisher_id')}:{env.get('observed_time')}")
    events = [packet_event]
    intero = packet.get('intero') if isinstance(packet, dict) else None
    energy = intero.get('energy') if isinstance(intero, dict) else None
    if energy is not None:
        row = ec.observation('energy', energy, units='ratio', source=str(env.get('publisher_id') or 'vessel'),
                             source_category='simulation', observed_time=env.get('observed_time'), clock_domain='vessel',
                             received_time=env.get('received_time_utc'), lower=0, upper=1,
                             version=env.get('measurement_version'), publisher_id=env.get('publisher_id'))
        events.append(ec.envelope('observation', row, producer_id=str(env.get('publisher_id') or 'vessel'),
                                  source_category='simulation', observed_time=env.get('observed_time'),
                                  clock_domain='vessel', received_time=env.get('received_time_utc'),
                                  publisher_id=env.get('publisher_id'), measurement_version=env.get('measurement_version')))
    return events
