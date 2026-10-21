import time
import pytest
import daily_tools
import memory_agent
import discord_state as ds

@pytest.fixture
def mirror(tmp_path, monkeypatch):
    monkeypatch.setattr(ds, 'DIR', str(tmp_path/'discord'))
    monkeypatch.setenv('ASTRA_DISCORD','1')
    monkeypatch.setattr(ds, 'bridge_alive', lambda:True)
    ds.set_channels([{'id':'22','name':'general','guild_id':'11'}])
    ds.append_inbox({'id':'44','channel':'general','channel_id':'22','guild_id':'11',
                     'author':'Tester','author_id':'33','is_dm':False,'text':'Hello','ts':time.time()})
    return ds


def test_discord_is_native_and_selectable():
    assert 'discord' in memory_agent.requested_tool_names('Read Discord')
    assert memory_agent.TOOL_GROUPS['discord']=={'discord','discord_voice','discord_voice_leave'}
    assert 'discord' in {s['function']['name'] for s in daily_tools.SCHEMA}

@pytest.mark.parametrize('action,args',[
    ('post',{'channel':'general','text':'Hello'}),
    ('reply',{'message_id':'44','text':'Hello'}),
    ('react',{'message_id':'44','emoji':'👍'}),   # Wren 21 Oct 2026: a real emoji, so ASTRA_DISCORD_REACT_GUARD on or off queues it
])
def test_native_actions_queue_once_without_claiming_delivery(mirror, action, args):
    result=daily_tools.execute('discord',dict(action=action,**args))
    assert result['status']=='queued' and result['delivered'] is False
    assert len(mirror.outbox())==1
    assert result['outbox_ids']==[mirror.outbox()[0]['oid']]


def test_disabled_and_offline_cannot_queue(mirror,monkeypatch):
    monkeypatch.setenv('ASTRA_DISCORD','0')
    with pytest.raises(ValueError,match='disabled'):
        daily_tools.execute('discord',{'action':'post','channel':'general','text':'Hi'})
    monkeypatch.setenv('ASTRA_DISCORD','1')
    monkeypatch.setattr(ds,'bridge_alive',lambda:False)
    with pytest.raises(ValueError,match='offline'):
        daily_tools.execute('discord',{'action':'post','channel':'general','text':'Hi'})
    assert mirror.outbox()==[]


def test_unknown_channel_is_failure_not_a_claimed_post(mirror):
    with pytest.raises(ValueError):
        daily_tools.execute('discord',{'action':'post','channel':'missing','text':'Hi'})
    assert mirror.outbox()==[]


def test_read_does_not_queue(mirror):
    result=daily_tools.execute('discord',{'action':'read','channel':'general'})
    assert 'Hello' in result['text']
    assert mirror.outbox()==[]
