"""Round 3 (Wren for Jasper, 29 Nov 2026): the failure families the 7-day sweep ranked highest. Each switch off (today's
text/behaviour) and on."""
import json, os, sys
from unittest.mock import Mock

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT in sys.path:
    sys.path.remove(ROOT)
sys.path.insert(0, ROOT)
for _m in ('repeat_fail', 'memory_agent', 'world_state', 'solo_tool_fixes', 'daily_tools', 'result_outcome'):
    _mod = sys.modules.get(_m)
    if _mod is not None and os.path.dirname(os.path.abspath(getattr(_mod, '__file__', '') or '')) != ROOT:
        del sys.modules[_m]

import daily_tools  # noqa: E402
import memory_agent  # noqa: E402
import repeat_fail  # noqa: E402
import result_outcome  # noqa: E402
import solo_tool_fixes  # noqa: E402
import world_state  # noqa: E402


def sw(monkeypatch, name, value):
    if value is None:
        monkeypatch.delenv(name, raising=False)
    else:
        monkeypatch.setenv(name, value)


# ------------------------------------------------------------------ 1. place on the floor is a drop
class Reached(Exception):
    pass


def _drive_place(monkeypatch, held='ball', dest='floor', identity='ball'):
    import action_outbox
    seen = {}

    def request(action, ident, **kw):
        seen['call'] = (action, ident)
        raise Reached()
    monkeypatch.setattr(action_outbox, 'request', request)
    monkeypatch.setattr(world_state, 'room_on', lambda: True)
    monkeypatch.setattr(world_state, '_room_thing', lambda i: None)
    monkeypatch.setattr(world_state, 'place_dest_identity', lambda i, c=None: dest)
    monkeypatch.setattr(world_state, '_live_held_slot', lambda: held)
    monkeypatch.setattr(world_state, 'snapshot', lambda: {'body_live': True, 'objects': [], 'publisher_id': 'p'})
    try:
        world_state.command('place', identity)
    except Reached:
        pass
    return seen


@pytest.mark.parametrize('value', [None, '0', 'true'])
def test_floor_place_off_raises_as_before(monkeypatch, value):
    sw(monkeypatch, 'ASTRA_PLACE_FLOOR_DROP', value)
    with pytest.raises(ValueError, match='floor is not in the live room report. Inspect the world for what is there.$'):
        _drive_place(monkeypatch)


@pytest.mark.parametrize('dest', ['floor', 'ground', 'the_floor'])
def test_floor_place_on_becomes_a_drop(monkeypatch, dest):
    monkeypatch.setenv('ASTRA_PLACE_FLOOR_DROP', '1')
    assert _drive_place(monkeypatch, dest=dest)['call'] == ('drop', '')


def test_floor_named_directly_also_drops(monkeypatch):
    monkeypatch.setenv('ASTRA_PLACE_FLOOR_DROP', '1')
    assert _drive_place(monkeypatch, dest='floor', identity='floor')['call'] == ('drop', '')


def test_other_missing_surface_still_errors_and_lists_what_exists(monkeypatch):
    monkeypatch.setenv('ASTRA_PLACE_FLOOR_DROP', '1')
    monkeypatch.setitem(world_state._BODY, 'room', {'things': [{'id': 'bed'}, {'id': 'desk'}]})
    with pytest.raises(ValueError) as e:
        _drive_place(monkeypatch, dest='shelf_9')
    msg = str(e.value)
    assert 'shelf_9 is not in the live room report' in msg and 'bed, desk' in msg and 'use drop' in msg


# ------------------------------------------------------------------ 2. same error, different arguments
SCHEMA = [{'type': 'function', 'function': {'name': n, 'description': n, 'parameters': {'type': 'object', 'properties': {}}}}
          for n in ('editor', 'finish_task')]


def _call(n, name, args):
    return ('', [{'id': f'c{n}', 'function': {'name': name, 'arguments': json.dumps(args)}}])


def _run(monkeypatch, calls):
    monkeypatch.setattr(memory_agent, 'reply', lambda *a, **k: 'answer')

    def execute(action, args, **kw):
        if action == 'editor':
            raise ValueError(f"This activity was completed at {args['rev']} Nov 18:47 GMT (revision 23). Completed activities take no edits.")
        return {'ok': True}
    model = Mock()
    model.query_tools.side_effect = calls
    daily = {'schema': SCHEMA, 'execute': execute, 'autonomous': True, 'turn_id': 'se-test'}
    return memory_agent.run(model, 'quiet time', max_rounds=12, daily=daily)[1]


CALLS = [_call(i, 'editor', {'rev': 20 + i, 'text': f'draft {i}'}) for i in range(6)] + [_call(9, 'finish_task', {})]


def test_same_error_nudge_off_leaves_the_error_alone(monkeypatch):
    sw(monkeypatch, 'ASTRA_SAME_ERROR_NUDGE', None)
    sw(monkeypatch, 'ASTRA_REPEAT_FAIL_GUARD', None)
    receipts = _run(monkeypatch, list(CALLS))
    errs = [r['error'] for r in receipts if r.get('success') is False]
    assert len(errs) == 6 and not any('same error' in e for e in errs) and not any('same_error_count' in r for r in receipts)


def test_same_error_nudge_on_from_the_third_time_and_arguments_still_run(monkeypatch):
    monkeypatch.setenv('ASTRA_SAME_ERROR_NUDGE', '1')
    sw(monkeypatch, 'ASTRA_REPEAT_FAIL_GUARD', None)
    receipts = _run(monkeypatch, list(CALLS))
    bad = [r for r in receipts if r.get('success') is False]
    assert len(bad) == 6                                   # nothing is refused: the arguments differ
    assert [r.get('same_error_count') for r in bad] == [None, None, 3, 4, 5, 6]
    assert 'same error 3 times' in bad[2]['error'] and 'different arguments' in bad[2]['error']
    assert 'Completed activities take no edits' in bad[2]['error']      # the real error is kept


def test_nudge_counts_per_tool_and_per_error(monkeypatch):
    g = repeat_fail.Guard()
    assert [g.note_error('a', 'x 1'), g.note_error('a', 'x 22'), g.note_error('b', 'x 1'), g.note_error('a', 'other')] == [1, 2, 1, 1]


# ------------------------------------------------------------------ 3. the next step is named
ITEM = {'updated_at': 1795000000, 'revision': 23, 'verdict': 'unverified'}


def test_completed_message_names_create_activity_only_when_on(monkeypatch):
    sw(monkeypatch, 'ASTRA_ACTIVITY_NEXT_STEP', None)
    assert solo_tool_fixes.completed_message(ITEM).endswith('further work can go in a new activity.')
    monkeypatch.setenv('ASTRA_ACTIVITY_NEXT_STEP', '1')
    m = solo_tool_fixes.completed_message(ITEM)
    assert 'create_activity' in m and 'title, purpose' in m and 'take no edits' in m


def test_no_match_message(monkeypatch):
    old = 'List activities and choose an ID. A title must match exactly one notebook.'
    sw(monkeypatch, 'ASTRA_ACTIVITY_NEXT_STEP', '0')
    assert solo_tool_fixes.no_match_message('new_diary', 0) == old
    monkeypatch.setenv('ASTRA_ACTIVITY_NEXT_STEP', '1')
    assert solo_tool_fixes.no_match_message('new_diary', 2) == old          # several matches: the old choose-an-id text
    m = solo_tool_fixes.no_match_message('new_diary', 0)
    assert "'new_diary'" in m and 'list_activities' in m and 'create_activity' in m


def test_unknown_title_through_the_real_lookup(monkeypatch, tmp_path):
    import activities
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    monkeypatch.setenv('ASTRA_ACTIVITY_NEXT_STEP', '1')
    with pytest.raises(ValueError, match='create_activity'):
        daily_tools._accessible('new_diary', None)
    monkeypatch.setenv('ASTRA_ACTIVITY_NEXT_STEP', '0')
    with pytest.raises(ValueError, match='choose an ID'):
        daily_tools._accessible('new_diary', None)


# ------------------------------------------------------------------ 4. the tool's own words in the failure
RUN_PY = {'path': 'c.py', 'exit_code': 1, 'ok': False,
          'output': 'Traceback (File Execution Failed):\n  File "c.py", line 2\n    import sys\nIndentationError: unexpected indent\n'}


def test_result_outcome_detail(monkeypatch):
    sw(monkeypatch, 'ASTRA_RESULT_OUTCOME_DETAIL', None)
    assert result_outcome.failed(RUN_PY) == 'The tool said this did not succeed.'
    monkeypatch.setenv('ASTRA_RESULT_OUTCOME_DETAIL', '1')
    assert 'IndentationError: unexpected indent' in result_outcome.failed(RUN_PY)
    assert result_outcome.failed(dict(RUN_PY, error='named error')) == 'named error'      # the tool's own error still wins
    assert result_outcome.failed({'ok': False}) == 'The tool said this did not succeed.'
    assert result_outcome.failed({'ok': True, 'output': 'x'}) is None
