"""W14: integrated commissioning and bounded autonomy (T103-T110)."""
import json
import sqlite3
from pathlib import Path
from unittest.mock import Mock

import pytest

import commissioning as cm
import continuity_ledger as ledger


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(cm, 'PERMISSIONS_PATH', tmp_path / 'permissions.json')
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')
    monkeypatch.setattr(cm, '_STORAGE', {'mode': 'normal', 'checked_at': None, 'free_bytes': None})


# T103 authoritative write failure
def test_an_unsaved_decision_is_not_reported_durable_or_dispatched(tmp_path, monkeypatch):
    out = cm.durable_write(lambda: {'row': 1}, describe='request')
    assert out['durable'] and out['dispatchable'] and out['described_as'] == 'request: saved'
    def broken():
        raise sqlite3.OperationalError('disk I/O error')
    out = cm.durable_write(broken, describe='request')
    assert out == {'durable': False, 'dispatchable': False, 'described_as': 'request: NOT saved', 'error': 'OperationalError: disk I/O error'}
    import action_outbox as ob
    monkeypatch.setattr(ob, 'PATH', tmp_path / 'outbox.sqlite3')
    monkeypatch.setattr(ob, '_connect', Mock(side_effect=sqlite3.OperationalError('disk full')))
    sent = Mock()
    with pytest.raises(sqlite3.OperationalError):
        ob.request('attend', 'ball', source='astra_choice', authorisation='native_choice', publisher_id='v1', ownership_epoch=1)
    sent.assert_not_called()


# T104 disk quota mode
def test_diagnostics_reduce_before_history_and_unsafe_storage_pauses_mutations(tmp_path):
    assert cm.storage_mode(free_bytes=10 * 1024 ** 3)['mode'] == 'normal'
    assert cm.storage_mode(free_bytes=1 * 1024 ** 3)['mode'] == 'reduce_diagnostics' and not cm.mutations_paused()
    assert cm.storage_mode(free_bytes=100 * 1024 ** 2)['mode'] == 'pause_mutations' and cm.mutations_paused()
    (tmp_path / 'response_timing.jsonl').write_text('\n'.join(str(i) for i in range(50)) + '\n', encoding='utf-8')
    (tmp_path / 'continuity_ledger.sqlite3').write_bytes(b'critical')
    r = cm.reduce_diagnostics(keep_lines=10, root=tmp_path)
    assert r['reduced']['response_timing.jsonl'] == {'before': 50, 'after': 10}
    assert (tmp_path / 'continuity_ledger.sqlite3').read_bytes() == b'critical' and 'continuity_ledger.sqlite3' in r['critical_untouched']
    import evidence_contract as ec
    with pytest.raises(ledger.LedgerError, match='paused'):
        ledger.append(ec.envelope('note', {'n': 1}, producer_id='t', source_category='system'))
    cm.storage_mode(free_bytes=10 * 1024 ** 3)
    assert ledger.append(ec.envelope('note', {'n': 2}, producer_id='t', source_category='system'))['accepted']
    assert ledger.snapshot()['event_counts'].get('storage') == 3


# T105 permission revocation
def test_revocation_is_enforced_without_waiting_for_native_agreement(tmp_path, monkeypatch):
    import action_outbox as ob
    monkeypatch.setattr(ob, 'PATH', tmp_path / 'outbox.sqlite3')
    assert cm.permissions() == cm.DEFAULT_PERMISSIONS
    out = cm.revoke('movement', by='jasper', reason='hands off tonight')
    assert out['allowed'] is False and out['before'] is True and 'without native agreement' in out['enforced']
    row = ob.request('attend', 'ball', source='astra_choice', authorisation='native_choice', publisher_id='v1', ownership_epoch=1, now=100.0)
    sent = Mock(return_value={'id': 'vi-1'})
    r = ob.dispatch(row['request_id'], sent, live={'body_live': True, 'publisher_id': 'v1'}, epoch=1, now=101.0)
    assert r['status'] == 'rejected' and 'movement permission revoked' in r['reason_last']
    sent.assert_not_called()
    cm.grant('movement', by='jasper')
    row2 = ob.request('attend', 'ball', source='astra_choice', authorisation='native_choice', publisher_id='v1', ownership_epoch=1, now=102.0)
    assert ob.dispatch(row2['request_id'], sent, live={'body_live': True, 'publisher_id': 'v1'}, epoch=1, now=103.0)['status'] == 'dispatched'
    with pytest.raises(cm.CommissioningError):
        cm.grant('watch', by='jasper')
    with pytest.raises(cm.CommissioningError):
        cm.revoke('flight', by='jasper')


# T106 privacy controls
def test_sensing_retained_recording_and_speech_are_controlled_independently():
    cm.revoke('retained_recording', by='jasper')
    p = cm.permissions()
    assert p['retained_recording'] is False and p['sensing'] is True and p['proactive_speech'] is True
    cm.revoke('proactive_speech', by='jasper')
    p = cm.permissions()
    assert p['proactive_speech'] is False and p['sensing'] is True and p['movement'] is True
    import percepts as pc
    s = pc.PerceptStore()
    out = s.observe({'things': [{'id': 'ball', 'leftOfMe': 2, 'away': 1.0}]}, now=1.0)
    assert out == {'estimates': 0, 'skipped': 'retained_recording is off'} and s.report()['estimates'] == {}
    cm.grant('retained_recording', by='jasper')
    assert s.observe({'things': [{'id': 'ball', 'leftOfMe': 2, 'away': 1.0}]}, now=2.0)['estimates'] == 1


# T107 full timing trace
def test_the_trace_keeps_queueing_persistence_and_overlaps():
    rows = [{'stage': 'incoming.persist', 'elapsed_ms': 22.0, 'since_start_ms': 22.0},
            {'stage': 'model.tokenize', 'elapsed_ms': 30.0, 'since_start_ms': 102.0, 'input_tokens': 2975},
            {'stage': 'model.generate', 'elapsed_ms': 4000.0, 'since_start_ms': 4102.0, 'input_tokens': 2975, 'output_tokens': 80},
            {'stage': 'speech.sentence_ready', 'elapsed_ms': 0.0, 'since_start_ms': 2500.0},
            {'stage': 'speech.audio_playback', 'elapsed_ms': 1500.0, 'since_start_ms': 4300.0},
            {'stage': 'speech.playback_started', 'elapsed_ms': 0.0, 'since_start_ms': 2800.0}]
    t = cm.timing_trace(rows, context={'load_state': 'cold', 'last_prompt_tokens': 2975, 'cpu_percent': 40.0})
    assert t['persistence_ms'] == 22.0 and t['total_ms'] == 4300.0
    assert {'after': 'incoming.persist', 'before': 'model.tokenize', 'queue_ms': 50.0} in t['queue_gaps']
    assert any(o['a'] == 'model.generate' and o['b'] == 'speech.audio_playback' and o['ms'] == 1302.0 for o in t['overlaps'])
    assert t['arrival_to'] == {'text': 2500.0, 'audio': 2800.0, 'action': 4102.0}
    assert t['context']['load_state'] == 'cold' and t['context']['last_prompt_tokens'] == 2975


# T108 cold/warm separation
def test_timing_comparisons_retain_load_state_token_counts_and_concurrent_workload():
    c = cm.measurement_context()
    assert set(c) >= {'taken_at', 'model_loaded', 'load_state', 'pulse_running'}
    assert c['load_state'] in ('cold', 'warm', 'unknown')
    warm = cm.timing_trace([{'stage': 'model.generate', 'elapsed_ms': 900.0, 'since_start_ms': 900.0, 'input_tokens': 3000}],
                           context={'load_state': 'warm', 'last_prompt_tokens': 3000, 'cpu_percent': 12.0, 'pulse_running': True})
    cold = cm.timing_trace([{'stage': 'model.generate', 'elapsed_ms': 70000.0, 'since_start_ms': 70000.0, 'input_tokens': 3000}],
                           context={'load_state': 'cold', 'last_prompt_tokens': 3000, 'cpu_percent': 90.0, 'pulse_running': True})
    assert warm['context']['load_state'] != cold['context']['load_state'] and warm['context']['last_prompt_tokens'] == cold['context']['last_prompt_tokens']


# T109 explicit enablement
def test_watch_and_bounded_autonomy_stay_off_until_a_person_enables_the_passed_configuration():
    assert cm.permissions()['watch'] is False and cm.permissions()['bounded_autonomy'] is False
    failing = {'passed': False, 'failed': ['suite'], 'configuration_id': 'cfg-abc'}
    out = cm.enable('watch', by='jasper', gates_result=failing, configuration_id='cfg-abc')
    assert out['allowed'] is False and out['refused'] == 'the gates have not passed' and cm.permissions()['watch'] is False
    passing = {'passed': True, 'failed': [], 'configuration_id': 'cfg-abc'}
    with pytest.raises(cm.CommissioningError):
        cm.enable('watch', by='system', gates_result=passing, configuration_id='cfg-abc')
    other = cm.enable('watch', by='jasper', gates_result=passing, configuration_id='cfg-xyz')
    assert other['allowed'] is False and 'not the one that passed' in other['refused']
    assert cm.permissions()['watch'] is False
    ok = cm.enable('bounded_autonomy', by='jasper', gates_result=passing, configuration_id='cfg-abc')
    assert ok['allowed'] is True and cm.permissions()['bounded_autonomy'] is True and cm.permissions()['watch'] is False
    with pytest.raises(cm.CommissioningError):
        cm.enable('movement', by='jasper', gates_result=passing, configuration_id='cfg-abc')


# T110 release restore
def test_the_release_has_a_tested_stop_recovery_and_rollback_path(tmp_path):
    live = tmp_path / 'live'; live.mkdir()
    for name in ('recovery_memory.sqlite3', 'turn_journal.sqlite3'):
        with sqlite3.connect(live / name) as db:
            db.execute('CREATE TABLE t (x)'); db.execute('INSERT INTO t VALUES (1)')
    b = cm.backup_now(tmp_path / 'backup', root=live)
    assert b['stores'] == {'recovery_memory.sqlite3': 'ok', 'turn_journal.sqlite3': 'ok'} and (tmp_path / 'backup' / 'MANIFEST.json').exists()
    r = cm.restore_route(backup_dir=tmp_path / 'backup', scratch=tmp_path / 'scratch')
    assert r['ok'] is True and r['stores']['turn_journal.sqlite3'] == {'restored': True, 'integrity': 'ok', 'tables': 1}
    assert (live / 'turn_journal.sqlite3').stat().st_size > 0                    # live untouched
    s = cm.stop_route_status()
    assert s['route'] == '/api/continuity/stop' and s.get('model_involved') is False


def test_gates_and_manifest_run_the_checks_now_and_disclose_what_was_not_run(tmp_path):
    work = tmp_path / 'work'; (work / 'w09-continuity').mkdir(parents=True)
    (work / 'w09-continuity' / 'pytest_full.log').write_text('FAILED Test/test_a.py::t1 - x\n14 failed, 3000 passed in 600s\nexit=1\n', encoding='utf-8')
    (work / 'w09-continuity' / 'W09_completion.md').write_text('# W09', encoding='utf-8')
    g = cm.gates(baseline_failures=['Test/test_a.py::t1'], work_root=work)
    assert g['gates']['suite']['passed'] is True and g['gates']['suite']['new_failures_vs_baseline'] == []
    assert g['gates']['permissions']['passed'] is True and g['configuration_id'].startswith('cfg-')
    g2 = cm.gates(baseline_failures=[], work_root=work)
    assert g2['gates']['suite']['passed'] is False and g2['gates']['suite']['new_failures_vs_baseline'] == ['Test/test_a.py::t1']
    m = cm.manifest(baseline_failures=['Test/test_a.py::t1'], work_root=work)
    assert m['work_orders_with_records'] == ['w09-continuity'] and m['native_competencies']['run'] is False
    assert 'unexercised' in m['native_competencies']['disclosed'] and m['enablement']['watch'] is False


@pytest.mark.parametrize('log', ['', 'collecting ...', '3 passed, 1 error in 1.0s'])
def test_incomplete_or_collection_error_suite_cannot_enable_autonomy(tmp_path, log):
    run = tmp_path / 'w16-continuity'
    run.mkdir()
    (run / 'pytest_full.log').write_text(log, encoding='utf-8')
    assert cm.gates(work_root=tmp_path)['gates']['suite']['passed'] is False
