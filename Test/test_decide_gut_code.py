"""ASTRA_DECIDE_GUT_CODE (Wren, 27 Oct 2026; staged for Jasper): gut reads for her code group (select_tools code:
read_file, write_file, patch_file, run_python) in chat and solo tool steps.

Off (the default; only "1" turns it on; ASTRA_DECIDE_GUT must be "1" too): no code question is asked and every block,
log record and outcome is as before. On: three read kinds (code_read, code_write, code_run), each its own shadow kind
(its own calibration track), queued behind the tool reads, never waited on; same HEADER and faint/untested wording."""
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
import memory_agent  # noqa: E402

TEXT = "can you open notes.txt in your workspace and run the little script that counts the words"
CHAT_P = {"web": 0.1, "paint": 0.1, "notebooks": 0.2, "game": 0.05, "interests": 0.1, "learning": 0.05, "camera": 0.02}
CODE_P = {"code_read": 0.91, "code_write": 0.42, "code_run": 0.77}
TOOLS = [{"type": "function", "function": {"name": n}} for n in ("read_file", "list_activities", "finish_task")]
FIRST_PERSON = re.compile(r"\b(?:I|I'm|I've|me|my|mine|myself)\b")


@pytest.fixture
def gut(monkeypatch, tmp_path):
    for k in ("ASTRA_DECIDE_SHADOW", "ASTRA_SLOT_PIN", "ASTRA_DECIDE_GUT", "ASTRA_DECIDE_GUT_SOLO", "ASTRA_DECIDE_GUT_CODE"):
        monkeypatch.setenv(k, "1")
    monkeypatch.setattr(decide, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(g, "LOG_DIR", str(tmp_path))
    asked = []
    monkeypatch.setattr(decide, "shadow", lambda kind, state, q, **k: asked.append((kind, q, k)) or True)
    def no_http(*a, **k):
        raise AssertionError("decide_gut must never call the model")
    monkeypatch.setattr(decide, "_http", no_http)
    decide._values.clear(); decide._seen.clear(); g._shown.clear(); g._texts.clear(); g._room.clear()
    monkeypatch.setattr(dc, "CALIB", str(tmp_path / "c.json")); dc._cache["mtime"] = None
    if "code" not in memory_agent.TOOL_GROUPS:
        monkeypatch.setitem(memory_agent.TOOL_GROUPS, "code", {"read_file", "write_file", "patch_file", "run_python"})
    return types_ns(tmp_path, asked)


class types_ns:
    def __init__(self, path, asked):
        self.path, self.asked = path, asked


def _put(text, p):
    for grp, v in p.items():
        decide._values[decide.tool_key(text, grp)] = {"p": v, "status": "ok", "question": "q", "kind": grp, "at": time.time()}


def _log(path):
    out = []
    for f in sorted(os.listdir(path)):
        if f.startswith("gut-"):
            out += [json.loads(l) for l in open(path / f, encoding="utf-8")]
    return out


@pytest.mark.parametrize("val", [None, "0", "true", "yes", " 2"])
def test_code_off_asks_and_shows_nothing_new(gut, monkeypatch, val):
    if val is None:
        monkeypatch.delenv("ASTRA_DECIDE_GUT_CODE")
    else:
        monkeypatch.setenv("ASTRA_DECIDE_GUT_CODE", val)
    assert g.code_on() is False and g._groups() == list(decide.TOOL_QUESTIONS)
    memory_agent.requested_tool_names(TEXT)
    assert not any(k in g.CODE_QUESTIONS for k, _, _ in gut.asked)
    _put(TEXT, {**CHAT_P, **CODE_P, "paint": 0.9})
    g.note_tool_text(TEXT)
    for b in (g.tool_block(TEXT, TOOLS), g.solo_block(TEXT, TOOLS)):
        assert "workspace" not in b and "select_tools code" not in b
    assert not any(d.get("group") in g.CODE_QUESTIONS for d in _log(gut.path))


def test_code_needs_the_gut_switch(gut, monkeypatch):
    monkeypatch.setenv("ASTRA_DECIDE_GUT", "0")
    assert g.code_on() is False
    memory_agent.requested_tool_names(TEXT)
    assert not any(k in g.CODE_QUESTIONS for k, _, _ in gut.asked)


def test_code_needs_the_code_group(gut, monkeypatch):
    monkeypatch.delitem(memory_agent.TOOL_GROUPS, "code")
    assert g.code_on() is False


def test_code_reads_queued_behind_tool_reads_each_its_own_kind(gut):
    names = memory_agent.requested_tool_names(TEXT)
    kinds = [k for k, _, _ in gut.asked]
    code = [(k, q, kw) for k, q, kw in gut.asked if k in g.CODE_QUESTIONS]
    assert [k for k, _, _ in code] == ["code_read", "code_write", "code_run"]
    assert kinds.index("code_read") > max(i for i, k in enumerate(kinds) if k == "tool")       # behind the tool reads
    for k, q, kw in code:
        assert q == decide.Q_TOOL.format(what=g.CODE_QUESTIONS[k])
        assert kw["key"] == decide.tool_key(TEXT, k) and kw["meta"] == {"group": k}
        assert kw["code"] == bool(set(names) & g.CODE_TOOLS[k])
        assert dc.kind_of(k, q) == k                                                        # own calibration track
    assert g.tool_adds(TEXT, names) == set()                                                 # adds no reach


def test_chat_block_has_code_lines(gut):
    _put(TEXT, {**CHAT_P, **CODE_P})
    g.note_tool_text(TEXT)
    b = g.tool_block(TEXT, TOOLS)
    assert b == ("\n" + g.HEADER + "\n"
                 "  Gut: about reading a file in your workspace -- likely useful here (faint, untested)\n"
                 "  Gut: about running a Python script in your workspace -- likely useful here (faint, untested); not loaded this turn, select_tools code loads it\n"
                 "  Gut: about writing or editing a file in your workspace -- unsure (faint, untested); not loaded this turn, select_tools code loads it\n")
    assert not FIRST_PERSON.search(b)
    shown = [d for d in _log(gut.path) if d["event"] == "shown"]
    assert {(d["type"], d["group"]) for d in shown} == {("code_read", "code_read"), ("code_run", "code_run"),
                                                         ("code_write", "code_write")}
    assert all("turn" not in d and d["where"] == "tool_phase" and d["strength"] == "faint, untested" for d in shown)


def test_solo_block_has_code_lines_tagged_solo(gut):
    _put(TEXT, {**CHAT_P, **CODE_P})
    g.note_tool_text(TEXT)
    b = g.solo_block(TEXT, TOOLS)
    assert "Gut: about reading a file in your workspace -- likely useful here (faint, untested)" in b
    assert all(d["turn"] == "solo" for d in _log(gut.path) if d["event"] == "shown")


def test_code_kind_untested_even_if_a_tool_kind_passed(gut, monkeypatch):
    monkeypatch.setattr(dc, "calibrated", lambda kind, p: 0.99 if kind == "tool:paint" else None)
    s = g.sense(g._kind("code_read"), 0.95)
    assert g._kind("code_read") == "code_read" and s["strength"] == "faint, untested"


def test_outcome_names_code_kinds_used(gut):
    _put(TEXT, {**CHAT_P, **CODE_P})
    g.note_tool_text(TEXT)
    g.tool_block(TEXT, TOOLS)
    g.turn_outcome(TEXT, [{"arguments": {"action": "run_python"}, "success": True}])
    out = [d for d in _log(gut.path) if d["event"] == "outcome"]
    assert len(out) == 1 and out[0]["groups_used"] == ["code_run"]


def test_code_lines_never_wait(gut, monkeypatch):
    def slow(*a, **k):
        time.sleep(3)
    monkeypatch.setattr(decide, "_http", slow)
    t = time.monotonic()
    memory_agent.requested_tool_names(TEXT)
    for _ in range(5):
        g.tool_block(TEXT, TOOLS); g.solo_block(TEXT, TOOLS)
    assert time.monotonic() - t < 0.3


def test_max_four_lines_shared_with_tool_reads(gut):
    _put(TEXT, {**CHAT_P, "paint": 0.8, "notebooks": 0.7, "interests": 0.6, **CODE_P})
    g.note_tool_text(TEXT)
    b = g.tool_block(TEXT, TOOLS)
    assert b.count("\n  Gut: ") == g.MAX_TOOL_LINES
