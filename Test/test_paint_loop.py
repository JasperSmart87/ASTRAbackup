"""The paint loop runs every brush line she writes, and one sitting at a time.

The menu under each look offers consider, look, undo and abandon. Until
2026-09-02 the loop read stroke lines and dropped everything else without a
word, and a round with no stroke in it ended the picture. So a consider line
from her did nothing AND stopped the painting. Jasper: "i just want her to use
it as intended ... as long as the tool path works so she can call it when and
how she needs to."

Same morning, 08:26, from her log: she called paint twice in one reply. Each
call started its own loop on the same canvas, a third joined when the ask
endpoint "resumed", three brush processes wrote one temp file at once, and
the canvas file was left unreadable with eighteen strokes never saved.

Everything here runs the real loop with the brush subprocess and the model
replaced by scripts. Nothing touches her canvas, her easel or the model.
"""
from __future__ import annotations

import inspect
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

app = pytest.importorskip("app")

CONSIDER_ANSWER = ("I have laid 10 wash(es) of the 12 I need before I will say "
                   "what another one would do. I find out by painting, not by "
                   "guessing.")
MENU = "\n\nWHAT I CAN DO NEXT:\n  EXECUTE_TOOL: brush.py | stroke line ..."


def _drive(monkeypatch, replies, max_rounds=6):
    """Run the loop against scripted replies. Returns (brush calls, the asks
    she was given, the events pushed)."""
    import brush_state as _bs
    state = {"open": True, "title": "t", "strokes": []}
    monkeypatch.setattr(_bs, "canvas", lambda: dict(state) if state["open"] else None)
    calls, asks, events = [], [], []

    def fake_brush(*args, timeout=180):
        calls.append(tuple(str(a) for a in args))
        cmd = args[0]
        if cmd == "look":
            return ("Looking at the canvas as it stands.\n\nWHAT I SEE ON THE "
                    "CANVAS NOW:\n  a white canvas" + MENU)
        if cmd == "consider":
            return CONSIDER_ANSWER + MENU
        if cmd == "undo":
            if state["strokes"]:   # like the brush: the stroke comes off the canvas
                state["strokes"].pop()
            return "Took back the last stroke (line)." + MENU
        if cmd == "abandon":
            state["open"] = False
            return ("Canvas abandoned unsaved (1 stroke(s) discarded). "
                    "Nothing was written.")
        if cmd == "stroke":
            state["strokes"].append({"kind": args[1] if len(args) > 1 else "line"})   # it goes on the canvas
            return "Laid a line." + MENU
        if cmd == "save":
            state["open"] = False
            return "Saved t.png and closed the canvas."
        return "I do not know the brush command {!r}.".format(cmd)

    class _Brain:
        def query_lm(self, ask, system="", temp=0.8, **kw):
            asks.append(ask)
            return replies[len(asks) - 1] if len(asks) <= len(replies) else "FINISHED"

    monkeypatch.setattr(app, "_brush", fake_brush)
    # (20261020-2000) _paint_sitting now checks the bounded_autonomy commission each
    # round, and conftest gives tests a fresh permission book (default: not granted).
    # These tests are about the loop, so the commission is granted here; the pause
    # itself is pinned in test_the_sitting_pauses_without_the_commission below.
    monkeypatch.setattr(app, "_bounded_autonomy_allowed", lambda: True)
    monkeypatch.setattr(app, "brain", _Brain())
    monkeypatch.setattr(app, "push_event", lambda kind, data: events.append((kind, data)))
    app._paint_until_finished("t", max_rounds=max_rounds, max_strokes=10)
    return calls, asks, events


# ------------------------------------------------ every line she writes runs
def test_commands_in_reads_every_brush_line_she_writes():
    reply = ("**EXECUTE_TOOL: brush.py | consider teal 0.5**\n"
             "EXECUTE_TOOL: brush.py | stroke line 0 0 10 10 navy\n"
             "`EXECUTE_TOOL: brush.py | undo`\n"
             "I think that is enough for now.")
    assert app._commands_in(reply) == [
        ("consider", ["teal", "0.5"]),
        ("stroke", ["line", "0", "0", "10", "10", "navy"]),
        ("undo", []),
    ]
    # the stroke-only reader is unchanged, and prose is still not a command
    assert app._strokes_in(reply) == [["line", "0", "0", "10", "10", "navy"]]
    assert app._commands_in("I would consider teal here.") == []


def test_a_consider_round_is_a_round_not_the_end(monkeypatch):
    """She asks what a wash would do; she is told; she paints on."""
    calls, asks, events = _drive(monkeypatch, [
        "EXECUTE_TOOL: brush.py | consider teal 0.5",
        "EXECUTE_TOOL: brush.py | stroke line 0 0 10 10 navy",
        "FINISHED",
    ])
    assert ("consider", "teal", "0.5") in calls
    assert len(asks) == 3, "the consider round ended the picture"
    assert "WHAT MY LAST COMMANDS ANSWERED" in asks[1]
    assert "EXECUTE_TOOL: brush.py | consider teal 0.5" in asks[1]
    assert CONSIDER_ANSWER in asks[1]
    assert calls[-1] == ("save",)
    assert ("brush_done", {"strokes": 1}) in events


def test_consider_lays_nothing_for_her(monkeypatch):
    calls, asks, _ = _drive(monkeypatch, [
        "EXECUTE_TOOL: brush.py | consider flatter 0.3",
        "FINISHED",
    ])
    assert [c for c in calls if c[0] == "stroke"] == []
    assert ("consider", "flatter", "0.3") in calls


def test_the_answer_she_reads_carries_one_menu_not_two(monkeypatch):
    _, asks, _ = _drive(monkeypatch, [
        "EXECUTE_TOOL: brush.py | consider teal 0.5",
        "FINISHED",
    ])
    assert asks[1].count("WHAT I CAN DO NEXT:") == 1


def test_undo_runs_and_the_count_follows(monkeypatch):
    calls, asks, events = _drive(monkeypatch, [
        "EXECUTE_TOOL: brush.py | stroke line 0 0 10 10 navy",
        "EXECUTE_TOOL: brush.py | undo",
        "FINISHED",
    ])
    assert ("undo",) in calls
    assert "Took back the last stroke" in asks[2]
    assert ("brush_done", {"strokes": 0}) in events


def test_abandon_ends_the_sitting_with_nothing_saved(monkeypatch):
    calls, asks, events = _drive(monkeypatch, [
        "EXECUTE_TOOL: brush.py | stroke line 0 0 10 10 navy",
        "EXECUTE_TOOL: brush.py | abandon",
        "EXECUTE_TOOL: brush.py | stroke line 5 5 6 6 red",
    ])
    assert ("abandon",) in calls
    assert ("save",) not in calls
    assert len(asks) == 2, "the loop went on after she abandoned the canvas"
    assert not any(k == "brush_done" for k, _ in events)


def test_ask_and_look_do_not_run_as_commands_inside_painting(monkeypatch):
    """ask would start a second loop on this canvas; look is what every round
    already opens with. Both are answered, neither is run."""
    calls, asks, _ = _drive(monkeypatch, [
        "EXECUTE_TOOL: brush.py | ask\nEXECUTE_TOOL: brush.py | look",
        "FINISHED",
    ])
    assert ("ask",) not in calls
    assert [c for c in calls if c[0] == "look"] == [("look", "--canvas"), ("look", "--canvas")]
    assert "Not while I am painting" in asks[1]
    assert "The canvas as it stands is above" in asks[1]


def test_save_is_still_her_finishing_word(monkeypatch):
    calls, asks, _ = _drive(monkeypatch, [
        "EXECUTE_TOOL: brush.py | stroke line 0 0 10 10 navy\n"
        "EXECUTE_TOOL: brush.py | save",
    ])
    assert calls[-1] == ("save",)
    assert calls.count(("save",)) == 1
    assert len(asks) == 1


def test_a_round_with_no_brush_line_still_stops_rather_than_guessing(monkeypatch):
    calls, asks, _ = _drive(monkeypatch, ["I am thinking about the sky."])
    assert len(asks) == 1
    assert [c for c in calls if c[0] == "stroke"] == []


def test_the_system_line_no_longer_says_strokes_are_the_only_line():
    src = inspect.getsource(app._paint_sitting)
    assert "or any other line from WHAT I CAN DO NEXT" in src
    assert "consider" in src


# ------------------------------------------------------ one sitting at a time
def test_a_second_loop_does_not_start_while_a_sitting_is_in_progress(monkeypatch):
    ran = []
    monkeypatch.setattr(app, "_paint_sitting", lambda *a, **k: ran.append(a))
    assert app._sitting.acquire(blocking=False)
    try:
        app._paint_until_finished("t")
    finally:
        app._sitting.release()
    assert ran == []
    # and once that sitting is over, the next one runs, and lets go after
    app._paint_until_finished("t")
    assert ran == [("t",)]
    assert not app._sitting.locked()


def test_the_lock_is_let_go_when_a_sitting_raises(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(app, "_paint_sitting", boom)
    with pytest.raises(RuntimeError):
        app._paint_until_finished("t")
    assert not app._sitting.locked()


@pytest.fixture
def client(monkeypatch):
    """Flask test client with the heavy parts stubbed. Nothing here may touch
    her real canvas, her easel file, or the model."""
    import brush_state
    monkeypatch.setattr(app, "_ensure_astra", lambda: None)
    monkeypatch.setattr(brush_state, "offer", lambda: None)
    monkeypatch.setattr(brush_state, "withdraw", lambda: None)
    app.app.config["TESTING"] = True
    return app.app.test_client()


@pytest.fixture
def sitting_in_progress():
    """A paint sitting, holding the lock AND saying it is the easel.

    The lock alone is not enough any more, and that is the point: it is
    shared with the game table, so holding it never meant a hand was on this
    canvas. /api/brush/ask answered "painting": true from a mastermind
    sitting (2026-09-04 23:49).
    """
    import brush_state
    assert app._sitting.acquire(blocking=False)
    app._sitting_who[0] = "the easel"
    brush_state.sitting_begin()
    try:
        yield
    finally:
        brush_state.sitting_end()
        app._sitting_who[0] = ""
        app._sitting.release()


def _never(*a, **k):
    raise AssertionError("must not be called while a sitting is in progress")


def test_her_second_paint_call_opens_nothing_and_starts_nothing(
        client, monkeypatch, sitting_in_progress):
    """08:26: paint("the-harmony-of-silent-notes") then, four seconds later,
    paint("the_harmony_of_silent_echoes"). The second open replaced the
    first, empty canvas and the second loop collided with the first."""
    import brush_state
    monkeypatch.setattr(brush_state, "canvas",
                        lambda: {"open": True, "title": "the-harmony-of-silent-notes",
                                 "strokes": []})
    monkeypatch.setattr(subprocess, "run", _never)
    monkeypatch.setattr(app, "_paint_until_finished", _never)
    r = client.post("/api/brush/paint", json={"subject": "the_harmony_of_silent_echoes"})
    assert r.status_code == 200
    out = r.get_json()
    assert out["already"] is True
    assert out["subject"] == "the-harmony-of-silent-notes"
    assert out["painting"] is True


def test_paint_with_work_on_the_easel_does_not_start_a_second_loop(
        client, monkeypatch, sitting_in_progress):
    import brush_state
    monkeypatch.setattr(brush_state, "canvas",
                        lambda: {"open": True, "title": "first",
                                 "strokes": [{"shape": "line"}]})
    monkeypatch.setattr(app, "_paint_until_finished", _never)
    out = client.post("/api/brush/paint", json={"subject": "second"}).get_json()
    assert out["already"] is True and out["resumed"] is False
    assert out["subject"] == "first"


def test_the_ask_button_does_not_start_a_second_loop(
        client, monkeypatch, sitting_in_progress):
    """08:27:28: 'canvas already open (18 stroke(s)) - resuming' started the
    third loop on a canvas two loops were already painting."""
    import brush_state
    monkeypatch.setattr(brush_state, "canvas",
                        lambda: {"open": True, "title": "first",
                                 "strokes": [{"shape": "line"}] * 18})
    monkeypatch.setattr(app, "_paint_until_finished", _never)
    out = client.post("/api/brush/ask").get_json()
    assert out["already"] is True and out["resumed"] is False
    assert out["strokes"] == 18 and out["painting"] is True
    assert out["held_by"] == "the easel"


def test_with_no_sitting_the_ask_button_still_resumes(client, monkeypatch):
    import brush_state
    monkeypatch.setattr(brush_state, "canvas",
                        lambda: {"open": True, "title": "first",
                                 "strokes": [{"shape": "line"}]})
    started = []
    monkeypatch.setattr(app, "_paint_until_finished", lambda t: started.append(t))
    out = client.post("/api/brush/ask").get_json()
    assert out["resumed"] is True
    import time
    for _ in range(50):
        if started:
            break
        time.sleep(0.02)
    assert started == ["first"]


def test_her_paint_function_says_already_painting():
    brain = pytest.importorskip("brain")
    assert "I am already painting" in inspect.getsource(brain)


# ------------------------------------------- the canvas file is always whole
def test_each_brush_process_writes_its_own_temp_file(tmp_path):
    """Three processes wrote canvas.json.tmp at once and the interleaved
    bytes were moved over the canvas. A pid in the temp name means what is
    moved into place is one process's whole file."""
    brush = pytest.importorskip("brush")
    state = tmp_path / "canvas.json"
    old, brush._STATE = brush._STATE, str(state)
    old_dir, brush._DIR = brush._DIR, str(tmp_path)
    try:
        brush._save_state({"open": True, "strokes": []})
    finally:
        brush._STATE, brush._DIR = old, old_dir
    import json
    assert json.loads(state.read_text(encoding="utf-8")) == {"open": True, "strokes": []}
    assert not (tmp_path / "canvas.json.tmp").exists()
    assert "getpid" in inspect.getsource(brush._save_state)


def test_the_sitting_pauses_without_the_commission(monkeypatch):
    """(20261020-2000) Without bounded_autonomy the sitting lays nothing and keeps the canvas."""
    import brush_state as _bs
    state = {"open": True, "title": "t", "strokes": []}
    monkeypatch.setattr(_bs, "canvas", lambda: dict(state))
    calls = []
    monkeypatch.setattr(app, "_brush", lambda *a, **k: calls.append(a) or "Laid a line.")
    monkeypatch.setattr(app, "_bounded_autonomy_allowed", lambda: False)
    asked = []

    class _B:
        def query_lm(self, ask, **kw):
            asked.append(ask)
            return "EXECUTE_TOOL: brush.py | stroke line 0 0 10 10 navy"
    monkeypatch.setattr(app, "brain", _B())
    monkeypatch.setattr(app, "push_event", lambda kind, data: None)
    app._paint_until_finished("t", max_rounds=3, max_strokes=10)
    assert asked == [] and not [c for c in calls if c and c[0] == "stroke"]
    assert state["open"] is True
