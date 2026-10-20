"""Solo tool fixes (Wren, 20 Oct 2026). Replays the real failing calls of today's 12:29, 13:01 and 13:33 solo turns
(Test/fixtures/solo_tool_fixes_20261020.json, read from turn_journal) with each switch off and on.
Real activities + daily_tools + memory_agent, isolated activity store, model mocked."""
import copy
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

import activities
import daily_tools
import memory_agent
import solo_tool_fixes as stf

FX = json.loads((Path(__file__).parent / 'fixtures' / 'solo_tool_fixes_20261020.json').read_text(encoding='utf-8'))
T1229, T1301, T1333 = ('b10b9f16-9729-4855-aca5-93bc9fde6490', '8107f908-6224-4083-a769-3de04285a419',
                       '9062a0f8-92f3-4b52-961d-a839e6442b5c')
OUTCOME = ('**Observation**: The smallest detectable shift in the gradient occurs between **50% and 60%**'
           '\u2014where the hue transitions from teal-green to a deeper blue. This aligns with the midpoint of the canvas.')


def raw_args(turn, n):
    r = FX[turn]['receipts'][n]
    return r['call']['arguments'] if 'call' in r else json.dumps(r['tool_arguments'], ensure_ascii=False)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    for s in stf.SWITCHES:
        monkeypatch.delenv(s, raising=False)
    monkeypatch.setenv('ASTRA_ACTIVITY_CHECK', '1')   # live value
    monkeypatch.delenv('ASTRA_ACTIVITY_VERIFY', raising=False)
    stf._UNREADABLE.clear()


def at_revision(rev, notebook='Step 1: Open a canvas.'):
    item = activities.create('Testing Subtle Green\u2192Blue Gradient Thresholds', 'Draw a 10-step gradient',
                             notebook=notebook, next_step='Label each segment')
    while item['revision'] < rev:
        item = activities.change(item['id'], item['revision'], 'save', notebook=notebook + ' r' + str(item['revision']))
    return item


def replay(turn, n, item, **override):
    args = json.loads(raw_args(turn, n))
    args.update(identity=item['id'], **override)
    return args


# ---------------------------------------------------------------- ASTRA_FINISH_FIELDS
def test_1229_finish_without_outcome_off_is_todays_message():
    item = at_revision(5)
    with pytest.raises(ValueError, match=r'^Outcome must be text of 1 to 2000 characters\.$'):
        daily_tools.execute('update_activity', replay(T1229, 1, item), autonomous=True)


def test_1229_finish_without_outcome_on_names_fields(monkeypatch):
    monkeypatch.setenv('ASTRA_FINISH_FIELDS', '1')
    item = at_revision(5)
    with pytest.raises(ValueError) as e:
        daily_tools.execute('update_activity', replay(T1229, 1, item), autonomous=True)
    msg = str(e.value)
    assert 'outcome was not given' in msg and 'evidence (' in msg and 'verdict "pass"' in msg
    assert 'Nothing was saved' in msg and 'revision 5' in msg
    assert activities.get(item['id'])['revision'] == 5 and activities.get(item['id'])['state'] == 'active'
    print('\n12:29 receipt 1 ON ->', msg)


def test_1229_pass_without_evidence_on_lists_both_gaps(monkeypatch):
    monkeypatch.setenv('ASTRA_FINISH_FIELDS', '1')
    item = at_revision(5)
    with pytest.raises(ValueError) as e:
        daily_tools.execute('update_activity', replay(T1229, 3, item), autonomous=True)
    assert 'outcome was not given' in str(e.value) and 'verdict pass came without evidence' in str(e.value)


def test_finish_with_outcome_still_works_on(monkeypatch):
    monkeypatch.setenv('ASTRA_FINISH_FIELDS', '1')
    item = at_revision(5)
    done = daily_tools.execute('update_activity', replay(T1229, 1, item, outcome=OUTCOME), autonomous=True)
    assert done['state'] == 'completed' and done['outcome'] == OUTCOME.strip()


def test_no_auto_fill_from_evidence(monkeypatch):
    monkeypatch.setenv('ASTRA_FINISH_FIELDS', '1')
    item = at_revision(5)
    with pytest.raises(ValueError):
        daily_tools.execute('update_activity', replay(T1229, 1, item), autonomous=True)
    assert activities.get(item['id'])['outcome'] == ''


def test_too_long_outcome_states_length(monkeypatch):
    monkeypatch.setenv('ASTRA_FINISH_FIELDS', '1')
    item = at_revision(5)
    with pytest.raises(ValueError, match='outcome was 2500 characters; the limit is 2000'):
        daily_tools.execute('update_activity', replay(T1229, 1, item, outcome='x' * 2500), autonomous=True)


def test_schema_lists_finish_fields():
    schema = stf.finish_schema(copy.deepcopy(daily_tools.SCHEMA))
    ua = next(t['function'] for t in schema if t['function']['name'] == 'update_activity')
    assert 'Fields for action finish: identity, revision, outcome' in ua['description']
    assert 'required' in ua['parameters']['properties']['outcome']['description']
    assert stf.finish_schema(schema) == schema   # idempotent


# ---------------------------------------------------- ASTRA_COMPLETED_ACTIVITY_FACTS
def _finished_at_8():
    item = at_revision(7)
    return activities.change(item['id'], 7, 'finish', outcome=OUTCOME, verdict='unverified')


def test_1301_repeat_finish_off_is_stale_then_completed():
    item = _finished_at_8()
    assert item['revision'] == 8
    with pytest.raises(ValueError, match='revision 7 is stale; current_revision is 8'):
        daily_tools.execute('update_activity', replay(T1301, 3, item), autonomous=True)
    with pytest.raises(ValueError, match='Start a new activity'):
        daily_tools.execute('update_activity', replay(T1301, 4, item), autonomous=True)


def test_1301_repeat_finish_on_says_already_applied(monkeypatch):
    monkeypatch.setenv('ASTRA_COMPLETED_ACTIVITY_FACTS', '1')
    item = _finished_at_8()
    msgs = []
    for n in (3, 4, 6, 7):
        with pytest.raises(ValueError) as e:
            daily_tools.execute('update_activity', replay(T1301, n, item), autonomous=True)
        msgs.append(str(e.value))
        print(f'\n13:01 receipt {n} ON ->', msgs[-1])
    assert msgs[0].startswith('This finish was already applied: the activity was completed at ')
    assert '(revision 8, verdict unverified)' in msgs[0] and 'named revision 7' in msgs[0]
    for m in msgs[1:]:
        assert m.startswith('This activity was completed at ') and 'revision 8' in m
        assert 'stay readable' in m and 'Start a new activity' not in m
    assert activities.get(item['id'])['revision'] == 8


def test_stale_hint_on_ends_in_fact(monkeypatch):
    monkeypatch.setenv('ASTRA_COMPLETED_ACTIVITY_FACTS', '1')
    item = at_revision(3)
    with pytest.raises(ValueError) as e:
        activities.change(item['id'], 2, 'save', notebook='x')
    assert 'current_revision is 3' in str(e.value) and 'would apply' in str(e.value)
    assert 'To save, call' not in str(e.value)


def test_finish_success_note_on(monkeypatch):
    monkeypatch.setenv('ASTRA_COMPLETED_ACTIVITY_FACTS', '1')
    item = at_revision(7)
    done = daily_tools.execute('update_activity', replay(T1301, 2, item), autonomous=True)
    assert done['state'] == 'completed' and done['revision'] == 8
    assert 'finish_task ends this turn whenever I choose' in done['note']


# ------------------------------------------------------ ASTRA_TOOLCALL_PARSE_RECOVER
BROKEN = raw_args(T1333, 6)   # the real 13:33 paint stroke, cut off mid-string


def _daily():
    return {'schema': daily_tools.SCHEMA, 'execute': daily_tools.execute, 'autonomous': True, 'turn_id': 'stf-test'}


def _model(first):
    model = Mock()
    model.query_tools.side_effect = [first, ('', [{'id': 'f', 'function': {'name': 'finish_task', 'arguments': '{}'}}])]
    return model


def _replayed_args(history):
    return [c['function']['arguments'] for m in history if isinstance(m, dict) for c in (m.get('tool_calls') or [])]


def test_fixture_is_really_broken():
    with pytest.raises(json.JSONDecodeError, match='Unterminated string'):
        json.loads(BROKEN)


def test_1333_broken_call_off_replays_broken_args():
    model = _model(('', [{'id': 'p', 'function': {'name': 'paint', 'arguments': BROKEN}}]))
    memory_agent.run(model, 'quiet time', max_rounds=3, daily=_daily())
    second = model.query_tools.call_args_list[1].kwargs['history']
    assert BROKEN in _replayed_args(second)   # what llama-server then refuses with a 500


def test_1333_broken_call_on_not_run_and_replay_parses(monkeypatch):
    monkeypatch.setenv('ASTRA_TOOLCALL_PARSE_RECOVER', '1')
    model = _model(('', [{'id': 'p', 'function': {'name': 'paint', 'arguments': BROKEN}}]))
    _, receipts = memory_agent.run(model, 'quiet time', max_rounds=3, daily=_daily())
    r = next(x for x in receipts if x.get('unreadable_arguments'))
    print('\n13:33 receipt 6 ON ->', r['error'])
    assert r['error'].startswith("My last tool call couldn't be read: its arguments weren't valid JSON (missing closing quote")
    assert r['error'].endswith('Nothing was run.') and r['call']['arguments_characters'] == len(BROKEN)
    second = model.query_tools.call_args_list[1].kwargs
    for a in _replayed_args(second['history']):
        json.loads(a)
    assert second['max_tokens'] >= 1200
    assert any(x.get('arguments', {}).get('action') == 'finish_task' for x in receipts)


class Parse500(Exception):
    status_code = 500


ERR = Parse500("Error code: 500 - {'error': {'code': 500, 'message': 'Failed to parse tool call arguments as JSON: "
               "[json.exception.parse_error.101] parse error at line 1, column 273: syntax error while parsing value - "
               "invalid string: missing closing quote; last read: \\'\"720 360 720 400 #0\\'', 'type': 'server_error'}}")


def test_500_off_ends_turn():
    model = _model(ERR)
    _, receipts = memory_agent.run(model, 'quiet time', max_rounds=3, daily=_daily())
    assert model.query_tools.call_count == 1 and receipts[-1]['call']['name'] == 'model_generation'


def test_500_on_retries_once_and_continues(monkeypatch):
    monkeypatch.setenv('ASTRA_TOOLCALL_PARSE_RECOVER', '1')
    model = _model(ERR)
    _, receipts = memory_agent.run(model, 'quiet time', max_rounds=3, daily=_daily())
    assert model.query_tools.call_count == 2
    assert receipts[0]['parse_recovered_round'] == 1
    notes = [m['content'] for m in model.query_tools.call_args_list[1].kwargs['history'] if m.get('role') == 'user']
    assert any("My last tool call couldn't be read" in n and 'Nothing was run.' in n for n in notes)
    assert receipts[-1].get('arguments', {}).get('action') == 'finish_task'


def test_500_on_always_failing_is_bounded(monkeypatch):
    monkeypatch.setenv('ASTRA_TOOLCALL_PARSE_RECOVER', '1')
    model = Mock()
    model.query_tools.side_effect = ERR
    _, receipts = memory_agent.run(model, 'quiet time', max_rounds=8, daily=_daily())
    assert model.query_tools.call_count == 2   # one retry in round 1, the repeat in the same round ends as before
    assert len([r for r in receipts if r.get('parse_recovered_round') is not None]) == 1


def test_other_errors_not_recovered(monkeypatch):
    monkeypatch.setenv('ASTRA_TOOLCALL_PARSE_RECOVER', '1')
    model = _model(Parse500('Error code: 500 - context overflow'))
    memory_agent.run(model, 'quiet time', max_rounds=3, daily=_daily())
    assert model.query_tools.call_count == 1
