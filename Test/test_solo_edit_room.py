"""ASTRA_SOLO_EDIT_ROOM (Wren, 27 Oct 2026). Each change with the switch off (unset / '0' / other values:
today's behaviour, checked against what she saw in turn_journal) and on ('1'). Real code_tools / artificer /
memory_agent / daily_agenda / llm, model mocked; replays of the 26-27 Oct solo turns from
Test/fixtures/solo_edit_room_20261026.json."""
import io
import json
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import activities
import canvas_choice
import code_tools
import daily_agenda
import daily_tools
import discord_voice_choice as voice
import memory_agent
import solo_edit_room as room_mod
import solo_tool_fixes as stf
import replay_solo_edit_room as replay
from test_native_voice_choice_integration import room, decision_model  # noqa: F401
from test_voice_later_after_activity import owner_book, OWNER, plain  # noqa: F401
from test_voice_later_whole_activity import _later_with_work

SW = 'ASTRA_SOLO_EDIT_ROOM'
OFF = [None, '0', '', 'true', 'on', '2']
FX = replay.load()


def setsw(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(SW, raising=False)
    else:
        monkeypatch.setenv(SW, value)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.delenv(SW, raising=False)
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    stf._UNREADABLE.clear()
    room_mod.clear_finish()
    monkeypatch.setenv('ASTRA_SOLO_WEB_DAILY', '1000')
    monkeypatch.setitem(memory_agent._SOLO_WEB, 'used', 0)


def test_switch_only_1_turns_it_on(monkeypatch):
    for value in OFF:
        setsw(monkeypatch, value)
        assert room_mod.on() is False, value
    for value in ('1', ' 1 '):
        setsw(monkeypatch, value)
        assert room_mod.on() is True


# ------------------------------------------------------------------ 1. patch_file: whole small file, first difference
SMALL = 'import numpy as np\nsteps = 20\nfor i in range(steps):\n    print(i)\n'


def _art(tmp_path, text=SMALL, name='brush/scratch/t.py'):
    art = replay.artificer(tmp_path)
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding='utf-8')
    return art, name, p


@pytest.mark.parametrize('value', OFF)
def test_patch_miss_off_is_todays_message(tmp_path, monkeypatch, value):
    setsw(monkeypatch, value)
    art, name, p = _art(tmp_path)
    with pytest.raises(ValueError) as e:
        code_tools.patch_file(art, name, 'steps = 30\nfor i in range(steps):', 'steps = 40')
    msg = str(e.value)
    assert msg.startswith('ERROR: PATCH could not find') and '\nNearest text in brush/scratch/t.py (lines' in msg
    assert 'similarity' in msg and 'Copy old exactly from this text and retry. The file was not changed.' in msg
    assert 'The whole current text' not in msg and 'First difference' not in msg
    assert p.read_text() == SMALL


def test_patch_miss_on_shows_whole_small_file(tmp_path, monkeypatch):
    setsw(monkeypatch, '1')
    art, name, p = _art(tmp_path)
    with pytest.raises(ValueError) as e:
        code_tools.patch_file(art, name, 'steps = 30\nfor i in range(steps):', 'steps = 40')
    msg = str(e.value)
    assert msg.startswith('ERROR: PATCH could not find my search text in brush/scratch/t.py')
    assert 'EASIEST FIX' in msg and "File's actual head" in msg           # artificer's guidance kept in full
    assert 'First difference (spacing ignored, as patch_file ignores it): at line 1, character 9 of old, old has "30\\n"' in msg
    assert f'The whole current text of brush/scratch/t.py (4 lines), exactly as in the file:\n{SMALL}(end of brush/scratch/t.py)\n' in msg
    assert msg.endswith('To change it: copy old exactly from this text; or set old to ALL and new to the whole new file; '
                        'or write_file brush/scratch/t.py with the whole file. The file was not changed.')
    assert 'similarity' not in msg
    assert p.read_text() == SMALL
    # the three ways it names all work
    code_tools.patch_file(art, name, 'steps = 20\nfor i in range(steps):', 'steps = 40\nfor i in range(steps):')
    assert 'steps = 40' in p.read_text()
    code_tools.patch_file(art, name, 'ALL', SMALL.replace('20', '50'))
    assert p.read_text().startswith('import numpy as np\nsteps = 50')
    code_tools.write_file(art, name, SMALL)
    assert p.read_text().rstrip('\n') == SMALL.rstrip('\n')


def test_patch_miss_on_large_file_keeps_window_without_score(tmp_path, monkeypatch):
    setsw(monkeypatch, '1')
    text = ''.join(f'value_{i} = {i}\n' for i in range(80))
    art, name, p = _art(tmp_path, text)
    with pytest.raises(ValueError) as e:
        code_tools.patch_file(art, name, 'value_40 = 41\nvalue_41 = 41', 'x = 1')
    msg = str(e.value)
    assert 'The whole current text' not in msg and 'Nearest text in brush/scratch/t.py (lines' in msg
    assert 'similarity' not in msg and 'First difference' in msg
    assert p.read_text() == text


def test_patch_noop_and_success_paths_unchanged(tmp_path, monkeypatch):
    results = {}
    for value in (None, '1'):
        setsw(monkeypatch, value)
        art, name, p = _art(tmp_path)
        with pytest.raises(ValueError) as e:
            code_tools.patch_file(art, name, 'steps = 20', 'steps = 20')
        results[value] = [str(e.value)]
        results[value].append(code_tools.patch_file(art, name, 'steps = 20', 'steps = 21'))
        results[value].append(p.read_text())
    assert 'no-op' in results[None][0] and results[None] == results['1']


def test_first_difference():
    content = 'a = 1\nb = 2\nc = 3\n'
    assert room_mod.first_difference('a = 1\nb = 2', content) is None
    d = room_mod.first_difference('a = 1\nb = 9', content)
    assert (d['old_line'], d['old_char'], d['old_has'], d['file_line'], d['file_char']) == (2, 5, '9', 2, 5)
    assert d['file_has'].startswith('2')
    d = room_mod.first_difference('a  =  1\n    b = 9', content)        # spacing does not count
    assert d['old_line'] == 2 and d['old_has'] == '9'
    d = room_mod.first_difference('zzz', content)
    assert d['matched_chars'] == 0 and 'is not anywhere in the file' in room_mod.difference_line(d)
    d = room_mod.first_difference('c = 3)', content)
    assert d['old_has'] == ')' and d['file_has'] == '\n'


@pytest.mark.parametrize('value', OFF)
def test_schema_off_is_identical(monkeypatch, value):
    setsw(monkeypatch, value)
    daily = {'schema': [{'type': 'function', 'function': {'name': 'x', 'description': 'd', 'parameters': {}}}]}
    out = code_tools.extend_daily(daily)
    assert out['schema'][1:] == code_tools.CODE_SCHEMAS and out['schema'][1:][0] is code_tools.CODE_SCHEMAS[0]


def test_schema_on_adds_one_line(monkeypatch):
    setsw(monkeypatch, '1')
    before = [s['function']['description'] for s in code_tools.CODE_SCHEMAS]
    out = code_tools.extend_daily({'schema': []})['schema']
    for s, d in zip(out, before):
        if s['function']['name'] == 'patch_file':
            assert s['function']['description'] == d + room_mod.PATCH_SCHEMA_LINE
        else:
            assert s['function']['description'] == d
    assert [s['function']['description'] for s in code_tools.CODE_SCHEMAS] == before   # not mutated


# ------------------------------------------------------------------ 1. replays: 10:04, 12:07, 22:48, 23:49
@pytest.mark.parametrize('prefix', replay.EDIT_TURNS)
def test_replay_off_matches_what_she_saw_and_on_shows_whole_file(prefix):
    rows = replay.replay_turn(prefix, FX)
    failures = [r for r in rows if not r['journal_success']]
    assert failures
    for r in rows:
        if r['journal_success']:
            assert r['off_ok'] and r['on_ok'], r['index']               # her successful edits still succeed
            continue
        assert not r['off_ok'] and not r['on_ok'], r['index']           # no failed edit is made to succeed
        if 'could not find my search text' in r['journal_error']:
            assert r['off'] == r['journal_error'], r['index']           # replay is faithful at 0
            assert 'The whole current text of' in r['on'] and 'similarity' not in r['on']
            assert 'First difference' in r['on'] and r['on'].startswith(r['journal_error'].split('\n')[0])
        elif 'does not exist' in r['journal_error']:
            assert r['on'] == r['off']                                  # missing-file message unchanged
    print(f'\n{prefix}: {len(failures)} failed edit call(s) replayed')


def test_replay_1004_receipt_23_names_the_closing_paren():
    row = next(r for r in replay.replay_turn('7af99b22', FX) if r['index'] == 23)
    assert 'similarity 1.0' in row['off']
    assert 'old has ")"; the file at line 22, character 60 has "\\n"' in row['on']


def test_replay_2349_cleanup_fractals():
    row = next(r for r in replay.replay_turn('703a0295', FX) if r['index'] == 16)
    assert row['off'] == row['journal_error']
    assert 'The whole current text of workspace/cleanup_fractals.py (17 lines)' in row['on']


# ------------------------------------------------------------------ 2 + 4 + 5. memory_agent
def _daily(**extra):
    d = {'schema': daily_tools.SCHEMA, 'execute': daily_tools.execute, 'autonomous': True, 'turn_id': 'ser-test'}
    d.update(extra)
    return d


def _finish():
    return ('', [{'id': 'f', 'function': {'name': 'finish_task', 'arguments': '{}'}}])


@pytest.mark.parametrize('value,budget', [(None, 600), ('0', 600), ('1', 2048)])
def test_solo_round_ceiling(monkeypatch, value, budget):
    setsw(monkeypatch, value)
    model = Mock()
    model.query_tools.side_effect = [_finish()]
    memory_agent.run(model, 'quiet time', max_rounds=3, daily=_daily())
    assert model.query_tools.call_args_list[0].kwargs['max_tokens'] == budget


def test_round_ceiling_not_raised_for_non_autonomous_daily(monkeypatch):
    for value in (None, '1'):
        setsw(monkeypatch, value)
        model = Mock()
        model.query_tools.side_effect = [('fine', [])]
        memory_agent.run(model, 'hello', max_rounds=1, daily=_daily(autonomous=False))
        assert model.query_tools.call_args_list[0].kwargs['max_tokens'] == 600


def _statements(prefix):
    return [s if isinstance(s, str) else s.get('text', '') for s in replay.turn(prefix, FX)['model_statements']]


@pytest.mark.parametrize('prefix', ['2207fa1c', '703a0295'])
@pytest.mark.parametrize('value', [None, '0'])
def test_prose_ending_off_is_solo_decision(monkeypatch, prefix, value):
    setsw(monkeypatch, value)
    said = _statements(prefix)
    model = Mock()
    model.query_tools.side_effect = [(said[0], []), (said[-1], [])]
    ended = []
    answer, receipts = memory_agent.run(model, 'quiet time', max_rounds=None,
                                        daily=_daily(on_own_ending=lambda: ended.append(1)))
    assert receipts[-1]['call']['name'] == 'solo_decision' and receipts[-1]['success'] is False
    assert receipts[-1]['error'] == replay.turn(prefix, FX)['receipts'][-1]['error']
    second = model.query_tools.call_args_list[1].kwargs['history']
    users = [m['content'] for m in second if m.get('role') == 'user']
    assert any(u.startswith('Internal decision protocol: no stop decision was submitted.') for u in users)
    assert room_mod.PROSE_NOTE not in users and ended == []


@pytest.mark.parametrize('prefix', ['2207fa1c', '703a0295'])
def test_prose_ending_on_is_her_ending(monkeypatch, prefix):
    setsw(monkeypatch, '1')
    said = _statements(prefix)
    model = Mock()
    model.query_tools.side_effect = [(said[0], []), (said[-1], [])]
    ended = []
    answer, receipts = memory_agent.run(model, 'quiet time', max_rounds=None,
                                        daily=_daily(on_own_ending=lambda: ended.append(1)))
    assert receipts == [] and answer == said[-1] and ended == [1]
    second = model.query_tools.call_args_list[1].kwargs['history']
    users = [m['content'] for m in second if m.get('role') == 'user']
    assert room_mod.PROSE_NOTE in users
    assert not any('Internal decision protocol' in u for u in users)
    assert any(m.get('role') == 'assistant' and m.get('content') == said[0] for m in second)
    print(f'\n{prefix} after first prose, ON she sees: {room_mod.PROSE_NOTE}')


def test_prose_then_action_on_goes_on(monkeypatch):
    """What she did on 22:18 and 23:49: after the first prose reply she went on with tool calls."""
    setsw(monkeypatch, '1')
    model = Mock()
    model.query_tools.side_effect = [(_statements('703a0295')[0], []), _finish()]
    ended = []
    _, receipts = memory_agent.run(model, 'quiet time', max_rounds=None, daily=_daily(on_own_ending=lambda: ended.append(1)))
    assert [r['arguments']['action'] for r in receipts] == ['finish_task'] and ended == []


def test_prose_ending_chat_unchanged(monkeypatch):
    for value in (None, '1'):
        setsw(monkeypatch, value)
        model = Mock()
        model.query_tools.side_effect = [('Hello Jasper.', [])]
        answer, receipts = memory_agent.run(model, 'hello', max_rounds=2, daily=_daily(autonomous=False))
        assert model.query_tools.call_count == 1


# ---- 5. repeat lookups: the 01:35 sequence
WEB = [{'type': 'function', 'function': {'name': n, 'description': n, 'parameters': {'type': 'object', 'properties': {}}}}
       for n in ('read_url', 'web_search')]


def _web_daily(log, **extra):
    def execute(action, args, **kw):
        if action in ('read_url', 'web_search'):
            log.append((action, dict(args)))
            return {'status': 'read', 'text': f'page {len(log)}', 'final_url': args.get('url', '')}
        return daily_tools.execute(action, args, **kw)
    return _daily(schema=daily_tools.SCHEMA + WEB, execute=execute, **extra)


def _lookup_calls():
    """The 01:35 turn's lookups in order (0, 5 repeat, 6-10), then a second exact repeat of receipt 0 (the
    journal does not keep which lookup the 11th call repeated; receipt 0's is used), then finish_task."""
    t = replay.turn('fcf62603', FX)
    out = []
    for i in (0, 5, 6, 7, 8, 9, 10, 0):
        r = t['receipts'][i]
        name = replay.name_of(r)
        out.append(('', [{'id': f'c{len(out)}', 'function': {'name': name, 'arguments': json.dumps(replay.args_of(r))}}]))
    return out + [_finish()]


@pytest.mark.parametrize('value', [None, '0'])
def test_0135_lookups_off_end_the_turn_through_reply(monkeypatch, value):
    setsw(monkeypatch, value)
    replied = []
    monkeypatch.setattr(memory_agent, 'reply', lambda *a, **k: replied.append(1) or 'canned web answer')
    model = Mock()
    model.query_tools.side_effect = _lookup_calls()
    log = []
    answer, receipts = memory_agent.run(model, 'quiet time', max_rounds=None, daily=_web_daily(log))
    assert receipts[-1]['call'] == {'name': 'lookup_loop'} and receipts[-1]['success'] is False
    assert receipts[-1]['error'] == 'Repeated lookups stopped; no new evidence.'
    assert replied == [1] and answer == 'canned web answer'
    assert receipts[1]['error'] == replay.turn('fcf62603', FX)['receipts'][5]['error']


def test_0135_lookups_on_refuse_the_repeat_and_go_on(monkeypatch):
    setsw(monkeypatch, '1')
    replied = []
    monkeypatch.setattr(memory_agent, 'reply', lambda *a, **k: replied.append(1) or 'canned web answer')
    model = Mock()
    model.query_tools.side_effect = _lookup_calls()
    log = []
    answer, receipts = memory_agent.run(model, 'quiet time', max_rounds=None, daily=_web_daily(log))
    names = [replay.name_of(r) for r in receipts]
    assert 'lookup_loop' not in names and replied == [] and answer != 'canned web answer'
    refused = [i for i, r in enumerate(receipts) if r.get('error') == room_mod.LOOKUP_REPEAT]
    assert refused == [1, 7]
    assert names[-1] == 'finish_task' and receipts[-1]['success']
    assert len(log) == 6                                        # the two repeats fetched nothing


def test_lookup_repeat_after_new_work_runs(monkeypatch):
    setsw(monkeypatch, '1')
    model = Mock()
    url = json.dumps({'url': 'https://example.org/a'})
    model.query_tools.side_effect = [
        ('', [{'id': 'a', 'function': {'name': 'read_url', 'arguments': url}}]),
        ('', [{'id': 'b', 'function': {'name': 'list_activities', 'arguments': '{}'}}]),
        ('', [{'id': 'c', 'function': {'name': 'read_url', 'arguments': url}}]),
        ('', [{'id': 'd', 'function': {'name': 'read_url', 'arguments': url}}]),
        _finish()]
    log = []
    _, receipts = memory_agent.run(model, 'quiet time', max_rounds=None, daily=_web_daily(log))
    assert [r.get('success') for r in receipts] == [True, True, True, False, True]
    assert receipts[3]['error'] == room_mod.LOOKUP_REPEAT and len(log) == 2


def test_lookup_chat_turn_unchanged_on(monkeypatch):
    setsw(monkeypatch, '1')
    replied = []
    monkeypatch.setattr(memory_agent, 'reply', lambda *a, **k: replied.append(1) or 'canned')
    model = Mock()
    url = json.dumps({'url': 'https://example.org/a'})
    model.query_tools.side_effect = [('', [{'id': f'c{i}', 'function': {'name': 'read_url', 'arguments': url}}])
                                     for i in range(3)] + [('done', [])]
    _, receipts = memory_agent.run(model, 'what is on example.org', max_rounds=6,
                                   daily=_web_daily([], autonomous=False))
    assert replay.name_of(receipts[-1]) == 'lookup_loop' and replied == [1]


# ------------------------------------------------------------------ 3. finish_reason
BROKEN_TAIL = 'ear gradient fill\\n    for x in range(wid'


def _cut_call():
    raw = '{"path": "brush/scratch/Gradient_Test_20_Segments.py", "old": "ALL", "new": "' + 'x' * 1700 + BROKEN_TAIL
    return {'id': 'u', 'function': {'name': 'patch_file', 'arguments': raw}}, raw


def _cut_model(reason):
    call, raw = _cut_call()
    model = Mock()

    def side(*a, **k):
        if model.query_tools.call_count == 1:
            room_mod.note_finish(reason, k['max_tokens'])
            return '', [call]
        return _finish()
    model.query_tools.side_effect = side
    return model, raw


@pytest.mark.parametrize('value', [None, '0'])
def test_cut_off_call_off_says_invalid_json(monkeypatch, value):
    setsw(monkeypatch, value)
    monkeypatch.setenv('ASTRA_TOOLCALL_PARSE_RECOVER', '1')
    model, raw = _cut_model('length')
    _, receipts = memory_agent.run(model, 'quiet time', max_rounds=None, daily=code_tools.extend_daily(_daily()))
    assert receipts[0]['error'].startswith("My last tool call couldn't be read: its arguments weren't valid JSON")
    assert 'finish_reason' not in receipts[0]


def test_cut_off_call_on_says_output_limit(monkeypatch):
    setsw(monkeypatch, '1')
    monkeypatch.setenv('ASTRA_TOOLCALL_PARSE_RECOVER', '1')
    model, raw = _cut_model('length')
    _, receipts = memory_agent.run(model, 'quiet time', max_rounds=None, daily=code_tools.extend_daily(_daily()))
    r = receipts[0]
    assert r['finish_reason'] == 'length' and r['unreadable_arguments'] and r['success'] is False
    assert r['error'] == (f'The last tool call reached the 2048-token output limit mid-call, so its arguments were cut '
                          f'off after {len(raw)} characters, ending "{raw[-40:]}". Nothing was run.')
    assert 'JSON' not in r['error']
    print('\nON cut-off call:', r['error'])


def test_unreadable_not_cut_off_on_keeps_json_message(monkeypatch):
    setsw(monkeypatch, '1')
    monkeypatch.setenv('ASTRA_TOOLCALL_PARSE_RECOVER', '1')
    model, raw = _cut_model('stop')
    _, receipts = memory_agent.run(model, 'quiet time', max_rounds=None, daily=code_tools.extend_daily(_daily()))
    assert receipts[0]['error'].startswith("My last tool call couldn't be read: its arguments weren't valid JSON")


def _resp(reason):
    return SimpleNamespace(choices=[SimpleNamespace(finish_reason=reason, message=SimpleNamespace(
        content='', tool_calls=[{'id': 'x', 'type': 'function', 'function': {'name': 'finish_task', 'arguments': '{}'}}]))])


@pytest.mark.parametrize('value,expect', [(None, (None, None)), ('1', ('length', None))])
def test_llm_query_tools_passes_finish_reason(monkeypatch, value, expect):
    import llm as llm_mod
    setsw(monkeypatch, value)
    monkeypatch.setattr(llm_mod, 'local_only', lambda: False)
    monkeypatch.delenv('ASTRA_CHAT_PRIORITY', raising=False)
    client = llm_mod.LLMClient()
    client._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: _resp('length'))))
    monkeypatch.setattr(llm_mod.LLMClient, '_create_on', staticmethod(lambda c, kw: c.chat.completions.create(**kw)))
    room_mod.clear_finish()
    content, calls = client.query_tools('quiet time', system='s', tools=[], max_tokens=700)
    assert calls and calls[0]['function']['name'] == 'finish_task'
    reason, limit = room_mod.last_finish()
    assert reason == expect[0]
    if value == '1':
        assert isinstance(limit, int) and 0 < limit <= 700


# ------------------------------------------------------------------ 4. end_reason consumers
@pytest.fixture
def canvas(monkeypatch):
    logged = []
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_OFFER_ON_COMPLETE', '1')
    monkeypatch.setattr(canvas_choice, '_log', logged.append)
    monkeypatch.setattr(canvas_choice, '_offered', {'carried': False, 'pending_at': 0.0})

    def end(reason):
        canvas_choice._offered.update(carried=False, pending_at=time.time())
        logged.clear()
        canvas_choice.turn_ended(reason)
        return dict(canvas_choice._offered), list(logged)
    return end


@pytest.mark.parametrize('value', [None, '0', '1'])
def test_canvas_known_ends_unchanged(canvas, monkeypatch, value):
    setsw(monkeypatch, value)
    for reason in ('native_stop', 'rest_chosen', 'voice_choice_recorded', 'incomplete', 'opportunity_withdrawn', None):
        state, _ = canvas(reason)
        assert state['carried'] is (reason in canvas_choice.COMPLETE_ENDS), reason


def test_canvas_own_ending_completes_on(canvas, monkeypatch):
    setsw(monkeypatch, '1')
    state, logged = canvas('own_ending')
    assert state['carried'] is True
    assert logged == ['[CANVAS_CHOICE] carried-over offer used: the turn that showed it completed (own_ending)']


def test_canvas_own_ending_off_as_any_unknown_end(canvas, monkeypatch):
    setsw(monkeypatch, '0')
    state, logged = canvas('own_ending')
    assert state['carried'] is False and 'did not complete' in logged[0]


def test_voice_own_ending_ends_wait_on(room, owner_book, monkeypatch, plain):
    setsw(monkeypatch, '1')
    _later_with_work(room, monkeypatch)
    assert voice.later_wait() is not None
    daily_agenda._busy_later(None, [], 'own_ending', time.time(), 'x')
    assert voice.later_wait() is None


@pytest.mark.parametrize('value', [None, '1'])
def test_voice_incomplete_still_waits(room, owner_book, monkeypatch, plain, value):
    setsw(monkeypatch, value)
    _later_with_work(room, monkeypatch)
    daily_agenda._busy_later(None, [], 'incomplete', time.time(), 'x')
    assert voice.later_wait() is not None


def test_voice_own_ending_off_still_waits(room, owner_book, monkeypatch, plain):
    setsw(monkeypatch, '0')
    _later_with_work(room, monkeypatch)
    daily_agenda._busy_later(None, [], 'own_ending', time.time(), 'x')
    assert voice.later_wait() is not None


# ------------------------------------------------------------------ 6. SVG
SVG = (b'<?xml version="1.0" encoding="utf-8"?>\n<!-- Generator: Adobe Illustrator -->\n'
       b'<svg version="1.1" xmlns="http://www.w3.org/2000/svg" width="24" height="24"><circle r="4"/></svg>')
SUNRISE = 'https://cdn.worldweatheronline.com/staticv150817/assets-202110/img/sun-rise.svg'


def _inspect(monkeypatch, raw):
    import url_tools
    monkeypatch.setattr(url_tools, 'image_bytes', lambda url: {'bytes': raw, 'final_url': url})
    brain = SimpleNamespace(llm=Mock())
    brain.llm.vision.return_value = 'A red square.'
    return daily_tools.execute('inspect_url_image', {'url': SUNRISE, 'question': 'Is this a symbol?'}, brain=brain)


@pytest.mark.parametrize('value', [None, '0'])
def test_svg_off_is_pillow_error(monkeypatch, value):
    setsw(monkeypatch, value)
    with pytest.raises(Exception) as e:
        _inspect(monkeypatch, SVG)
    assert 'cannot identify image file' in str(e.value)
    assert replay.turn('fcf62603', FX)['receipts'][2]['error'].startswith('cannot identify image file')


def test_svg_on_says_not_supported(monkeypatch):
    setsw(monkeypatch, '1')
    with pytest.raises(ValueError) as e:
        _inspect(monkeypatch, SVG)
    assert str(e.value) == room_mod.SVG_MESSAGE


def test_png_unchanged_on(monkeypatch):
    from PIL import Image
    setsw(monkeypatch, '1')
    buf = io.BytesIO()
    Image.new('RGB', (8, 8), 'red').save(buf, format='PNG')
    assert _inspect(monkeypatch, buf.getvalue())['description'] == 'A red square.'
    assert not room_mod.is_svg(buf.getvalue()) and room_mod.is_svg(SVG) and room_mod.is_svg(b'<svg></svg>')


# ------------------------------------------------------------------ 4. end to end: activity_review -> daily_agenda
@pytest.fixture
def journal(tmp_path, monkeypatch):
    import turn_journal, waking_mind
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(waking_mind, 'is_asleep', lambda: False)
    for name in ('ASTRA_CHAT_PRIORITY', 'ASTRA_SOLO_YIELD', 'ASTRA_DREAM_YIELD'):
        monkeypatch.delenv(name, raising=False)


def _prose_client(monkeypatch, prompts):
    import llm as llm_mod
    monkeypatch.setattr(llm_mod, 'local_only', lambda: False)
    client = llm_mod.LLMClient()
    said = _statements('2207fa1c')

    def create_on(c, kw):
        prompts.append(kw.get('messages') or [])
        return SimpleNamespace(choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(
            content=said[len(prompts) % 2], tool_calls=[]))])
    monkeypatch.setattr(llm_mod.LLMClient, '_create_on', staticmethod(create_on))
    return client


def _two_turns(monkeypatch):
    import activity_review, solo_facts, threading
    monkeypatch.setattr(solo_facts, 'enabled', lambda: False)     # the old 'ended incomplete' block shows
    prompts = []
    brain = SimpleNamespace(llm=_prose_client(monkeypatch, prompts))
    item = activities.create('Colour loop', 'Explore')
    activities.change(item['id'], 1, 'save', next_step='Log approach 11')
    lock = threading.Lock()
    first = activity_review.run(lock=lock, available=lambda: True, brain=brain)
    with activities.database() as db:
        db.execute("UPDATE agenda SET next_at=0 WHERE name='daily'")
    n = len(prompts)
    second = activity_review.run(lock=lock, available=lambda: True, brain=brain)
    later = json.dumps(prompts[n:], ensure_ascii=False)
    return first, second, later


@pytest.mark.parametrize('value', [None, '0'])
def test_e2e_prose_turn_off_ends_incomplete(journal, monkeypatch, value):
    import turn_journal
    setsw(monkeypatch, value)
    first, second, later = _two_turns(monkeypatch)
    assert first is not None and first['end_reason'] == 'incomplete'
    rec = [r for r in turn_journal.recent(5) if r['id'] == first['id']][0]
    assert [(r.get('call') or {}).get('name') for r in rec['receipts']] == ['solo_decision']
    assert second is not None and 'The last quiet opportunity ended incomplete' in later


def test_e2e_prose_turn_on_is_own_ending(journal, monkeypatch):
    import turn_journal
    setsw(monkeypatch, '1')
    first, second, later = _two_turns(monkeypatch)
    assert first is not None and first['end_reason'] == 'own_ending' and first['failed'] == 0
    rec = [r for r in turn_journal.recent(5) if r['id'] == first['id']][0]
    assert rec['receipts'] == [] and rec['end_reason'] == 'own_ending'
    assert second is not None and len(later) > 1000
    assert 'ended incomplete' not in later and 'solo_decision' not in later


# ------------------------------------------------------------------ 4. stand-ins are not her ending; the five
# existing tests that pin the old solo_decision receipt, re-checked at 1 for everything else they guard
@pytest.mark.parametrize('stand_in', ['', '   ', '[CACHED \u2014 offline] I will join.', 'Cognitive error: unavailable',
                                      'I lost that thought. Say it again?'])
def test_stand_in_or_empty_keeps_todays_path_on(monkeypatch, stand_in):
    setsw(monkeypatch, '1')
    model = Mock()
    model.query_tools.side_effect = [(stand_in, []), (stand_in, [])]
    ended = []
    _, receipts = memory_agent.run(model, 'quiet time', max_rounds=None, daily=_daily(on_own_ending=lambda: ended.append(1)))
    assert receipts[-1]['call']['name'] == 'solo_decision' and ended == []
    users = [m['content'] for m in model.query_tools.call_args_list[1].kwargs['history'] if m.get('role') == 'user']
    assert any(u.startswith('Internal decision protocol') for u in users)


def test_her_reply_then_stand_in_is_not_her_ending(monkeypatch):
    setsw(monkeypatch, '1')
    model = Mock()
    model.query_tools.side_effect = [('I will leave it there.', []), ('I lost that thought. Say it again?', [])]
    ended = []
    _, receipts = memory_agent.run(model, 'quiet time', max_rounds=None, daily=_daily(on_own_ending=lambda: ended.append(1)))
    assert receipts[-1]['call']['name'] == 'solo_decision' and ended == []


def test_on_proposal_is_not_executed(journal, monkeypatch):
    """test_daily_agenda::test_proposal_is_not_executed_or_counted_as_decision at 1."""
    import turn_journal
    setsw(monkeypatch, '1')
    item = activities.create('Notebook', 'Explore', next_step='Inspect later')
    brain = Mock()
    brain.llm.query_tools.return_value = ('Would you like me to pause?', [])
    out = daily_agenda.step(brain, now=1000)
    saved = turn_journal.recent()[0]
    assert brain.llm.query_tools.call_count == 2 and len(saved['model_statements']) == 2
    assert saved['receipts'] == [] and saved['end_reason'] == 'own_ending' and out['end_reason'] == 'own_ending'
    assert activities.get(item['id'])['state'] == 'active' and activities.get(item['id'])['revision'] == 1
    brain.llm.query.assert_not_called()


def test_on_her_reply_without_a_tool_still_ends_the_turn(monkeypatch):
    """test_solo_own_end::test_her_reply_without_a_tool_still_ends_the_turn at 1."""
    setsw(monkeypatch, '1')
    model = Mock()
    model.query_tools.side_effect = [('I will leave it there.', []), ('Still leaving it.', [])]
    answer, receipts = memory_agent.run(model, 'Choose.', max_rounds=None, daily=_daily())
    assert model.query_tools.call_count == 2 and receipts == [] and answer == 'Still leaving it.'
