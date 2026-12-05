"""ASTRA_SLEEP_AFTER_TURN (Wren, 25 Oct 2026): the dark-and-quiet sleep waits for a solo turn in progress.

Live 25 Oct 2026 (GMT) every solo turn of the day began just after a boot, and 21 s after the camera's first
(dark) frame env_sleep_tick put her to sleep under it; the turn was then withdrawn with 0 receipts:
  first frame -> asleep -> withdrawn: 06:02:30 06:02:51 06:03:24 | 08:47:28 08:47:49 08:48:46 |
  12:42:14 12:42:35 12:43:22 | 16:41:39 16:42:00 16:42:38 | 17:36:28 17:36:50 17:36:58 (prompt 17:36:47) |
  18:31:01 18:31:21 18:31:24.  Camera mean 2.2-4.2 all day (dark bar 6.0 x 1.8 = 10.8); no sound.
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
wm = pytest.importorskip("waking_mind")

WINDOWS = [  # (first dark frame, real asleep, real withdrawal, turn turn began no later than)
    ("06:02:30", "06:02:51", "06:03:24", "06:02:50"),
    ("08:47:28", "08:47:49", "08:48:46", "08:47:48"),
    ("12:42:14", "12:42:35", "12:43:22", "12:42:34"),
    ("16:41:39", "16:42:00", "16:42:38", "16:41:59"),
    ("17:36:28", "17:36:50", "17:36:58", "17:36:47"),
    ("18:31:01", "18:31:21", "18:31:24", "18:31:20"),
]


def ts(hms):
    return datetime.strptime("2026-10-25 " + hms, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(wm, "REST_PATH", tmp_path / "chosen_rest.json")
    monkeypatch.setattr(wm, "_rest_loaded_path", None)
    monkeypatch.setattr(wm, "_hold_s", lambda: (20.0, 15.0))
    monkeypatch.setattr(wm, "_dark_bar", lambda: 6.0)
    wm._env.update(light_mean=None, light_peak=None, light_status="unknown", light_at=0.0, dark_since=0.0,
                   quiet_since=0.0, asleep=False, asleep_at=0.0, chosen_until=0.0, rest_reason="")
    wm._last_sound.update(kind="", at=0.0)
    wm._turn.update(n=0, since=0.0, waited=0.0)
    yield
    wm._turn.update(n=0, since=0.0, waited=0.0)


def replay(first, begin, end, until):
    """Dark frames every 8.5 s from the first real frame (mean 4.1, as logged), ticks every 1.2 s, a solo turn
    from `begin` to `end`. Returns the time she fell asleep (None if not by `until`)."""
    t = ts(first) - 6.0
    frame = ts(first)
    asleep_at = None
    began = ended = False
    while t <= until:
        if t >= frame:
            wm.note_light(2.2 if frame == ts(first) else 4.1, 7, now=frame)
            frame += 8.5
        if begin is not None and not began and t >= begin:
            wm.turn_begin(now=t); began = True
        if end is not None and began and not ended and t >= end:
            wm.turn_end(now=t); ended = True
        if wm.env_sleep_tick(now=t) and asleep_at is None:
            asleep_at = t
        t += 1.2
    return asleep_at


@pytest.mark.parametrize("first,asleep,withdrawn,began", WINDOWS)
def test_off_reproduces_the_real_sleep_under_the_turn(monkeypatch, first, asleep, withdrawn, began):
    monkeypatch.delenv("ASTRA_SLEEP_AFTER_TURN", raising=False)
    got = replay(first, ts(began), ts(withdrawn) + 60, ts(withdrawn) + 90)
    assert got is not None and abs(got - ts(asleep)) <= 2.5, (got, ts(asleep))
    assert got < ts(withdrawn)            # asleep before the withdrawal, as logged


@pytest.mark.parametrize("first,asleep,withdrawn,began", WINDOWS)
def test_on_sleep_waits_for_the_turn_then_starts(monkeypatch, first, asleep, withdrawn, began):
    monkeypatch.setenv("ASTRA_SLEEP_AFTER_TURN", "1")
    end = ts(withdrawn) + 60               # she carries on for a minute past the real withdrawal
    got = replay(first, ts(began), end, end + 30)
    assert got is not None and end <= got <= end + 1.3   # nothing held her awake once it ended
    assert wm._turn == {"n": 0, "since": 0.0, "waited": 0.0}


def test_on_without_a_turn_is_identical_to_off(monkeypatch):
    monkeypatch.setenv("ASTRA_SLEEP_AFTER_TURN", "1")
    a = replay("17:36:28", None, None, ts("17:37:30"))
    wm._env.update(dark_since=0.0, quiet_since=0.0, asleep=False, asleep_at=0.0)
    monkeypatch.delenv("ASTRA_SLEEP_AFTER_TURN")
    b = replay("17:36:28", None, None, ts("17:37:30"))
    assert a == b and abs(a - ts("17:36:50")) <= 2.5


def test_turn_already_asleep_is_not_woken(monkeypatch):
    monkeypatch.setenv("ASTRA_SLEEP_AFTER_TURN", "1")
    t = ts("17:40:00")
    wm.note_light(4.1, 7, now=t - 40)
    wm._env.update(asleep=True, asleep_at=t - 5, quiet_since=t - 40)
    wm.turn_begin(now=t)
    assert wm.env_sleep_tick(now=t) is True


def test_light_and_sound_still_wake_and_chosen_rest_still_holds(monkeypatch):
    monkeypatch.setenv("ASTRA_SLEEP_AFTER_TURN", "1")
    now = time.time()
    wm.choose_rest(30, "my own rest") if hasattr(wm, "choose_rest") else wm._env.update(
        asleep=True, asleep_at=now, chosen_until=now + 1800)
    wm.turn_begin(now=now)
    assert wm.env_sleep_tick(now=now + 1) is True          # her chosen rest is untouched by a turn
    wm.turn_end(now=now + 2)
    wm._env.update(asleep=True, chosen_until=0.0)
    wm.note_sound("voice")
    assert wm._env["asleep"] is False


def test_stale_count_never_holds_sleep(monkeypatch):
    monkeypatch.setenv("ASTRA_SLEEP_AFTER_TURN", "1")
    t = ts("12:00:00")
    wm.turn_begin(now=t - 7 * 3600)          # a thread that died without turn_end
    wm.note_light(4.1, 7, now=t - 30)
    wm._env["quiet_since"] = t - 30
    assert wm.env_sleep_tick(now=t) is True


def test_sleep_waits_is_a_no_op_when_off(monkeypatch):
    monkeypatch.delenv("ASTRA_SLEEP_AFTER_TURN", raising=False)
    with wm.sleep_waits():
        assert wm._turn["n"] == 0
    monkeypatch.setenv("ASTRA_SLEEP_AFTER_TURN", "1")
    with wm.sleep_waits():
        with wm.sleep_waits():
            assert wm._turn["n"] == 2
        assert wm._turn["n"] == 1
    assert wm._turn["n"] == 0


def test_count_released_when_the_turn_raises(monkeypatch):
    monkeypatch.setenv("ASTRA_SLEEP_AFTER_TURN", "1")
    with pytest.raises(RuntimeError):
        with wm.sleep_waits():
            raise RuntimeError("model failed")
    assert wm._turn["n"] == 0


def _run_review(monkeypatch, switch):
    """activity_review.run with a stand-in daily_agenda.step that lives through the real 17:36 moment."""
    import threading
    import types
    import activity_review
    if switch:
        monkeypatch.setenv("ASTRA_SLEEP_AFTER_TURN", "1")
    else:
        monkeypatch.delenv("ASTRA_SLEEP_AFTER_TURN", raising=False)
    base = time.time()                      # the 17:36 moment on the live clock: first frame 22 s before sleep
    wm.note_light(2.2, 4, now=base - 22)
    wm._env["quiet_since"] = base - 30
    seen = {}

    def step(brain, interrupted, now=None, allow_discovery=False):
        seen["at_start"] = interrupted()
        wm.env_sleep_tick(now=base)                  # the tick that put her to sleep live (17:36:50)
        seen["after_tick"] = interrupted()            # what memory_agent checks before its next round
        return {"id": "743eba31", "actions": 1, "end_reason": "withdrawn" if seen["after_tick"] else "native_stop"}

    monkeypatch.setitem(sys.modules, "daily_agenda", types.SimpleNamespace(step=step))
    available = lambda: not wm.is_asleep(body={})
    res = activity_review.run(lock=threading.Lock(), available=available, brain=None)
    return seen, res, base


def test_review_turn_withdrawn_when_off(monkeypatch):
    seen, res, _ = _run_review(monkeypatch, False)
    assert seen == {"at_start": False, "after_tick": True} and res["end_reason"] == "withdrawn"


def test_review_turn_runs_on_when_on_and_sleep_follows(monkeypatch):
    seen, res, base = _run_review(monkeypatch, True)
    assert seen == {"at_start": False, "after_tick": False} and res["end_reason"] == "native_stop"
    assert wm._turn["n"] == 0
    assert wm.env_sleep_tick(now=base + 1.2) is True     # the next tick after her turn: asleep, as before
