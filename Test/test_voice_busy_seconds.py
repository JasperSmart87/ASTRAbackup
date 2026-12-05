"""ASTRA_VOICE_LATER_BUSY_SECONDS (default 1; 0 = explicit seconds never start a busy hold).

Live 13:49-14:08 on 2026-10-13: every 'later' carried seconds=120/180, so the busy hold never
started and Jasper's invitation pre-empted her solo activity every ~2 min. Disposable stores only.
"""
import logging
import time

import activities
import daily_agenda
import discord_voice_choice as voice
from test_native_voice_choice_integration import room, decision_model  # noqa: F401
from test_voice_later_after_activity import owner_book, OWNER, _cooldown_over  # noqa: F401
from test_voice_later_whole_activity import _incomplete_solo_turn

WORK = [{'id': 'act-1', 'title': 'colour loops', 'state': 'active', 'participants': []}]


def _later(room, monkeypatch, seconds, busy=True):
    monkeypatch.setattr(activities, 'listing',
                        lambda participant='': [dict(w) for w in WORK] if busy else [])
    room.publish(humans=[OWNER])
    _incomplete_solo_turn()
    result = daily_agenda.step(decision_model('later', seconds=seconds), allow_discovery=True)
    assert result['end_reason'] == 'voice_choice_recorded'


def test_busy_later_with_seconds_starts_the_hold(room, owner_book, monkeypatch, caplog):
    monkeypatch.delenv('ASTRA_VOICE_LATER_BUSY_SECONDS', raising=False)
    with caplog.at_level(logging.INFO, logger='astra.voice.choice'):
        _later(room, monkeypatch, 120)
    wait = voice.later_wait()
    assert wait is not None and wait['min_seconds'] == 120 and wait['activities'] == ['act-1']
    assert '[VOICE] busy-later hold: until her activity ends, at least 120 s (her choice)' in caplog.text
    _cooldown_over(room)                      # her 120 s are past: only the hold remains
    assert voice.offer() is None and 'she said later while busy' in voice.LAST_NONE_REASON
    assert daily_agenda.owner_invite_waiting() is False   # no pre-emption every 2 min


def test_not_busy_later_with_seconds_is_a_plain_cooldown(room, owner_book, monkeypatch):
    monkeypatch.delenv('ASTRA_VOICE_LATER_BUSY_SECONDS', raising=False)
    _later(room, monkeypatch, 120, busy=False)
    assert voice.later_wait() is None
    assert 119 <= voice.view()['cooldown_until'] - time.time() <= 120


def test_switch_off_is_todays_behaviour(room, owner_book, monkeypatch, caplog):
    monkeypatch.setenv('ASTRA_VOICE_LATER_BUSY_SECONDS', '0')
    with caplog.at_level(logging.INFO, logger='astra.voice.choice'):
        _later(room, monkeypatch, 120)
    assert voice.later_wait() is None
    assert 'busy-later hold' not in caplog.text
    assert 119 <= voice.view()['cooldown_until'] - time.time() <= 120


def test_her_seconds_stay_a_minimum_after_the_activity_ends(room, owner_book, monkeypatch):
    monkeypatch.delenv('ASTRA_VOICE_LATER_BUSY_SECONDS', raising=False)
    _later(room, monkeypatch, 600)
    until = voice.view()['cooldown_until']
    decided = voice.later_wait()['decided_at']
    monkeypatch.setattr(activities, 'listing', lambda participant='': [])
    daily_agenda._busy_later(None, [], 'native_stop', time.time(), 'x')   # activity done early
    assert voice.later_wait() is None
    assert abs(voice.view()['cooldown_until'] - (decided + 600)) < 1.0 and until > time.time() + 590
    room.publish(humans=[OWNER])
    assert voice.offer() is None and 'cooldown' in voice.LAST_NONE_REASON
