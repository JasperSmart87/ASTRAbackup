"""A1: who said what, in her working context.

Neuro-sama hears "Vedal said: ..." because the speaker is registered before
he speaks. Astra already knew who was talking (app.resolve_speaker) and
handed it to think(), which then dropped it: history stored the bare text,
the vessel row said "User said" for everyone, and the trust that moved was
always jasper's. With ASTRA_HISTORY_SPEAKERS on, each turn carries its
speaker, an unplaced speaker is said to be unplaced, and the exchange is
filed under the one who spoke.

A bare Brain: the methods under test touch only the history and the two
speaker fields.
"""
from __future__ import annotations

import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

brain_mod = pytest.importorskip("brain")


def _bare(speaker="", how="", turns=4):
    b = brain_mod.Brain.__new__(brain_mod.Brain)
    b._history_lock = threading.Lock()
    b.conversation_history = []
    b.max_history_turns = turns
    b._speaker, b._speaker_how = speaker, how
    return b


def _who(entry):
    """20261020-2000: history entries now also carry dialogue_context/dialogue_scope (dialogue_context.metadata(),
    kept so identical words from two places stay apart). These tests are about role, content and speaker."""
    assert entry.get("dialogue_scope") == "local"
    return {k: v for k, v in entry.items() if k not in ("dialogue_context", "dialogue_scope")}


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("ASTRA_HISTORY_SPEAKERS", "1")


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setenv("ASTRA_HISTORY_SPEAKERS", "0")


def test_each_turn_says_who_said_it(on):
    b = _bare("Zed", "said so")
    b._record_turn("hello there", "Hello, Zed.")
    b._speaker, b._speaker_how = "Jasper", "by sight"
    b._record_turn("what did Zed just say?", "He said hello.")
    users = [m for m in b.conversation_history if m["role"] == "user"]
    assert users[0]["content"] == "Zed said: hello there"
    assert users[0]["raw"] == "hello there" and users[0]["speaker"] == "Zed"
    assert users[1]["content"] == "Jasper said: what did Zed just say?"


def test_only_role_and_content_reach_the_model(on):
    b = _bare("Zed", "said so")
    b._record_turn("hello there", "Hello.")
    snap = b._history_snapshot()
    assert snap == [{"role": "user", "content": "Zed said: hello there"},
                    {"role": "assistant", "content": "Hello."}]


def test_rewind_still_cuts_on_what_was_typed(on):
    b = _bare("Zed", "said so")
    b._record_turn("teh weather", "Pardon?")
    b._record_turn("the weather", "Grey.")
    assert b.rewind_to("teh weather") == 4
    assert b.conversation_history == []


def test_an_unplaced_speaker_is_said_to_be_unplaced(on):
    b = _bare("", "could not tell")
    assert b._speaker_line() == "Talking to me: someone I could not place (could not tell)"
    b._record_turn("hi", "Hi.")
    assert b.conversation_history[0]["content"] == "Someone said: hi"
    assert b._growth_row("hi", "Hi.") == "Someone said: hi | I replied: Hi."
    assert b._interlocutor_id() == "someone"


def test_a_system_ask_with_no_account_of_a_speaker_gets_no_line(on):
    """The shutdown question calls think() with no speaker and no how.
    That is a system asking, not a stranger; no line, no prefix."""
    b = _bare("", "")
    assert b._speaker_line() == ""
    b._record_turn("do you want to sleep?", "Not yet.")
    assert _who(b.conversation_history[0]) == {"role": "user", "content": "do you want to sleep?", "speaker": ""}


def test_a_named_speaker_is_named(on):
    b = _bare("Zed", "by sight")
    assert b._speaker_line().startswith("Talking to me: Zed (by sight)")
    assert b._growth_row("hi", "Hi.") == "Zed said: hi | I replied: Hi."
    assert b._interlocutor_id() == "zed"


def test_the_history_cap_still_holds(on):
    b = _bare("Zed", "said so", turns=2)
    for i in range(5):
        b._record_turn(f"m{i}", f"r{i}")
    assert len(b.conversation_history) == 4
    assert b.conversation_history[0]["content"] == "Zed said: m3"


def test_labels_can_be_hidden_without_losing_identity(off):
    b = _bare("Zed", "said so")
    b._record_turn("hello there", "Hello.")
    assert _who(b.conversation_history[0]) == {"role": "user", "content": "hello there", "speaker": "Zed"}
    assert b._history_snapshot()[0] == {"role": "user", "content": "hello there"}
    assert b._growth_row("hello there", "Hello.") == "Zed said: hello there | I replied: Hello."
    assert b._interlocutor_id() == "zed"
    b._speaker, b._speaker_how = "", "could not tell"
    assert b._speaker_line() == ""
    # rewind on the typed text is the old behaviour, and it still drops the
    # user turn and the reply after it
    assert b.rewind_to("hello there") == 2
    assert b.conversation_history == []


def test_think_takes_its_line_from_speaker_line():
    """The block in think() is the one place the line is built. (20261020-2000: think() is now a thin wrapper
    that sets the dialogue context and calls _think(), where the block lives.)"""
    import inspect
    src = inspect.getsource(brain_mod.Brain._think)
    assert "self._speaker_line()" in src
    assert "Talking to me: " not in src


@pytest.mark.parametrize("labels", ["0", "1"])
def test_identical_words_keep_separate_people_and_unknown_identity(monkeypatch, labels):
    monkeypatch.setenv("ASTRA_HISTORY_SPEAKERS", labels)
    b = _bare()
    rows, identities = [], []
    for speaker in ("Zed", "Jasper", ""):
        b._speaker, b._speaker_how = speaker, "said so" if speaker else "could not tell"
        b._record_turn("I like blue", "Understood.")
        rows.append(b._growth_row("I like blue", "Understood."))
        identities.append(b._interlocutor_id())
    assert identities == ["zed", "jasper", "someone"]
    assert [entry["speaker"] for entry in b.conversation_history if entry["role"] == "user"] == ["Zed", "Jasper", ""]
    assert rows == [f"{who} said: I like blue | I replied: Understood." for who in ("Zed", "Jasper", "Someone")]
