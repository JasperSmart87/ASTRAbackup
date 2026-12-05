"""Build 162 (Wren for Jasper, 29 Nov 2026): the body.series crash and its seven identical retries, the hand-take
'failed' verdict, and button holds ("hold l1") routed as pad inputs. Each change off (today's behaviour) and on."""
import json, os, shutil, sys
from unittest.mock import Mock

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Other staged tests insert their own tree at sys.path[0] while the suite is collected. These tests are about this
# tree's files, so they take this tree first and drop any same-named module already loaded from another one.
if ROOT in sys.path:
    sys.path.remove(ROOT)
sys.path.insert(0, ROOT)
for _m in ('own_tools', 'repeat_fail', 'memory_agent', 'world_state', 'body_pad', 'daily_tools'):
    _mod = sys.modules.get(_m)
    if _mod is not None and os.path.dirname(os.path.abspath(getattr(_mod, '__file__', '') or '')) != ROOT:
        del sys.modules[_m]

import daily_tools  # noqa: E402
import memory_agent  # noqa: E402
import own_tools  # noqa: E402
import repeat_fail  # noqa: E402
import world_state  # noqa: E402


# ------------------------------------------------------------------ 1. own_tools: flags reach the sandbox, failures are readable
def test_child_env_passes_only_named_plain_flags():
    env = own_tools.child_env({'ASTRA_EXP_TRUE_FACTS': '1', 'ASTRA_SECRET_KEY': 'abc', 'ASTRA_OTHER': '1',
                               'PYTHONPATH': 'x', 'PATH': 'p'})
    assert env['ASTRA_EXP_TRUE_FACTS'] == '1' and env['PATH'] == 'p'
    assert 'ASTRA_SECRET_KEY' not in env and 'ASTRA_OTHER' not in env and 'PYTHONPATH' not in env


@pytest.mark.parametrize('value', ['yes', 'sk-123', '', '2', 'true'])
def test_child_env_refuses_any_value_that_is_not_a_plain_zero_or_one(value):
    assert 'ASTRA_EXP_TRUE_FACTS' not in own_tools.child_env({'ASTRA_EXP_TRUE_FACTS': value})


def test_child_env_pass_through_can_be_switched_off():
    env = own_tools.child_env({'ASTRA_EXP_TRUE_FACTS': '1', 'ASTRA_OWN_TOOLS_PASS_FLAGS': '0'})
    assert 'ASTRA_EXP_TRUE_FACTS' not in env and 'ASTRA_OWN_TOOLS_PASS_FLAGS' not in env


def test_failure_text_names_the_call_the_error_and_what_to_change():
    err = "Traceback (most recent call last):\n  File x\nAttributeError: 'str' object has no attribute 'get'\n"
    t = own_tools.failure_text('body', 'series', {'name': 'a', 'src': 'joint_loads'}, 1, err)
    assert "body.series failed" in t and '"src": "joint_loads"' in t
    assert "AttributeError: 'str' object has no attribute 'get'" in t and 'wrong type or shape' in t
    t2 = own_tools.failure_text('toy', 'f', None, 3, '')
    assert 'no error text' in t2 and 'wrong type' not in t2


TOY = '''import os
def flag():
    return {"v": os.environ.get("ASTRA_EXP_TRUE_FACTS"), "k": os.environ.get("ASTRA_SECRET_KEY")}
def series(name, src=None):
    for r in list(src):
        r.get(name)
'''


@pytest.fixture
def ot(tmp_path, monkeypatch):
    (tmp_path / 'astra_tools').mkdir()
    (tmp_path / 'astra_tools' / '__init__.py').write_text('')
    (tmp_path / 'astra_tools' / 'toy.py').write_text(TOY)
    monkeypatch.setattr(own_tools, '_ROOT', str(tmp_path))
    monkeypatch.delenv('ASTRA_OWN_TOOLS', raising=False)
    monkeypatch.setenv('ASTRA_OWN_TOOLS_TIMEOUT', '20')
    st = {r['name']: r for r in own_tools.status()}
    own_tools.approve('toy', st['toy']['sha256'])
    return own_tools


def test_sandbox_child_sees_the_flag_but_never_a_secret(ot, monkeypatch):
    monkeypatch.setenv('ASTRA_EXP_TRUE_FACTS', '1')
    monkeypatch.setenv('ASTRA_SECRET_KEY', 'hunter2')
    assert ot.run('toy', 'flag')['result'] == {'v': '1', 'k': None}
    monkeypatch.setenv('ASTRA_OWN_TOOLS_PASS_FLAGS', '0')
    assert ot.run('toy', 'flag')['result'] == {'v': None, 'k': None}


def test_wrong_shape_error_is_actionable_in_the_real_sandbox(ot):
    with pytest.raises(ot.OwnToolError) as e:
        ot.run('toy', 'series', {'name': 'x', 'src': 'joint_loads'})
    s = str(e.value)
    assert 'toy.series failed' in s and 'joint_loads' in s and 'wrong type or shape' in s


def test_real_body_tool_refuses_a_stream_name_clearly(tmp_path, monkeypatch):
    (tmp_path / 'astra_tools').mkdir()
    for f in os.listdir(os.path.join(ROOT, 'astra_tools')):
        if f.endswith('.py'):
            shutil.copy(os.path.join(ROOT, 'astra_tools', f), tmp_path / 'astra_tools' / f)
    monkeypatch.setattr(own_tools, '_ROOT', str(tmp_path))
    monkeypatch.delenv('ASTRA_OWN_TOOLS', raising=False)
    monkeypatch.setenv('ASTRA_OWN_TOOLS_TIMEOUT', '30')
    monkeypatch.setenv('ASTRA_EXP_TRUE_FACTS', '1')
    st = {r['name']: r for r in own_tools.status()}
    own_tools.approve('body', st['body']['sha256'])
    with pytest.raises(own_tools.OwnToolError) as e:
        own_tools.run('body', 'series', {'name': 'gut', 'src': 'joint_loads'})
    s = str(e.value)
    assert 'LIST of rows' in s and "has no attribute 'get'" not in s.split('Traceback tail')[0]


# ------------------------------------------------------------------ 2. repeat_fail: the guard
def test_switch_only_1_turns_the_guard_on(monkeypatch):
    for v in (None, '0', '', 'true', 'on', '2'):
        if v is None:
            monkeypatch.delenv('ASTRA_REPEAT_FAIL_GUARD', raising=False)
        else:
            monkeypatch.setenv('ASTRA_REPEAT_FAIL_GUARD', v)
        assert repeat_fail.on() is False, v
    monkeypatch.setenv('ASTRA_REPEAT_FAIL_GUARD', '1')
    assert repeat_fail.on() is True


def test_guard_unit_keyed_on_exact_arguments():
    g = repeat_fail.Guard()
    k = repeat_fail.key_of('use_my_tool', {'tool': 'body', 'args': {'b': 1, 'a': 2}})
    assert g.check(k) is None
    g.note_failure(k, 'boom')
    assert g.check(k) is None                       # one failure: a retry is still allowed
    g.note_failure(k, 'boom')
    r = g.check(k)
    assert r['refusals'] == 1 and 'boom' in r['message'] and 'Change the arguments' in r['message']
    assert g.check(k)['refusals'] == 2
    assert g.check(repeat_fail.key_of('use_my_tool', {'tool': 'body', 'args': {'a': 3}})) is None
    assert repeat_fail.key_of('x', {'b': 1, 'a': 2}) == repeat_fail.key_of('x', {'a': 2, 'b': 1})


SCHEMA = [{'type': 'function', 'function': {'name': n, 'description': n, 'parameters': {'type': 'object', 'properties': {}}}}
          for n in ('flaky', 'finish_task')]


def _call(n, name, args):
    return ('', [{'id': f'c{n}', 'function': {'name': name, 'arguments': json.dumps(args)}}])


def _run(monkeypatch, calls, replied):
    monkeypatch.setattr(memory_agent, 'reply', lambda *a, **k: replied.append(1) or 'stopped answer')
    ran = []

    def execute(action, args, **kw):
        ran.append((action, dict(args)))
        if action == 'flaky':
            raise RuntimeError("'str' object has no attribute 'get'")
        return {'ok': True}
    model = Mock()
    model.query_tools.side_effect = calls
    daily = {'schema': SCHEMA, 'execute': execute, 'autonomous': True, 'turn_id': 'rf-test'}
    answer, receipts = memory_agent.run(model, 'quiet time', max_rounds=12, daily=daily)
    return answer, receipts, ran


def test_seven_identical_failures_off_run_all_seven(monkeypatch):
    monkeypatch.delenv('ASTRA_REPEAT_FAIL_GUARD', raising=False)
    calls = [_call(i, 'flaky', {'x': 1}) for i in range(7)] + [_call(9, 'finish_task', {})]
    answer, receipts, ran = _run(monkeypatch, calls, [])
    assert len([r for r in ran if r[0] == 'flaky']) == 7


def test_seven_identical_failures_on_stop_at_the_third_and_end_on_the_fourth(monkeypatch):
    monkeypatch.setenv('ASTRA_REPEAT_FAIL_GUARD', '1')
    replied = []
    calls = [_call(i, 'flaky', {'x': 1}) for i in range(7)] + [_call(9, 'finish_task', {})]
    answer, receipts, ran = _run(monkeypatch, calls, replied)
    assert len([r for r in ran if r[0] == 'flaky']) == 2          # the 3rd and 4th never ran
    refused = [r for r in receipts if r.get('repeat_failure')]
    assert len(refused) == 2 and all(r['success'] is False for r in refused)
    assert 'already failed 2 times' in refused[0]['error'] and 'Change the arguments' in refused[0]['error']
    assert receipts[-1]['call'] == {'name': 'repeat_failure_loop'} and receipts[-1]['success'] is False
    assert replied == [1] and answer == 'stopped answer'


def test_changed_arguments_are_not_blocked(monkeypatch):
    monkeypatch.setenv('ASTRA_REPEAT_FAIL_GUARD', '1')
    calls = [_call(i, 'flaky', {'x': i}) for i in range(5)] + [_call(9, 'finish_task', {})]
    answer, receipts, ran = _run(monkeypatch, calls, [])
    assert len([r for r in ran if r[0] == 'flaky']) == 5 and not any(r.get('repeat_failure') for r in receipts)


# ------------------------------------------------------------------ 3. world_state: a taken ball is not a failure
ROWS = [{'at': 101, 'action': 'take', 'target': 'ball', 'outcome': 'done', 'command_id': 'own'}]
CMD = {'command_id': 'own', 'target': 'ball', 'action': 'hand_contact', 'requested_at': 100}


@pytest.mark.parametrize('value', [None, '0', 'true'])
def test_hand_take_done_off_is_as_before(monkeypatch, value):
    if value is None:
        monkeypatch.delenv('ASTRA_HAND_TAKE_DONE', raising=False)
    else:
        monkeypatch.setenv('ASTRA_HAND_TAKE_DONE', value)
    monkeypatch.setattr(world_state, 'body_history', lambda **kw: list(ROWS))
    r = world_state.command_outcome(dict(CMD), {'body_live': True})
    assert r['completion_status'] == 'rejected' and not r['movement_completed']


def test_hand_take_done_on_is_completed_and_other_outcomes_unchanged(monkeypatch):
    monkeypatch.setenv('ASTRA_HAND_TAKE_DONE', '1')
    monkeypatch.setattr(world_state, 'body_history', lambda **kw: list(ROWS))
    r = world_state.command_outcome(dict(CMD), {'body_live': True})
    assert r['completion_status'] == 'completed' and r['movement_completed']
    for outcome in ('refused', 'failed', 'unseen'):
        monkeypatch.setattr(world_state, 'body_history',
                            lambda **kw: [dict(ROWS[0], outcome=outcome)])
        assert world_state.command_outcome(dict(CMD), {'body_live': True})['completion_status'] == 'rejected', outcome
    monkeypatch.setattr(world_state, 'body_history', lambda **kw: [dict(ROWS[0], action='attend')])
    assert world_state.command_outcome(dict(CMD), {'body_live': True})['completion_status'] == 'rejected'


# ------------------------------------------------------------------ 4. body_pad: button holds stay pad inputs
BUTTON_TEXTS = ['hold l1', 'press l1', 'hold r2', 'hold r2 for 2 s', 'tap x', 'press r1']


def test_button_holds_off_keep_todays_goal_parse(monkeypatch):
    monkeypatch.setenv('ASTRA_BODY_PAD', '1')
    monkeypatch.delenv('ASTRA_PAD_BUTTON_VERBS', raising=False)
    import body_pad
    assert os.path.dirname(os.path.abspath(body_pad.__file__)) == ROOT
    op, _ = body_pad.op_from('hold l1')
    assert op.get('goal') or op['inputs'][0]['c'] != 'L1'


@pytest.mark.parametrize('text', BUTTON_TEXTS)
def test_button_holds_on_are_pad_inputs(monkeypatch, text):
    monkeypatch.setenv('ASTRA_BODY_PAD', '1')
    monkeypatch.setenv('ASTRA_BODY_PAD_LOG', '0')
    monkeypatch.setenv('ASTRA_PAD_BUTTON_VERBS', '1')
    import body_pad
    assert os.path.dirname(os.path.abspath(body_pad.__file__)) == ROOT
    op, notes = body_pad.op_from(text)
    assert op is not None and not op.get('goal'), (text, op, notes)
    assert op['inputs'] and op['inputs'][0]['c'] in ('L1', 'R1', 'L2', 'R2', 'X'), (text, op)


def test_button_hold_switch_leaves_real_goals_and_limbs_alone(monkeypatch):
    monkeypatch.setenv('ASTRA_BODY_PAD', '1')
    monkeypatch.setenv('ASTRA_BODY_PAD_LOG', '0')
    monkeypatch.setenv('ASTRA_PAD_BUTTON_VERBS', '1')
    import body_pad
    assert os.path.dirname(os.path.abspath(body_pad.__file__)) == ROOT
    op, _ = body_pad.op_from('hold the ball')
    assert op.get('goal')
    op, _ = body_pad.op_from('hold left arm')
    assert op['inputs'][0]['c'] == 'LIMB'
    op, _ = body_pad.op_from('go to the table then pick up the ball')
    assert op.get('goal') or op.get('following')
