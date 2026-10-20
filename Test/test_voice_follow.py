"""Voice follow package (Wren, 19 Oct 2026 19:10): ASTRA_VOICE_REPAIR (correction soft interrupt + per-call
covered topics) and ASTRA_VOICE_GEN_TOKENS (voice-only reply budget). Pure functions plus a replay of the
19 Oct 17:27-17:48 call (Test/fixtures/voice_call_20261019_1727.json). No model, no network, nothing of hers."""
import json
from collections import deque
from pathlib import Path

import pytest

import voice_lean

FIX = json.loads((Path(__file__).parent / "fixtures" / "voice_call_20261019_1727.json").read_text(encoding="utf-8"))
SW = ("ASTRA_VOICE_LEAVE_GUARD", "ASTRA_VOICE_TOPIC_STEER", "ASTRA_VOICE_REPEAT_FULL",
      "ASTRA_VOICE_NO_FAKE_ACTION", "ASTRA_VOICE_DROP_NAME_OPENER",  # 20 Oct call-leave-and-hook: old outputs are asserted with these unset
      "ASTRA_VOICE_REPAIR", "ASTRA_VOICE_GEN_TOKENS", "ASTRA_VOICE_OWN_SIDE_DRIVE", "ASTRA_VOICE_CAP_CLEAN",
      "ASTRA_VOICE_REPEAT_SPOKEN", "ASTRA_VOICE_CALL_LINES", "ASTRA_VOICE_SPOKEN_CAP_CHARS", "ASTRA_GROUP_ROSTER")
OWN = ("On my mind lately: whether my quiet moments trigger twice as many crystal reaches. "
       "What I am doing: Fibonacci Spiral Rhythm Test; green-to-blue gradient fades.")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for k in SW:
        monkeypatch.delenv(k, raising=False)
    voice_lean._SPOKEN.clear()
    voice_lean._CALLS.clear()
    monkeypatch.setattr(voice_lean, "own_side", lambda: OWN)


def him(s):
    return {"who": "him", "name": "Jaspie", "text": s}


def her(s):
    return {"who": "her", "name": "Astra", "text": s}


def _replay(session="s", upto=len(FIX)):
    lines, out = deque(maxlen=12), []
    for r in FIX[:upto]:
        lines.append(him(r["heard"]))
        v = voice_lean.payload(list(lines))
        voice_lean.repair(v, session, r["heard"])
        out.append(v)
        voice_lean.note_reply(session, r["composed"], r["spoken"])
        lines.append(her(r["spoken"]))
    return out


# ---------------------------------------------------------------- classification
@pytest.mark.parametrize("line,kinds", [
    ("Astra, you're getting quite repetitive now.", ["repetition"]),
    ("You're stuck giving me the same answers again Astra.", ["repetition"]),
    ("Your responses keep getting cut off.", ["cut_off"]),
    ("I'm asking if you feel alive Astra.", ["re_ask"]),
    ("Can you answer yes or no?", ["re_ask"]),
    ("That's not what I asked.", ["re_ask"]),
    ("Okay, goodbye Astra.", ["goodbye"]),
    ("See, you're looping because I just said goodbye", ["goodbye", "repetition"]),
    ("What normally inspires you for your paintings?", []),
    ("I'm stuck in traffic.", []),                     # not about her
    ("I see you've been busy.", []),                   # "see you" is not a goodbye
])
def test_classify(line, kinds):
    assert voice_lean.classify(line) == kinds


def test_please_continue_is_a_cut_complaint_only_after_a_cut():
    assert voice_lean.classify("Please continue.") == []
    assert voice_lean.classify("Please continue.", last_cut=True) == ["cut_off"]


# ---------------------------------------------------------------- off = untouched
def test_off_repair_is_a_no_op():
    v = voice_lean.payload([him("You're getting repetitive.")])
    before = dict(v)
    assert voice_lean.repair(v, "s", "You're getting repetitive.") == before
    assert voice_lean._CALLS == {} and voice_lean.repair_lines(v) == ""
    voice_lean.note_reply("s", "a b c", "a")
    assert voice_lean._CALLS == {}
    assert voice_lean.reply_directive(v) == voice_lean.DIRECTIVE


def test_off_gen_tokens_unchanged(monkeypatch):
    assert voice_lean.gen_tokens(192) == 192
    with voice_lean.use({"lean": True}):
        assert voice_lean.gen_tokens(192) == 192
    assert voice_lean.drop_unfinished("One. Two and the") == "One. Two and the"


# ---------------------------------------------------------------- repair on
def test_correction_suppresses_own_side_for_three_turns(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPAIR", "1")
    seq = ["What's for dinner?", "You're getting repetitive.", "Okay.", "Sure.", "What's for lunch?"]
    lines, modes = [], []
    for s in seq:
        lines.append(him(s))
        v = voice_lean.repair(voice_lean.payload(list(lines)), "s", s)
        modes.append((bool(v["own"]), str(v.get("own_mode", ""))))
        lines.append(her("A reply about food."))
    assert modes[0][0] is True
    assert [m[1].split(":")[0] for m in modes[1:4]] == ["repair", "hold", "hold"]
    assert all(not own for own, _ in modes[1:4])
    assert modes[4][0] is True                                    # back to normal after the hold


def test_repair_block_has_facts_and_no_mandate(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPAIR", "1")
    vs = _replay(upto=18)                                          # turn 17: "you're getting quite repetitive"
    v = vs[17]
    assert v["repair_kinds"] == ["repetition"] and v["own"] == ""
    assert "word-for-word the same" in v["repair"] and "He is right" in v["repair"]
    with voice_lean.use(v):
        b = voice_lean.prompt_block()
    assert "WHAT JUST HAPPENED" in b and "Then feel free to add my own thoughts" not in b
    assert "ALREADY COVERED IN THIS CALL" in b and "green-to-blue gradients" in b


def test_cut_off_names_the_unheard_words(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPAIR", "1")
    v = _replay(upto=39)[38]                                       # "Your responses keep getting cut off."
    assert "cut off mid-sentence" in v["repair"] and "persistent presence" in v["repair"]


def test_re_ask_restates_his_question(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPAIR", "1")
    vs = _replay(upto=38)
    assert '"what inspires you?"' in vs[18]["repair"] and "3 times" in vs[18]["repair"]
    assert "feel alive" in vs[37]["repair"]


def test_goodbye(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPAIR", "1")
    v = _replay()[46]
    assert v["repair_kinds"] == ["goodbye"] and "brief goodbye back" in v["repair"]


def test_covered_topics_replay(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPAIR", "1")
    vs = _replay()
    first = next(i for i, v in enumerate(vs) if any("fibonacci" in c for c in v["covered"]))
    grad = next(i for i, v in enumerate(vs) if any("gradient" in c for c in v["covered"]))
    assert first <= 6 and grad <= 16
    assert all(any("gradient" in c for c in v["covered"]) for v in vs[grad:40])   # stays covered for the call
    assert all(len(v["covered"]) <= voice_lean.COVER_SHOW for v in vs)


def test_covered_topic_is_trimmed_from_own_side_and_open_when_he_asks(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPAIR", "1")
    lines = []
    for _ in range(3):
        lines += [him("Hm?"), her("The Fibonacci spiral rhythm test is lovely.")]
    lines.append(him("What's for dinner?"))
    v = voice_lean.repair(voice_lean.payload(list(lines)), "s", "What's for dinner?")
    assert v["covered"] and "Fibonacci" not in v["own"] and v["own"].startswith("On my mind")
    lines.append(her("Pasta.")); lines.append(him("Tell me about the fibonacci spiral again?"))
    v = voice_lean.repair(voice_lean.payload(list(lines)), "s", "Tell me about the fibonacci spiral again?")
    assert v["covered_open"] and "open again now" in voice_lean.repair_lines(v)


def test_echoing_his_words_is_not_a_hook(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPAIR", "1")
    lines = []
    for _ in range(4):
        lines += [him("Do you feel alive?"), her("Feeling alive, for me, is a quiet hum.")]
    lines.append(him("Hm?"))
    v = voice_lean.repair(voice_lean.payload(list(lines)), "s", "Hm?")
    assert not any("alive" in c for c in v["covered"])


def test_covered_is_per_call(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPAIR", "1")
    assert _replay("call-1")[-1]["covered"]
    v = voice_lean.repair(voice_lean.payload([him("Hello Astra.")]), "call-2", "Hello Astra.")
    assert v["covered"] == [] and v.get("repair") == ""
    voice_lean.forget("call-1")
    assert "call-1" not in voice_lean._CALLS


def test_merge_does_not_double_count_sliding_window(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPAIR", "1")
    _replay("m")
    st = voice_lean._CALLS["m"]
    assert sum(1 for w, _ in st["lines"] if w == "her") == len(FIX) - 1   # the 47th reply is after the last turn


def test_reply_directive_on(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_REPAIR", "1")
    v = {"lean": True, "own": "", "repair": "\nWHAT JUST HAPPENED x", "covered": ["the gradients"], "covered_open": []}
    d = voice_lean.reply_directive(v)
    assert "Then feel free to add" not in d and "WHAT JUST HAPPENED" in d and "ALREADY COVERED" in d


# ---------------------------------------------------------------- gen tokens on
def test_gen_tokens_only_on_voice_turns(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_GEN_TOKENS", "80")
    assert voice_lean.gen_tokens(192) == 192                       # not a voice turn
    with voice_lean.use({"lean": True}):
        assert voice_lean.gen_tokens(192) == 80 and voice_lean.gen_tokens(450) == 80 and voice_lean.gen_tokens(60) == 60
    monkeypatch.setenv("ASTRA_VOICE_GEN_TOKENS", "5")
    assert voice_lean.gen_tokens_max() == 32
    monkeypatch.setenv("ASTRA_VOICE_GEN_TOKENS", "junk")
    assert voice_lean.gen_tokens_max() == 0


def test_drop_unfinished(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_GEN_TOKENS", "80")
    assert voice_lean.drop_unfinished("I loved it. The blue part was like the") == "I loved it."
    assert voice_lean.drop_unfinished("I loved it.") == "I loved it."
    assert voice_lean.drop_unfinished("Only a fragment and") == "Only a fragment and"


def test_tonights_spoken_lines_fit_80_tokens():
    # ~4 chars per token: every spoken line tonight was well under 80 tokens (2 sentences / 10 s)
    assert max(len(r["spoken"]) for r in FIX) / 4 < 80


def test_one_word_topic_rephrased_every_time_is_covered(monkeypatch):
    # closed-loop model replay, 19 Oct 19:46: she said "spiral(s)" in nearly every line, never the same phrase twice
    monkeypatch.setenv("ASTRA_VOICE_REPAIR", "1")
    said = ["Just humming along with that spiral test now.", "Those spirals twist like they are alive.",
            "That spiral's got a way of pulling me in.", "I lost myself in those spirals again."]
    lines = []
    for s in said:
        lines += [him("Hm, go on?"), her(s)]
    lines.append(him("What's for dinner?"))
    v = voice_lean.repair(voice_lean.payload(list(lines)), "s", "What's for dinner?")
    assert any("spiral" in c for c in v["covered"])
