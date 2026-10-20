"""ASTRA_VOICE_LATER_AFTER_ACTIVITY (default 1; 0 = earlier 120 s cooldown then re-offer/pre-empt).

Disposable stores only; no Discord SDK, model or transport.
"""
import json
import logging
import time

import pytest

import daily_agenda
import discord_voice_choice as voice
from test_native_voice_choice_integration import room, decision_model  # noqa: F401
import turn_journal

OWNER = {'id': '4008', 'display_name': 'Jaspie'}
NOTE = '[VOICE] she said later while busy; waiting until her current activity ends'


@pytest.fixture(params=['0', '1'])
def plain(request, monkeypatch):
    """ASTRA_VOICE_INVITE_PLAIN, both states (2026-10-19): with it on the invitation never pre-empts her
    activity and a later without seconds waits 15 min, not 120 s; everything else here is unchanged."""
    monkeypatch.setenv('ASTRA_VOICE_INVITE_PLAIN', request.param)
    return request.param == '1'


@pytest.fixture
def owner_book(monkeypatch):
    import people
    book = {'Jasper': {}, 'Jaspie': {'kind': 'discord', 'platform_ids': {'discord': '4008'}}}
    monkeypatch.setattr(people, '_load', lambda: json.loads(json.dumps(book)))
    monkeypatch.delenv('ASTRA_OWNER_DISCORD_IDS', raising=False)
    monkeypatch.delenv('ASTRA_OWNER_NAMES', raising=False)
    monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', '1')
    monkeypatch.setenv('ASTRA_VOICE_INVITE_PREEMPT', '1')
    return book


def _yielded_solo_turn():
    """A solo turn that wrapped up for Jasper's invitation, as the journal records it."""
    identity = turn_journal.record('', 'solo work', 'In progress.', [],
                                   origin='solo activity continuation', completed=False)
    turn_journal.checkpoint(identity, [], '', completed=True, end_reason='opportunity_withdrawn')


def _busy_later(room, seconds=None, caplog=None):
    room.publish(humans=[OWNER])
    _yielded_solo_turn()
    result = daily_agenda.step(decision_model('later', seconds=seconds), allow_discovery=True)
    assert result['end_reason'] == 'voice_choice_recorded'
    return result


def _cooldown_over(room):
    # Move the later's own cooldown into the past so only the new wait can hold offers.
    with voice._transaction(None) as (db, state):
        state['cooldown_until'] = time.time() - 1
    room.publish(humans=[OWNER])


def test_switch_on_no_preempt_after_busy_later(room, owner_book, monkeypatch, caplog, plain):
    monkeypatch.setenv('ASTRA_VOICE_LATER_AFTER_ACTIVITY', '1')
    with caplog.at_level(logging.INFO, logger='astra.voice.choice'):
        _busy_later(room)
    assert caplog.text.count(NOTE) == 1
    assert voice.later_wait() is not None
    _cooldown_over(room)
    # past the 120 s: still no new offer and no pre-emption while her activity runs
    assert voice.offer() is None
    assert 'she said later while busy' in voice.LAST_NONE_REASON
    assert daily_agenda.owner_invite_waiting() is False
    caplog.clear()
    with caplog.at_level(logging.INFO, logger='astra.voice.choice'):
        assert voice.offer() is None
    assert NOTE not in caplog.text          # once per decision, not per check


def test_reoffer_after_activity_ends(room, owner_book, monkeypatch, plain):
    monkeypatch.setenv('ASTRA_VOICE_LATER_AFTER_ACTIVITY', '1')
    _busy_later(room)
    decided = voice.later_wait()['decided_at']
    # a turn that began BEFORE the decision ending does not count
    assert voice.activity_ended(decided - 5) is False
    assert voice.later_wait() is not None
    # a yielded/interrupted solo turn does not end the wait
    daily_agenda._busy_later(None, [], 'opportunity_withdrawn', time.time(), 'x')
    assert voice.later_wait() is not None
    # a solo turn started after the decision ends on its own: wait and the later's cooldown end
    daily_agenda._busy_later(None, [], 'native_stop', time.time(), 'x')
    assert voice.later_wait() is None
    room.publish(humans=[OWNER])
    offered = voice.offer()                 # next free moment, cooldown not waited out
    assert offered is not None and offered['invited_by_owner'] is True
    # pre-emption: on as before; never with ASTRA_VOICE_INVITE_PLAIN (offered at her next turn boundary)
    assert daily_agenda.owner_invite_waiting() is (not plain)


def test_explicit_seconds_still_honoured(room, owner_book, monkeypatch, caplog, plain):
    monkeypatch.setenv('ASTRA_VOICE_LATER_BUSY_SECONDS', '0')   # the pre-2026-10-13 rule
    monkeypatch.setenv('ASTRA_VOICE_LATER_AFTER_ACTIVITY', '1')
    with caplog.at_level(logging.INFO, logger='astra.voice.choice'):
        _busy_later(room, seconds=300)
    assert NOTE not in caplog.text
    assert voice.later_wait() is None
    state = voice.view()
    assert 299 <= state['cooldown_until'] - time.time() <= 300
    room.publish(humans=[OWNER])
    assert voice.offer() is None and 'cooldown' in voice.LAST_NONE_REASON
    # ending an activity does not cut her explicit interval short
    daily_agenda._busy_later(None, [], 'native_stop', time.time(), 'x')
    assert voice.view()['cooldown_until'] == state['cooldown_until']


def test_not_busy_later_keeps_the_120s_cooldown(room, owner_book, monkeypatch, plain):
    monkeypatch.setenv('ASTRA_VOICE_LATER_AFTER_ACTIVITY', '1')
    room.publish(humans=[OWNER])
    daily_agenda.step(decision_model('later'), allow_discovery=True)   # no yielded solo turn before it
    assert voice.later_wait() is None
    left = voice.view()['cooldown_until'] - time.time()
    assert (895 <= left <= 900) if plain else (118 <= left <= 120)     # PLAIN: 15 min when she gave no seconds
    _cooldown_over(room)
    assert voice.offer() is not None


def test_switch_off_is_the_old_behaviour(room, owner_book, monkeypatch, caplog, plain):
    monkeypatch.setenv('ASTRA_VOICE_LATER_AFTER_ACTIVITY', '0')
    with caplog.at_level(logging.INFO, logger='astra.voice.choice'):
        _busy_later(room)
    assert NOTE not in caplog.text
    assert voice.later_wait() is None
    state = voice.view()
    left = state['cooldown_until'] - time.time()
    assert (895 <= left <= 900) if plain else (118 <= left <= 120)
    _cooldown_over(room)
    offered = voice.offer()                 # re-offered after the cooldown, mid-activity
    assert offered is not None
    assert daily_agenda.owner_invite_waiting() is (not plain)


def test_switch_off_ignores_a_wait_left_on_disk(room, owner_book, monkeypatch, plain):
    monkeypatch.setenv('ASTRA_VOICE_LATER_AFTER_ACTIVITY', '1')
    _busy_later(room)
    monkeypatch.setenv('ASTRA_VOICE_LATER_AFTER_ACTIVITY', '0')
    _cooldown_over(room)
    assert voice.offer() is not None


def test_wait_is_capped(room, owner_book, monkeypatch, plain):
    monkeypatch.setenv('ASTRA_VOICE_LATER_AFTER_ACTIVITY', '1')
    _busy_later(room)
    _cooldown_over(room)
    assert voice.later_wait(now=time.time() + 1801) is None


def test_running_from_staged_copy():
    assert 'ASTRA-main' not in voice.__file__ and 'ASTRA-main' not in daily_agenda.__file__
