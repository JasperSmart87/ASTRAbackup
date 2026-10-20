"""ASTRA_VOICE_LATER_WHOLE_ACTIVITY (default 1; 0 = busylater as first applied).

Live 20:49-21:23 on 2026-10-12: every 'later' came from a voice turn whose previous solo
turn had ended 'incomplete' (not 'opportunity_withdrawn'), so no wait was ever recorded and
she was re-asked every ~2 min. Disposable stores only.
"""
import time

import activities
import daily_agenda
import discord_voice_choice as voice
from test_native_voice_choice_integration import room, decision_model  # noqa: F401
from test_voice_later_after_activity import owner_book, OWNER, _cooldown_over, plain  # noqa: F401
import turn_journal

WORK = [{'id': 'act-1', 'title': 'colour loops', 'state': 'active', 'participants': []}]


def _incomplete_solo_turn():
    identity = turn_journal.record('', 'solo work', 'In progress.', [],
                                   origin='solo activity continuation', completed=False)
    turn_journal.checkpoint(identity, [], '', completed=True, end_reason='incomplete')


def _later_with_work(room, monkeypatch, seconds=None):
    monkeypatch.setattr(activities, 'listing', lambda participant='': [dict(w) for w in WORK])
    room.publish(humans=[OWNER])
    _incomplete_solo_turn()
    result = daily_agenda.step(decision_model('later', seconds=seconds), allow_discovery=True)
    assert result['end_reason'] == 'voice_choice_recorded'


def test_active_activity_makes_her_busy(room, owner_book, monkeypatch, plain):
    _later_with_work(room, monkeypatch)
    wait = voice.later_wait()
    assert wait is not None and wait['activities'] == ['act-1']
    _cooldown_over(room)
    assert voice.offer() is None and 'she said later while busy' in voice.LAST_NONE_REASON
    assert daily_agenda.owner_invite_waiting() is False


def test_incomplete_turn_does_not_end_wait_while_activity_active(room, owner_book, monkeypatch, plain):
    _later_with_work(room, monkeypatch)
    daily_agenda._busy_later(None, [], 'incomplete', time.time(), 'x')
    assert voice.later_wait() is not None
    # the activity is finished/paused: the next solo turn ending ends the wait
    monkeypatch.setattr(activities, 'listing', lambda participant='': [])
    daily_agenda._busy_later(None, [], 'incomplete', time.time(), 'x')
    assert voice.later_wait() is None
    room.publish(humans=[OWNER])
    assert voice.offer() is not None


def test_native_stop_ends_wait_even_with_activity_active(room, owner_book, monkeypatch, plain):
    _later_with_work(room, monkeypatch)
    daily_agenda._busy_later(None, [], 'native_stop', time.time(), 'x')
    assert voice.later_wait() is None


def test_voice_turn_never_ends_the_wait(room, owner_book, monkeypatch, plain):
    _later_with_work(room, monkeypatch)
    # a voice-choice turn goes down the voice branch, never activity_ended
    daily_agenda._busy_later({'choice_id': 'other'}, [], 'voice_choice_recorded', time.time(), 'x')
    assert voice.later_wait() is not None


def test_explicit_seconds_still_no_wait(room, owner_book, monkeypatch, plain):
    monkeypatch.setenv('ASTRA_VOICE_LATER_BUSY_SECONDS', '0')   # the pre-2026-10-13 rule
    _later_with_work(room, monkeypatch, seconds=300)
    assert voice.later_wait() is None


def test_still_capped(room, owner_book, monkeypatch, plain):
    _later_with_work(room, monkeypatch)
    assert voice.later_wait(now=time.time() + 1801) is None


def test_switch_off_is_first_busylater(room, owner_book, monkeypatch, plain):
    monkeypatch.setenv('ASTRA_VOICE_LATER_WHOLE_ACTIVITY', '0')
    _later_with_work(room, monkeypatch)
    assert voice.later_wait() is None          # incomplete previous turn: not busy, as before
