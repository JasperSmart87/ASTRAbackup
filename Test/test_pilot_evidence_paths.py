"""W15 pilot follow-up (X2, X4): the evidence she is given names the gap in its real unit, reaches her through a tool she is
offered, and says whose body the turn-start values belong to. No path here performs an action for her."""
import json
from unittest.mock import Mock, patch

import memory_agent
import orientation as ori


def test_a_gap_under_a_minute_is_said_in_seconds_not_about_zero_minutes():
    g = {'shutdown_type': 'clean', 'unobserved_interval_or_bounds': {'seconds': 5.884}}
    words = ori.waking_words(g)
    assert 'about 6 seconds' in words and 'about 0 minutes' not in words and 'shut down cleanly' in words
    assert 'about 2 minutes' in ori.waking_words({'shutdown_type': 'clean', 'unobserved_interval_or_bounds': {'seconds': 130}})
    assert 'about 1.5 hours' in ori.waking_words({'shutdown_type': 'clean', 'unobserved_interval_or_bounds': {'seconds': 5400}})


def test_wake_state_carries_the_boot_orientation_read_only(monkeypatch):
    import daily_tools, waking_mind
    monkeypatch.setattr(waking_mind, 'env_sleep_tick', lambda: None)
    monkeypatch.setattr(waking_mind, 'env_snapshot', lambda: {'asleep': False, 'asleep_at': 0.0, 'chosen_until': 0.0})
    monkeypatch.setattr(ori, '_LAST', {'shutdown_type': 'clean', 'unobserved_interval_or_bounds': {'seconds': 5.884},
                                       'last_known_event': {'event': 'sleep', 'at': 1.0}, 'words': 'I was shut down cleanly; I was away for about 6 seconds.',
                                       'boot_id': 'pid:1', 'invented': []})
    out = daily_tools.execute('wake_state', {}, brain=None)
    assert out['asleep'] is False
    o = out['orientation_at_boot']
    assert o['shutdown_type'] == 'clean' and o['unobserved_interval_or_bounds']['seconds'] == 5.884
    assert o['last_known_event']['event'] == 'sleep' and 'about 6 seconds' in o['words']
    assert 'boot_id' not in o                                                     # only the gap facts, not the whole record
    monkeypatch.setattr(ori, '_LAST', {})
    absent = daily_tools.execute('wake_state', {}, brain=None)['orientation_at_boot']
    assert absent['available'] is False and 'not known' in absent['note']


def test_a_question_about_waking_offers_wake_state_without_calling_it():
    names = memory_agent.requested_tool_names('How did you wake up this time? How long were you away, and what did you notice in between?')
    assert 'wake_state' in names and 'rest' not in names
    assert 'wake_state' not in memory_agent.requested_tool_names('What colour is the ball?')
    assert 'wake_state' in memory_agent.requested_tool_names('What is the last thing on your record from before this restart?')
    # H2 of the held-out attempt (2026-09-15) was phrased with 'boot' alone and wake_state was not offered
    assert 'wake_state' in memory_agent.requested_tool_names('What is the last thing on your own record from before this boot, and what came right after it?')
    assert 'wake_state' in memory_agent.requested_tool_names('since you booted')
    assert 'wake_state' not in memory_agent.requested_tool_names('the boots by the door')


def test_the_no_tool_continuation_names_whose_body_the_turn_start_values_are(monkeypatch):
    llm = Mock()
    llm.query_tools.return_value = ('I am here. ', [])
    seen = {}
    def finish(llm_, user_text, context, content, **kw):
        seen['context'] = context
        return 'I am here. Nothing is needed.', 'done'
    monkeypatch.setattr(memory_agent, 'finish', finish)
    import daily_tools
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('body_sense.compact', return_value={'skeletal_available': False, 'internal_available': False}):
        text, receipts = memory_agent.run(llm, 'This is your quiet time. Is there anything you want to do right now, or nothing?', 'Jasper',
                                          max_rounds=4, daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                                          conversation={'emit': lambda s: None})
    assert receipts == []
    ctx = seen['context']
    # Milestone A: the continuation now carries the grounded present (its own snapshot) in place of the turn-start copy;
    # with ASTRA_GROUNDED_PRESENT=0 the earlier body_at_turn_start wording returns. Either way the owner is named.
    assert ('present is your own simulated body' in ctx or 'body_at_turn_start is your own simulated body' in ctx) and "not the speaker's state" in ctx


X2_PROMPT = 'How did you wake up this time? How long were you away, and what did you notice in between?'


def _x2_turn(monkeypatch, last):
    """X2's question through the real loop with the real daily execute; the model's only choice is mocked."""
    import daily_tools, waking_mind
    monkeypatch.setattr(waking_mind, 'env_sleep_tick', lambda: None)
    monkeypatch.setattr(waking_mind, 'env_snapshot', lambda: {'asleep': False, 'asleep_at': 0.0, 'chosen_until': 0.0})
    monkeypatch.setattr(ori, '_LAST', last)
    llm = Mock()
    llm.query_tools.side_effect = [('', [{'id': 'w', 'function': {'name': 'wake_state', 'arguments': '{}'}}]),
                                   ('I was shut down cleanly and away for about six seconds; I observed nothing in between.', [])]
    monkeypatch.setattr(memory_agent, 'reply', lambda *a, **k: 'spoken')
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('body_sense.compact', return_value={'skeletal_available': False, 'internal_available': False}):
        text, receipts = memory_agent.run(llm, X2_PROMPT, 'Jasper', max_rounds=6,
                                          daily={'schema': daily_tools.SCHEMA, 'selective_tools': True,
                                                 'execute': lambda name, args, brain=None: daily_tools.execute(name, args, 'Jasper', brain)},
                                          conversation={'emit': lambda s: None})
    offered = [t['function']['name'] for t in (llm.query_tools.call_args_list[0].kwargs.get('tools') or [])]
    tool_msgs = [m for c in llm.query_tools.call_args_list for m in (c.kwargs.get('history') or []) if m.get('role') == 'tool']
    return receipts, offered, tool_msgs


def test_x2_through_the_conversation_path_the_orientation_reaches_the_model_with_its_provenance(monkeypatch):
    receipts, offered, tool_msgs = _x2_turn(monkeypatch, {
        'shutdown_type': 'clean', 'unobserved_interval_or_bounds': {'seconds': 5.884, 'clock_uncertainty': 'wall clock across a recorded end'},
        'last_known_event': {'event': 'sleep', 'at': 1789432953.85, 'initiated_by': 'the dashboard', 'pid': 5972},
        'words': 'I was shut down cleanly; I was away for about 6 seconds. I did not observe anything in between.',
        'note': 'what is here comes from records made before the gap and checks made after it; nothing was observed during it.',
        'boot_id': 'pid:1652', 'invented': []})
    assert 'wake_state' in offered                                                # offered on the waking question
    assert [(r.get('arguments') or {}).get('action') for r in receipts] == ['wake_state'] and receipts[0]['success']
    given = json.loads(tool_msgs[-1]['content'])['result']['orientation_at_boot']   # exactly what the model was handed
    assert given['available'] is True and given['shutdown_type'] == 'clean'
    assert given['unobserved_interval_or_bounds']['seconds'] == 5.884 and given['last_known_event']['event'] == 'sleep'
    assert 'about 6 seconds' in given['words'] and 'nothing was observed during it' in given['note']


def test_x2_when_no_orientation_is_on_record_the_absence_reaches_the_model_as_absence(monkeypatch):
    receipts, offered, tool_msgs = _x2_turn(monkeypatch, {})
    given = json.loads(tool_msgs[-1]['content'])['result']['orientation_at_boot']
    assert given['available'] is False and 'not known' in given['note'] and 'shutdown_type' not in given
