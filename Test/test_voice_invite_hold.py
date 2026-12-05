"""ASTRA_VOICE_INVITE_HOLD / ASTRA_VOICE_INVITE_PREEMPT, both switch states.
Disposable stores only; no Discord SDK, model or transport."""
import time
import pytest

import daily_agenda
import discord_voice_choice as voice
from test_native_voice_choice_integration import room  # noqa: F401
from test_voice_owner_invite import owner_book, OWNER, OTHER  # noqa: F401

NEW = {'id': '44', 'display_name': 'Newcomer'}


@pytest.fixture
def switches(monkeypatch):
    def set_(v):
        monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', '1')
        monkeypatch.setenv('ASTRA_VOICE_INVITE_HOLD', v)
        monkeypatch.setenv('ASTRA_VOICE_INVITE_PREEMPT', v)
    return set_


@pytest.mark.parametrize('switch', ['1', '0'])
def test_room_change_with_owner_still_there(room, owner_book, switches, switch):
    switches(switch)
    room.publish(humans=[OWNER, OTHER])
    offered = voice.offer()
    room.publish(humans=[OWNER, OTHER, NEW])  # someone else joins: digest changes
    pending = voice.view()['pending']
    if switch == '1':
        assert pending and pending['choice_id'] == offered['choice_id']
        assert voice.choose(offered['choice_id'], 'join', 'yes')['accepted']
    else:
        assert pending is None
        with pytest.raises(voice.ChoiceRefused):
            voice.choose(offered['choice_id'], 'join', 'yes')


@pytest.mark.parametrize('switch', ['1', '0'])
def test_owner_leaving_still_cancels(room, owner_book, switches, switch):
    switches(switch)
    room.publish(humans=[OWNER, OTHER])
    offered = voice.offer()
    room.publish(humans=[OTHER])
    assert voice.view()['pending'] is None
    with pytest.raises(voice.ChoiceRefused):
        voice.choose(offered['choice_id'], 'join', 'yes')


def test_new_bridge_instance_still_cancels(room, owner_book, switches):
    switches('1')
    room.publish(humans=[OWNER, OTHER])
    voice.offer()
    room.publish(instance_id='b' * 32)
    assert voice.view()['pending'] is None


@pytest.mark.parametrize('switch', ['1', '0'])
def test_rolling_expiry_while_owner_stays(room, owner_book, switches, switch):
    switches(switch)
    room.publish(humans=[OWNER, OTHER])
    offered = voice.offer()
    t0 = offered['created_at']
    if switch == '0':
        assert offered['expires_at'] == pytest.approx(t0 + voice.CHOICE_TTL)
        return
    assert offered['expires_at'] == pytest.approx(t0 + voice.OWNER_HOLD_S)
    time.sleep(0.05)
    room.publish()  # fresh, unchanged observation renews
    renewed = voice.view()['pending']['expires_at']
    assert renewed > offered['expires_at']
    # action from a held offer keeps the 60 s claim window
    res = voice.choose(offered['choice_id'], 'join', 'yes')
    act = voice.view()['actions'][0]
    assert act['action_id'] == res['action_id'] and act['expires_at'] <= time.time() + voice.CHOICE_TTL + 1


def test_offer_without_owner_keeps_60s(room, owner_book, switches):
    switches('1')
    offered = voice.offer()
    assert offered['expires_at'] == pytest.approx(offered['created_at'] + voice.CHOICE_TTL)
    room.publish(humans=[OTHER, NEW])
    assert voice.view()['pending'] is None


@pytest.mark.parametrize('switch', ['1', '0'])
def test_solo_turn_wraps_up_for_owner_invite(room, owner_book, switches, switch, caplog, monkeypatch):
    switches(switch)
    monkeypatch.setattr(daily_agenda, '_OWNER_WAIT_LOG_AT', [0.0])
    room.publish(humans=[OWNER, OTHER])
    voice.offer()
    with caplog.at_level('INFO'):
        waiting = daily_agenda.owner_invite_waiting(log_it=True)
    if switch == '1':
        assert waiting is True
        assert 'owner invite waiting: her solo activity is wrapping up' in caplog.text
        caplog.clear()
        with caplog.at_level('INFO'):
            daily_agenda.owner_invite_waiting(log_it=True)
        assert 'owner invite waiting' not in caplog.text  # rate-limited
    else:
        assert waiting is False


def test_solo_turn_round_boundary_yields(room, owner_book, switches, monkeypatch):
    """The real step(): memory_agent is handed an interrupted() that turns True
    once the owner's invitation is pending, and the turn ends 'opportunity_withdrawn'."""
    switches('1')
    seen = {}
    import memory_agent
    def fake_run(llm, prompt, **kw):
        daily = kw['daily']
        seen['voice_choice'] = daily['voice_choice']
        seen['before'] = daily['interrupted']()
        room.publish(humans=[OWNER, OTHER]); voice.offer()
        seen['after'] = daily['interrupted']()
        return '', []
    monkeypatch.setattr(memory_agent, 'run', fake_run)
    monkeypatch.setattr(daily_agenda, '_voice_opportunity', lambda now: None)
    monkeypatch.setattr(daily_agenda, '_voice_busy', lambda now: False)
    from types import SimpleNamespace
    from unittest.mock import Mock
    brain = SimpleNamespace(llm=Mock())
    out = daily_agenda.step(brain, allow_discovery=True)
    assert out is not None and 'before' in seen, 'fixture must produce a solo turn'
    assert seen['voice_choice'] is False and seen['before'] is False and seen['after'] is True
    assert out['end_reason'] == 'opportunity_withdrawn'
