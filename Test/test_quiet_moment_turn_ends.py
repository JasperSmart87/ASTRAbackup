"""ASTRA_QUIET_MOMENT_CHOICE: the 'sleep_chosen' turn end (she chose sleep with the sleep tool) is known to the
two places that already treat rest_chosen as a completed, chosen end:

- canvas_choice.turn_ended: the carried-over canvas offer counts as used when the turn that showed it ends
  sleep_chosen, as with rest_chosen (ASTRA_PAINT_CANVAS_OFFER_ON_COMPLETE).
- discord_voice_choice.activity_ended: a busy 'later' wait ends when the turn ends sleep_chosen even while the
  activity is still active, as with rest_chosen (ASTRA_VOICE_LATER_WHOLE_ACTIVITY).

At 0 'sleep_chosen' is never produced, and both behave exactly as before (sleep_chosen is treated like any
unknown end). Every test sets the switch itself, so the file passes whatever the outer environment says.
Disposable stores only.
"""
import time

import pytest

import activities
import canvas_choice
import daily_agenda
import discord_voice_choice as voice
from test_native_voice_choice_integration import room, decision_model  # noqa: F401
from test_voice_later_after_activity import owner_book, OWNER, plain  # noqa: F401
from test_voice_later_whole_activity import _later_with_work
from Test.test_quiet_moment_choice import _repo_stays_clean  # noqa: F401  (nothing left in the repo)

KNOWN = ('native_stop', 'rest_chosen', 'voice_choice_recorded', 'incomplete', 'opportunity_withdrawn', None)


@pytest.fixture
def canvas(monkeypatch):
    logged = []
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_OFFER_ON_COMPLETE', '1')
    monkeypatch.setattr(canvas_choice, '_log', logged.append)
    monkeypatch.setattr(canvas_choice, '_offered', {'carried': False, 'pending_at': 0.0})

    def end(reason):
        canvas_choice._offered.update(carried=False, pending_at=time.time())
        logged.clear()
        canvas_choice.turn_ended(reason)
        return dict(canvas_choice._offered), list(logged)
    return end


@pytest.mark.parametrize('switch', ['1', '0'])
def test_canvas_known_ends_unchanged_by_the_switch(canvas, monkeypatch, switch):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', switch)
    for reason in KNOWN:
        state, logged = canvas(reason)
        assert state['carried'] is (reason in canvas_choice.COMPLETE_ENDS), reason
        assert state['pending_at'] == 0.0


def test_canvas_sleep_chosen_completes_when_on(canvas, monkeypatch):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '1')
    state, logged = canvas('sleep_chosen')
    assert state['carried'] is True
    assert logged == ['[CANVAS_CHOICE] carried-over offer used: the turn that showed it completed (sleep_chosen)']
    assert canvas('rest_chosen')[0]['carried'] is True    # same as the chosen rest it already knew


@pytest.mark.parametrize('switch', ['0', '', '2', 'true'])
def test_canvas_sleep_chosen_off_is_as_before(canvas, monkeypatch, switch):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', switch)
    state, logged = canvas('sleep_chosen')
    assert state['carried'] is False and state['pending_at'] == 0.0
    assert logged == ["[CANVAS_CHOICE] carried-over offer kept: the turn that showed it did not complete "
                      "(sleep_chosen); it comes up again"]
    unknown_state, unknown_log = canvas('some_unknown_end')
    assert unknown_state == state and unknown_log == [l.replace('sleep_chosen', 'some_unknown_end') for l in logged]


def test_canvas_complete_ends_tuple_unchanged():
    assert canvas_choice.COMPLETE_ENDS == ('native_stop', 'rest_chosen', 'voice_choice_recorded')


def test_voice_sleep_chosen_ends_wait_when_on(room, owner_book, monkeypatch, plain):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '1')
    _later_with_work(room, monkeypatch)
    assert voice.later_wait() is not None
    daily_agenda._busy_later(None, [], 'sleep_chosen', time.time(), 'x')   # activity still active
    assert voice.later_wait() is None


def test_voice_rest_chosen_unchanged_when_on(room, owner_book, monkeypatch, plain):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '1')
    _later_with_work(room, monkeypatch)
    daily_agenda._busy_later(None, [], 'rest_chosen', time.time(), 'x')
    assert voice.later_wait() is None


@pytest.mark.parametrize('switch', ['1', '0'])
def test_voice_incomplete_still_waits(room, owner_book, monkeypatch, plain, switch):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', switch)
    _later_with_work(room, monkeypatch)
    daily_agenda._busy_later(None, [], 'incomplete', time.time(), 'x')
    assert voice.later_wait() is not None


def test_voice_sleep_chosen_off_is_as_before(room, owner_book, monkeypatch, plain):
    monkeypatch.setenv('ASTRA_QUIET_MOMENT_CHOICE', '0')
    _later_with_work(room, monkeypatch)
    daily_agenda._busy_later(None, [], 'sleep_chosen', time.time(), 'x')   # treated like any other end: still waiting
    assert voice.later_wait() is not None
    monkeypatch.setattr(activities, 'listing', lambda participant='': [])
    daily_agenda._busy_later(None, [], 'sleep_chosen', time.time(), 'x')   # activity over: ends, as before
    assert voice.later_wait() is None
