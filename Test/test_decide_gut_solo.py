"""ASTRA_DECIDE_GUT_SOLO (Wren, 27 Oct 2026; staged for Jasper, t794u): the same gut sense in her solo turns.

Off (the default; only "1" turns it on, and ASTRA_DECIDE_GUT must be "1" too): solo prompts byte-identical and the
helper is never called. On: the same HEADER and faint/untested tool lines in the solo tool phase, no addressee line,
ready values only (never waits), logged to gut-*.jsonl with "turn":"solo" and the shadow `key`, plus one outcome
record at the end of the solo turn. Voice-choice turns stay excluded. Chat turns are unchanged.
Round 1 (her first tool choice): the reads are queued at the start of the turn, and the block is there in round 1
either with the reads that are back or, when none is back yet, with the HEADER and PENDING_LINE."""
import json
import os
import re
import sys
import time
import types
from unittest.mock import Mock

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import activities  # noqa: E402
import daily_tools  # noqa: E402
import decide  # noqa: E402
import decide_calib as dc  # noqa: E402
import decide_gut as g  # noqa: E402
import memory_agent  # noqa: E402
import turn_journal  # noqa: E402
import waking_mind  # noqa: E402

TEXT = "Free time; nobody has assigned anything and nothing here is suggested. Choose."
P = {"notebooks": 0.84, "paint": 0.488, "interests": 0.463, "learning": 0.372, "web": 0.208, "game": 0.163, "camera": 0.07}
TOOLS = [{"type": "function", "function": {"name": n}} for n in ("list_activities", "read_activity", "web_search", "finish_task")]
FIRST_PERSON = re.compile(r"\b(?:I|I'm|I've|me|my|mine|myself)\b")


@pytest.fixture
def gut(monkeypatch, tmp_path):
    for k in ("ASTRA_DECIDE_SHADOW", "ASTRA_SLOT_PIN", "ASTRA_DECIDE_GUT", "ASTRA_DECIDE_GUT_SOLO"):
        monkeypatch.setenv(k, "1")
    monkeypatch.delenv("ASTRA_DECIDE_OFFER", raising=False)
    monkeypatch.setattr(decide, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(g, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(decide, "shadow", lambda *a, **k: True)          # no model, no worker
    def no_http(*a, **k):
        raise AssertionError("decide_gut must never call the model")
    monkeypatch.setattr(decide, "_http", no_http)
    decide._values.clear(); g._shown.clear(); g._texts.clear(); g._room.clear()
    monkeypatch.setattr(dc, "CALIB", str(tmp_path / "c.json")); dc._cache["mtime"] = None
    import dialogue_context
    monkeypatch.setattr(dialogue_context, "is_discord", lambda: True)
    # a solo turn, isolated from her state (as Test/test_solo_own_end.py does)
    monkeypatch.setattr(activities, "PATH", tmp_path / "activities.sqlite3")
    monkeypatch.setattr(turn_journal, "PATH", tmp_path / "turns.sqlite3")
    monkeypatch.setattr(waking_mind, "is_asleep", lambda: False)
    if "token_account" not in sys.modules:
        ta = types.ModuleType("token_account")
        ta.TokenBudgetError = type("TokenBudgetError", (Exception,), {})
        ta.RESERVE_MIN, ta.WORKING = 256, 16384
        ta.fit_messages = lambda messages, reserve=0, **k: (messages, 0)
        ta.estimate_messages = lambda messages: 0
        monkeypatch.setitem(sys.modules, "token_account", ta)
    return tmp_path


def _put(text, p=P):
    for grp, v in p.items():
        decide._values[decide.tool_key(text, grp)] = {"p": v, "status": "ok", "question": "q", "kind": "tool", "at": time.time()}


def _log(tmp_path):
    out = []
    for f in sorted(os.listdir(tmp_path)):
        if f.startswith("gut-"):
            out += [json.loads(l) for l in open(tmp_path / f, encoding="utf-8")]
    return out


def _call(name, **args):
    return "", [{"id": name, "function": {"name": name, "arguments": json.dumps(args)}}]


def _solo(text=TEXT, voice=False, steps=1):
    """One solo turn through memory_agent.run: `steps` rounds of select_tools paint, then her own finish_task."""
    systems, model = [], Mock()
    def choose(*a, **k):
        systems.append(str(k.get("system") or ""))
        return _call("select_tools", group="paint") if len(systems) <= steps else _call("finish_task")
    model.query_tools.side_effect = choose
    daily = {"schema": daily_tools.SCHEMA, "execute": daily_tools.execute, "autonomous": True,
             "selective_tools": True, "turn_id": "gut-solo-test"}
    if voice:
        daily["voice_choice"] = True
    _, receipts = memory_agent.run(model, text, max_rounds=None, daily=daily)
    return systems, receipts


def _norm(s):
    return re.sub(r'"started_at": [0-9.]+', '"started_at": X', s)


# ------------------------------------------------------------ switch
@pytest.mark.parametrize("val", [None, "0", "true", "yes", " 2", "on"])
def test_only_1_turns_solo_on(gut, monkeypatch, val):
    if val is None:
        monkeypatch.delenv("ASTRA_DECIDE_GUT_SOLO")
    else:
        monkeypatch.setenv("ASTRA_DECIDE_GUT_SOLO", val)
    assert g.solo_on() is False
    g.note_tool_text(TEXT); _put(TEXT)
    assert g.solo_block(TEXT, TOOLS) == "" and _log(gut) == []


def test_solo_needs_the_gut_switch_too(gut, monkeypatch):
    monkeypatch.setenv("ASTRA_DECIDE_GUT", "0")
    g.note_tool_text(TEXT); _put(TEXT)
    assert g.solo_on() is False and g.solo_block(TEXT, TOOLS) == ""
    g.solo_outcome(TEXT, ("", [{"arguments": {"action": "list_activities"}, "success": True}]))
    assert _log(gut) == []


# ------------------------------------------------------------ off = identical
def test_off_solo_prompts_identical_and_helper_never_called(gut, monkeypatch):
    called = []
    monkeypatch.setattr(g, "solo_block", lambda *a, **k: called.append("block") or "X")
    monkeypatch.setattr(g, "solo_outcome", lambda *a, **k: called.append("outcome"))
    monkeypatch.setattr(g, "solo_prefetch", lambda *a, **k: called.append("prefetch"))
    _put(TEXT)
    monkeypatch.delenv("ASTRA_DECIDE_GUT_SOLO")
    base, _ = _solo()
    for val in ("0", "true", ""):
        monkeypatch.setenv("ASTRA_DECIDE_GUT_SOLO", val)
        again, _ = _solo()
        assert [_norm(s) for s in again] == [_norm(s) for s in base]
    assert called == [] and len(base) == 2
    assert not any("GUT SENSE" in s for s in base) and _log(gut) == []


# ------------------------------------------------------------ on = block in the solo tool phase
def test_on_block_present_in_solo_and_logged(gut):
    _put(TEXT)
    systems, receipts = _solo()
    assert len(systems) == 2
    for s in systems:
        assert s.count(g.HEADER) == 1
        assert "\n  Gut: about your notebooks -- likely useful here (faint, untested)" in s
        assert "  Gut: about painting on your canvas or looking at it -- unsure (faint, untested)" in s
        assert "searching the web" not in s.split(g.HEADER)[1] and "your games" not in s.split(g.HEADER)[1]
    assert "not loaded this turn, select_tools paint loads it" in systems[0]
    shown = [d for d in _log(gut) if d["event"] == "shown"]
    assert {d["group"] for d in shown} == {"notebooks", "paint", "interests", "learning"}   # max 4, unlikely is silence
    assert all(d["turn"] == "solo" and d["where"] == "solo_tool_phase" and d["strength"] == "faint, untested"
               and d["key"] == decide.tool_key(TEXT, d["group"]) and d["ctx"] == "tool|" + decide.sha(TEXT) for d in shown)
    out = [d for d in _log(gut) if d["event"] == "outcome"]
    assert len(out) == 1 and out[0]["turn"] == "solo" and out[0]["ctx"] == "tool|" + decide.sha(TEXT)
    assert out[0]["select_tools"] == ["paint"] and out[0]["tools_used"] == ["finish_task"]
    assert sorted(out[0]["shown_keys"]) == sorted(d["key"] for d in shown)


def test_solo_block_shape_and_wording(gut):
    g.note_tool_text(TEXT); _put(TEXT)
    b = g.solo_block(TEXT, TOOLS)
    assert b == ("\n" + g.HEADER + "\n"
                 "  Gut: about your notebooks -- likely useful here (faint, untested)\n"
                 "  Gut: about painting on your canvas or looking at it -- unsure (faint, untested); not loaded this turn, select_tools paint loads it\n"
                 "  Gut: about your list of interests -- unsure (faint, untested); not loaded this turn, select_tools interests loads it\n"
                 "  Gut: about your training and adapter status -- unsure (faint, untested); not loaded this turn, select_tools learning loads it\n")
    assert "nothing has been chosen for you" in b and not FIRST_PERSON.search(b)


# ------------------------------------------------------------ no reply-target / addressee line in solo
def test_no_addressee_line_in_solo(gut):
    g.note_room("m1", "Tom", ["Mia", "Astra"])
    decide._values[decide.addr_key("m1", "Astra")] = {"p": 0.9, "status": "ok", "at": time.time()}
    decide._values[decide.addr_key("m1", "Mia")] = {"p": 0.9, "status": "ok", "at": time.time()}
    g.note_tool_text(TEXT); _put(TEXT)
    assert "whether this message is for" in g.tool_block(TEXT, TOOLS)          # chat would say it
    b = g.solo_block(TEXT, TOOLS)
    assert "Gut: about your notebooks" in b and "whether this message is for" not in b
    _put(TEXT, {})
    decide._values.clear(); g.note_room("m2", "Tom", ["Astra"])
    decide._values[decide.addr_key("m2", "Astra")] = {"p": 0.9, "status": "ok", "at": time.time()}
    assert g.solo_block(TEXT, TOOLS) == ""                                       # an addressee alone is no block


# ------------------------------------------------------------ helper None / timeout: no block, no wait
def test_helper_none_no_block(gut):
    g.note_tool_text(TEXT)
    assert g.solo_block(TEXT, TOOLS) == ""                                       # nothing ready
    for grp in P:
        decide._values[decide.tool_key(TEXT, grp)] = {"p": None, "status": "timeout", "at": time.time()}
    assert g.solo_block(TEXT, TOOLS) == "" and _log(gut) == []
    systems, _ = _solo()
    assert not any("GUT SENSE" in s for s in systems) and _log(gut) == []


def test_helper_timeout_never_waits(gut, monkeypatch):
    def slow(*a, **k):
        time.sleep(3); return {}
    monkeypatch.setattr(decide, "_http", slow)
    g.note_tool_text(TEXT); _put(TEXT, {"web": 0.9})
    t = time.monotonic()
    for _ in range(5):
        g.solo_block(TEXT, TOOLS)
    g.solo_outcome(TEXT, ("", []))
    assert time.monotonic() - t < 0.3


def test_broken_helper_is_swallowed(gut, monkeypatch):
    monkeypatch.setattr(decide, "peek", lambda k: (_ for _ in ()).throw(RuntimeError("x")))
    assert g.solo_block(TEXT, TOOLS) == ""
    g.solo_outcome(TEXT, None); g.solo_outcome(TEXT, ("", "not a list"))
    monkeypatch.setattr(g, "solo_block", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setattr(g, "solo_outcome", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    systems, receipts = _solo()
    assert len(systems) == 2 and not any("GUT SENSE" in s for s in systems)
    assert any((r.get("arguments") or {}).get("action") == "finish_task" for r in receipts)


# ------------------------------------------------------------ exclusions and chat unchanged
def test_voice_choice_excluded(gut, monkeypatch):
    called = []
    monkeypatch.setattr(g, "solo_block", lambda *a, **k: called.append(1) or "X")
    monkeypatch.setattr(g, "solo_outcome", lambda *a, **k: called.append(2))
    _put(TEXT)
    try:
        _solo(voice=True)
    except Exception:   # noqa: BLE001  (a voice-choice turn may refuse non-voice tools; only the gut is checked here)
        pass
    assert called == []


def test_chat_records_untagged_and_kept_apart(gut):
    chat = "could you paint the sea for me"
    g.note_tool_text(chat); _put(chat, {"paint": 0.9}); g.note_tool_text(TEXT); _put(TEXT)
    g.tool_block(chat, TOOLS); g.solo_block(TEXT, TOOLS)
    shown = [d for d in _log(gut) if d["event"] == "shown"]
    assert all("turn" not in d for d in shown if d["where"] == "tool_phase")
    assert all(d.get("turn") == "solo" for d in shown if d["where"] == "solo_tool_phase")
    g.turn_outcome(chat, [{"arguments": {"action": "paint"}, "success": True}])            # chat reply(): chat only
    out = [d for d in _log(gut) if d["event"] == "outcome"]
    assert len(out) == 1 and "turn" not in out[0] and out[0]["ctx"] == "tool|" + decide.sha(chat)
    g.solo_outcome(TEXT, ("", [{"arguments": {"action": "list_activities"}, "success": True}]))
    out = [d for d in _log(gut) if d["event"] == "outcome"]
    assert len(out) == 2 and out[1]["turn"] == "solo" and out[1]["ctx"] == "tool|" + decide.sha(TEXT)


def test_source_gates():
    src = open(os.path.join(ROOT, "memory_agent.py"), encoding="utf-8").read()
    assert src.count("ASTRA_DECIDE_GUT_SOLO') == '1'") == 3
    assert "_decide_hook_gut('solo_prefetch', user_text)" in src
    assert ("if (os.environ.get('ASTRA_DECIDE_GUT_SOLO') == '1' and autonomous and not voice_choice) else ''),tools=current_tools," in src)
    assert "os.environ.get('ASTRA_DECIDE_GUT') == '1' and conversation and not autonomous and not voice_choice" in src


# ------------------------------------------------------------ round 1: the sense is there before her first tool choice
def _shadow_into(monkeypatch, order, answer=None):
    """decide.shadow stand-in: records the queueing (decide._seen) like the real one; `answer` fills the value at once
    (a helper that answered before round 1) or, when None, leaves it pending (still being asked)."""
    def shadow(kind, state, question, *, code=None, key=None, meta=None):
        order.append(("queued", key))
        with decide._lock:
            decide._seen[key] = time.time()
        if answer is not None and key and key.startswith("tool|"):
            grp = key.split("|")[2]
            if grp in answer:
                decide._values[key] = {"p": answer[grp], "status": "ok", "question": question, "kind": kind, "at": time.time()}
        return True
    monkeypatch.setattr(decide, "shadow", shadow)


def _solo_ordered(order, steps=1):
    systems, model = [], Mock()
    def choose(*a, **k):
        order.append(("round", len(systems) + 1))
        systems.append(str(k.get("system") or ""))
        return _call("select_tools", group="paint") if len(systems) <= steps else _call("finish_task")
    model.query_tools.side_effect = choose
    daily = {"schema": daily_tools.SCHEMA, "execute": daily_tools.execute, "autonomous": True,
             "selective_tools": True, "turn_id": "gut-solo-r1"}
    memory_agent.run(model, TEXT, max_rounds=None, daily=daily)
    return systems


def test_round1_has_the_block_with_reads_that_are_back(gut, monkeypatch):
    decide._seen.clear()
    order = []
    _shadow_into(monkeypatch, order, answer=P)
    systems = _solo_ordered(order)
    first_round = order.index(("round", 1))
    queued_text = [k for what, k in order[:first_round] if what == "queued" and str(k).startswith("tool|" + decide.sha(TEXT))]
    assert {k.split("|")[2] for k in queued_text} >= set(decide.TOOL_QUESTIONS)      # asked before round 1
    assert systems[0].count(g.HEADER) == 1                                              # round 1, not only later rounds
    assert "\n  Gut: about your notebooks -- likely useful here (faint, untested)" in systems[0]
    assert g.PENDING_LINE not in systems[0]
    shown = [d for d in _log(gut) if d["event"] == "shown"]
    assert shown and all(d["turn"] == "solo" for d in shown)


def test_round1_has_the_block_while_reads_are_pending(gut, monkeypatch):
    decide._seen.clear()
    order = []
    _shadow_into(monkeypatch, order, answer=None)                                       # asked, nothing back yet
    systems = _solo_ordered(order)
    assert systems[0].count(g.HEADER) == 1
    assert "\n  " + g.PENDING_LINE + "\n" in systems[0]
    assert not FIRST_PERSON.search(g.PENDING_LINE)
    pend = [d for d in _log(gut) if d["event"] == "pending"]
    assert pend and pend[0]["turn"] == "solo" and pend[0]["ctx"] == "tool|" + decide.sha(TEXT)
    _put(TEXT)                                                                          # back by round 2
    systems2 = _solo_ordered([], steps=1)
    assert "Gut: about your notebooks" in systems2[0] and g.PENDING_LINE not in systems2[0]


def test_round1_prefetch_is_queued_before_memory_and_prompt_building(gut, monkeypatch):
    decide._seen.clear()
    order = []
    _shadow_into(monkeypatch, order)
    real = memory_agent._run_outer
    monkeypatch.setattr(memory_agent, "_run_outer", lambda *a, **k: (order.append(("run_outer", 0)), real(*a, **k))[1])
    _solo_ordered(order)
    assert order.index(("run_outer", 0)) > 0 and order[0][0] == "queued"


def test_no_pending_line_when_nothing_was_asked_or_helper_answered_none(gut):
    decide._seen.clear()
    assert g.solo_block(TEXT, TOOLS) == ""                                              # never queued: no block
    with decide._lock:
        decide._seen[decide.tool_key(TEXT, "web")] = time.time()
    assert g.PENDING_LINE in g.solo_block(TEXT, TOOLS)
    for grp in P:
        decide._values[decide.tool_key(TEXT, grp)] = {"p": None, "status": "timeout", "at": time.time()}
    assert g.solo_block(TEXT, TOOLS) == ""                                              # answered (None): silence
    assert g.tool_block(TEXT, TOOLS) == ""                                              # chat never gets a pending line
