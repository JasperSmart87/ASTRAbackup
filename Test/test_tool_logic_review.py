"""Contract checks at the native tool boundary; no live Discord or memories."""
import copy
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import daily_tools
import discord_state as ds
from astra_tools import brush
from astra_tools.games import _table, memory_match
from PIL import Image

@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(_table, 'DIR', str(tmp_path/'games'))
    monkeypatch.setattr(ds, 'DIR', str(tmp_path/'discord'))

@pytest.mark.parametrize('extra', [{'move':'flip 2'}, {'direction':'left'}, {'position':True}, {'position':1.5}])
def test_ambiguous_card_moves_do_not_mutate(extra):
    _table.open_game('memory_match', 4)
    before = _table.load()
    args = dict(action='move', position=1)
    args.update(extra)
    with pytest.raises(ValueError): daily_tools.execute('game', args)
    assert _table.load() == before


def test_failed_consider_is_not_successful_observation(monkeypatch):
    _table.open_game('memory_match', 4)
    before = _table.load()
    def broken(*args): raise RuntimeError('test observation failure')
    monkeypatch.setattr(memory_match, 'consider', broken)
    with pytest.raises(ValueError, match='test observation failure'):
        daily_tools.execute('game', {'action':'consider'})
    assert _table.load() == before
    assert _table.moves()[-1]['outcome'] == 'consider_failed'

@pytest.mark.parametrize('reply', ['', '   ', RuntimeError('vision unavailable')])
def test_failed_canvas_vision_cannot_be_claimed_as_a_look(monkeypatch, reply):
    import canvas_state
    state = {'open':True, 'strokes':[], 'width':32, 'height':32}
    before = copy.deepcopy(state)
    monkeypatch.setattr(brush, '_load', lambda:state)
    monkeypatch.setattr(brush, '_render', lambda *args:Image.new('RGB',(32,32),'blue'))
    monkeypatch.setattr(canvas_state, 'last_description', lambda:('', ''))
    client=Mock()
    if isinstance(reply, Exception): client.vision.side_effect=reply
    else: client.vision.return_value=reply
    with pytest.raises(ValueError, match='observation failed'):
        daily_tools.execute('paint', {'command':'look'}, brain=SimpleNamespace(llm=client))
    assert state == before


def test_delivery_is_checked_for_the_specific_outbox_id(monkeypatch):
    monkeypatch.setenv('ASTRA_DISCORD','1')
    monkeypatch.setattr(ds,'bridge_alive',lambda:True)
    ds.set_channels([{'id':'channel1','name':'general'}])
    queued=daily_tools.execute('discord',{'action':'post','channel':'general','text':'Fixture only'})
    oid=queued['outbox_ids'][0]
    def status(): return daily_tools.execute('discord',{'action':'status','outbox_ids':[oid,'missing']})['deliveries']
    assert status()[oid]['status']=='queued' and not status()[oid]['delivered']
    ds.mark(oid,'failed',reason='fixture failure')
    assert status()[oid]['reason']=='fixture failure' and not status()[oid]['delivered']
    ds.mark(oid,'sent',sent_id='discord-message-id')
    assert status()[oid]['delivered'] and status()[oid]['sent_id']=='discord-message-id'
    assert status()['missing']=={'status':'unknown','delivered':False}


def test_action_report_distinguishes_interest_recording_and_discord_queue():
    import action_report
    report=action_report.describe([
        {'arguments':{'action':'interests'},'tool_arguments':{'action':'propose'},'success':True,
         'result':{'id':'i','title':'Patterns','revision':1,'state':'tentative'}},
        {'arguments':{'action':'discord'},'success':True,'result':{'status':'queued','delivered':False}}])
    assert 'Patterns' in report and 'queued' in report and 'not been confirmed' in report


def test_full_native_interest_game_project_cycle(tmp_path, monkeypatch):
    import json, activities, interests, memory_agent
    monkeypatch.setattr(activities, 'PATH', tmp_path/'activities.sqlite3')
    model=Mock()
    def choose(*args, **kwargs):
        n=model.query_tools.call_count
        item=interests.listing()[0] if interests.listing() else None
        if n==1: name, data='interests',dict(action='propose',title='Visual pairs',question='Can I improve recall?')
        elif n==2: name, data='game',dict(action='open',name='memory_match',seed=18)
        elif n in (3,4): name, data='game',dict(action='move',position=n-2)
        elif n==5: name, data='interests',dict(action='review',identity=item['id'],revision=item['revision'],reflection='I observed two cards.',evaluation=1,evidence_steps=[3,4])
        elif n==6: name, data='create_activity',dict(title='Pair practice',purpose='Explore recall',scope='solo',notebook='Two cards observed.',next_step='Continue the saved board.')
        elif n==7: name, data='interests',dict(action='link_project',identity=item['id'],revision=item['revision'],activity_id=activities.listing()[0]['id'])
        else: name, data='finish_task',{}
        return '',[{'id':str(n),'function':{'name':name,'arguments':json.dumps(data)}}]
    model.query_tools.side_effect=choose
    _, receipts=memory_agent.run(model,'Explore interests with a game and a notebook.',max_rounds=8,
        daily={'schema':daily_tools.SCHEMA,'execute':daily_tools.execute,'autonomous':True,'turn_id':'full-cycle'})
    assert not [r for r in receipts if r.get('success') is False]
    saved=interests.listing()[0]
    assert saved['voluntary_reviews']==1 and len(saved['projects'])==1
    assert activities.get(saved['projects'][0])['participants']==[]
    assert _table.load()['state']['attempts']==1
