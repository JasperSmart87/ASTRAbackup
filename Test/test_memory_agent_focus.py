import json
from unittest.mock import Mock
import pytest

import daily_tools
import memory_agent


@pytest.mark.parametrize('question,expects_game',[
    ('What is the speaker in the video describing?',False),
    ('Please solve this Sokoban game.',True),
])
def test_conversation_only_gets_detailed_game_rules_when_game_tools_are_loaded(monkeypatch,question,expects_game):
    import watch_memory
    monkeypatch.setattr(watch_memory,'context_for_question',lambda _question:{'active':False})
    model=Mock()
    model.query_tools.return_value=('I have answered.\nDONE',[])
    memory_agent.run(model,question,daily={'schema':daily_tools.SCHEMA,'interrupted':lambda:False},
                     conversation={'cancelled':lambda:False})
    system=model.query_tools.call_args.kwargs['system']
    assert ('For a request to solve Sokoban' in system) is expects_game
    assert ('Read simulation.would_win' in system) is expects_game


def call(name, **args):
    return '', [{'function': {'name': name, 'arguments': json.dumps(args)}}]


def test_unchanged_read_uses_latest_actual_evidence_and_never_counts_a_write():
    def row(revision, name='read_activity', success=True):
        return {'arguments': {'action': name}, 'tool_arguments': {'identity': 'note'},
                'success': success, 'result': {'id': 'note', 'revision': revision, 'notebook': 'Text'}}
    old, current = row(1), row(2)
    assert memory_agent._unchanged_read_step(old, [old]) == 1
    assert memory_agent._unchanged_read_step(current, [old]) is None
    assert memory_agent._unchanged_read_step(old, [old, current]) is None
    assert memory_agent._unchanged_read_step(current, [old, current]) == 2
    assert memory_agent._unchanged_read_step(row(1, success=False), [old]) is None
    assert memory_agent._unchanged_read_step(row(1, name='update_activity'), [old]) is None


def test_notebook_scope_keeps_room_tools_selectable_without_loading_them():
    names = memory_agent.requested_tool_names('Read and correct my notebook.')
    assert memory_agent.NOTEBOOK_TOOLS <= names
    assert not {'world', 'inspect_workspace'} & names
    assert 'read_activity_history' not in names
    assert 'set_activity_review' in names
    assert 'read_activity_history' in memory_agent.requested_tool_names('Read my notebook history.')
    assert {'world', 'inspect_workspace'} <= memory_agent.TOOL_GROUPS['workspace']
    assert 'world' in memory_agent.requested_tool_names('Read my notebook and colour the ball.')


def test_summary_does_not_duplicate_visible_reasoning_or_notebook():
    note = {'arguments': {'action': 'read_activity'}, 'success': True,
            'result': {'id': 'note', 'revision': 3, 'notebook': 'Exact saved text.'}}
    reason = {'arguments': {'action': 'reason'}, 'success': True,
              'result': {'conclusion': 'Fallible interpretation.', 'verified': False}}
    summary = memory_agent._action_summary([note, reason], [reason])
    assert summary[0]['effect']['notebook_snapshot'] == note['result']
    assert 'conclusion' not in summary[1]['effect']
    assert reason['result']['conclusion'] == 'Fallible interpretation.'
    both_visible = memory_agent._action_summary([note, reason], [note, reason])
    assert 'notebook_snapshot' not in both_visible[0]['effect']
    assert both_visible[0]['effect']['revision'] == 3


def test_round_exhaustion_is_recorded_separately_from_saved_actions():
    model = Mock()
    model.query_tools.return_value = call('update_activity', identity='note', revision=1, action='save', notebook='Saved.')
    execute = Mock(return_value={'id': 'note', 'title': 'Notes', 'state': 'active', 'revision': 2})
    _, receipts = memory_agent.run(model, 'Save this note.', max_rounds=1,
        daily={'schema': daily_tools.SCHEMA, 'execute': execute})
    assert receipts[0]['success']
    assert receipts[-1]['call']['name'] == 'decision_budget'
    assert not receipts[-1]['result']['native_stop']
    assert execute.call_count == 1


def test_summary_keeps_current_notebook_after_body_read_and_calculation():
    current = {'id': 'note', 'revision': 3, 'notebook': 'Observed facts.', 'snapshot_kind': 'current'}
    historical = {**current, 'revision': 1, 'notebook': 'Old claim.', 'snapshot_kind': 'historical'}
    receipts = [
        {'arguments': {'action': 'read_activity'}, 'success': True, 'result': current},
        {'arguments': {'action': 'read_body'}, 'success': True, 'result': {}},
        {'arguments': {'action': 'calculate'}, 'success': True, 'result': {'value': 12}},
        {'arguments': {'action': 'read_activity_history'}, 'success': True, 'result': historical}]
    summary = memory_agent._action_summary(receipts)
    assert summary[0]['effect']['notebook_snapshot'] == current
    assert summary[3]['effect']['notebook_snapshot'] == historical
    updated = {**current, 'revision': 4, 'notebook': 'Verified correction.'}
    receipts.append({'arguments': {'action': 'update_activity'}, 'success': True, 'result': updated})
    summary = memory_agent._action_summary(receipts)
    assert 'notebook_snapshot' not in summary[0]['effect']
    assert summary[-1]['effect']['notebook_snapshot'] == updated
    assert summary[3]['effect']['notebook_snapshot'] == historical


def test_body_evidence_does_not_bypass_notebook_completion_check(monkeypatch):
    monkeypatch.setattr('cognition.draft', lambda *args, **kwargs: 'A draft is not a saved correction.')
    model = Mock()
    model.query_tools.side_effect = [
        call('read_activity', identity='note'),
        call('read_body', detail='recovery'),
        call('reason', question='Which correction is supported?'),
        ('I will correct the notebook.', []),
        call('update_activity', identity='note', revision=1, action='save', notebook='Observed facts.'),
        ('Saved.\nDONE', [])]
    execute = Mock(return_value={'id': 'note', 'title': 'Notes', 'state': 'active', 'revision': 2})
    _, receipts = memory_agent.run(model, 'Correct this notebook using the recorded body evidence.',
        max_rounds=6, daily={'schema': daily_tools.SCHEMA, 'execute': execute})
    assert [c.args[0] for c in execute.call_args_list] == ['read_activity', 'read_body', 'update_activity']
    assert any(r.get('arguments', {}).get('action') == 'update_activity' and r['success'] for r in receipts)
    history = model.query_tools.call_args_list[4].kwargs['history']
    assert any('No saved state was changed' in str(m.get('content', '')) for m in history)
    after_body = model.query_tools.call_args_list[2].kwargs['system']
    assert 'recovery_history is past simulated-body evidence' in after_body
    assert 'Do not describe a proposed edit instead of performing it.' in after_body


@pytest.mark.parametrize('question,colour',[
    ('Use world to attend to the ball and report the result.',False),
    ('Change the colour of the ball to blue.',True),
])
def test_world_feedback_only_gets_colour_workflow_for_colour_requests(question,colour):
    model=Mock()
    model.query_tools.side_effect=[call('world',action='attend',identity='ball'),('The attempt failed.\nDONE',[])]
    memory_agent.run(model,question,daily={'schema':daily_tools.SCHEMA,
        'execute':Mock(return_value={'completed':False,'text':'The body reported unseen.'})},
        conversation={'cancelled':lambda:False})
    system=model.query_tools.call_args_list[1].kwargs['system']
    assert ('After saving, inspect again to compare revision and rendered_revision' in system) is colour
    assert 'a failed attempt is a result to explain' in system


@pytest.mark.parametrize('conversation', [None, {'cancelled': lambda: False}])
def test_game_task_can_switch_to_notebook_without_repeating_the_game(conversation):
    model = Mock()
    turns = iter([
        call('select_tools', group='game'),
        call('game', action='simulate', moves=['right']),
        call('select_tools', group='workspace'),
        call('read_activity', identity='note'),
        call('update_activity', identity='note', revision=1, action='save', notebook='Prediction saved.'),
        ('Finished.\nDONE', []),
    ])
    exposed = []
    def query(*args, tools, **kwargs):
        names = {t['function']['name'] for t in tools}
        exposed.append(names)
        response = next(turns)
        if response[1]:
            assert response[1][0]['function']['name'] in names, 'Required next tool is hidden'
        return response
    model.query_tools.side_effect = query
    execute = Mock(side_effect=[
        {'simulation': {'moves': ['right'], 'would_win': True, 'executed': False}, 'state': {'outcome': None}},
        {'id': 'note', 'title': 'Note', 'state': 'active', 'revision': 1, 'notebook': ''},
        {'id': 'note', 'title': 'Note', 'state': 'active', 'revision': 2, 'notebook': 'Prediction saved.'},
    ])
    _, receipts = memory_agent.run(model, 'Simulate the board and save the prediction in my notebook.',
        max_rounds=6, daily={'schema': daily_tools.SCHEMA, 'execute': execute},
        conversation=conversation)
    assert execute.call_count == 3
    assert 'select_tools' in exposed[2]
    assert 'read_activity' in exposed[3]
    assert all(r.get('success') for r in receipts)


def test_compacted_history_keeps_plan_conditions_and_executed_directions():
    receipts = [
        {'success': True, 'arguments': {'action': 'game'},
         'tool_arguments': {'action': 'simulate', 'moves': ['left', 'up']},
         'result': {'board': 'START', 'simulation': {'moves': ['left', 'up'],
                     'would_win': True, 'executed': False, 'board': ['PREDICTED']}}},
        {'success': True, 'arguments': {'action': 'game'},
         'tool_arguments': {'action': 'move', 'direction': 'left'},
         'result': {'board': 'ACTUAL', 'state': {'outcome': None}}},
    ]
    summary = memory_agent._action_summary(receipts)
    assert summary[0]['effect']['tested_plan']['starting_board'] == 'START'
    assert summary[0]['effect']['tested_plan']['executed'] is False
    assert summary[1]['effect']['action']['direction'] == 'left'
    assert summary[1]['effect']['board'] == 'ACTUAL'
    assert summary[1]['effect']['state']['outcome'] is None


def test_later_single_step_simulation_does_not_erase_winning_plan():
    receipts = [
        {'success': True, 'arguments': {'action': 'game'},
         'tool_arguments': {'action': 'plan'},
         'result': {'board': 'START', 'simulation': {'moves': ['left', 'up', 'right'],
                     'would_win': True, 'executed': False, 'board': ['WON']}}},
        {'success': True, 'arguments': {'action': 'game'},
         'tool_arguments': {'action': 'move', 'move': 'left'},
         'result': {'board': 'AFTER LEFT', 'state': {'outcome': None}}},
        {'success': True, 'arguments': {'action': 'game'},
         'tool_arguments': {'action': 'simulate', 'moves': ['up']},
         'result': {'board': 'AFTER LEFT', 'simulation': {'moves': ['up'],
                     'would_win': False, 'executed': False, 'board': ['AFTER UP']}}},
    ]
    summary = memory_agent._action_summary(receipts)
    assert summary[0]['effect']['tested_plan']['moves'] == ['left', 'up', 'right']
    assert summary[0]['effect']['tested_plan']['starting_board'] == 'START'
    assert summary[1]['effect']['action']['move'] == 'left'
    assert summary[2]['effect']['tested_plan']['moves'] == ['up']
    assert summary[2]['effect']['tested_plan']['starting_board'] == 'AFTER LEFT'


def test_named_tools_are_visible_before_first_choice_and_remain_after_game_focus():
    model = Mock()
    responses = iter([call('game', action='status'), ('Finished.\nDONE', [])])
    seen = []
    def query(*args, tools, **kwargs):
        seen.append({t['function']['name'] for t in tools})
        return next(responses)
    model.query_tools.side_effect = query
    execute = Mock(return_value={'state': {'game': 'sokoban', 'moves': 0, 'outcome': None}})
    memory_agent.run(model, 'Inspect the game and my notebook.', max_rounds=2,
        daily={'schema': daily_tools.SCHEMA, 'execute': execute}, conversation={'cancelled': lambda: False})
    assert len(seen) == 2
    assert all({'game', 'read_activity', 'update_activity'} <= names for names in seen)
    execute.assert_called_once_with('game', {'action': 'status'})
    assert memory_agent.requested_tool_names('Hello there.') == {'read_body'}


def test_action_result_followup_reads_fresh_body_feedback():
    dialogue = {'exchanges': [{'actions': [{'tool': 'world', 'ok': True}]}]}
    assert memory_agent._turn_needs_grounding(
        'did that work?', {'active': False}, None, dialogue)
    assert not memory_agent._turn_needs_grounding(
        'hello there', {'active': False}, None, dialogue)


def test_model_finish_stops_without_repeating_an_action_or_claiming_task_success():
    model = Mock()
    model.query_tools.side_effect = [call('game', action='status'), call('finish_task')]
    model.query.return_value='The game is unfinished.\nDONE'
    execute = Mock(return_value={'state': {'game': 'sokoban', 'moves': 0, 'outcome': None}})
    answer, receipts = memory_agent.run(model, 'Inspect my game.', max_rounds=8,
        daily={'schema': daily_tools.SCHEMA, 'execute': execute}, conversation={'cancelled': lambda: False})
    assert execute.call_count == 1
    assert model.query_tools.call_count == 2
    assert receipts[-1]['result']['model_reported_finished'] is True
    assert 'unfinished' in answer
    assert model.query.call_count==1
    assert 'unfinished' in model.query.call_args.kwargs['system']


def test_native_rest_answer_continues_until_done_without_regenerating_the_start(monkeypatch):
    monkeypatch.setenv("ASTRA_REPLY_STATUS_REPAIR", "1")
    model=Mock()
    model.query_tools.side_effect=[call('rest',minutes=1),('The rest timer is saved.',[])]
    model.query.return_value='Lying posture is not confirmed yet.\nDONE'
    execute=Mock(return_value={'asleep_at':100,'chosen_until':160,'body_confirmed':False})
    answer,receipts=memory_agent.run(model,'Rest for one minute.',
        daily={'schema':daily_tools.SCHEMA,'execute':execute},conversation={'cancelled':lambda:False})
    assert answer=='The rest timer is saved. Lying posture is not confirmed yet.'
    assert model.query.call_count==1
    assert 'The rest timer is saved.' in str(model.query.call_args)
    execute.assert_called_once_with('rest',{'minutes':1})


@pytest.mark.parametrize('read_step,stamp,expected',[(0,99,'before request'),
    (1,99,'before request'),(1,101,'at or after request'),(1,None,'unknown')])
def test_body_evidence_checks_sensor_time_as_well_as_read_call_order(read_step,stamp,expected):
    from copy import deepcopy
    reading={'success':True,'arguments':{'action':'read_body'},'result':{'sensations':{
        'skeletal':{'available':True,'sampled_at':stamp},'internal':{'available':False}}}}
    action={'success':True,'arguments':{'action':'rest'},'result':{'asleep_at':100,'chosen_until':160}}
    receipts=[reading,action] if read_step==0 else [action,reading]
    original=deepcopy(receipts)
    result=memory_agent.body_evidence_order(receipts)
    assert result['read_called_after_request']==bool(read_step)
    assert result['sample_order']=={'skeletal':expected,'internal':'unknown'}
    assert receipts==original


def test_failed_rest_does_not_supersede_successful_request_or_confirm_a_body_sample():
    receipts=[{'success':True,'arguments':{'action':'rest'},
               'result':{'asleep_at':100,'chosen_until':160}},
              {'success':False,'call':{'name':'rest'},'error':'not saved'}]
    result=memory_agent.body_evidence_order(receipts)
    assert result['latest_body_request']['step']==1
    assert result['sample_order']['skeletal']=='unknown'
    assert not result['read_called_after_request']


def test_rest_model_view_preserves_timer_source_and_verification_without_mutation():
    from copy import deepcopy
    receipt={'success':True,'arguments':{'action':'rest'},'result':{
        'asleep':True,'asleep_at':100,'chosen_until':160,'body_confirmed':False,
        'rest_reason':'Test recovery','recovery_record_id':'episode',
        'verification':'Timer saved; movement is unconfirmed.',
        'renderer_request':{'source':'astra_choice','since':100,'until':160,
                            'explanation':'Test recovery'},'light_mean':120,'dark':False,'quiet':True}}
    original=deepcopy(receipt)
    result=memory_agent._model_receipt(receipt)['result']
    assert result['source']=='astra_choice'
    assert result['asleep_at']==100 and result['chosen_until']==160
    assert result['body_confirmed'] is False
    assert result['verification']==original['result']['verification']
    assert result['recovery_record_id']=='episode'
    assert receipt==original

def test_activity_projection_keeps_saved_text_without_duplicate_argument_text():
    import copy
    text = 'Prediction only. No observation yet. ' * 80
    receipt = {'arguments': {'action': 'update_activity', 'identity': 'note', 'revision': 1, 'notebook': text},
               'tool_arguments': {'action': 'save', 'identity': 'note', 'revision': 1, 'notebook': text},
               'result': {'id': 'note', 'revision': 2, 'notebook': text, 'next_step': 'Read later'},
               'success': True}
    before = copy.deepcopy(receipt)
    view = memory_agent._model_receipt(receipt)
    assert view['result'] == receipt['result']
    assert view['tool_arguments']['identity'] == 'note'
    assert view['tool_arguments']['revision'] == 1
    assert 'notebook' not in view['arguments']
    assert 'notebook' not in view['tool_arguments']
    assert receipt == before


def test_learning_view_preserves_learning_and_source_time_without_unrelated_actions(monkeypatch):
    import copy
    import body_sense
    monkeypatch.setattr(body_sense,'compact',lambda senses:{})
    learning={'measurement_version':6,'retired_estimate_count':11,
              'last_episode':{'updated':True,'observed':{'risk':.3}}}
    receipt={'success':True,'arguments':{'action':'read_body'},
             'tool_arguments':{'detail':'learning'},'result':{
             'actions':[{'action':'take','outcome':'refused','source':'unknown'}],
             'sensations':{'skeletal':{'learning':learning,'available':True,
                 'sampled_at':100,'age_s':1,'publisher_id':'vessel'}}}}
    original=copy.deepcopy(receipt)
    result=memory_agent._model_receipt(receipt)['result']
    assert result['learning']['last_episode']=={'updated':True,'observed':{'mean_balance_deficit':.3}}
    assert result['learning']['retired_estimate_count']==11
    assert result['observation']['sampled_at']==100
    assert 'actions' not in result
    assert 'detail command' in result['other_evidence']
    assert receipt==original


def test_learning_statistics_keep_mean_peak_and_prediction_times_distinct():
    import copy
    learning={'pooled_estimates':[{'action':'speak','effort':.431,'risk':.265}],
        'last_episode':{'predicted':{'effort':.4241,'risk':.2365},
                        'observed':{'effort':.452,'risk':.349,'peak_risk':1},
                        'error':{'effort':.0279,'risk':.1125}}}
    original=copy.deepcopy(learning)
    view=memory_agent._learning_model_view(learning)
    assert view['pooled_estimates'][0]['estimated_mean_balance_deficit']==.265
    last=view['last_episode']
    assert last['predicted']['mean_balance_deficit']==.2365
    assert last['observed']['mean_balance_deficit']==.349
    assert last['observed']['peak_balance_deficit']==1
    assert last['error']['mean_balance_deficit']==.1125
    assert learning==original
