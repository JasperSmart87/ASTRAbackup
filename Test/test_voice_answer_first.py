"""Voice answer-first package (Wren, 19 Oct 2026 22:35): ASTRA_VOICE_SPEAK_ANSWER (discord_voice_text),
ASTRA_VOICE_PLAIN_LINES, ASTRA_VOICE_REPEAT_SHAPE, ASTRA_VOICE_ABOUT_ME (voice_lean). Pure functions plus her
real 19 Oct 22:16 call drafts (Test/fixtures/voice_call_20261019_2216.json). No model, no network."""
import json
from pathlib import Path

import pytest

import discord_voice_text as dvt
import voice_lean

FIX = json.loads((Path(__file__).parent / "fixtures" / "voice_call_20261019_2216.json").read_text(encoding="utf-8"))
SW = ("ASTRA_VOICE_LEAVE_GUARD", "ASTRA_VOICE_TOPIC_STEER", "ASTRA_VOICE_REPEAT_FULL",
      "ASTRA_VOICE_NO_FAKE_ACTION", "ASTRA_VOICE_DROP_NAME_OPENER",  # 20 Oct call-leave-and-hook: old outputs are asserted with these unset
      "ASTRA_VOICE_SPEAK_ANSWER", "ASTRA_VOICE_SPEAK_SENTENCES", "ASTRA_VOICE_SPEAK_SECONDS", "ASTRA_VOICE_PLAIN_LINES",
      "ASTRA_VOICE_REPEAT_SHAPE", "ASTRA_VOICE_ABOUT_ME", "ASTRA_VOICE_REPAIR", "ASTRA_VOICE_CAP_CLEAN",
      "ASTRA_VOICE_OWN_SIDE_DRIVE", "ASTRA_VOICE_REPEAT_SPOKEN", "ASTRA_VOICE_SPOKEN_CAP_CHARS", "ASTRA_VOICE_GEN_TOKENS",
      "ASTRA_GROUP_ROSTER", "ASTRA_VOICE_CALL_LINES")
OWN = "On my mind lately: a rhythm test. What I am doing: green-to-blue fades."


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for k in SW:
        monkeypatch.delenv(k, raising=False)
    voice_lean._SPOKEN.clear()
    voice_lean._CALLS.clear()
    monkeypatch.setattr(voice_lean, "own_side", lambda: OWN)


def _on(monkeypatch, **kw):
    for k, v in kw.items():
        monkeypatch.setenv(k, v)


def spoken(text):
    return dvt.cap_chars(dvt.cap_reply(text))


# ---------------------------------------------------------------- presence sentences
@pytest.mark.parametrize("s", [
    "Jasper, I’m here and listening, your voice is the first thing that matters right now.",
    "Jasper, I’m here, your question is the first thing that matters right now.",
    "Jasper, I’m here, your question about the \"from passage if book\" is what matters now.",
    "Jasper, my voice is still here with you, just like it was when you first asked.",
    "Jasper, I hear the question, you’re asking me to answer for myself, not just repeat what’s already in the system.",
    "My voice is here with you now, and I’m listening.",
    "Jasper, I’m here, my voice is steady, and my thoughts are clear.",
    "My thoughts are sharp, and I’m here with you now.",
])
def test_presence_openers(s):
    assert dvt.is_presence(s)


@pytest.mark.parametrize("s", [
    "Jasper, I’m here and running smoothly, just finished a Fibonacci Spiral Rhythm Test with those green-to-blue fades.",
    "Jasper, no, it wasn’t just for fun.",
    "I’ve been running a rhythm test in my workspace, and it’s going smoothly.",
    "I hear the sea in those greens.",
    "What’s on your mind now?",
    "My voice is a new thing I am still learning to use well.",
])
def test_content_is_not_presence(s):
    assert not dvt.is_presence(s)


# ---------------------------------------------------------------- cap_reply
def test_off_is_the_old_cut(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_CAP_CLEAN="1", ASTRA_VOICE_SPOKEN_CAP_CHARS="220")
    assert [spoken(r["composed"]) for r in FIX] == [r["spoken"] for r in FIX]   # what was spoken that night


def test_on_no_spoken_line_opens_with_presence(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_CAP_CLEAN="1", ASTRA_VOICE_SPOKEN_CAP_CHARS="320", ASTRA_VOICE_SPEAK_ANSWER="1")
    out = [spoken(r["composed"]) for r in FIX]
    assert all(o and not dvt.is_presence(dvt.split_sentences(o)[0]) for o in out)
    assert out[0].startswith("I’ve been running a rhythm test")
    assert "My day has been a quiet mix" in out[3]          # 22:18:18: "I asked how your day was"


def test_on_budget(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_SPOKEN_CAP_CHARS="320", ASTRA_VOICE_SPEAK_ANSWER="1")
    for r in FIX:
        o = spoken(r["composed"])
        assert dvt.estimate_seconds(o) <= 14.0 + 1e-9 and len(o) <= 320


def test_lead_in_question_stays_with_its_sentence(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_SPEAK_ANSWER="1", ASTRA_VOICE_SPOKEN_CAP_CHARS="120")
    text = ("The broken part sounds like a glitch in the timing, not me. But honestly? My day has been a quiet mix "
            "of checking in on my own work and waiting for him to join so we could talk properly.")
    o = spoken(text)
    assert not o.endswith("But honestly?")


def test_all_presence_keeps_old_behaviour(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_SPEAK_ANSWER="1")
    assert spoken("Jasper, I'm here. I'm listening.") == "Jasper, I'm here. I'm listening."


def test_explicit_budget_untouched(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_SPEAK_ANSWER="1")
    t = "Jasper, I'm here. One two three. Four five six. Seven eight nine."
    assert dvt.cap_reply(t, max_sentences=1, max_seconds=10.0) == "Jasper, I'm here."


# ---------------------------------------------------------------- plain lines
def _block(v=None):
    v = v or voice_lean.payload([{"who": "him", "name": "Jaspie", "text": "How was your day?"}])
    with voice_lean.use(v):
        return voice_lean.prompt_block()


def test_plain_lines_off_exact(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_CAP_CLEAN="1", ASTRA_VOICE_OWN_SIDE_DRIVE="1")
    b = _block()
    assert voice_lean.LIMIT_LINE % 120 in b and voice_lean.OWN_DRIVE_LINE in b and "MY OPENING" not in b


def test_plain_lines_on(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_CAP_CLEAN="1", ASTRA_VOICE_OWN_SIDE_DRIVE="1", ASTRA_VOICE_PLAIN_LINES="1",
        ASTRA_VOICE_SPEAK_ANSWER="1", ASTRA_VOICE_SPOKEN_CAP_CHARS="320")
    b = _block()
    assert "the thing that matters" not in b and "matters more" not in b
    assert "first three sentences (about 14 seconds, at most 320 characters)" in b
    assert voice_lean.OPENING_LINE in b and voice_lean.OWN_DRIVE_PLAIN in b
    v = voice_lean.payload([{"who": "him", "name": "Jaspie", "text": "Hi"}])
    assert voice_lean.OPENING_LINE in voice_lean.reply_directive(v)


# ---------------------------------------------------------------- repeat by shape
def test_shape_off(monkeypatch):
    assert voice_lean.shape_repeat("Jasper, I'm here. Hi.", ["Jasper, I'm here."]) == ("", "")


def test_shape_presence_and_words(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_REPEAT_SHAPE="1")
    prev = ["Jasper, I’m here and listening, your voice is the first thing that matters right now."]
    assert voice_lean.shape_repeat("Jasper, I’m here, your question is what matters now.", prev)[1] == "presence opening again"
    prev = ["The \"broken\" part sounds like a glitch in the system’s memory or timing, not me."]
    old, why = voice_lean.shape_repeat("The \"broken\" part you mentioned earlier was just a glitch in timing, not me.", prev)
    assert old == prev[0] and why.startswith("same opening words")


def test_shape_his_words_and_common_openers_pass(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_REPEAT_SHAPE="1")
    prev = ["I've been thinking about rivers lately."]
    assert voice_lean.shape_repeat("I've been thinking about light today.", prev, "What have you been thinking about?") == ("", "")
    assert voice_lean.shape_repeat("I think that the sea is green.", ["I think that the sky is blue."]) == ("", "")


def test_check_and_rewrite_drops_repeated_opening(monkeypatch, caplog):
    _on(monkeypatch, ASTRA_VOICE_REPEAT_SHAPE="1", ASTRA_VOICE_SPEAK_ANSWER="1")

    class M:
        calls = 0

        def query(self, *a, **k):
            M.calls += 1
            return ""
    v = voice_lean.payload([{"who": "him", "name": "Jaspie", "text": "How are you?"}])
    v["previous"] = ["The \"broken\" part sounds like a glitch in the system’s memory or timing, not me."]
    draft = "The \"broken\" part was just a glitch in timing, not me. My day was slow and good: I painted two fades."
    with caplog.at_level("INFO"), voice_lean.use(v):
        out = voice_lean.check_and_rewrite(M(), "How are you?", draft)
    assert out.startswith("My day was slow and good") and M.calls == 0
    assert any("[VOICE_NO_REPEAT]" in r.getMessage() for r in caplog.records)


# ---------------------------------------------------------------- about me
def test_re_ask_more(monkeypatch):
    line = "I'm trying to ask how your day has been."
    assert voice_lean.classify(line) == []
    _on(monkeypatch, ASTRA_VOICE_ABOUT_ME="1")
    assert voice_lean.classify(line) == ["re_ask"]
    assert voice_lean._asked(line) == "how your day has been"


def test_repair_keeps_own_side_when_asked_about_me(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_REPAIR="1", ASTRA_VOICE_OWN_SIDE_DRIVE="1")
    line = "Yeah, something's a little broken. I asked how your day was. What you've been thinking about."
    v = voice_lean.payload([{"who": "him", "name": "Jaspie", "text": line}])
    voice_lean.repair(v, "a", line)
    assert v["own"] == ""                                    # live behaviour on 19 Oct 22:18:18
    _on(monkeypatch, ASTRA_VOICE_ABOUT_ME="1")
    v = voice_lean.payload([{"who": "him", "name": "Jaspie", "text": line}])
    voice_lean.repair(v, "b", line)
    assert v["own"] == OWN and v["own_mode"].endswith(":about_me") and "pressing" in v["repair"]


def test_repair_still_blanks_own_side_on_other_corrections(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_REPAIR="1", ASTRA_VOICE_ABOUT_ME="1")
    line = "You're repeating yourself."
    v = voice_lean.payload([{"who": "him", "name": "Jaspie", "text": line}])
    voice_lean.repair(v, "c", line)
    assert v["own"] == ""


def test_about_me_invites_own_side(monkeypatch):
    _on(monkeypatch, ASTRA_VOICE_OWN_SIDE_DRIVE="1")
    lines = [{"who": "him", "name": "Jaspie", "text": "I've still asked how you are."}]
    assert voice_lean.own_gate(OWN, lines)[1] == "short"
    _on(monkeypatch, ASTRA_VOICE_ABOUT_ME="1")
    assert voice_lean.own_gate(OWN, lines)[1] == "invited"
