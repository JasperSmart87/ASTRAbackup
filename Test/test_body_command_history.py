import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import daily_tools
import world_state
import memory_agent


@pytest.fixture
def history(tmp_path, monkeypatch):
    monkeypatch.setattr(world_state, 'PATH', tmp_path/'world.sqlite3')
    monkeypatch.setattr(world_state, '_BODY', {})
    monkeypatch.setattr(world_state, 'snapshot', lambda: {
        'body_live':True,'publisher_id':'new-vessel','attention':'palette'})


def event(command='earlier', outcome='looked', publisher='old-vessel', at=100):
    return {'event_id':publisher+':'+str(at), 'at':at, 'command_id':command,
            'action':'attend','target':'ball','source':'astra_choice',
            'publisher_id':publisher,'outcome':outcome}


def save_events(*rows):
    with world_state.database() as db:
        db.executemany('INSERT INTO body_actions VALUES (?,?,?)',
                       [(r['event_id'],r['at'],json.dumps(r)) for r in rows])


def test_historical_completion_survives_restart_and_later_attention(history, monkeypatch):
    save_events(event(outcome='dispatched'),event(at=115))
    # No in-memory command or world observation survives this restart.
    monkeypatch.setattr(world_state, '_BODY', {})
    brain=SimpleNamespace(_last_body_command=None)
    send=Mock(side_effect=AssertionError('History reads must not send commands'))
    monkeypatch.setattr(world_state,'command',send)
    result=daily_tools.execute('read_body',{'detail':'command','command_id':'earlier'},brain=brain)
    assert result['movement_completed'] is True
    assert result['current_state_confirms'] is False
    assert result['movement_requested_now'] is False
    assert result['historical_command']['requested_at'] is None
    assert result['historical_command']['publisher_id']=='old-vessel'
    assert result['record_source']=='renderer_events_only'
    assert 'action_requested_this_turn' not in result
    assert brain._last_body_command is None
    send.assert_not_called()


def test_missing_and_ambiguous_records_are_not_success(history):
    assert world_state.read_command('missing')['found'] is False
    save_events(event(),event(publisher='other-vessel',at=116))
    result=world_state.read_command('earlier')
    assert result['found'] is False
    assert result['reason']=='ambiguous_command_records'


def test_unknown_completion_after_publisher_change_is_not_reported_pending_or_failed(history):
    save_events(event(outcome='dispatched'))
    result=world_state.read_command('earlier')
    assert result['completion_status']=='unconfirmed'
    assert result['outcome'] is None
    assert result['movement_completed'] is False


def test_latest_legacy_attempt_uses_first_event_time_not_late_completion(history):
    save_events(event('old',at=100,outcome='dispatched'),event('new',at=110,outcome='dispatched'),
                event('old',at=120))
    assert world_state.read_command()['historical_command']['command_id']=='new'


def test_new_request_persists_without_a_renderer_event(history, monkeypatch):
    monkeypatch.setattr(world_state,'snapshot',lambda:{'body_live':True,'publisher_id':'owner',
                        'objects':[{'id':'ball','distance_m':2}]})
    response=Mock()
    response.read.return_value=json.dumps({'intents':[{'id':'queued','recipient_publisher':'owner'}]}).encode()
    response.__enter__=Mock(return_value=response)
    response.__exit__=Mock(return_value=False)
    monkeypatch.setattr('urllib.request.urlopen',lambda *a,**k:response)
    # Expire only the tool's wait. The request still exists, with no outcome.
    monkeypatch.setattr(world_state.time,'monotonic',Mock(side_effect=[100,111]))
    result=world_state.command('attend','ball')
    stored=world_state.read_command()
    assert stored['historical_command']==result['command']
    assert stored['record_source']=='saved_request'
    assert stored['completion_status']=='pending'
    assert stored['movement_completed'] is False


def test_wrong_detail_cannot_silently_ignore_requested_command(history):
    with pytest.raises(ValueError,match='detail command'):
        daily_tools.execute('read_body',{'detail':'summary','command_id':'earlier'})


def test_incomplete_id_offers_candidates_without_resolving_or_claiming_failure(history):
    save_events(event('run-18',at=100),event('run-19',at=110))
    result=world_state.read_command('run')
    assert result['found'] is False
    assert result['completion_status']=='unknown'
    assert result['movement_completed'] is None
    assert result['candidate_command_ids']==['run-19','run-18']
    assert [r['historical_command']['command_id'] for r in result['candidate_records']]==['run-19','run-18']
    assert 'historical_command' not in result


def test_model_view_preserves_both_past_success_and_current_difference(history):
    save_events(event())
    result=world_state.read_command('earlier')
    receipt={'arguments':{'action':'read_body'},'tool_arguments':{'detail':'command'},'success':True,'result':result}
    compact=memory_agent._model_receipt(receipt)['result']
    assert compact['historical_command']['completion_status']=='completed'
    assert compact['historical_command']['source']=='astra_choice'
    assert compact['current_observation']['recorded_action_state_observed_now'] is False
    assert compact['current_observation']['same_publisher'] is False
    assert result['movement_completed'] is True
    assert 'current_state_confirms' not in compact


def test_selected_target_without_measured_focus_does_not_confirm_current_attention(history,monkeypatch):
    monkeypatch.setattr(world_state,'snapshot',lambda:{'body_live':True,
        'publisher_id':'old-vessel','attention':'ball','objects':[{'id':'ball','visible':True,'focused':False}]})
    save_events(event())
    result=world_state.read_command('earlier')
    assert result['movement_completed'] is True
    assert result['current_state_confirms'] is False
    monkeypatch.setattr(world_state,'snapshot',lambda:{'body_live':True,
        'publisher_id':'old-vessel','attention':'ball','objects':[{'id':'ball','visible':True,'focused':True}]})
    assert world_state.read_command('earlier')['current_state_confirms'] is True


def test_world_focus_requires_current_visible_geometry(tmp_path,monkeypatch):
    monkeypatch.setattr(world_state,'PATH',tmp_path/'world.sqlite3')
    monkeypatch.setattr(world_state,'_BODY',{})
    base={'position':[0,0],'visible':['ball'],'attention':'ball'}
    for errors, expected in [({},False),({'ball':24.4},False),({'ball':2},True)]:
        world_state.observe({**base,'gaze_error_degrees':errors})
        assert world_state.snapshot()['objects'][0]['focused'] is expected
    world_state.observe({**base,'visible':[],'gaze_error_degrees':{'ball':2}})
    assert world_state.snapshot()['objects'][0]['focused'] is False
    before=world_state._BODY.copy()
    with pytest.raises(ValueError,match='gaze'):
        world_state.observe({**base,'gaze_error_degrees':{'ball':float('nan')}})
    assert world_state._BODY==before
