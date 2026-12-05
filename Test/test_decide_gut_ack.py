"""ASTRA_DECIDE_GUT acknowledged/agreed (Wren, 27 Oct 2026; staged for Jasper): log only, purely observational.

For each shown tool/code gut line whose outcome is logged, one "ack" record (joined on ctx + key) says whether her own
words that turn name the hunch near its family (acknowledged + snippet <= 120 chars), and whether her tool choice went
the way the line leaned (agreed: likely -> used that family; unsure -> None). No prompt text, wording or choice changes."""
import inspect
import json
import os
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import decide  # noqa: E402
import decide_calib as dc  # noqa: E402
import decide_gut as g  # noqa: E402
import memory_agent  # noqa: E402

TEXT = "what would you like to do with the quiet hour"
P = {"web": 0.1, "paint": 0.9, "notebooks": 0.5, "game": 0.05, "interests": 0.1, "learning": 0.05, "camera": 0.02}
TOOLS = [{"type": "function", "function": {"name": n}} for n in ("paint", "finish_task")]


@pytest.fixture
def gut(monkeypatch, tmp_path):
    for k in ("ASTRA_DECIDE_SHADOW", "ASTRA_SLOT_PIN", "ASTRA_DECIDE_GUT", "ASTRA_DECIDE_GUT_SOLO"):
        monkeypatch.setenv(k, "1")
    monkeypatch.delenv("ASTRA_DECIDE_GUT_CODE", raising=False)
    monkeypatch.setattr(decide, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(g, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(decide, "shadow", lambda *a, **k: True)
    def no_http(*a, **k):
        raise AssertionError("decide_gut must never call the model")
    monkeypatch.setattr(decide, "_http", no_http)
    decide._values.clear(); decide._seen.clear(); g._shown.clear(); g._texts.clear(); g._room.clear(); g._acks.clear()
    monkeypatch.setattr(dc, "CALIB", str(tmp_path / "c.json")); dc._cache["mtime"] = None
    for grp, v in P.items():
        decide._values[decide.tool_key(TEXT, grp)] = {"p": v, "status": "ok", "question": "q", "kind": grp, "at": time.time()}
    g.note_tool_text(TEXT)
    return tmp_path


def _log(path, event=None):
    out = []
    for f in sorted(os.listdir(path)):
        if f.startswith("gut-"):
            out += [json.loads(l) for l in open(path / f, encoding="utf-8")]
    return [d for d in out if event is None or d.get("event") == event]


def _chat_turn(words, receipts):
    block = g.tool_block(TEXT, TOOLS)
    g.turn_outcome(TEXT, receipts)
    g.turn_ack(TEXT, (words, receipts))
    return block


PAINTED = [{"arguments": {"action": "paint"}, "tool_arguments": {"command": "stroke"}, "success": True}]


def test_agreed_likely_used_and_unsure_is_na(gut):
    _chat_turn("Here is the sky I painted.", PAINTED)
    out = _log(gut, "outcome")[0]
    paint, notes = decide.tool_key(TEXT, "paint"), decide.tool_key(TEXT, "notebooks")
    assert out["agreed"] == {paint: True, notes: None}          # paint was likely; notebooks was unsure
    acks = {d["key"]: d for d in _log(gut, "ack")}
    assert set(acks) == {paint, notes}
    assert acks[paint]["agreed"] is True and acks[paint]["lean"] == "likely" and acks[paint]["group"] == "paint"
    assert acks[notes]["agreed"] is None and acks[notes]["lean"] == "unsure"
    assert all(d["ctx"] == out["ctx"] for d in acks.values())   # joined on ctx + key


def test_agreed_false_when_she_went_another_way(gut):
    _chat_turn("I read instead.", [{"arguments": {"action": "read_activity"}, "success": True}])
    acks = {d["group"]: d for d in _log(gut, "ack")}
    assert acks["paint"]["agreed"] is False


def test_a_failed_call_is_not_a_use(gut):
    _chat_turn("It did not work.", [{"arguments": {"action": "paint"}, "success": False}])
    assert {d["group"]: d for d in _log(gut, "ack")}["paint"]["agreed"] is False


def test_acknowledged_with_snippet(gut):
    words = ("It was a slow hour and I looked around for a while before deciding anything at all. " * 3 +
             "My gut said painting, so I went to the canvas and tried a sky. " + "Then I rested for a bit. " * 5)
    _chat_turn(words, PAINTED)
    a = {d["group"]: d for d in _log(gut, "ack")}["paint"]
    assert a["acknowledged"] is True and a["hunch_word_seen"] is True
    assert "gut" in a["snippet"] and "painting" in a["snippet"] and len(a["snippet"]) <= g.SNIPPET_MAX
    assert a["snippet"] in words


def test_her_tool_arguments_count_as_her_words(gut):
    rec = [{"arguments": {"action": "reason"}, "tool_arguments": {"question": "Should I follow the hunch to paint?"},
            "success": True}]
    _chat_turn("", rec)
    assert {d["group"]: d for d in _log(gut, "ack")}["paint"]["acknowledged"] is True


@pytest.mark.parametrize("words,seen", [
    ("That makes sense, I will paint the sky.", False),
    ("I have a sense of the canvas now.", False),
    ("Painting it is.", False),
    ("My hunch was right about something else entirely, unrelated to anything I did today, I think, in the end.", True),
])
def test_not_acknowledged(gut, words, seen):
    _chat_turn(words, PAINTED)
    a = {d["group"]: d for d in _log(gut, "ack")}["paint"]
    assert a["acknowledged"] is False and a["snippet"] is None and a["hunch_word_seen"] is seen


def test_family_must_be_the_lines_own(gut):
    _chat_turn("My gut said the web, so I searched.", [])
    acks = {d["group"]: d for d in _log(gut, "ack")}
    assert acks["paint"]["acknowledged"] is False                # the web was not a shown line here


def test_solo_turn_gets_ack_tagged_solo(gut):
    g.solo_block(TEXT, TOOLS)
    g.solo_outcome(TEXT, ("", PAINTED + [{"arguments": {"action": "finish_task"},
                                           "tool_arguments": {"summary": "followed my gut on the painting"}, "success": True}]))
    g.turn_ack(TEXT, ("", PAINTED + [{"arguments": {"action": "finish_task"},
                                       "tool_arguments": {"summary": "followed my gut on the painting"}, "success": True}]))
    acks = {d["group"]: d for d in _log(gut, "ack")}
    assert acks["paint"]["turn"] == "solo" and acks["paint"]["agreed"] is True and acks["paint"]["acknowledged"] is True


def test_one_ack_per_turn_and_none_without_a_shown_line(gut):
    _chat_turn("painted, gut", PAINTED)
    n = len(_log(gut, "ack"))
    g.turn_ack(TEXT, ("again", PAINTED))                         # stash was consumed
    g.turn_ack("some other turn", ("my gut said paint", PAINTED))
    assert len(_log(gut, "ack")) == n == 2


def test_ack_changes_no_prompt_text(gut):
    before = g.tool_block(TEXT, TOOLS)
    g.turn_outcome(TEXT, PAINTED); g.turn_ack(TEXT, ("my gut said paint", PAINTED))
    g.note_tool_text(TEXT)
    assert g.tool_block(TEXT, TOOLS) == before


def test_off_logs_no_ack(gut, monkeypatch):
    g.tool_block(TEXT, TOOLS)
    monkeypatch.setenv("ASTRA_DECIDE_GUT", "0")
    g.turn_outcome(TEXT, PAINTED); g.turn_ack(TEXT, ("my gut said paint", PAINTED))
    assert _log(gut, "ack") == [] and _log(gut, "outcome") == []


@pytest.mark.parametrize("result", [None, "text", (), (None,), ("x", "notalist"), ("x", [None, 3, {"arguments": 5}])])
def test_never_raises(gut, result):
    g.tool_block(TEXT, TOOLS); g.turn_outcome(TEXT, PAINTED)
    g.turn_ack(TEXT, result)


def test_run_hook_is_behind_the_gut_switch_and_log_only():
    src = inspect.getsource(memory_agent.run)
    i = src.index("_decide_hook_gut('turn_ack', user_text, result)")
    assert "if os.environ.get('ASTRA_DECIDE_GUT') == '1':" in src[max(0, i - 120):i]
    assert src.index("_decide_hook_gut('solo_outcome'") < i < src.index("return result")


def test_report_counts_acks(gut):
    _chat_turn("My gut said painting, so I painted.", PAINTED)
    r = g.report(1)
    assert r["acks"]["paint|chat"] == {"lines": 1, "acknowledged": 1, "agreed": 1, "disagreed": 0, "n/a": 0}
    assert r["acks"]["notebooks|chat"]["n/a"] == 1
