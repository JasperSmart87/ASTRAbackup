"""ASTRA_DECIDE_GUT (Wren, 27 Oct 2026): gut-sense lines -- only added, ready values only, faint while untested,
never in her voice, and every line shown plus what she did next is logged (joinable to the shadow log by key)."""
import json
import os
import re
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import decide  # noqa: E402
import decide_calib as dc  # noqa: E402
import decide_gut as g  # noqa: E402

FIRST_PERSON = re.compile(r"\b(?:I|I'm|I've|me|my|mine|myself)\b")


@pytest.fixture
def gut(monkeypatch, tmp_path):
    for k in ("ASTRA_DECIDE_SHADOW", "ASTRA_SLOT_PIN", "ASTRA_DECIDE_GUT"):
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
    return tmp_path


def _put(key, p):
    decide._values[key] = {"p": p, "status": "ok", "question": "q", "kind": "x", "at": time.time()}


def _calibrate(tmp_path, kinds, passed=True):
    (tmp_path / "c.json").write_text(json.dumps({"kinds": {k: {"pass": passed, "method": "identity", "params": {}} for k in kinds}}))
    os.utime(tmp_path / "c.json", (time.time() + 9, time.time() + 9)); dc._cache["mtime"] = None


def _log(tmp_path):
    out = []
    for f in sorted(os.listdir(tmp_path)):
        if f.startswith("gut-"):
            out += [json.loads(l) for l in open(tmp_path / f, encoding="utf-8")]
    return out


TOOLS = [{"type": "function", "function": {"name": "read_body"}}, {"type": "function", "function": {"name": "paint"}}]


# ------------------------------------------------------------ switch
@pytest.mark.parametrize("val", [None, "0", "true", "yes", " 2", "on"])
def test_only_1_turns_it_on(gut, monkeypatch, val):
    if val is None:
        monkeypatch.delenv("ASTRA_DECIDE_GUT")
    else:
        monkeypatch.setenv("ASTRA_DECIDE_GUT", val)
    assert g.on() is False


def test_needs_the_shadow_and_the_pin(gut, monkeypatch):
    monkeypatch.setenv("ASTRA_DECIDE_SHADOW", "0"); assert g.on() is False
    monkeypatch.setenv("ASTRA_DECIDE_SHADOW", "1"); monkeypatch.setenv("ASTRA_SLOT_PIN", "0"); assert g.on() is False


def test_off_says_and_logs_nothing(gut, monkeypatch):
    text = "paint me the sea"; g.note_tool_text(text); _put(decide.tool_key(text, "paint"), 0.99)
    monkeypatch.setenv("ASTRA_DECIDE_GUT", "0")
    assert g.tool_block(text, TOOLS) == "" and g.reply_block(text) == ""
    assert g.paper_lines("q", [{"title": "t"}], ["  [1] t"]) is None and g.tool_adds(text, set()) == set()
    g.turn_outcome(text, []); g.addr_outcome("m", True)
    assert _log(gut) == []


# ------------------------------------------------------------ wording and strength
@pytest.mark.parametrize("p", [0.999, 0.9, 0.5, 0.1, 0.001])
def test_untested_is_always_faint(gut, p):
    s = g.sense("tool:paint", p)
    assert s["strength"] == "faint, untested" and s["calibrated"] is False and s["raw_p"] == round(p, 4)


def test_failed_calibration_is_still_untested(gut):
    _calibrate(gut, ["addr"], passed=False)
    assert g.sense("addr", 0.99)["strength"] == "faint, untested"


def test_passed_calibration_gives_strength_from_calibrated_value(gut):
    _calibrate(gut, ["addr"])
    assert g.sense("addr", 0.95)["strength"] == "strong"
    assert g.sense("addr", 0.75)["strength"] == "moderate"
    assert g.sense("addr", 0.6)["strength"] == "faint"
    assert g.sense("addr", 0.02) == {"raw_p": 0.02, "value": 0.02, "calibrated": True, "strength": "strong", "lean": "unlikely"}


def test_lines_are_never_in_her_voice(gut):
    for lean_p in (0.9, 0.5, 0.1):
        s = g.sense("x", lean_p)
        lines = [g.tool_line(gr, s, loaded=l) for gr in g.TOOL_WHAT for l in (True, False)]
        lines += [g.addr_line("Mia", s, astra=a) for a in (True, False)] + [g.paper_line(s), g.HEADER]
        for ln in lines:
            assert not FIRST_PERSON.search(ln), ln


def test_example_lines(gut):
    u = g.sense("addr", 0.91)
    assert g.addr_line("Astra", u) == "Gut: about whether this message is for you -- likely (faint, untested)"
    w = g.sense("tool:web", 0.52)
    assert g.tool_line("web", w) == "Gut: about searching the web -- unsure (faint, untested)"
    assert g.tool_line("paint", g.sense("tool:paint", 0.8), loaded=False) == (
        "Gut: about painting on your canvas or looking at it -- likely useful here (faint, untested); "
        "not loaded this turn, select_tools paint loads it")


# ------------------------------------------------------------ ready values only, never waits
def test_nothing_ready_nothing_shown(gut):
    g.note_tool_text("hello"); g.note_room("m1", "Mia", ["Astra"])
    assert g.tool_block("hello", TOOLS) == "" and g.reply_block("hello") == "" and _log(gut) == []


def test_never_waits_even_if_the_server_hangs(gut, monkeypatch):
    def slow(*a, **k):
        time.sleep(3); return {}
    monkeypatch.setattr(decide, "_http", slow)
    text = "x"; g.note_tool_text(text); _put(decide.tool_key(text, "game"), 0.9); g.note_room("m", "Mia", ["Astra"])
    t = time.monotonic()
    g.tool_block(text, TOOLS); g.reply_block(text); g.paper_lines("q", [{"title": "t"}], ["  [1] t"]); g.tool_adds(text, set())
    assert time.monotonic() - t < 0.3


def test_errors_are_swallowed(gut, monkeypatch):
    monkeypatch.setattr(decide, "peek", lambda k: (_ for _ in ()).throw(RuntimeError("x")))
    g.note_tool_text("t")
    assert g.tool_block("t", TOOLS) == "" and g.reply_block("t") == "" and g.paper_lines("q", [{}], ["  [1] t"]) is None
    assert g.tool_adds("t", {"a"}) == set()


# ------------------------------------------------------------ tool phase block
def test_tool_block_shape_and_log(gut):
    text = "could you make something for me"
    g.note_tool_text(text)
    _put(decide.tool_key(text, "paint"), 0.88); _put(decide.tool_key(text, "web"), 0.5); _put(decide.tool_key(text, "game"), 0.05)
    b = g.tool_block(text, TOOLS)
    assert b.startswith("\n" + g.HEADER + "\n")
    assert "  Gut: about painting on your canvas or looking at it -- likely useful here (faint, untested)\n" in b
    assert "  Gut: about searching the web -- unsure (faint, untested); not loaded this turn, select_tools web loads it\n" in b
    assert "games" not in b                                     # an "unlikely" is silence, not a line
    assert b.index("painting") < b.index("searching")           # strongest pull first
    shown = [d for d in _log(gut) if d["event"] == "shown"]
    assert {d["key"] for d in shown} == {decide.tool_key(text, "paint"), decide.tool_key(text, "web")}
    assert all(d["ctx"] == "tool|" + decide.sha(text) and d["strength"] == "faint, untested" and d["calibrated"] is False for d in shown)
    g.tool_block(text, TOOLS)                                   # the next round: same lines, not logged again
    assert len([d for d in _log(gut) if d["event"] == "shown"]) == 2


def test_tool_block_finds_the_trimmed_text_requested_tool_names_saw(gut):
    g.note_tool_text("the instruction part"); _put(decide.tool_key("the instruction part", "notebooks"), 0.7)
    assert "your notebooks" in g.tool_block("a very long solo prompt ... the instruction part", TOOLS)


def test_tool_outcome_logged_and_joined(gut):
    text = "paint the sea"; g.note_tool_text(text); _put(decide.tool_key(text, "paint"), 0.9)
    g.tool_block(text, TOOLS)
    rec = [{"arguments": {"action": "paint"}, "success": True}, {"call": {"name": "select_tools"}, "arguments": {"group": "web"}, "success": True}]
    g.turn_outcome(text, rec)
    out = [d for d in _log(gut) if d["event"] == "outcome"]
    assert len(out) == 1 and out[0]["groups_used"] == ["paint"] and out[0]["tools_used"] == ["paint"]
    assert out[0]["select_tools"] == ["web"] and out[0]["shown_keys"] == [decide.tool_key(text, "paint")]
    rep = g.report(1)
    assert rep["by_type"]["tool"]["shown"] == 1 and rep["by_type"]["tool"]["followed"] == 1


def test_no_outcome_without_a_shown_sense(gut):
    g.turn_outcome("nothing shown", [{"arguments": {"action": "paint"}, "success": True}])
    assert _log(gut) == []


# ------------------------------------------------------------ addressee
def test_addressee_for_you_and_one_other(gut):
    g.note_room("m1", "Tom", ["Mia", "Astra"])
    _put(decide.addr_key("m1", "Astra"), 0.2); _put(decide.addr_key("m1", "Mia"), 0.9)
    b = g.reply_block("hi")
    assert "  Gut: about whether this message is for you -- unlikely (faint, untested)\n" in b
    assert "  Gut: about whether this message is for Mia -- likely (faint, untested)\n" in b
    g.addr_outcome("m1", False)
    out = [d for d in _log(gut) if d["event"] == "outcome"]
    assert out == [dict(out[0], type="addr", ctx="addr|m1", answered=False)]
    assert g.reply_block("hi") == ""                             # the turn ended: room cleared


def test_addressee_two_others_says_only_her_line(gut):
    g.note_room("m2", "Tom", ["Mia", "Zed", "Astra"])
    for n, p in (("Astra", 0.6), ("Mia", 0.9), ("Zed", 0.8)):
        _put(decide.addr_key("m2", n), p)
    b = g.reply_block("x")
    assert "for you -- unsure" in b and "Mia" not in b and "Zed" not in b


def test_addressee_only_on_discord(gut, monkeypatch):
    import dialogue_context
    monkeypatch.setattr(dialogue_context, "is_discord", lambda: False)
    g.note_room("m3", "Tom", ["Astra"]); _put(decide.addr_key("m3", "Astra"), 0.9)
    assert g.reply_block("x") == ""


# ------------------------------------------------------------ reach: add-only, calibrated only
def test_tool_adds_nothing_while_untested(gut):
    import memory_agent as ma
    text = "anything fun?"; _put(decide.tool_key(text, "game"), 0.99)
    assert not set(ma.TOOL_GROUPS["game"]) & ma.requested_tool_names(text)


def test_tool_adds_only_add_once_passed(gut):
    import memory_agent as ma
    text = "I am bored, any ideas?"
    before = ma.requested_tool_names(text)
    _calibrate(gut, ["tool:" + x for x in decide.TOOL_QUESTIONS])
    _put(decide.tool_key(text, "game"), 0.95); _put(decide.tool_key(text, "paint"), 0.6)
    after = ma.requested_tool_names(text)
    assert before <= after and set(ma.TOOL_GROUPS["game"]) <= after and not ((set(ma.TOOL_GROUPS["paint"]) - before) & after)


def test_requested_tool_names_survives_a_broken_gut(gut, monkeypatch):
    import memory_agent as ma
    monkeypatch.setattr(g, "tool_adds", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    assert isinstance(ma.requested_tool_names("hi"), set)


# ------------------------------------------------------------ papers
def test_paper_lines_add_never_drop(gut):
    import literature as lit
    papers = [{"title": "Sleep and memory", "abstract": "a", "doi": "10.1/a"}, {"title": "Other", "abstract": "b", "doi": "10.1/b"}]
    res = {"query": "sleep memory", "papers": papers}
    base = lit.format_for_prompt(res)
    _put(decide.paper_key("sleep memory", papers[1]), 0.12)
    on = lit.format_for_prompt(res)
    added = [l for l in on.splitlines() if l not in base.splitlines()]
    assert added == ["      Gut: unlikely to be about what the search asks for (faint, untested)"]
    assert [l for l in on.splitlines() if l not in added] == base.splitlines()
    assert on.index("[1] Sleep") < on.index("[2] Other") < on.index("Gut:")
    shown = [d for d in _log(gut) if d["event"] == "shown"]
    assert len(shown) == 1 and shown[0]["key"] == decide.paper_key("sleep memory", papers[1]) and shown[0]["n"] == 2
    tight = lit.format_for_prompt(res, cap=len(base))          # would need trimming -> no gut line
    assert "Gut:" not in tight


# ------------------------------------------------------------ gates untouched
def test_gates_untouched():
    src_ma = open(os.path.join(ROOT, "memory_agent.py"), encoding="utf-8").read()
    src_lit = open(os.path.join(ROOT, "literature.py"), encoding="utf-8").read()
    i = src_ma.index("def _wants_web_search_rules"); j = src_ma.index("def _decide_hook")
    assert "GUT" not in src_ma[i:j]
    assert "kept = [p for p in merged if _on_topic(p, tokens)]" in src_lit
    k = src_lit.index("def _search_inner"); m = src_lit.index("def format_for_prompt")
    assert "GUT" not in src_lit[k:m]
    assert src_ma.count("os.environ.get('ASTRA_DECIDE_GUT') == '1'") == 5   # +1: run()'s turn_ack (log only, gut_solo_pkg_v2)
    assert src_lit.count('os.environ.get("ASTRA_DECIDE_GUT") == "1"') == 1
    for f in ("dream_exec.py", "dream.py"):
        p = os.path.join(ROOT, f)
        if os.path.exists(p):
            assert "DECIDE_GUT" not in open(p, encoding="utf-8").read()


def test_web_search_effect_untouched(gut):
    import memory_agent as ma
    text = "what's the weather like"; _put(decide.tool_key(text, "web"), 0.99)
    assert ma.wants_web_search(text) == ma._wants_web_search_rules(text)
