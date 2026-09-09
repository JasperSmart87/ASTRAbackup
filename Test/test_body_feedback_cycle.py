import json
from types import SimpleNamespace
from unittest.mock import Mock

import body_sense
import daily_tools
import world_state


def sample(at, effort):
    return body_sense.from_states({'present':True,'ts':at,'effort':effort}, {}, at)


def test_chosen_rest_replaces_old_body_command_and_checks_its_own_observation_interval(monkeypatch):
    import recovery_memory
    import waking_mind
    before=sample(99,.9)
    after=sample(103,.2)
    monkeypatch.setattr(body_sense,'read',Mock(side_effect=[before,after]))
    monkeypatch.setattr(waking_mind,'request_rest',lambda **kw:{'asleep_at':100,'chosen_until':160})
    monkeypatch.setattr(waking_mind,'renderer_rest',lambda:{'reason':'chosen_rest','source':'astra_choice'})
    monkeypatch.setattr(recovery_memory,'start',lambda *a:'recorded-rest')
    monkeypatch.setattr(world_state,'body_history',lambda **kw:[])
    outcome=Mock(side_effect=AssertionError('Timed rest is not a world-object command'))
    monkeypatch.setattr(world_state,'command_outcome',outcome)
    brain=SimpleNamespace(_last_body_command={'command_id':'old','action':'attend','target':'ball'})
    result=daily_tools.execute('rest',{'minutes':1},brain=brain)
    assert not result['body_confirmed']
    sensed=daily_tools.execute('read_body',{},brain=brain)
    own=sensed['action_requested_this_turn']
    assert own['action']=='rest' and own['source']=='astra_choice'
    assert own['completion_status']=='timer_saved'
    assert not own['movement_completed']
    assert own['recovery_record_id']=='recorded-rest'
    assert sensed['body_feedback']['sample_times']['skeletal']=={'before':99,'after':103}
    assert not sensed['body_feedback']['cause_established']
    outcome.assert_not_called()


def test_saved_outcome_survives_unrelated_last_action_and_later_dispatch(monkeypatch,tmp_path):
    monkeypatch.setattr(world_state,'PATH',tmp_path/'world.sqlite3')
    monkeypatch.setattr(world_state,'_BODY',{})
    command={'command_id':'own','target':'ball','action':'attend','requested_at':100}
    events=[{'event_id':'1','at':101,'command_id':'own','target':'ball','action':'attend','source':'astra_choice','outcome':'unseen'},
            {'event_id':'2','at':102,'command_id':'other','target':'ball','action':'attend','source':'astra_choice','outcome':'looked'},
            {'event_id':'3','at':103,'command_id':'own','target':'ball','action':'attend','source':'astra_choice','outcome':'dispatched'}]
    world_state.observe({'position':[0,0],'action_sources':events})
    result=world_state.command_outcome(command,{'body_live':True,'attention':'ball','last_body_action':{
        'at':102,'command_id':'other','id':'ball','verb':'attend','outcome':'looked'}})
    assert result['outcome']=='unseen'
    assert result['completion_status']=='rejected' and not result['movement_completed']
    older_did={'body_live':True,'attention':'ball','last_body_action':{
        'at':100.5,'command_id':'own','id':'ball','verb':'attend','outcome':'looked'}}
    assert world_state.command_outcome(command,older_did)['outcome']=='unseen'
    assert world_state.command_outcome({**command,'command_id':'missing'}, {})['completion_status']=='pending'


def test_read_body_refreshes_delayed_command_outcome(monkeypatch):
    monkeypatch.setattr(body_sense,'read',lambda:sample(103,.6))
    monkeypatch.setattr(world_state,'body_history',lambda **kw:[])
    monkeypatch.setattr(world_state,'command_outcome',lambda command:{'outcome':'unseen','completion_status':'rejected','movement_completed':False})
    command={'command_id':'own','target':'ball','action':'attend','requested_at':100,
             'body_before':sample(99,.4),'source':'astra_choice','outcome':None}
    result=daily_tools.execute('read_body',{},brain=SimpleNamespace(_last_body_command=command))
    assert result['action_requested_this_turn']['outcome']=='unseen'
    assert result['action_requested_this_turn']['completion_status']=='rejected'


def test_later_body_motion_does_not_erase_recorded_completion(monkeypatch):
    monkeypatch.setattr(world_state,'body_history',lambda **kw:[{'at':101,'action':'attend','target':'ball','outcome':'looked'}])
    result=world_state.command_outcome({'command_id':'own','target':'ball','action':'attend','requested_at':100},
                                     {'body_live':False,'attention':None})
    assert result['movement_completed'] and result['completion_status']=='completed'
    assert not result['current_state_confirms']


def test_command_feedback_waits_for_new_sample_then_keeps_that_interval(monkeypatch):
    now=[100.5]
    clock=SimpleNamespace(time=lambda:now[0],monotonic=lambda:now[0],sleep=lambda dt:now.__setitem__(0,now[0]+dt))
    monkeypatch.setattr(body_sense,'time',clock)
    read=Mock(return_value=sample(100.6,.6))
    monkeypatch.setattr(body_sense,'read',read)
    command={'requested_at':100.1,'body_before':sample(100,.4)}
    feedback,_=body_sense.command_feedback(command,sample(100,.4))
    assert read.call_count==1
    assert feedback['sample_times']['skeletal']=={'before':100,'after':100.6}
    assert feedback['changes']['skeletal']['load']['effort']==.2
    assert not feedback['cause_established']
    fixed,_=body_sense.command_feedback(command,sample(105,.9))
    assert fixed==feedback and read.call_count==1


def test_missing_baseline_and_cancelled_feedback_do_not_poll(monkeypatch):
    read=Mock(side_effect=AssertionError('Must not poll'))
    monkeypatch.setattr(body_sense,'read',read)
    empty=body_sense.from_states({}, {}, 100)
    feedback,_=body_sense.command_feedback({'requested_at':100,'body_before':empty},sample(101,.4))
    assert feedback['status']=='unavailable_baseline'
    feedback,_=body_sense.command_feedback({'requested_at':100,'body_before':sample(99,.4)},sample(99,.4),cancelled=lambda:True)
    assert feedback['status']=='awaiting_fresh_feedback'


def test_queued_command_cannot_claim_feedback_before_actual_dispatch():
    command={'requested_at':100,'body_before':sample(99,.4),'dispatched_at':None}
    feedback,_=body_sense.command_feedback(command,sample(104,.7))
    assert feedback['status']=='awaiting_dispatch' and not feedback['changes']
    command['dispatched_at']=105
    feedback,_=body_sense.command_feedback(command,sample(104,.7),cancelled=lambda:True)
    assert feedback['status']=='awaiting_fresh_feedback'
    feedback,_=body_sense.command_feedback(command,sample(106,.8))
    assert feedback['status']=='observed'
    assert feedback['sample_times']['skeletal']['after']>command['dispatched_at']


def test_model_comparison_separates_decrease_from_negative_body_level():
    feedback=body_sense.compare(sample(99,.6),sample(102,.4),100)
    view=body_sense.feedback_view(feedback)
    assert view['selected_measurements']==[{'signal':'skeletal.load.effort','before':.6,'after':.4,'change':-.2}]
    assert view['causal_status']=='unknown'
    assert feedback['changes']['skeletal']['load']['effort']==-.2


def test_model_report_is_compact_with_explicit_detail_and_keeps_original():
    import memory_agent
    senses=sample(100,.8)
    senses['skeletal']['joints']={f'joint{i}':{'at':20,'rate':.2,'strain':.8} for i in range(24)}
    row={'arguments':{'action':'read_body'},'tool_arguments':{},'success':True,
         'result':{'sensations':senses,'body_feedback':{'status':'observed','cause_established':False}}}
    original=json.dumps(row)
    view=memory_agent._model_receipt(row)
    assert len(json.dumps(view)) < len(original)*.6
    assert view['result']['sensations']['effort']==.8
    assert not view['result']['body_feedback']['cause_established']
    assert json.dumps(row)==original
    row['tool_arguments']['detail']='joints'
    assert len(memory_agent._model_receipt(row)['result']['sensations']['joints'])==24


def test_duplicate_body_command_reuses_result_but_explicit_retry_can_dispatch(monkeypatch):
    command={'command_id':'own','target':'ball','action':'attend','requested_at':100,
             'body_before':sample(99,.4),'source':'astra_choice'}
    brain=SimpleNamespace(_last_body_command=command)
    monkeypatch.setattr(body_sense,'read',lambda:sample(103,.6))
    monkeypatch.setattr(world_state,'command_outcome',lambda c:{'movement_completed':False,
        'completion_status':'rejected','outcome':'unseen','dispatched_at':101})
    tool=Mock(return_value={'command':{k:v for k,v in command.items() if k!='body_before'},'completed':False})
    monkeypatch.setattr(world_state,'tool',tool)
    result=daily_tools.execute('world',{'action':'attend','identity':'ball'},brain=brain)
    assert result['reused_command'] and not result['queued']
    assert result['command']['command_id']=='own'
    tool.assert_not_called()
    daily_tools.execute('world',{'action':'attend','identity':'ball','retry':True},brain=brain)
    tool.assert_called_once_with(action='attend',identity='ball')
