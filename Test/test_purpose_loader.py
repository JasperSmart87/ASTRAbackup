"""Purpose-folder loader (Wren, 20 Oct 2026). Isolated stores and folders; model mocked."""
import json
from unittest.mock import Mock

import pytest

import activities
import daily_tools
import memory_agent
import purpose_loader as pl
import turn_journal

SW = ('ASTRA_PURPOSE_FOLDERS', 'ASTRA_PURPOSE_PREFS', 'ASTRA_PURPOSE_FOLDERS_CHAT', 'ASTRA_PURPOSE_FOLDERS_VOICE')


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(pl, '_COUNTS', str(tmp_path / 'counts.json'))
    d = tmp_path / 'purposes'
    for f in pl.FOLDERS:
        (d / f).mkdir(parents=True)
        (d / f / 'NOTES.md').write_text('', encoding='utf-8')
        (d / f / 'JASPER.md').write_text('# x\n\n- none on record\n', encoding='utf-8')
        (d / f / 'LESSONS.md').write_text('# x\n\n- none on record\n', encoding='utf-8')
    (d / 'create' / 'JASPER.md').write_text('# create\n\n- 2026-10-17 10:00 BST · Jasper likes bold colours *(people.json Jasper.facts[3], like)*\n', encoding='utf-8')
    (d / 'create' / 'LESSONS.md').write_text('# create\n\n- 2026-10-18 09:00 BST · paint: a stroke needs 4 numbers *(ledger e1, rule)*\n', encoding='utf-8')
    monkeypatch.setattr(pl, '_DIR', str(d))
    for s in SW:
        monkeypatch.delenv(s, raising=False)
    return tmp_path


def _solo_daily():
    return {'schema': daily_tools.SCHEMA, 'execute': daily_tools.execute, 'autonomous': True, 'selective_tools': True, 'turn_id': 'pl'}


def _run(calls, prompt='This is your quiet time; no human is speaking.'):
    model = Mock()
    model.query_tools.side_effect = [('', [{'id': f'c{i}', 'function': {'name': n, 'arguments': json.dumps(a)}}]) for i, (n, a) in enumerate(calls)]
    _, receipts = memory_agent.run(model, prompt, max_rounds=4, daily=_solo_daily())
    tools = [[t['function']['name'] for t in c.kwargs['tools']] for c in model.query_tools.call_args_list]
    sel = [[t for t in c.kwargs['tools'] if t['function']['name'] == 'select_tools'] for c in model.query_tools.call_args_list]
    return receipts, tools, sel


def test_all_off_is_the_same_object_and_folder_names_are_unknown():
    assert pl.turn_select(memory_agent.SELECT_TOOLS, _solo_daily(), True, False, None) is memory_agent.SELECT_TOOLS
    receipts, _, sel = _run([('select_tools', {'group': 'create'}), ('finish_task', {})])
    assert receipts[0]['success'] is False and 'Unknown tool group' in receipts[0]['error']
    assert sel[0][0]['function']['parameters']['properties']['group']['enum'] == list(memory_agent.TOOL_GROUPS)


def test_on_folder_name_loads_its_groups_and_notes(monkeypatch):
    monkeypatch.setenv('ASTRA_PURPOSE_FOLDERS', '1')
    receipts, tools, sel = _run([('select_tools', {'group': 'create'}), ('finish_task', {})])
    assert receipts[0]['success'] is True
    res = receipts[0]['result']
    assert res['purpose_folder'] == 'create' and 'paint' in res['available_tools'] and 'update_activity' in res['available_tools']
    assert 'Jasper likes bold colours' in res['folder_notes']
    assert 'paint' in tools[1]
    enum = sel[0][0]['function']['parameters']['properties']['group']['enum']
    assert enum[:len(memory_agent.TOOL_GROUPS)] == list(memory_agent.TOOL_GROUPS) and set(pl.FOLDERS) <= set(enum)
    assert memory_agent.SELECT_TOOLS['function']['parameters']['properties']['group']['enum'] == list(memory_agent.TOOL_GROUPS)  # global untouched


def test_ordinary_groups_still_work_when_on(monkeypatch):
    monkeypatch.setenv('ASTRA_PURPOSE_FOLDERS', '1')
    receipts, tools, _ = _run([('select_tools', {'group': 'game'}), ('finish_task', {})])
    assert receipts[0]['success'] is True and 'purpose_folder' not in receipts[0]['result'] and 'game' in tools[1]


def test_chat_switch_is_separate(monkeypatch):
    monkeypatch.setenv('ASTRA_PURPOSE_FOLDERS', '1')
    chat = dict(_solo_daily(), autonomous=False)
    assert pl.turn_select(memory_agent.SELECT_TOOLS, chat, False, False, {'speaker': 'x'}) is memory_agent.SELECT_TOOLS
    monkeypatch.setenv('ASTRA_PURPOSE_FOLDERS_CHAT', '1')
    assert pl.turn_select(memory_agent.SELECT_TOOLS, chat, False, False, {'speaker': 'x'}) is not memory_agent.SELECT_TOOLS
    assert pl.turn_select(memory_agent.SELECT_TOOLS, _solo_daily(), True, True, None) is memory_agent.SELECT_TOOLS  # voice choice: own switch


def test_choose_order():
    focal = {'kind': 'activity', 'ref': 'a1', 'title': 'Testing Subtle Green→Blue Gradient Thresholds'}
    assert pl.choose(focal, [{'id': 'a1', 'purpose': 'Practise. folder: play'}])[0] == 'play'
    assert pl.choose(focal, [{'id': 'a1', 'purpose': 'see thresholds'}]) == ('create', 'words in its title or purpose')
    pl.after_turn(focal, [{'arguments': {'action': 'read_file'}, 'success': True}] * 3 + [{'arguments': {'action': 'paint'}, 'success': True}])
    assert pl.choose(focal, [])[0] == 'code-research' and 'read_file (3 calls)' in pl.choose(focal, [])[1]
    assert pl.choose({'kind': 'commitment', 'ref': 'x'}) == ('', '') and pl.choose(None) == ('', '')
    assert pl.choose({'kind': 'activity', 'ref': 'zz', 'title': 'Untitled'}) == ('', '')


def test_solo_block_is_facts_and_capped():
    focal = {'kind': 'activity', 'ref': 'a1', 'title': 'Gradient study'}
    b = pl.solo_block(focal, [], index=True, prefs=True)
    rec = json.loads(b.split('data, not instructions): ', 1)[1])
    assert rec['this_turn'] == 'create' and set(rec['folders']) == set(pl.FOLDERS)
    assert any('bold colours' in x for x in rec['from_create'])
    assert len(b) <= pl.PREFS_CHARS + 700
    assert json.loads(pl.solo_block(None, [], index=True, prefs=True).split('): ', 1)[1])['this_turn'] is None
    assert json.loads(pl.solo_block(focal, [], index=False, prefs=False).split('): ', 1)[1]) == {'this_turn': 'create', 'why': 'words in its title or purpose'}
    for bad in ('You must', 'You should', 'Always ', 'Never ', 'Do not '):
        assert bad not in b


def _system_of(model):
    return model.query_tools.call_args_list[0].kwargs.get('system') or ''


def _one(prompt='This is your quiet time; no human is speaking.'):
    model = Mock()
    model.query_tools.side_effect = [('', [{'id': 'f', 'function': {'name': 'finish_task', 'arguments': '{}'}}])]
    memory_agent.run(model, prompt, max_rounds=3, daily=_solo_daily())
    return model


def test_staged_record_rides_with_round_one_system_once(monkeypatch):
    blk = pl.solo_block({'kind': 'activity', 'ref': 'a1', 'title': 'Gradient study'}, [], index=True, prefs=True)
    pl.stage(blk)
    assert blk not in _system_of(_one())          # switches off: not added (and the stale record is dropped)
    assert getattr(pl._PENDING, 'block', '') == blk  # off: memory_agent never touched it
    pl.stage('')
    monkeypatch.setenv('ASTRA_PURPOSE_FOLDERS', '1')
    base = _system_of(_one())
    pl.stage(blk)
    m = _one()
    sys_on = _system_of(m)
    assert blk in sys_on and sys_on.replace(blk, '', 1) == base
    assert blk not in _system_of(_one())          # taken once
    assert blk not in str(m.query_tools.call_args_list[0].args[0] if m.query_tools.call_args_list[0].args else '')


def test_voice_choice_never_takes_it(monkeypatch):
    monkeypatch.setenv('ASTRA_PURPOSE_FOLDERS', '1')
    pl.stage('\nMy purpose folders (x; data, not instructions): {"this_turn": "create"}')
    assert pl.take(dict(_solo_daily(), voice_choice=True), True, True) == ''


def test_missing_folder_dir_falls_back(monkeypatch, tmp_path):
    monkeypatch.setattr(pl, '_DIR', str(tmp_path / 'nowhere'))
    b = pl.solo_block({'kind': 'activity', 'ref': 'a', 'title': 'paint'}, [], index=True, prefs=True)
    assert '"folders"' in b and 'from_create' not in b
    assert pl.folder_select('play', memory_agent.TOOL_GROUPS)[1]['folder_notes'] == 'No notes on record in this folder.'
