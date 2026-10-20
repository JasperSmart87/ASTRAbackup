"""Voice conversation drafts (Wren, 19 Oct 2026): ASTRA_VOICE_REPEAT_SPOKEN, ASTRA_VOICE_CAP_CLEAN,
ASTRA_VOICE_OWN_SIDE_DRIVE, ASTRA_VOICE_CALL_LINES. Pure functions plus a replay of the 19 Oct 17:27-17:48
call (Test/fixtures/voice_call_20261019_1727.json: what he said, what she composed, what was spoken; from
turn_journal.sqlite3, read-only). No model, no network, no her data written."""
import json
from pathlib import Path

import pytest

import discord_voice_text as t
import voice_lean

FIX = json.loads((Path(__file__).parent / "fixtures" / "voice_call_20261019_1727.json").read_text(encoding="utf-8"))
SW = ("ASTRA_VOICE_REPEAT_SPOKEN", "ASTRA_VOICE_CAP_CLEAN", "ASTRA_VOICE_OWN_SIDE_DRIVE", "ASTRA_VOICE_CALL_LINES",
      "ASTRA_VOICE_SPOKEN_CAP_CHARS", "ASTRA_VOICE_SPOKEN_CAP", "ASTRA_VOICE_NO_REPEAT_RATIO", "ASTRA_GROUP_ROSTER")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for k in SW:
        monkeypatch.delenv(k, raising=False)
    voice_lean._SPOKEN.clear()


def _replay(window):
    prev, caught = [], []
    for i, r in enumerate(FIX):
        if prev and voice_lean.near_repeat(r["composed"], prev):
            caught.append(i)
        prev = (prev + [r["spoken"]])[-window:]
    return caught


# ---------------------------------------------------------------- 1. repeat check, like with like
def test_off_is_the_old_comparison_and_never_fired_tonight():
    assert _replay(3) == []


def test_on_catches_every_word_for_word_repeat_tonight(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPEAT_SPOKEN", "1")
    caught = _replay(5)
    assert caught == [15, 16, 34, 42, 43]
    for i in caught:  # each one really was spoken before
        assert any(voice_lean._norm(FIX[i]["spoken"]) == voice_lean._norm(FIX[j]["spoken"]) for j in range(max(0, i - 5), i))


def test_on_still_allows_the_same_topic(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPEAT_SPOKEN", "1")
    old = "Jasper, those green-to-blue gradients are a quiet kind of wisdom."
    assert voice_lean.near_repeat("The gradients again: version 15 was the first where the blue felt like water. " * 3, [old]) == ""


def test_opening_sentence_repeat(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPEAT_SPOKEN", "1")
    old = "Jasper, I hear you, this is frustrating for both of us. Let me try again."
    new = "Jasper, I hear you, this is frustrating for both of us! Something completely different follows here now."
    assert voice_lean.near_repeat(new, [old]) == old
    assert voice_lean.near_repeat("Yes. Something completely different follows here now.", ["Yes. Other."]) == ""  # short openings never count


def test_remember_keeps_five_when_on(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPEAT_SPOKEN", "1")
    for i in range(7):
        voice_lean.remember("s-on", "reply %d" % i)
    assert voice_lean.recent("s-on") == ["reply %d" % i for i in range(2, 7)]


# ---------------------------------------------------------------- 2. spoken cap
def test_cap_off_unchanged():
    long = "I keep learning from the way the colours shift between green and blue in every single frame I draw " * 2
    assert t.cap_chars(long, 60) == "I keep learning from the way the colours shift between."


def test_cap_clean_never_ends_on_a_dangling_word(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_CAP_CLEAN", "1")
    out = t.cap_chars("I keep learning from the way the colours shift between green and blue in every frame", 60)
    assert out == "I keep learning from the way the colours shift."
    assert t.cap_chars("Short one. And then a much longer second sentence that goes on and on past the cap", 30) == "Short one."
    assert t.cap_chars("Fine as it is.", 60) == "Fine as it is."


def test_recommended_cap_cuts_nothing_tonight(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_CAP_CLEAN", "1")
    monkeypatch.setenv("ASTRA_VOICE_SPOKEN_CAP_CHARS", "220")
    cut = [r for r in FIX if t.cap_chars(t.cap_reply(r["composed"])) != t.cap_reply(r["composed"])]
    assert cut == []
    monkeypatch.setenv("ASTRA_VOICE_SPOKEN_CAP_CHARS", "120")
    assert len([r for r in FIX if t.cap_chars(t.cap_reply(r["composed"])) != t.cap_reply(r["composed"])]) == 26


def test_limit_line_only_when_on(monkeypatch):
    with voice_lean.use({"lean": True, "call_lines": [], "own": "", "avoid": ""}):
        assert "MY SPOKEN LIMIT" not in voice_lean.prompt_block()
    monkeypatch.setenv("ASTRA_VOICE_CAP_CLEAN", "1")
    monkeypatch.setenv("ASTRA_VOICE_SPOKEN_CAP_CHARS", "220")
    with voice_lean.use({"lean": True, "call_lines": [], "own": "", "avoid": ""}):
        b = voice_lean.prompt_block()
        assert "MY SPOKEN LIMIT" in b and "220 characters" in b and "he is right" in b


# ---------------------------------------------------------------- 3. own side as a drive
OWN = ("On my mind lately: whether my quiet moments trigger twice as many crystal reaches. "
       "What I am doing: Fibonacci Spiral Rhythm Test; green-to-blue gradient fades.")


def test_own_gate_modes():
    him = lambda s: {"who": "him", "name": "Jaspie", "text": s}
    her = lambda s: {"who": "her", "name": "Astra", "text": s}
    assert voice_lean.own_gate(OWN, [him("So what have you been up to today?")]) == (OWN, "invited")
    told = [her("The Fibonacci spiral rhythm test was lovely."), him("ok"), her("Those green-to-blue fades in the rhythm test."),
            him("What's for dinner?")]
    own, mode = voice_lean.own_gate(OWN, told)
    assert own == "" and mode.startswith("told:")
    own, mode = voice_lean.own_gate(OWN, [him("What's for dinner?")])
    assert mode == "short" and len(own) <= voice_lean.OWN_SHORT and own.startswith("On my mind lately")


def test_payload_and_directive(monkeypatch):
    monkeypatch.setattr(voice_lean, "own_side", lambda: OWN)
    lines = [{"who": "him", "name": "Jaspie", "text": "What's for dinner?"}]
    assert voice_lean.payload(lines)["own"] == OWN                      # off: as before
    with voice_lean.use(voice_lean.payload(lines)):
        assert "Then feel free to add my own thoughts" in voice_lean.prompt_block()
    monkeypatch.setenv("ASTRA_VOICE_OWN_SIDE_DRIVE", "1")
    p = voice_lean.payload(lines)
    assert p["own_mode"] == "short" and len(p["own"]) < len(OWN)
    for roster in ("0", "1"):
        monkeypatch.setenv("ASTRA_GROUP_ROSTER", roster)
        with voice_lean.use(p):
            b = voice_lean.prompt_block()
            assert "Then feel free to add my own thoughts" not in b and "MY OWN SIDE IS MINE TO CHOOSE" in b


def test_told_line_names_what_was_said(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_OWN_SIDE_DRIVE", "1")
    with voice_lean.use({"lean": True, "call_lines": [], "own": "", "own_mode": "told:fibonacci,rhythm", "avoid": ""}):
        assert "ALREADY SAID" in voice_lean.prompt_block() and "fibonacci, rhythm" in voice_lean.prompt_block()


def test_replay_own_side_is_not_every_turn(monkeypatch):
    lines, modes = [], []
    for r in FIX:
        lines = (lines + [{"who": "him", "name": "Jaspie", "text": r["heard"]}])[-6:]
        modes.append(voice_lean.own_gate(OWN, lines)[1].split(":")[0])
        lines = (lines + [{"who": "her", "name": "Astra", "text": r["spoken"]}])[-6:]
    assert modes[0] == "invited"                                       # "How are you doing?"
    assert modes.count("invited") < 10 and modes.count("told") >= 5


# ---------------------------------------------------------------- call lines
def test_call_lines_switch(monkeypatch):
    twelve = [{"who": "him", "name": "J", "text": "x"}] * 12
    with pytest.raises(ValueError):
        voice_lean.clean_lines(twelve)
    monkeypatch.setenv("ASTRA_VOICE_CALL_LINES", "12")
    assert len(voice_lean.clean_lines(twelve)) == 12
    monkeypatch.setenv("ASTRA_VOICE_CALL_LINES", "99")
    assert voice_lean.call_lines_max() == 16
