"""Snag regressions execute current modules with temporary state and fake clocks."""
import ast
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('bound', [0, -1, True, 1.5])
def test_invalid_workspace_bound_rejected_before_eviction(bound):
    workspace, _ = module('workspace')
    with pytest.raises(ValueError):
        workspace.Workspace(max_candidates=bound)


@pytest.mark.parametrize('priority', [True, float('nan'), float('inf')])
def test_invalid_priority_cannot_enter_attention(priority):
    workspace, _ = module('workspace')
    with pytest.raises(ValueError):
        workspace.Candidate('activity', 'fixture', producer='fixture', policy='test', event_id='event',
                            eligible_at=100, priority=priority)


def test_failed_read_does_not_count_as_further_read():
    workspace, _ = module('workspace')
    assert workspace.outcome_from_receipts([{'call': {'name': 'read_body'}, 'success': False}])['outcome'] == 'incomplete'


@pytest.mark.parametrize('stamp,pid', [(True, 1), (float('nan'), 1), (10 ** 1000, 1), (1, True)])
def test_invalid_correction_cannot_change_sleep_history(tmp_path, stamp, pid):
    ledger, _ = module('sleep_ledger')
    with pytest.raises(ValueError):
        ledger.correct(str(tmp_path), corrects_ts=stamp, corrects_pid=pid, reason='fixture', evidence='fixture')
    assert not (tmp_path / ledger.LEDGER_NAME).exists()


def module(name):
    path = ROOT / (name + '.py')
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    if name == 'self_state':
        tree.body = [n for n in tree.body if not (isinstance(n, ast.ImportFrom) and n.module == 'log')
                     and not (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'log' for t in n.targets))]
    if name == 'trust_gate':
        # Replace only optional import-time providers; execute the real policy and methods.
        tree.body = [n for n in tree.body if not isinstance(n, ast.Try)]
    scope = {'__name__': 'isolated_' + name, '__file__': str(path), 'log': Mock(), '_SKG_AVAILABLE': False}
    exec(compile(tree, str(path), 'exec'), scope)
    return SimpleNamespace(**scope), scope


def test_failed_ledger_write_is_reported_and_can_retry(tmp_path):
    ledger, scope = module('sleep_ledger')
    scope['open'] = Mock(side_effect=OSError('fixture disk full'))
    receipt = ledger.append_event(str(tmp_path), 'sleep', initiated_by='self')
    assert receipt.saved is False and receipt.error
    scope['_HANDLER_ROOT'] = str(tmp_path)
    ledger._record_clean_exit('failed fixture')
    assert scope['_EXIT_RECORDED'] is False
    del scope['open']
    ledger._record_clean_exit('retry fixture')
    assert scope['_EXIT_RECORDED'] is True
    assert ledger.read_tail(str(tmp_path), 1)[0]['reason'] == 'retry fixture'


def test_append_preserves_authoritative_clock_and_process(tmp_path):
    ledger, scope = module('sleep_ledger')
    scope['time'] = SimpleNamespace(time=lambda: 123.0, strftime=lambda _: 'fixture')
    scope['os'] = SimpleNamespace(**vars(scope['os']))
    scope['os'].getpid = lambda: 42
    receipt = ledger.append_event(str(tmp_path), 'wake', ts=-1, pid=99, iso='invented')
    assert (receipt['ts'], receipt['pid'], receipt['iso']) == (123.0, 42, 'fixture')
    assert receipt.saved


def test_ledger_median_pairs_processes_and_applies_corrections(tmp_path):
    ledger, _ = module('sleep_ledger')
    rows = [None, {'event': 'wake', 'ts': float('inf'), 'pid': 99},
            {'event': 'wake', 'ts': 0, 'pid': 1},
            {'event': 'wake', 'ts': 60, 'pid': 2},
            {'event': 'sleep', 'ts': 120, 'pid': 1},
            {'event': 'sleep', 'ts': 240, 'pid': 2},
            {'event': 'correction', 'ts': 300, 'pid': 9, 'corrects_ts': 240, 'corrects_pid': 2}]
    (tmp_path / ledger.LEDGER_NAME).write_text('\n'.join(json.dumps(r) for r in rows), encoding='utf-8')
    assert ledger.median_run_min(root=str(tmp_path)) == 2.0
    assert ledger.read_tail(str(tmp_path), 0) == []


def candidate(workspace, ref, at):
    return workspace.Candidate('activity', ref, producer='p', policy='test', event_id='e', eligible_at=at)


def test_equal_priority_bound_replaces_oldest_candidate():
    workspace, _ = module('workspace')
    active = workspace.Workspace(max_candidates=2)
    for ref, at in [('old', 1), ('newer', 2), ('latest', 3)]:
        active.offer(candidate(workspace, ref, at))
    assert {c['ref'] for c in active.candidates.values()} == {'newer', 'latest'}


@pytest.mark.parametrize('success', [False, None, 1, 'yes'])
def test_failed_or_unverified_actions_are_not_completed_actions(success):
    workspace, _ = module('workspace')
    receipts = [{'call': {'name': 'update_activity'}, 'success': success},
                {'call': {'name': 'finish_task'}, 'success': True}]
    assert workspace.outcome_from_receipts(receipts)['outcome'] == 'incomplete'


def test_failed_finish_does_not_complete_cycle():
    workspace, _ = module('workspace')
    receipts = [{'call': {'name': 'update_activity'}, 'success': True},
                {'call': {'name': 'finish_task'}, 'success': False}]
    assert workspace.outcome_from_receipts(receipts)['outcome'] == 'incomplete'


@pytest.mark.parametrize('value', [float('inf'), float('-inf'), float('nan'), True])
def test_self_state_does_not_report_invalid_readings(value):
    state, _ = module('self_state')
    assert state._n(value) is None


def test_self_state_malformed_books_and_body_remain_readable(tmp_path, monkeypatch):
    for name, provider in {
        'body_curiosity': SimpleNamespace(load=lambda: []),
        'qualia': SimpleNamespace(region=lambda body: None, _load=lambda: {}),
        'acceptance': SimpleNamespace(prompt_line=lambda: ''),
        'affect': SimpleNamespace(),
        'interoception': SimpleNamespace(read=lambda: {}),
    }.items():
        monkeypatch.setitem(sys.modules, name, provider)
    state, scope = module('self_state')
    scope['_load'] = lambda name, default: ['malformed book']
    assert isinstance(state.mental(), dict)
    assert isinstance(state.emotional(body={'intero': {}}), dict)
    scope['_ROOT'] = str(tmp_path)
    (tmp_path / 'sleep_ledger.jsonl').write_text('null\n{"event":"thermal_night","ts":"bad"}\n', encoding='utf-8')
    assert isinstance(state.physical(body={'intero': {'energy': float('inf')}, 'urge': 'bad'}), dict)


def test_constant_large_surprise_cannot_earn_full_self_trust():
    gate, _ = module('trust_gate')
    assert gate._self_trust_from_mirror(SimpleNamespace(_history=[{'magnitude': 1.0}] * 20)) == 0
    assert gate._self_trust_from_mirror(SimpleNamespace(_history=[{'magnitude': 0.0}] * 20)) == 1


def test_invalid_surprise_never_promotes_self_trust():
    gate, _ = module('trust_gate')
    assert gate._self_trust_from_mirror(SimpleNamespace(_history=[{'magnitude': float('nan')}] * 20)) == 0


@pytest.mark.parametrize('weights', [(float('nan'), .5), (-1, 2), (0, 0), (True, .5)])
def test_invalid_policy_weights_are_refused(weights):
    gate, _ = module('trust_gate')
    tracker = gate.TrustGate(SimpleNamespace(trust=lambda _: .4))
    with pytest.raises(ValueError):
        tracker.compute('person', w_interlocutor=weights[0], w_self=weights[1])


def test_dashboard_gate_uses_same_gap_modifier_as_actual_gate(tmp_path):
    gate, scope = module('trust_gate')
    scope['_SKG_AVAILABLE'] = True
    scope['_SKG'] = lambda *args: SimpleNamespace(self_trust_modifier=lambda: .25, snapshot=lambda: {'gap': .75})
    scope['open'] = lambda *args: SimpleNamespace(read=lambda: b'{"trait":0.5}')
    tracker = gate.TrustGate(SimpleNamespace(trust=lambda _: .4))
    mirror = SimpleNamespace(_history=[{'magnitude': 0.0}] * 3, self_portrait=lambda: {})
    assert tracker.snapshot('person', mirror)['gate'] == tracker.compute('person', mirror)


def test_first_invalid_observation_stays_history():
    evidence, _ = module('evidence_contract')
    row = evidence.observation('energy', float('nan'), units='ratio', source='vessel',
                               source_category='simulation', observed_time=10)
    result = evidence.admit(None, row)
    assert result['current'] is None and result['history'] == [row]


def test_event_snapshot_is_independent_and_tampering_is_refused():
    evidence, scope = module('evidence_contract')
    scope['identity'] = lambda: {'agent_id': 'astra', 'boot_id': 'b', 'branch_id': 'canonical', 'model': {'config_hash': None}}
    original = {'nested': {'value': 1}}
    event = evidence.envelope('test', original, producer_id='test', source_category='system')
    original['nested']['value'] = 2
    assert event['payload']['nested']['value'] == 1
    event['payload']['nested']['value'] = 3
    assert not evidence.validate_event(event)['valid']
    assert evidence.Dedup().check(event)['accept'] is False


def test_missing_event_ids_do_not_poison_dedup():
    evidence, _ = module('evidence_contract')
    dedup = evidence.Dedup()
    assert not dedup.check({})['accept']
    assert not dedup.seen
