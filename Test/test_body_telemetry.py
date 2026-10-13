from unittest.mock import Mock
import re
from pathlib import Path
import pytest
import body_telemetry as wire


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    monkeypatch.setattr(wire,'_lease',(None,0))


def packet(identity='first',version=wire.MEASUREMENT_VERSION):
    return {'publisher':{'id':identity},'bodySchema':{'measurementVersion':version}}


def test_old_or_unknown_publishers_cannot_replace_the_current_body():
    writer=Mock(return_value={'recorded':True})
    for p in [packet(version=2),packet(version=3),packet(version=4),packet(version=None),packet(identity=''),{},packet(version=True)]:
        assert not wire.record(p,writer,now=100)[1]['accepted']
    writer.assert_not_called()


def test_single_owner_and_stale_takeover_do_not_mix_two_live_bodies():
    writer=Mock(return_value={'recorded':True})
    assert wire.record(packet(),writer,100)[1]['accepted']
    assert not wire.record(packet('second'),writer,105)[1]['accepted']
    assert wire.record(packet(),writer,108)[1]['accepted']
    assert not wire.record(packet('second'),writer,115)[1]['accepted']
    assert wire.record(packet('second'),writer,119)[1]['accepted']
    assert not wire.record(packet(),writer,120)[1]['accepted']
    assert writer.call_count==3


def test_failed_record_does_not_claim_ownership():
    with pytest.raises(RuntimeError):
        wire.record(packet(),Mock(side_effect=RuntimeError('not recorded')),100)
    assert wire.record(packet('second'),Mock(),101)[1]['accepted']


def test_renderer_and_backend_require_the_same_measurement_version():
    source=(Path(__file__).resolve().parents[1]/'static/js/astra_body_schema.mjs').read_text(encoding='utf-8')
    assert int(re.search(r'BODY_MEASUREMENT_VERSION = (\d+)',source)[1])==wire.MEASUREMENT_VERSION


def test_world_reports_cannot_acquire_or_extend_a_body_lease():
    writer=Mock()
    assert not wire.record_owned(packet(),writer,100)[1]['accepted']
    wire.record(packet(),Mock(),100)
    assert wire.record_owned(packet(),writer,109)[1]['accepted']
    assert not wire.record_owned(packet(),writer,111)[1]['accepted']
    assert not wire.record_owned(packet('second'),writer,105)[1]['accepted']
    writer.assert_called_once()


def test_command_routing_does_not_reassign_old_work_on_takeover():
    wire.record(packet(),Mock(),100)
    old={'id':'command','recipient_publisher':'first'}
    assert wire.routed_intents([old],None,101)==[]
    assert wire.routed_intents([old],'second',101)==[]
    assert wire.routed_intents([old],'first',101)==[old]
    wire.record(packet('second'),Mock(),111)
    assert wire.routed_intents([old],'second',112)==[]
    assert wire.routed_intents([old],'first',112)==[]


def test_world_endpoint_rejects_other_publishers_and_does_not_overwrite_state(monkeypatch,tmp_path):
    import time
    from flask import Flask
    import activity_api,world_state
    monkeypatch.setattr(world_state,'PATH',tmp_path/'world.sqlite3')
    monkeypatch.setattr(world_state,'_BODY',{})
    app=Flask(__name__);app.register_blueprint(activity_api.blueprint)
    client=app.test_client()
    monkeypatch.setattr(wire.time,'monotonic',lambda:100)
    wire.record(packet(),Mock())
    own={'publisher':{'id':'first'},'position':[0,0],'visible':['ball'],'rendered':{'ball':0},
         'action_sources':[{'event_id':'first:1','at':time.time(),'action':'attend','source':'astra_choice','outcome':'looked'}]}
    assert client.post('/api/world/body',json=own).json['ok']
    before=world_state.snapshot()
    for alien in ({**own,'publisher':{'id':'second'},'position':[3,3]}, {'position':[1,1]}):
        assert not client.post('/api/world/body',json=alien).json['ok']
        assert world_state.snapshot()['objects']==before['objects']
    assert [e['publisher_id'] for e in world_state.body_history()]==['first']
    monkeypatch.setattr(wire.time,'monotonic',lambda:111)
    wire.record(packet('second'),Mock())
    assert wire.owner()=='second'
    assert not world_state.snapshot()['body_live']


def test_stream_filters_motor_commands_but_keeps_chat(monkeypatch):
    monkeypatch.setattr(wire,'owner',lambda now=None:'first')
    event={'type':'astra-intent','data':{'ops':[{'recipient_publisher':'first','op':'pose'}]}}
    assert wire.routed_event(event,None) is None
    assert wire.routed_event(event,'second') is None
    assert wire.routed_event(event,'first')==event
    chat={'type':'message','data':{'text':'Example'}}
    assert wire.routed_event(chat,None)==chat
