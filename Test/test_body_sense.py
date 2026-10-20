from types import SimpleNamespace
from unittest.mock import Mock
import json
import pytest
import body_sense as sense
import daily_tools


def packet(at=100,effort=.4):
    return sense.from_states({'present':True,'ts':at,'posture':{'name':'standing'},
        'effort':effort,'fatigue':{'leftShoulder':.3},'support':{'stable':True},
        'efference':{'agency':.2,'said':'Not my body.'}},
        {'present':True,'ts':at,'intero':{'energy':.7,'muscle':.4}},at+1)


@pytest.mark.parametrize('stamp',[None,1,200,float('nan'),True])
def test_missing_old_future_or_invalid_body_is_unknown(stamp):
    state={'present':True,'ts':stamp,'posture':{'name':'standing'},'intero':{'energy':0}}
    result=sense.from_states(state,state,100)
    assert not result['skeletal']['available'] and not result['internal']['available']
    assert 'posture' not in result['skeletal'] and 'levels' not in result['internal']
    assert sense.compact(result)=={'skeletal_available':False,'internal_available':False}


def test_skeletal_and_internal_channels_expire_independently():
    result=sense.from_states({'present':True,'ts':99,'effort':.4},
                             {'present':True,'ts':1,'intero':{'energy':0}},100)
    assert result['skeletal']['available'] and not result['internal']['available']
    assert 'internal_levels' not in sense.compact(result)


def test_prediction_scores_do_not_claim_action_authorship_or_repeat_body_templates():
    result=packet()
    assert result['skeletal']['prediction']=={'prediction_accuracy':.2}
    assert 'Not my body' not in json.dumps(result)


def test_learned_costs_and_pre_update_errors_reach_native_model_without_body_narration():
    import memory_agent
    learned={'known':[{'id':'wave','effort':.2,'risk':.1,'times':7,
        'prediction_error':{'samples':4,'effort_error_ema':.08,'risk_error_ema':.02}}],
        'contextual':[{'id':'wave','effort':.15,'risk':.03,'times':3,'starting_posture':'standing'}],
        'lastLearning':{'id':'wave','starting_posture':'standing','predicted':{'effort':.3},
            'observed':{'effort':.1},'error':{'effort':-.2},'updated':True,'completed':True},
        'said':'I certainly have conscious feelings.'}
    senses=sense.from_states({'present':True,'ts':100,'schema':learned}, {},101)
    receipt={'success':True,'call':{'name':'read_body'},'tool_arguments':{'detail':'learning'},
             'result':{'sensations':senses}}
    view=memory_agent._model_receipt(receipt)['result']['learning']
    assert view['pooled_estimates'][0]['prediction_error']['peak_effort_absolute_error_ema']==.08
    assert view['current_posture_estimates'][0]['starting_posture']=='standing'
    assert view['last_episode']['predicted']['peak_effort']==.3
    assert view['last_episode']['error']['peak_effort']==-.2
    assert 'conscious feelings' not in json.dumps(view)
    assert sense.compact(senses)['body_learning']['reported_actions']==1
    stale=sense.from_states({'present':True,'ts':1,'schema':learned},{},101)
    assert 'learning' not in stale['skeletal']


def test_invalid_learning_values_cannot_be_reported_as_accuracy():
    view=sense.learning_view({'known':[{'id':'wave','times':1,'effort':float('nan'),
        'prediction_error':{'samples':True,'effort_error_ema':float('inf')}},
        {'id':'idle','times':0}], 'lastLearning':{'id':'wave','predicted':{'effort':True}}})
    assert view['pooled_estimates']==[{'action':'wave','times':1,'prediction_error':{}}]
    assert view['last_episode']['predicted']=={}
    json.dumps(view,allow_nan=False)


def test_deltas_and_contacts_use_recent_samples_only():
    skeleton={'present':True,'ts':100,'effort':.6,'history':[
        {'ts':1,'effort':.1},{'ts':98,'effort':.4},{'ts':100,'effort':.6}]}
    internal={'present':True,'ts':100,'intero':{'energy':.5},'contacts':[
        {'at':-100,'kind':'tap'},{'at':99,'kind':'press','zone':'hand','reward':.3},{'at':101,'kind':'future'}]}
    result=sense.from_states(skeleton,internal,100)
    assert result['skeletal']['recent_change']=={'over_s':2,'delta':{'effort':.2}}
    assert [c['kind'] for c in result['internal']['recent_contact']]==['press']
    assert result['internal']['recent_contact'][0]['reward']==.3


def test_action_feedback_waits_for_measurements_after_the_request():
    before=packet(100,.4)
    assert sense.compare(before,packet(101,.6),102)['status']=='awaiting_fresh_feedback'
    feedback=sense.compare(before,packet(103,.6),102)
    assert feedback['status']=='observed'
    assert feedback['changes']['skeletal']['load']['effort']==.2


@pytest.mark.parametrize('bad',[3,True,{},'invalid'])
def test_invalid_contact_collections_are_ignored(bad):
    result=sense.from_states({'present':True,'ts':100,'selfTouch':bad},
        {'present':True,'ts':100,'contacts':bad},100)
    assert result['skeletal']['self_contact']==[]
    assert result['internal']['recent_contact']==[]


def test_invalid_contact_fields_cannot_enter_model_packet():
    result=sense.from_states({}, {'present':True,'ts':100,'contacts':[
        {'at':99,'kind':'tap','intensity':float('nan'),'by':{'invalid':True}}]},100)
    events=result['internal']['recent_contact']
    assert len(events)==1
    event=events[0]
    assert event['at']==99 and event['kind']=='tap' and event['age_s']==1
    assert event['evidence']=='recorded digital contact event'
    assert event['by']=='unidentified' and event['source']=='unknown (legacy contact)'
    assert 'intensity' not in event and 'meaning' not in event
    json.dumps(result,allow_nan=False)


def test_read_body_refreshes_feedback_and_retains_command_author(monkeypatch):
    import world_state
    monkeypatch.setattr(sense,'read',lambda:packet(103,.6))
    monkeypatch.setattr(world_state,'body_history',lambda **kw:[])
    brain=SimpleNamespace(_last_body_command={'command_id':'a','requested_at':102,
        'source':'astra_choice','movement_completed':False,'body_before':packet(100,.4)})
    result=daily_tools.execute('read_body',{},brain=brain)
    assert result['body_feedback']['status']=='observed'
    assert not result['action_requested_this_turn']['movement_completed']
    assert result['action_requested_this_turn']['source']=='astra_choice'
    assert 'body_before' not in result['action_requested_this_turn']


def test_world_action_keeps_before_snapshot_and_reports_only_observed_feedback(monkeypatch):
    import world_state
    monkeypatch.setattr(sense,'read',Mock(side_effect=[packet(100,.4),packet(103,.6)]))
    command={'command_id':'a','requested_at':102,'source':'astra_choice'}
    monkeypatch.setattr(world_state,'tool',lambda **kw:{'command':command,'completed':False})
    brain=SimpleNamespace()
    result=daily_tools.execute('world',{'action':'attend','identity':'ball'},brain=brain)
    assert result['body_feedback']['changes']['skeletal']['load']['effort']==.2
    assert not brain._last_body_command['movement_completed']


def _present_block(system):
    import json
    import grounded_present as gp
    part = next(line for line in system.split('\n') if gp.HEADER in line)
    return json.loads(part.split(gp.HEADER, 1)[1])


@pytest.mark.parametrize('present_on', [True, False])
def test_native_conversation_gets_compact_body_without_an_extra_model_call(monkeypatch, present_on):
    """The first generation sees her body (effort, fatigue, energy) with no extra model call. Milestone A: through the
    grounded present, each value with its status; with ASTRA_GROUNDED_PRESENT=0, through the earlier body_now copy."""
    import memory_agent
    import watch_memory
    monkeypatch.setenv('ASTRA_GROUNDED_PRESENT', '1' if present_on else '0')
    monkeypatch.setattr(sense,'read',lambda:packet())
    monkeypatch.setattr(watch_memory,'conversation_evidence',lambda:{'active':False})
    model=Mock()
    model.query_tools.return_value=('I have answered.\nDONE',[])
    memory_agent.run(model,'How is your body?',conversation={'cancelled':lambda:False})
    system=model.query_tools.call_args.kwargs['system']
    if present_on:
        body=_present_block(system)['body']
        assert body['subject']=='Astra (simulated body)' and body['freshness']=='current' and body['source']=='reading at turn start'
        assert body['effort']==_effort(.4,'working')
        assert body['fatigue']==_fatigue(body['fatigue']['channels'],{'leftShoulder':.3},{'leftShoulder':'a little tired'})
        assert _energy_ok(body['energy_reserve'],.7,'good')
        assert 'body_now' not in system
    else:
        from Test.native_prompt_evidence import application_context
        context=application_context(model.query_tools.call_args.kwargs)
        assert 'body_now' in context
        assert 'leftShoulder' in __import__('json').dumps(context['body_now']) and 'internal_levels' in context['body_now']
        assert 'leftShoulder' not in system
    assert model.query_tools.call_count==1
    model.query.assert_not_called()


@pytest.mark.parametrize('present_on', [True, False])
def test_reply_continuation_keeps_initial_body_evidence(monkeypatch, present_on):
    """The reply and its continuation keep the body as read at turn start (effort .4), not a later sample (.8);
    the body is read once. Milestone A: the frozen present carries it; switch off: body_at_turn_start does."""
    import memory_agent
    import watch_memory
    monkeypatch.setenv('ASTRA_GROUNDED_PRESENT', '1' if present_on else '0')
    body_read=Mock(side_effect=[packet(100,.4),packet(101,.8)])
    monkeypatch.setattr(sense,'read',body_read)
    monkeypatch.setattr(watch_memory,'conversation_evidence',lambda:{'active':False})
    monkeypatch.setattr(watch_memory,'read_source',lambda:{'window_title':'Example'})
    model=Mock()
    call={'type':'function','function':{'name':'read_watch_source','arguments':'{}'}}
    model.query_tools.side_effect=[('',[call]),('The source is Example.',[])]
    model.query.side_effect=['The title is Example.','DONE']
    memory_agent.run(model,'Read the source.',conversation={'cancelled':lambda:False})
    assert body_read.call_count==1
    for query in model.query.call_args_list:
        evidence=__import__('json').loads(query.kwargs['system'].split('\nEvidence: ',1)[1].splitlines()[0])
        if present_on:
            assert 'body_at_turn_start' not in evidence
            assert evidence['present']['body']['effort']=={'value':.4,'status':'reported'}
            assert evidence['present']['body']['source']=='reading at turn start' and evidence['present']['body']['sampled_at']==100
        else:
            assert evidence['body_at_turn_start']['effort']==0.4


@pytest.mark.parametrize('present_on', [True, False])
def test_no_tool_speech_continuation_retains_body_packet(monkeypatch, present_on):
    """A no-tool answer's continuation still carries the body read at turn start with its value."""
    import memory_agent
    import watch_memory
    monkeypatch.setenv('ASTRA_GROUNDED_PRESENT', '1' if present_on else '0')
    monkeypatch.setattr(sense,'read',lambda:packet())
    monkeypatch.setattr(watch_memory,'conversation_evidence',lambda:{'active':False})
    model=Mock()
    model.query_tools.return_value=('My reported effort is 0.4.',[])
    model.query.return_value='DONE'
    memory_agent.run(model,'How is your body?',conversation={'cancelled':lambda:False})
    assert model.query.called
    for query in model.query.call_args_list:
        system=query.kwargs['system']
        if present_on:
            assert '"present"' in system and 'body_at_turn_start' not in system
            evidence=__import__('json').loads(system.split('\nEvidence: ',1)[1].splitlines()[0])
            assert evidence['present']['body']['effort']==_effort(.4,'working') and evidence['present']['path']=='no_tool_continuation'
        else:
            assert 'body_at_turn_start' in system and '"effort": 0.4' in system


def test_repeated_body_reads_keep_latest_full_sample_and_leave_journal_unchanged():
    import memory_agent
    history=[{'role':'user','content':'Read twice.'}]
    for effort in (.4,.8):
        history.extend([{'role':'assistant','content':''},
            {'role':'tool','name':'read_body','content':json.dumps({'success':True,
                'result':{'sensations':packet(effort=effort),'body_feedback':{'status':'observed'}}})}])
    original=json.dumps(history)
    compact=memory_agent._recent_tool_history(history)
    assert json.loads(compact[2]['content'])['superseded']
    assert json.loads(compact[4]['content'])['result']['sensations']['skeletal']['load']['effort']==.8
    assert json.dumps(history)==original
    history[4]['content']=json.dumps({'success':False,'error':'Unavailable'})
    assert memory_agent._recent_tool_history(history)==history


@pytest.mark.parametrize('question',[
    'Use world to attend to the ball.',
    'Look at the palette and check your body.',
])
def test_explicit_body_actions_are_available_before_first_model_choice(monkeypatch,question):
    import memory_agent
    import watch_memory
    monkeypatch.setattr(sense,'read',lambda:packet())
    monkeypatch.setattr(watch_memory,'conversation_evidence',lambda:{'active':False})
    model=Mock()
    model.query_tools.return_value=('DONE',[])
    memory_agent.run(model,question,daily={'schema':daily_tools.SCHEMA},
                     conversation={'cancelled':lambda:False})
    names={tool['function']['name'] for tool in model.query_tools.call_args_list[0].kwargs['tools']}
    assert {'world','read_body'} <= names
    assert 'game' not in names


@pytest.mark.parametrize('version',[None,1,7,True])
def test_learning_does_not_label_old_or_unknown_risk_as_current_measure(version):
    result=sense.learning_view({'measurementVersion':version})
    assert 'older or unrecognized measurement rules' in result['meaning']
    assert 'Risk is mean normalized' not in result['meaning']


@pytest.mark.parametrize('version',[2,3,4,5,6])
def test_learning_describes_current_balance_measure_and_retired_estimates(version):
    result=sense.learning_view({'measurementVersion':version,'retiredEstimateCount':7})
    assert 'Risk is mean normalized balance-margin deficit' in result['meaning']
    assert result['retired_estimate_count']==7


@pytest.mark.parametrize('old_version,new_version',[(2,3),(None,3),(3,None)])
def test_action_feedback_does_not_compare_different_measurement_rules(old_version,new_version):
    before,after=packet(100,.8),packet(103,.2)
    before['skeletal']['learning']={'measurement_version':old_version}
    after['skeletal']['learning']={'measurement_version':new_version}
    result=sense.compare(before,after,102)
    assert result['status']=='measurement_changed'
    assert result['changes']=={}
    assert result['readings']==[]
    assert not result['cause_established']


def test_native_body_view_preserves_scale_and_delta_meaning():
    import memory_agent
    senses=packet()
    senses['scales']={'effort_and_fatigue':'1 is the upper bound, not slight.',
                      'deltas':'Changes do not establish causes.'}
    receipt={'arguments':{'action':'read_body'},'tool_arguments':{'detail':'summary'},
             'result':{'sensations':senses},'success':True}
    result=memory_agent._model_receipt(receipt)
    assert result['result']['sensations']['scale_meaning']==senses['scales']


def test_explicit_rest_exposes_tools_without_executing_or_loading_other_groups():
    import memory_agent
    names=memory_agent.requested_tool_names('Decide whether rest would help.')
    assert {'read_body','rest','wake_state'} <= names
    assert 'game' not in names
    assert 'rest' not in memory_agent.requested_tool_names('How is your shoulder?')


def test_compact_body_keeps_reserve_and_fatigue_scale_next_to_the_values():
    senses=packet()
    senses['internal']['levels']['energy']=.001
    senses['skeletal']['fatigue']['leftShoulder']=1
    view=sense.compact(senses)
    assert view['energy_reserve']['quantity']=='available energy reserve'
    assert view['energy_reserve']['scale_position']=='near lower bound'
    assert view['fatigue_scale']['leftShoulder']['scale_position']=='near upper bound'
    assert view['fatigue_scale']['leftShoulder']['value']==1
    assert view['energy_reserve']['value']==.001


@pytest.mark.parametrize('effort,position',[(.407,'between bounds'),(.97,'near upper bound'),
                                         (.02,'near lower bound'),(None,'unknown')])
def test_effort_scale_is_independent_of_maximum_shoulder_fatigue(effort,position):
    import memory_agent
    senses=packet(effort=effort)
    senses['skeletal']['fatigue']['leftShoulder']=1
    receipt={'success':True,'arguments':{'action':'read_body'},
             'tool_arguments':{'detail':'summary'},'result':{'sensations':senses}}
    view=memory_agent._model_receipt(receipt)['result']['sensations']
    assert view['effort_scale']['value']==effort
    assert view['effort_scale']['scale_position']==position
    assert view['fatigue_scale']['leftShoulder']['scale_position']=='near upper bound'
    assert view['effort_scale']['quantity']=='current effort'


@pytest.mark.parametrize('value,position',[(0,'near lower bound'),(.05,'near lower bound'),
    (.051,'between bounds'),(.949,'between bounds'),(.95,'near upper bound'),
    (1,'near upper bound'),(None,'unknown'),(True,'unknown'),(-1,'unknown')])
def test_normalized_scale_bounds_are_explicit_and_missing_is_not_zero(value,position):
    assert sense.normalized_reading(value,'joint fatigue')['scale_position']==position


def test_body_feedback_cannot_compare_different_vessels_with_the_same_calibration():
    before,after=packet(100),packet(103)
    for channel in ('skeletal','internal'):
        before[channel]['publisher_id']='first'
        after[channel]['publisher_id']='second'
    feedback=sense.compare(before,after,101)
    assert feedback['status']=='publisher_changed'
    assert feedback['changes']=={}
    assert not feedback['cause_established']


def test_sample_span_is_not_mislabeled_as_elapsed_time_since_request():
    feedback=sense.compare(packet(99),packet(103),101)
    assert feedback['intervals']['skeletal']=={'baseline_before_request_s':2,
        'sample_after_request_s':2,'sample_span_s':4}
    assert sense.feedback_view(feedback)['intervals']==feedback['intervals']


# ASTRA_BODY_WORDS (batch 20261013-2310-bodyroom): with the switch on, the present says levels in words and keeps
# the exact value for read_body; with it 0, the decimals as before. Each expectation names both forms exactly.
def _words_on():
    import os  # noqa: PLC0415
    return os.environ.get('ASTRA_BODY_WORDS', '1') != '0'


def _effort(value, words):
    return ({'words': words, 'status': 'reported', 'exact': 'read_body gives the exact value'} if _words_on()
            else {'value': value, 'status': 'reported'})


def _energy_ok(reading, value, words):
    if _words_on():
        return reading == {'words': words, 'status': 'reported', 'exact': 'read_body gives the exact value',
                           'meaning': 'available simulated reserve'}
    return reading['value'] == value and reading['status'] == 'reported'


def _fatigue(channels, highest, words):
    if _words_on():
        return {'status': 'reported', 'channels': channels, 'most_tired': words, 'exact': 'read_body gives the exact values'}
    return {'status': 'reported', 'channels': channels, 'highest': highest}
