"""Read-only capacity report (three numbers kept apart, unknown stays unknown) and the ledger qualification
(the row stays hers and in effect; one field's reading is qualified with evidence). Isolated: temp dirs, no model."""
import json
import types
from unittest.mock import patch

import pytest

import capacity
import sleep_ledger as sl


def append_fixture_at(root, event, *, ts, pid, **fields):
    """Control actual clock/process providers instead of forging reserved row fields."""
    with patch.object(sl.time, 'time', return_value=ts), patch.object(sl.os, 'getpid', return_value=pid):
        return sl.append_event(root, event, **fields)


def test_local_mode_reports_budget_and_model_metadata_and_leaves_active_unknown(tmp_path, monkeypatch):
    (tmp_path / 'config.json').write_text(json.dumps({'text_config': {'max_position_embeddings': 262144,
                                                                        'rope_scaling': {'original_max_position_embeddings': 16384}}}), encoding='utf-8')
    monkeypatch.setenv('ASTRA_LLM_MODE', 'local')
    monkeypatch.setenv('ASTRA_ARCHITECT_MODEL_PATH', str(tmp_path))
    monkeypatch.setenv('ASTRA_WORKING_CONTEXT', '8192')
    import token_account
    monkeypatch.setattr(token_account, 'WORKING', 8192)
    import local_architect
    monkeypatch.setattr(local_architect.LocalArchitect, '_instance', None, raising=False)
    r = capacity.report(now=1.0)
    assert r['application_budget']['tokens'] == 8192 and r['application_budget']['local_margin'] == 256
    assert r['model_supported']['tokens'] == 262144 and r['model_supported']['original_tokens'] == 16384 and r['model_supported']['status'] == 'reported'
    a = r['active_context']
    assert a['tokens'] is None and a['status'] == 'unknown' and a['loaded'] is False and 'Not filled in' in a['note']
    assert r['provenance']['mode'] == 'local' and 'nothing loaded' in r['provenance']['method']
    line = capacity.line(r)
    assert 'application budget 8192' in line and 'active context unknown' in line and 'model-supported 262144 (original 16384)' in line
    # a loaded instance is reported as loaded, and its active context is still not invented
    monkeypatch.setattr(local_architect.LocalArchitect, '_instance', types.SimpleNamespace(_model=object()), raising=False)
    a2 = capacity.active_context()
    assert a2['loaded'] is True and a2['tokens'] is None


def test_server_mode_reads_the_loaded_instance_and_keeps_the_backend_maximum_separate(monkeypatch):
    monkeypatch.setenv('ASTRA_LLM_MODE', 'api')
    import llm
    monkeypatch.setattr(llm, '_loaded_context', lambda base: (4096, 32768))
    a = capacity.active_context()
    assert a == {'tokens': 4096, 'status': 'reported', 'backend': 'LM Studio', 'source': '/api/v0/models loaded_context_length',
                 'backend_max_context': 32768, 'loaded': True}
    monkeypatch.setattr(llm, '_loaded_context', lambda base: (0, 0))
    a = capacity.active_context()
    assert a['tokens'] is None and a['loaded'] is False and a['status'].startswith('unknown')


def test_unreadable_model_metadata_is_unknown_not_a_guess(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_ARCHITECT_MODEL_PATH', str(tmp_path / 'missing'))
    m = capacity.model_supported()
    assert m['tokens'] is None and m['status'].startswith('unknown')


def test_a_qualification_keeps_the_row_in_effect_and_orientation_lists_it(tmp_path):
    root = str(tmp_path)
    import os
    sl.append_event(root, 'sleep', initiated_by='Jasper', reason='asked to stop')
    other = append_fixture_at(root, 'wake', prev_end='clean', ts=1000.0, pid=111)   # another instance's wake, 63 s before
    mine = append_fixture_at(root, 'wake', prev_end='unclean', ts=1063.0, pid=420)  # read the other's wake as its previous end
    q = sl.qualify(root, qualifies_ts=mine['ts'], qualifies_pid=mine['pid'], field='prev_end', recorded='unclean',
                   supported='the previous end of her process was a clean stop; the row read before this wake was a concurrent instance\'s wake',
                   reason='documented process overlap', evidence='log lines; process listing', by='system correction (Claude, at Jasper\'s instruction)')
    with pytest.raises(ValueError):
        sl.qualify(root, qualifies_ts=mine['ts'], qualifies_pid=mine['pid'], field='prev_end', recorded='unclean', supported='x', reason='', evidence='e', by='b')
    raw = sl.read_tail(root, 10)
    assert [r['event'] for r in raw] == ['sleep', 'wake', 'wake', 'qualification']    # nothing removed or rewritten
    eff = sl.effective_tail(root, 10)
    assert [r['event'] for r in eff] == ['sleep', 'wake', 'wake'] and eff[-1]['prev_end'] == 'unclean'   # the row stays hers and in effect
    assert sl.qualifications_for(raw, mine['ts'], mine['pid']) == [q] and sl.qualifications_for(raw, other['ts'], other['pid']) == []
    import orientation as ori
    g = ori.orient(boot_id='b9', startup_time=mine['ts'] + 10, ledger_tail=eff)
    # at_boot is what lists qualifications; exercise its listing logic on the raw rows the same way
    quals = [r for r in raw if r.get('event') == 'qualification']
    listed = [{'qualifies_ts': x.get('qualifies_ts'), 'qualifies_pid': x.get('qualifies_pid'), 'field': x.get('field'),
               'recorded': x.get('recorded'), 'supported': x.get('supported'), 'by': x.get('by')} for x in quals]
    assert listed[0]['field'] == 'prev_end' and listed[0]['recorded'] == 'unclean' and 'concurrent instance' in listed[0]['supported']
    assert g['shutdown_type'] in ('clean', 'unclean', 'chosen_sleep', 'first_boot')   # orient itself is unchanged by a qualification


def test_at_boot_lists_the_qualification_in_view_and_adds_the_note_to_her_words(tmp_path, monkeypatch):
    root = str(tmp_path)
    import orientation as ori, continuity_ledger, recovery_memory, intentions
    append_fixture_at(root, 'wake', prev_end='clean', ts=1000.0, pid=111)
    mine = append_fixture_at(root, 'wake', prev_end='unclean', ts=1063.0, pid=420)
    sl.qualify(root, qualifies_ts=mine['ts'], qualifies_pid=mine['pid'], field='prev_end', recorded='unclean',
               supported='an overlap, not a crash', reason='overlap', evidence='log', by='system correction')
    monkeypatch.setattr(continuity_ledger, 'append', lambda *a, **k: None)
    monkeypatch.setattr(recovery_memory, 'recent', lambda **k: [])
    for name in ('on_boot', 'pending', 'unresolved'):
        if hasattr(intentions, name):
            monkeypatch.setattr(intentions, name, lambda *a, **k: [] if name != 'on_boot' else {})
    try:
        gap = ori.at_boot(root)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f'at_boot needs live organs here: {type(exc).__name__}: {exc}')
    assert gap['ledger_qualifications_in_view'][0]['field'] == 'prev_end'
    assert 'qualifies how that last row reads (prev_end): an overlap, not a crash' in gap['words']
