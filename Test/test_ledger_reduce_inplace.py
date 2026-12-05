"""ASTRA_LEDGER_REDUCE_INPLACE (2 Dec 2026): reduce(own=True) mutates the caller's own state instead of copying the whole
state through JSON for every event. Same result, no stall. Live cause: ShadowPulse.tick -> ledger.checkpoint() every 24th
tick (~125 s) replayed ~88 events x ~35 ms on a 3.7 MB state, holding the GIL 1.2-4.6 s (py-spy 14:03:29-14:03:33 GMT)."""
import json
import os
import time

import pytest

import continuity_ledger as cl


def _events(n):
    out = []
    for i in range(n):
        kind = ('observation', 'action_request', 'action_status', 'bridge_ref', 'correction')[i % 5]
        payload = {'observation': {'source': f's{i % 7}', 'quantity': f'q{i % 3}', 'value': i, 'observed_time': 1000 + i},
                   'action_request': {'action_id': f'a{i}', 'status': 'queued', 'kind': 'x'},
                   'action_status': {'action_id': f'a{i - 1}', 'status': 'completed' if i % 2 else 'queued'},
                   'bridge_ref': {'store': 'chroma', 'row_id': str(i), 'note': 'n'},
                   'correction': {'corrects_event_id': f'e{i - 4}', 'field': 'f', 'new_value': i, 'reason': 'r'}}[kind]
        out.append({'event_id': f'e{i}', 'event_type': kind, 'payload': payload, 'committed_sequence': i + 1,
                    'received_time_utc': f't{i}'})
    return out


def _dump(x):
    return json.dumps(x, sort_keys=True)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv('ASTRA_LEDGER_REDUCE_INPLACE', raising=False)


def _run(events, own):
    s = cl.initial_state()
    for e in events:
        s = cl.reduce(s, e, own=own)
    return s


def test_inplace_gives_the_same_state_as_the_copy():
    ev = _events(300)
    assert _dump(_run(ev, True)) == _dump(_run(ev, False))


def test_switch_off_is_the_old_path(monkeypatch):
    ev = _events(120)
    inplace = _run(ev, True)
    monkeypatch.setenv('ASTRA_LEDGER_REDUCE_INPLACE', '0')
    s = cl.initial_state(); before = id(s)
    s2 = cl.reduce(s, ev[0], own=True)
    assert s2 is not s and _dump(s) == _dump(cl.initial_state())     # copied, caller's state untouched
    assert _dump(_run(ev, True)) == _dump(inplace)


def test_a_state_not_declared_own_is_never_mutated():
    s = cl.initial_state(); before = _dump(s)
    cl.reduce(s, _events(1)[0])
    assert _dump(s) == before


def test_inplace_does_not_cost_the_state_size():
    ev = _events(60)
    big = cl.initial_state()
    big['bridge_refs'] = {f'k{i}': {'event_id': f'x{i}', 'note': 'n' * 40} for i in range(20000)}
    t0 = time.perf_counter(); s = json.loads(json.dumps(big))
    for e in ev: s = cl.reduce(s, e, own=True)
    fast = time.perf_counter() - t0
    t0 = time.perf_counter(); s = json.loads(json.dumps(big))
    for e in ev: s = cl.reduce(s, e)
    slow = time.perf_counter() - t0
    assert fast * 5 < slow, (fast, slow)
