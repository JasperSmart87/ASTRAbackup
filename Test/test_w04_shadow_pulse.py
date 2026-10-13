"""W04: shadow pulse and health isolation (T035-T040)."""
import ast
import inspect
import threading
import time
from pathlib import Path

import pytest

import continuity_ledger as ledger
import evidence_contract as ec
import shadow_pulse as sp


def _wait(seconds):
    """A real wait. A test elsewhere in the suite replaces time.sleep with a no-op
    and does not restore it; Event.wait is untouched by that."""
    threading.Event().wait(seconds)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')
    monkeypatch.setattr(sp, '_PULSE', None)


def obs(value, at, source='renderer', quantity='energy'):
    row = ec.observation(quantity, value, units='ratio', source=source, source_category='simulation',
                         observed_time=at, received_time=at + .1, lower=0, upper=1)
    return ec.envelope('observation', row, producer_id=source, source_category='simulation',
                       observed_time=at, received_time=at + .1)


# T035 shadow cannot actuate
def test_the_shadow_has_no_production_command_capability():
    pulse = sp.ShadowPulse(period_s=0.01)
    assert pulse.capabilities == frozenset()
    with pytest.raises(sp.NoActuator):
        pulse.act('sit', 'chair')
    src = Path(sp.__file__).read_text(encoding='utf-8')
    names = {n.names[0].name.split('.')[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import)}
    names |= {n.module.split('.')[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom) and n.module}
    forbidden = {'action_registry', 'dream_exec', 'artificer', 'brain', 'vessel', 'astra_tools', 'llm', 'local_architect',
                 'requests', 'httpx', 'socket', 'subprocess'}
    assert not (names & forbidden), names & forbidden
    assert 'effects' not in inspect.signature(pulse.tick).parameters


# T036 pulse-rate invariance
def test_different_housekeeping_schedules_give_the_same_projection_for_the_same_timed_inputs(tmp_path, monkeypatch):
    inputs = [obs(0.1, 100.0), obs(0.2, 101.0), obs(0.15, 100.5), obs(1.0, 102.0, quantity='fatigue'), obs(0.3, 103.0)]
    results = []
    for schedule in ((1, 1), (5, 2), (1, 0)):          # (events per tick, checkpoint_every)
        monkeypatch.setattr(ledger, 'PATH', tmp_path / f'l{schedule}.sqlite3')
        pulse = sp.ShadowPulse(period_s=0.01, checkpoint_every=schedule[1])
        for i, e in enumerate(inputs):
            pulse.submit(dict(e))
            if (i + 1) % schedule[0] == 0:
                pulse.tick()
        pulse.tick()
        snap = ledger.snapshot()
        results.append({k: snap[k] for k in ('current_observations', 'last_known_observations')})
    # The current state is schedule-invariant. History is not (coalescing stands
    # a newer reading in for older ones), and that stand-in is counted, never hidden.
    def bare(cur):
        return {k: {f: v for f, v in row.items() if f != 'coalesced'} for k, row in cur.items()}
    assert bare(results[0]['current_observations']) == bare(results[1]['current_observations']) == bare(results[2]['current_observations'])
    assert results[0]['current_observations']['renderer:energy']['value_or_null'] == 0.3
    coalesced = results[1]['current_observations']['renderer:energy']
    assert coalesced['coalesced'] == {'count': 4, 'observed_from': 100.0, 'observed_to': 103.0}
    assert 'coalesced' not in results[0]['current_observations']['renderer:energy']


# T037 model stall isolation
def test_a_hung_model_probe_does_not_stop_state_updates_or_stop_admission():
    release = threading.Event()
    def hung_model():
        release.wait(30)
        return {'online': True}
    pulse = sp.ShadowPulse(period_s=0.01, probes={'model': hung_model}, probe_timeout_s=0.05)
    pulse.start()
    _wait(0.2)
    t0 = time.monotonic()
    assert pulse.submit(obs(0.4, 100.0))['accepted'] is True
    assert time.monotonic() - t0 < 0.05
    _wait(0.1)
    assert ledger.snapshot()['current_observations']['renderer:energy']['value_or_null'] == 0.4
    assert pulse.health['model']['status'] == 'stalled' and 'not awaited' in pulse.health['model']['note']
    assert pulse.last_tick['phases']['probes_ms'] < 20                       # the tick did not wait on the hung probe
    out = pulse.stop()
    assert out['stopped'] is True and out['took_s'] < 1.0
    release.set()


# T038 Chroma stall isolation
def test_a_memory_service_timeout_cannot_hold_the_ledger_transaction_or_the_pulse():
    def hung_chroma():
        _wait(5)
        return 200
    pulse = sp.ShadowPulse(period_s=0.01, probes={'chroma': hung_chroma}, probe_timeout_s=0.02)
    pulse.submit(obs(0.5, 100.0))
    t0 = time.monotonic()
    pulse.tick()                                                         # starts the probe; does not wait for it
    assert time.monotonic() - t0 < 1.0 and pulse.health['chroma']['status'] == 'pending'
    _wait(0.05)
    pulse.tick()                                                         # past its timeout: stalled, abandoned, counted once
    assert pulse.health['chroma']['status'] == 'stalled' and pulse.counts['probe_timeouts'] == 1
    assert ledger.append(obs(0.6, 101.0))['accepted'] is True          # the canonical transaction is free
    pulse.tick()                                                         # still hung: not awaited, not counted again
    assert pulse.health['chroma']['status'] == 'stalled' and 'abandoned' in pulse.health['chroma']['note']
    assert pulse.counts['ticks'] == 3 and pulse.counts['probe_timeouts'] == 1


# T039 idle overhead
def test_idle_overhead_is_measured_against_declared_targets():
    pulse = sp.ShadowPulse(period_s=0.005)
    pulse.start()
    _wait(0.3)
    pulse.stop()
    o = pulse.overhead()
    assert set(o) == {'measured', 'targets', 'within_targets', 'note'}
    assert o['targets'] == sp.TARGETS and o['measured']['ticks'] >= 5
    for key in ('cpu_fraction', 'tick_wall_ms_max', 'tick_wall_ms_mean'):
        assert isinstance(o['measured'][key], float)
    assert set(o['within_targets']) == set(sp.TARGETS)
    assert o['measured']['cpu_fraction'] < 0.5                          # idle ticks are cheap, not free


# T040 bounded ingress pressure
def test_bursts_coalesce_or_reject_with_explicit_accounting_and_critical_events_are_kept():
    pulse = sp.ShadowPulse(period_s=0.01, queue_limit=4)
    for i in range(50):
        pulse.submit(obs(i / 100, 100.0 + i))                           # same key: coalesces to the newest
    assert pulse.counts == dict(pulse.counts, submitted=50, coalesced=49, rejected=0)
    for q in ('a', 'b', 'c', 'd', 'e'):
        r = pulse.submit(obs(0.1, 100.0, quantity=q))
    assert r['accepted'] is False and 'bound' in r['reason'] and pulse.counts['rejected'] == 2
    stop = ec.envelope('stop', {'reason': 'user'}, producer_id='jasper', source_category='user')
    assert pulse.submit(stop) == {'accepted': True, 'coalesced': False, 'critical': True}
    pulse.tick()
    snap = ledger.snapshot()
    assert snap['current_observations']['renderer:energy']['value_or_null'] == 0.49
    assert snap['event_counts']['stop'] == 1 and snap['event_counts']['observation'] == 4
    assert pulse.status()['counts']['appended'] == 5


def test_body_admission_becomes_a_coalesced_packet_event_and_an_energy_observation():
    import body_telemetry as wire
    from unittest.mock import Mock
    wire._lease = (None, 0)
    packet = {'publisher': {'id': 'v9'}, 'bodySchema': {'measurementVersion': wire.MEASUREMENT_VERSION}, 't': 12.0,
              'intero': {'energy': 0.42}}
    _, admission = wire.record(packet, Mock(return_value={}), now=100)
    events = sp.body_admission_events(packet, admission)
    assert [e['event_type'] for e in events] == ['body_packet', 'observation']
    assert events[1]['payload']['value_or_null'] == 0.42 and events[1]['clock_domain'] == 'vessel'
    pulse = sp.ShadowPulse(period_s=0.01)
    for e in events:
        assert pulse.submit(e)['accepted']
    for e in sp.body_admission_events(dict(packet, t=13.0, intero={'energy': 0.43}), wire.record(packet, Mock(return_value={}), now=101)[1]):
        pulse.submit(e)
    assert pulse.counts['coalesced'] == 2
    pulse.tick()
    assert ledger.snapshot()['current_observations']['v9:energy']['value_or_null'] == 0.43
    # two packets at different vessel times are two events, not a duplicate of the first
    for tval in (14.0, 15.0):
        later = dict(packet, t=tval)
        for e in sp.body_admission_events(later, wire.record(later, Mock(return_value={}), now=102)[1]):
            if e['event_type'] == 'body_packet':
                pulse.submit(e)
        pulse.tick()
    assert ledger.snapshot()['event_counts']['body_packet'] == 3 and pulse.counts['duplicates'] == 0
    assert sp.body_admission_events(packet, {'accepted': False}) == []


def test_shadow_compare_reports_differences_without_correcting_the_live_store():
    live = {'current_observations': {'renderer:energy': {'value_or_null': 0.9}}}
    pulse = sp.ShadowPulse(period_s=0.01, live_state=lambda: live)
    pulse.submit(obs(0.2, 100.0))
    pulse.tick()
    c = pulse.last_compare
    assert c['value_differences'] == [{'key': 'renderer:energy', 'shadow': 0.2, 'live': 0.9}]
    assert live['current_observations']['renderer:energy']['value_or_null'] == 0.9


def test_a_tick_is_attributed_by_phase_and_a_probe_reports_its_own_latency():
    def slowish():
        _wait(0.03)
        return {'online': True}
    pulse = sp.ShadowPulse(period_s=0.01, probes={'model': slowish}, probe_timeout_s=1.0)
    pulse.submit(obs(0.5, 100.0))
    t = pulse.tick()
    assert set(t['phases']) == {'drain_ms', 'append_ms', 'checkpoint_ms', 'probes_ms', 'compare_ms'} and t['slowest_phase']
    assert t['phases']['probes_ms'] < 20 and pulse.health['model']['status'] == 'pending'
    _wait(0.06)
    pulse.tick()
    h = pulse.health['model']
    assert h['status'] == 'ok' and h['latency_ms'] >= 30 and h['value'] == {'online': True}
    o = pulse.overhead()['measured']
    assert 'append_ms' in o['phase_ms_max'] and o['probe_latency_ms']['model'] == h['latency_ms']
