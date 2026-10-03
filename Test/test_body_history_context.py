import json
from copy import deepcopy
from unittest.mock import Mock

import memory_agent


def command(identity='chosen-1', status='completed'):
    return {'success': True, 'arguments': {'action': 'read_body'},
            'tool_arguments': {'detail': 'command', 'command_id': identity},
            'result': {'found': True,
                       'historical_command': {'command_id': identity, 'source': 'astra_choice', 'target': 'palette'},
                       'completion_status': status, 'outcome': 'looked',
                       'body_result': {'at': 100, 'reason': 'Sharp gaze observed.'}}}


def sample(detail='summary', value=1):
    return {'success': True, 'arguments': {'action': 'read_body'},
            'tool_arguments': {'detail': detail}, 'result': {'sample': value}}


def history(*receipts):
    messages = [{'role': 'user', 'content': 'Compare the earlier command and current body.'}]
    for index, receipt in enumerate(receipts):
        messages += [{'role': 'assistant', 'content': '', 'tool_calls': [{'id': str(index)}]},
                     {'role': 'tool', 'name': 'read_body', 'tool_call_id': str(index),
                      'content': json.dumps(receipt)}]
    return messages


def tools(messages):
    return [json.loads(m['content']) for m in messages if m['role'] == 'tool']


def test_current_summary_does_not_supersede_historical_command():
    original = history(command(), sample())
    saved = deepcopy(original)
    assert memory_agent._recent_tool_history(original) == original == saved


def test_only_same_detail_and_command_can_supersede_a_body_read():
    original = history(command('first'), command('second'), sample('joints'), sample(), sample(value=2))
    result = tools(memory_agent._recent_tool_history(original, groups=5))
    assert result[:3] == [command('first'), command('second'), sample('joints')]
    assert result[3]['superseded'] is True
    assert result[4] == sample(value=2)
    result = tools(memory_agent._recent_tool_history(history(command(status='pending'), command())))
    assert result[0]['superseded'] is True and result[1] == command()


def test_older_commands_survive_history_group_limit_in_action_evidence():
    receipts = [command('first'), command('second'), sample(), sample(value=2)]
    compact = memory_agent._recent_tool_history(history(*receipts))
    assert all('historical_command' not in r.get('result', {}) for r in tools(compact))
    summary = memory_agent._action_summary(receipts)
    retained = [r['effect']['saved_command']['historical_command'] for r in summary if 'saved_command' in r['effect']]
    assert [r['command_id'] for r in retained] == ['first', 'second']
    assert all(r['source'] == 'astra_choice' and r['completion_status'] == 'completed' for r in retained)


def test_final_reply_context_keeps_command_and_current_summary():
    model = Mock()
    model.query.return_value = 'Test answer.\nDONE'
    memory_agent.reply(model, 'Compare', {}, [], [command(), sample()], conversation={})
    context = model.query.call_args.kwargs['system']
    evidence = json.loads(context.split('\nEvidence: ', 1)[1])
    results = [r['result'] for r in evidence['tool_results']]
    assert results[0]['historical_command']['command_id'] == 'chosen-1'
    assert results[0]['historical_command']['source'] == 'astra_choice'
    assert results[1]['sample'] == 1


def test_recovery_read_preserves_old_summary_episode_and_command():
    summary = sample()
    summary['result']['sensations'] = {'effort': .2}
    recovery = sample('recovery')
    recovery['result'].update(sensations={'effort': .3}, recovery_history=[{'id': 'earlier-rest'}])
    original = history(command(), summary, recovery)
    saved = deepcopy(original)
    result = tools(memory_agent._recent_tool_history(original, groups=3))
    assert result[0] == command()
    assert result[1] == summary
    assert result[2] == recovery
    assert original == saved


def test_later_summary_does_not_discard_recovery_or_joint_detail():
    readings = []
    for detail in ('recovery', 'joints', 'summary'):
        reading = sample(detail)
        reading['result']['sensations'] = {'effort': .2}
        readings.append(reading)
    original = history(*readings)
    assert memory_agent._recent_tool_history(original, groups=3) == original


def test_final_reply_uses_latest_summary_and_retains_recovery():
    from Test.test_body_sense import packet
    summary = sample()
    summary['result']['sensations'] = packet(effort=.2)
    recovery = sample('recovery')
    recovery['result'].update(sensations=packet(effort=.3), recovery_history=[])
    model = Mock()
    model.query.return_value = 'Readings retained.'
    memory_agent.reply(model, 'Compare', {}, [], [command(), summary, recovery], body_evidence={'effort': .1})
    context = model.query.call_args.kwargs['system']
    evidence = json.JSONDecoder().raw_decode(context.split('\nEvidence: ', 1)[1])[0]
    assert 'body_at_turn_start' not in evidence
    results = [r['result'] for r in evidence['tool_results']]
    assert results[0]['historical_command']['command_id'] == 'chosen-1'
    assert len(results) == 3
    assert results[1]['sensations']['effort'] == .2
    assert 'sensations' not in results[2] and 'recovery_history' in results[2]


def test_historical_reply_does_not_inject_default_current_body():
    from Test.test_body_sense import packet
    recovery = sample('recovery')
    recovery['result'].update(sensations=packet(effort=.9), recovery_history=[])
    model = Mock()
    model.query.return_value = 'No saved rests.'
    memory_agent.reply(model, 'Read past recovery', {}, [], [recovery], body_evidence={'effort': .9})
    context = model.query.call_args.kwargs['system']
    evidence = json.JSONDecoder().raw_decode(context.split('\nEvidence: ', 1)[1])[0]
    assert 'body_at_turn_start' not in evidence
    assert 'sensations' not in evidence['tool_results'][0]['result']
    assert memory_agent.RECOVERY_SYSTEM in context


def test_history_read_is_not_current_measurement_after_rest_request():
    recovery = sample('recovery')
    recovery['result']['sensations'] = {'skeletal': {'available': True, 'sampled_at': 102},
                                        'internal': {'available': True, 'sampled_at': 102}}
    request = {'success': True, 'arguments': {'action': 'rest'},
               'result': {'asleep_at': 100, 'chosen_until': 160}}
    order = memory_agent.body_evidence_order([request, recovery])
    assert order['last_read_step'] is None
    assert order['sample_order'] == {'skeletal': 'unknown', 'internal': 'unknown'}
