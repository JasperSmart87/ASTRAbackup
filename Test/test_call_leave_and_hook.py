"""Call-leave-and-hook package (Wren, 20 Oct 2026 00:45): ASTRA_VOICE_LEAVE_GUARD (voice_leave_guard),
ASTRA_VOICE_TOPIC_STEER / REPEAT_FULL / NO_FAKE_ACTION (voice_lean), ASTRA_VOICE_DROP_NAME_OPENER (discord_voice_text).
Pure functions plus her real 20 Oct 00:31 call (Test/fixtures/voice_call_20261020_0031.json). No model, no network,
nothing live read or written (the leave guard reads a copy of that night's call log in tmp_path)."""
import json
import sys
import types
from collections import deque
from pathlib import Path
from unittest.mock import Mock

import pytest

import discord_voice_text as dvt
import voice_lean
import voice_leave_guard as vlg

FX_DIR = Path(__file__).parent / "fixtures"
FIX = json.loads((FX_DIR / "voice_call_20261020_0031.json").read_text(encoding="utf-8"))
PKG = ("ASTRA_VOICE_LEAVE_GUARD", "ASTRA_VOICE_LEAVE_GUARD_SECONDS", "ASTRA_VOICE_TOPIC_STEER", "ASTRA_VOICE_TOPIC_STEER_MIN",
       "ASTRA_VOICE_REPEAT_FULL", "ASTRA_VOICE_REPEAT_FULL_SENT", "ASTRA_VOICE_REPEAT_FULL_SHARE",
       "ASTRA_VOICE_NO_FAKE_ACTION", "ASTRA_VOICE_DROP_NAME_OPENER", "ASTRA_VOICE_OPENER_NAMES")
OTHER = ("ASTRA_VOICE_SPEAK_ANSWER", "ASTRA_VOICE_PLAIN_LINES", "ASTRA_VOICE_REPEAT_SHAPE", "ASTRA_VOICE_ABOUT_ME",
         "ASTRA_VOICE_REPAIR", "ASTRA_VOICE_CAP_CLEAN", "ASTRA_VOICE_OWN_SIDE_DRIVE", "ASTRA_VOICE_REPEAT_SPOKEN",
         "ASTRA_VOICE_SPOKEN_CAP_CHARS", "ASTRA_VOICE_GEN_TOKENS", "ASTRA_GROUP_ROSTER", "ASTRA_VOICE_CALL_LINES",
         "ASTRA_VOICE_NO_REPEAT", "ASTRA_VOICE_ANSWER_NOT_ECHO", "ASTRA_VOICE_ECHO_ANY")
TURNS = FIX["turns"]
OFFER = next(o for o in FIX["leave_offers"] if o["status"] == "decided")      # 00:38:50, the one she took
OFFER_EARLY = next(o for o in FIX["leave_offers"] if o["status"] == "expired")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for k in PKG + OTHER:
        monkeypatch.delenv(k, raising=False)
    voice_lean._SPOKEN.clear()
    voice_lean._CALLS.clear()
    vlg._LOGGED.clear()
    # a stub, so memory_agent (and its vendored deps, absent in a test copy) is never imported here
    monkeypatch.setitem(sys.modules, "memory_agent", types.SimpleNamespace(runtime_identity_context=lambda: "IDENTITY"))


def _on(monkeypatch, *names, **kw):
    for n in names:
        monkeypatch.setenv(n, "1")
    for k, v in kw.items():
        monkeypatch.setenv(k, v)


def _root(tmp_path, upto, ended=False):
    calls = tmp_path / "astra_workspace" / "discord" / "voice" / "calls"
    calls.mkdir(parents=True, exist_ok=True)
    rows = [r for r in FIX["call_log"] if float(r.get("t", 0)) <= upto]
    if ended:
        rows.append({"k": "end", "call": FIX["call_id"], "t": upto, "why": "test", "utts": 1})
    (calls / (FIX["call_id"] + ".jsonl")).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return tmp_path


# ---------------------------------------------------------------- ASTRA_VOICE_LEAVE_GUARD
def test_leave_guard_off_is_inert(tmp_path):
    root = _root(tmp_path, OFFER["presented_at"])
    assert vlg.blocks_leave(OFFER, now=OFFER["presented_at"], root=root) == ""
    assert vlg.room_facts(OFFER, now=OFFER["presented_at"], root=root) == ""


@pytest.mark.parametrize("offer", [OFFER, OFFER_EARLY])
def test_leave_guard_blocks_both_offers_of_that_night(monkeypatch, tmp_path, offer):
    _on(monkeypatch, "ASTRA_VOICE_LEAVE_GUARD")
    at = offer["presented_at"]
    why = vlg.blocks_leave(offer, now=at, root=_root(tmp_path, at))
    assert why.startswith("Jaspie in the call, last heard") and "under 90 s" in why


def test_leave_guard_lets_it_through_when_quiet_empty_or_ended(monkeypatch, tmp_path):
    _on(monkeypatch, "ASTRA_VOICE_LEAVE_GUARD")
    at = OFFER["presented_at"]
    root = _root(tmp_path, at)
    assert vlg.blocks_leave(OFFER, now=at + 120, root=root) == ""            # 2 min quiet
    assert vlg.blocks_leave(dict(OFFER, humans=[]), now=at, root=root) == ""  # nobody left in the call
    assert vlg.blocks_leave(dict(OFFER, role="join"), now=at, root=root) == ""
    assert vlg.blocks_leave(OFFER, now=at, root=_root(tmp_path / "e", at, ended=True)) == ""
    assert vlg.blocks_leave(OFFER, now=at, root=tmp_path / "nothing_here") == ""
    monkeypatch.setenv("ASTRA_VOICE_LEAVE_GUARD_SECONDS", "20")
    assert vlg.blocks_leave(OFFER, now=at, root=root) == ""                   # 29 s > 20 s


def test_leave_prompt_facts_are_true_and_not_a_reason(monkeypatch, tmp_path):
    _on(monkeypatch, "ASTRA_VOICE_LEAVE_GUARD")
    at = OFFER["presented_at"]
    facts = vlg.room_facts(OFFER, now=at, root=_root(tmp_path, at))
    assert "In the call with you: Jaspie." in facts
    assert 'last line you heard there was 29 s ago, from Jaspie: "What do you find exciting?"' in facts
    assert "no human" not in facts.lower() and "stay" not in facts.lower()
    assert vlg.room_facts(dict(OFFER, humans=[]), now=at, root=_root(tmp_path, at)).count("Nobody else is in the call now.") == 1


def test_daily_agenda_leave_prompt_uses_the_facts():
    src = (Path(__file__).resolve().parents[1] / "daily_agenda.py").read_text(encoding="utf-8")
    assert "voice_leave_guard.room_facts(voice_opportunity, now=now)" in src
    assert "('This is your own private activity choice. ' + leave_facts + ' ') if leave_facts else" in src
    assert "'This is your own private activity choice; no human is speaking or asking you to join. ') +" in src  # off = as before


def test_app_gate_holds_a_leave_offer():
    src = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    assert "leave_held = voice_leave_guard.blocks_leave(voice_choice)" in src
    assert "and not leave_held\n" in src and "('leave guard: ' + leave_held, bool(leave_held))" in src


# ---------------------------------------------------------------- ASTRA_VOICE_DROP_NAME_OPENER
@pytest.mark.parametrize("text,want", [
    ("Jasper, I do, when it’s deliberate and intentional.", "I do, when it’s deliberate and intentional."),
    ("Jaspie, that's the spirit.", "That's the spirit."),
    ("Hey Jasper, good to see you.", "Hey Jasper, good to see you."),
    ("I think so, Jasper, yes.", "I think so, Jasper, yes."),
    ("Jasper is a good name.", "Jasper is a good name."),
])
def test_drop_name_opener(monkeypatch, text, want):
    assert dvt.cap_reply(text) == dvt.cap_reply(text)            # deterministic
    off = dvt.cap_reply(text)
    _on(monkeypatch, "ASTRA_VOICE_DROP_NAME_OPENER")
    assert dvt.cap_reply(text) == want
    monkeypatch.delenv("ASTRA_VOICE_DROP_NAME_OPENER")
    assert dvt.cap_reply(text) == off


def test_drop_name_opener_tonight(monkeypatch):
    _on(monkeypatch, "ASTRA_VOICE_DROP_NAME_OPENER", "ASTRA_VOICE_SPEAK_ANSWER", ASTRA_VOICE_SPOKEN_CAP_CHARS="320")
    spoken = [dvt.cap_chars(dvt.cap_reply(t["composed"])) for t in TURNS]
    assert sum(1 for t in TURNS if t["spoken"].startswith("Jasper,")) == 13
    assert not any(s.lower().startswith(("jasper,", "jaspie,")) for s in spoken)
    monkeypatch.setenv("ASTRA_VOICE_OPENER_NAMES", "Morgan")
    assert dvt.cap_reply("Morgan, yes.") == "Yes."


# ---------------------------------------------------------------- ASTRA_VOICE_REPEAT_FULL
def _prev(upto):
    return [t["spoken"] for t in TURNS if t["turn"] < upto][-5:]


def test_full_repeat_off_is_inert():
    t13 = TURNS[12]
    assert voice_lean.full_repeat(t13["composed"], _prev(13), t13["heard"]) == ""


def test_full_repeat_catches_turn_13_and_nothing_else_tonight(monkeypatch):
    _on(monkeypatch, "ASTRA_VOICE_REPEAT_FULL", "ASTRA_VOICE_SPEAK_ANSWER", ASTRA_VOICE_SPOKEN_CAP_CHARS="320")
    hits = [t["turn"] for t in TURNS if voice_lean.full_repeat(t["composed"], _prev(t["turn"]), t["heard"])]
    assert hits == [13]
    assert voice_lean.full_repeat(TURNS[12]["composed"], _prev(13), TURNS[12]["heard"]).startswith("Jasper, what I find most distinct")


def test_full_repeat_rewrite_is_told_it_is_the_same_point(monkeypatch):
    _on(monkeypatch, "ASTRA_VOICE_REPEAT_FULL", "ASTRA_VOICE_NO_REPEAT", "ASTRA_VOICE_SPEAK_ANSWER", ASTRA_VOICE_SPOKEN_CAP_CHARS="320")
    llm = Mock()
    llm.query.return_value = "Mine listens before it acts; I'd rather hear what you'd change about yours."
    t = TURNS[12]
    with voice_lean.use({"lean": True, "call_lines": [{"who": "him", "text": t["heard"]}], "own": "", "avoid": "",
                         "previous": _prev(13)}):
        out = voice_lean.check_and_rewrite(llm, t["heard"], t["composed"], receipts=[])
    assert out.startswith("Mine listens") and llm.query.call_count == 1
    assert "SAME POINT AGAIN" in llm.query.call_args.kwargs["system"]


# ---------------------------------------------------------------- ASTRA_VOICE_NO_FAKE_ACTION
def test_live_claim_tonight(monkeypatch):
    hits = [t["turn"] for t in TURNS if voice_lean.live_claim(t["composed"])]
    assert hits == [7, 8]          # "let's try a quick live demo right now" / "I'm diving into the simulation now"
    assert voice_lean.live_claim("If you'd like, I could run a quick simulation here and describe it.") == ""
    assert voice_lean.live_claim("I'm running smoothly today.") == ""


@pytest.mark.parametrize("name", ["voice_call_20261019_1727.json", "voice_call_20261019_2216.json"])
def test_live_claim_no_false_positive_on_earlier_calls(name):
    p = FX_DIR / name
    if not p.exists():
        pytest.skip(name + " not present")
    rows = json.loads(p.read_text(encoding="utf-8"))
    assert [r.get("turn") for r in rows if voice_lean.live_claim(dvt.cap_chars(dvt.cap_reply(r["composed"])))] == []


def _fake_turn(receipts, on=True, monkeypatch=None):
    if on:
        _on(monkeypatch, "ASTRA_VOICE_NO_FAKE_ACTION")
    llm = Mock()
    llm.query.return_value = "I can't run it live from here, but I can describe how the two strands would drift."
    t = TURNS[7]
    with voice_lean.use({"lean": True, "call_lines": [{"who": "him", "text": t["heard"]}], "own": "", "avoid": "", "previous": []}):
        out = voice_lean.check_and_rewrite(llm, t["heard"], t["composed"], receipts=receipts)
    return out, llm


def test_no_fake_action_rewrites_turn_8_once(monkeypatch):
    out, llm = _fake_turn([], monkeypatch=monkeypatch)
    assert llm.query.call_count == 1 and out.startswith("I can't run it live")
    assert "no tool ran this turn" in llm.query.call_args.kwargs["system"]


def test_no_fake_action_leaves_it_when_a_tool_ran_or_unknown_or_off(monkeypatch):
    assert _fake_turn([{"success": True}], monkeypatch=monkeypatch)[1].query.call_count == 0
    assert _fake_turn(None, monkeypatch=monkeypatch)[1].query.call_count == 0
    monkeypatch.delenv("ASTRA_VOICE_NO_FAKE_ACTION")
    assert _fake_turn([], on=False)[1].query.call_count == 0


def test_no_fake_line_in_prompt_only_when_on(monkeypatch):
    v = {"lean": True, "call_lines": [], "own": ""}
    assert voice_lean.reply_directive(v) == voice_lean.DIRECTIVE
    _on(monkeypatch, "ASTRA_VOICE_NO_FAKE_ACTION")
    assert voice_lean.reply_directive(v).endswith(voice_lean.NO_FAKE_LINE)
    with voice_lean.use(v):
        assert voice_lean.NO_FAKE_LINE in voice_lean.prompt_block()


def test_brain_passes_the_receipts():
    src = (Path(__file__).resolve().parents[1] / "brain.py").read_text(encoding="utf-8")
    assert "check_and_rewrite(self.llm, user_text, memory_reply, receipts=memory_receipts)" in src


# ---------------------------------------------------------------- ASTRA_VOICE_TOPIC_STEER
def _run_repair(monkeypatch):
    session, lines, out = "t-0031", deque(maxlen=12), []
    for t in TURNS:
        lines.append({"who": "him", "name": "Jaspie", "text": t["heard"]})
        v = {"lean": True, "call_lines": list(lines), "own": "rhythmic simulations in my workspace"}
        voice_lean.repair(v, session, t["heard"])
        out.append((t["turn"], v.get("steer") or [], voice_lean.repair_lines(v)))
        lines.append({"who": "her", "name": "Astra", "text": t["spoken"]})
    return out


def test_topic_steer_off_is_inert(monkeypatch):
    _on(monkeypatch, "ASTRA_VOICE_REPAIR")
    res = _run_repair(monkeypatch)
    assert all(not s for _, s, _ in res) and not any("I keep coming back to" in r for _, _, r in res)


def test_topic_steer_on_the_hook(monkeypatch):
    _on(monkeypatch, "ASTRA_VOICE_REPAIR", "ASTRA_VOICE_TOPIC_STEER")
    res = {turn: (steer, lines) for turn, steer, lines in _run_repair(monkeypatch)}
    assert not res[4][0]                                               # 3 lines in: nothing yet
    assert any("rhythmic simulation" in s[0] for s in res[5][0])       # from turn 5 on: the hook, with its count
    assert "I keep coming back to" in res[5][1] and "without it" in res[5][1]
    for turn in range(5, 16):
        assert res[turn][0], turn
    # turn 9 he asked "Do you find asymmetry like this beautiful?": that topic is his now, never steered off then
    assert not any("asymmetr" in s[0] for s in res[9][0])
    assert all(n >= 3 for turn in res for _, n, _ in res[turn][0])
