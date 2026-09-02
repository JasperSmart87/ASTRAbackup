"""B1: a retained call's result stays one more turn.

Neuro's SDK marks game state ephemeral (forgotten after the action) or
retained. Astra's synthesis prompt discards the body block by design, so
what the easel or the remember call answered was gone the moment the turn
ended. A Tool may now be retained: the first line of what it returned stays
in front of her for retain_turns turns, as "Last turn I did: ...".
"""
from __future__ import annotations

import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

calling = pytest.importorskip("calling")
brain_mod = pytest.importorskip("brain")


def _registry():
    reg = calling.Registry()
    reg.add(calling.Tool("paint", lambda subject="": "Canvas open for " + subject + ".\nMore.",
                         {"subject": "s"}, "paint", retain=True))
    reg.add(calling.Tool("what_time", lambda: "System Time: noon", {}, "time"))
    return reg


def test_converse_hands_back_the_first_line_of_a_retained_result():
    reg = _registry()
    replies = ['CALL: {"fn": "paint", "args": {"subject": "the fig tree"}}\n'
               'CALL: {"fn": "what_time", "args": {}}',
               "Painting now."]
    asks = []

    def ask(system, user):
        asks.append(user)
        return replies[len(asks) - 1]

    kept: list = []
    final, ran = calling.converse(ask, reg, "identity", "paint something", max_rounds=2,
                                  retained=kept)
    assert final == "Painting now."
    assert [r["fn"] for r in ran] == ["paint", "what_time"]
    assert kept == ["Canvas open for the fig tree."], "only the retained tool, first line only"


def test_converse_without_the_parameter_is_unchanged():
    reg = _registry()
    final, ran = calling.converse(lambda s, u: "Nothing to do.", reg, "i", "hi", max_rounds=2)
    assert final == "Nothing to do." and ran == []


def _bare():
    b = brain_mod.Brain.__new__(brain_mod.Brain)
    b._history_lock = threading.Lock()
    b.conversation_history = []
    b._retained, b._turn_n = [], 0
    return b


def test_a_retained_line_is_shown_for_retain_turns_turns_then_gone(monkeypatch):
    monkeypatch.setenv("ASTRA_RETAIN_CALLS", "1")
    b = _bare()
    b._turn_n = 1
    b._note_retained(["Canvas open for the fig tree."])
    assert b._retained_lines() == "", "not on the turn it happened"
    b._turn_n = 2
    assert b._retained_lines() == "Last turn I did: Canvas open for the fig tree."
    b._turn_n = 3
    assert b._retained_lines() == "Before that I did: Canvas open for the fig tree."
    b._turn_n = 4
    assert b._retained_lines() == ""


def test_at_most_two_lines_newest_last(monkeypatch):
    monkeypatch.setenv("ASTRA_RETAIN_CALLS", "1")
    b = _bare()
    b._turn_n = 1
    b._note_retained(["a", "b", "c"])
    b._turn_n = 2
    lines = b._retained_lines().splitlines()
    assert lines == ["Last turn I did: b", "Last turn I did: c"]


def test_with_the_flag_off_nothing_is_kept(monkeypatch):
    monkeypatch.setenv("ASTRA_RETAIN_CALLS", "0")
    b = _bare()
    b._turn_n = 1
    b._note_retained(["Canvas open for the fig tree."])
    b._turn_n = 2
    assert b._retained == [] and b._retained_lines() == ""


def test_paint_and_remember_are_retained_in_the_live_registry():
    import inspect
    src = inspect.getsource(brain_mod.Brain._build_registry)
    paint = src[src.index('_add("paint"'):][:600]
    assert "retain=True" in paint
    remember = src[src.index('_add("remember"'):][:900]
    assert "retain=True" in remember
    assert "retained=_kept" in inspect.getsource(brain_mod.Brain.think)
