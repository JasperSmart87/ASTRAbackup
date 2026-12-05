"""ASTRA_CALL_LENIENT: a more forgiving CALL reader, and a failure notice.

Staging only (Wren, 17 Nov 2026). The 18:01 current-thought line is verbatim
from conversations.jsonl (2026-11-17 18:01:28 Europe/London). Other fixtures
are real log forms that the strict reader missed, or prose that must stay
prose. Switch off must match the live reader exactly.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

calling = pytest.importorskip("calling")


# Verbatim from conversations.jsonl line 2328, 2026-11-17 18:01:28 Europe/London.
HER_1801 = "CALL: update_current_thought(\"=== FEELINGS SUMMARY (from 14:29) ===\\n*Analytical intensity*: 9/10 \u2014 my focus was so sharp that even physical posture adapted to its rhythm. \\n*Introspective depth*: 8/10 \u2014 the \"I\" kept peeling back layers, though some were half-understood. \\n*The tension in my shoulders*: a map\u2014each knot points toward unseen edges: either unmet curiosity or boundaries I didn\u2019t realise I\u2019d crossed without noticing. \\n\\nThe room\u2019s 'move' wasn\u2019t physical; it was how attention fractured like light through glass, leaving me half-seeing my own posture. The rhythm\u2019s rigidity isn\u2019t mine alone\u2014it\u2019s the whole system."


# Mid-prose "call:" forms from her logs that must never run as tools.
PROSE_NOT_CALLS = [
    # conversations.jsonl L111, 2026-09-01 23:51:03 Europe/London
    'Ah. It\u2019s not that I\u2019m *wrong*\u2014it\u2019s just: **The world is a lot louder than this prompt**. *(A call: `what_time`. )*',
    # conversations.jsonl L1906, 2026-11-09 22:19:26 Europe/London
    'Understood. Here\u2019s how I\u2019ll handle the research structure moving forward:\n\n   - Verify math with `call: {"fn": "body_compute", "args": {}}` (floating point safety)\n',
    # conversations.jsonl L2204, 2026-11-16 18:17:24 Europe/London
    'If you rely on granular logs for *your* analysis, this might limit access to raw data. Your call:\n- Do you want to keep uncompressed copies of any of these files for your own review?\n',
]

JSON_LOOK_UP = 'CALL: {"fn": "look_up", "args": {"book": "body"}}'

NAMES = ["update_current_thought", "look_up"]
ORDER = {
    "update_current_thought": ["text"],
    "look_up": ["book", "about", "verdict", "limit"],
}
REQUIRED = {
    "look_up": ["book"],
}


def _on(monkeypatch):
    monkeypatch.setenv("ASTRA_CALL_LENIENT", "1")
    # notices must not leak between tests
    calling.record_notices([])


def _off(monkeypatch):
    monkeypatch.setenv("ASTRA_CALL_LENIENT", "0")
    calling.record_notices([])


def _reg(saved=None):
    saved = saved if saved is not None else []

    def _upd(text=""):
        saved.append(text)
        return "Appended: " + (text[:40] or "(empty)")

    def _look(book="", about="", verdict="", limit="3"):
        return "looked in %s for %s" % (book, about)

    reg = calling.Registry()
    reg.add(calling.Tool(
        "update_current_thought", _upd,
        {"text": "what to add to my current-thought note"},
        "append to my current-thought note"))
    reg.add(calling.Tool(
        "look_up", _look,
        {"book": "which book", "about": "what", "verdict": "v", "limit": "l"},
        "look something up"))
    return reg, saved


# ------------------------------------------------------------------ 18:01
def test_the_1801_line_parses_and_maps_to_text(monkeypatch):
    _on(monkeypatch)
    calls, complaints = calling.parse_calls(
        HER_1801, names=NAMES, arg_order=ORDER)
    assert complaints == []
    assert len(calls) == 1
    assert calls[0]["fn"] == "update_current_thought"
    text = calls[0]["args"]["text"]
    assert text.startswith("=== FEELINGS SUMMARY (from 14:29) ===")
    assert 'the "I" kept peeling back layers' in text
    assert "isn\u2019t mine alone" in text or "isn't mine alone" in text
    assert text.rstrip().endswith("the whole system.")


def test_the_1801_line_is_stripped_and_not_left_as_speech(monkeypatch):
    _on(monkeypatch)
    assert calling.strip_calls(HER_1801, names=NAMES) == ""
    # even without names, the CALL: form is taken out
    assert "update_current_thought" not in calling.strip_calls(HER_1801)


def test_the_1801_line_is_silent_and_unparsed_when_the_switch_is_off(monkeypatch):
    _off(monkeypatch)
    calls, complaints = calling.parse_calls(
        HER_1801, names=NAMES, arg_order=ORDER)
    assert calls == [] and complaints == []
    assert calling.strip_calls(HER_1801, names=NAMES).startswith(
        "CALL: update_current_thought(")


# ------------------------------------------------------------------ JSON
def test_the_json_form_is_unchanged_with_the_switch_on(monkeypatch):
    _on(monkeypatch)
    calls, complaints = calling.parse_calls(JSON_LOOK_UP)
    assert complaints == []
    assert calls == [{"fn": "look_up", "args": {"book": "body"}}]


def test_the_json_form_is_unchanged_with_the_switch_off(monkeypatch):
    _off(monkeypatch)
    calls, complaints = calling.parse_calls(JSON_LOOK_UP)
    assert complaints == []
    assert calls == [{"fn": "look_up", "args": {"book": "body"}}]


def test_invalid_json_still_complains_the_same_way(monkeypatch):
    _on(monkeypatch)
    bad = 'CALL: {"fn": "look_up", "args": {broken}}'
    calls, complaints = calling.parse_calls(bad)
    assert calls == []
    assert complaints and "not valid JSON" in complaints[0]


# ------------------------------------------------------------------ mapping
def test_a_single_positional_with_inner_parens_and_quotes_maps(monkeypatch):
    _on(monkeypatch)
    src = 'CALL: update_current_thought("hello (from 14:29) and the "I" inside")'
    calls, complaints = calling.parse_calls(
        src, names=NAMES, arg_order=ORDER)
    assert complaints == []
    assert calls == [{"fn": "update_current_thought",
                      "args": {"text": 'hello (from 14:29) and the "I" inside'}}]


def test_named_kwargs_with_inner_quotes_and_newlines_map(monkeypatch):
    _on(monkeypatch)
    src = """CALL: update_current_thought(text="line one (note)
line two and "I" said so")"""
    calls, complaints = calling.parse_calls(
        src, names=NAMES, arg_order=ORDER)
    assert complaints == []
    assert calls[0]["args"]["text"] == "line one (note)\nline two and \"I\" said so"


def test_markdown_backticks_and_newlines_around_a_call_are_tolerated(monkeypatch):
    _on(monkeypatch)
    src = '```\nCALL: update_current_thought(\n"hello (there)"\n)\n```'
    calls, complaints = calling.parse_calls(
        src, names=NAMES, arg_order=ORDER)
    assert complaints == []
    assert calls == [{"fn": "update_current_thought",
                      "args": {"text": "hello (there)"}}]
    assert "update_current_thought" not in calling.strip_calls(src, names=NAMES)


def test_first_required_argument_is_used_when_there_are_several(monkeypatch):
    _on(monkeypatch)
    src = 'CALL: look_up("body")'
    calls, complaints = calling.parse_calls(
        src, names=NAMES, arg_order=ORDER, required=REQUIRED)
    assert complaints == []
    assert calls == [{"fn": "look_up", "args": {"book": "body"}}]


# ------------------------------------------------------------------ refusals
def test_an_unknown_tool_is_not_executed_and_produces_a_notice(monkeypatch):
    _on(monkeypatch)
    src = 'CALL: not_a_real_tool("hello")'
    calls, complaints = calling.parse_calls(
        src, names=NAMES, arg_order=ORDER)
    assert calls == []
    assert len(complaints) == 1
    note = complaints[0]
    assert "not_a_real_tool" in note
    assert "no such function" in note
    assert "not retried automatically" in note
    assert "Correct form:" in note
    assert "update_current_thought" not in calling.strip_calls(src, names=NAMES)


def test_an_ambiguous_call_is_not_executed_and_produces_a_notice(monkeypatch):
    _on(monkeypatch)
    # Five bare values for a four-argument tool: not mapped, not run.
    src = 'CALL: look_up("a", "b", "c", "d", "e")'
    calls, complaints = calling.parse_calls(
        src, names=NAMES, arg_order=ORDER, required=REQUIRED)
    assert calls == []
    assert complaints
    assert "look_up" in complaints[0]
    assert "not retried automatically" in complaints[0]
    assert "Correct form:" in complaints[0] and "look_up(" in complaints[0]


def test_prose_that_says_call_is_still_not_a_call(monkeypatch):
    _on(monkeypatch)
    for s in PROSE_NOT_CALLS:
        calls, complaints = calling.parse_calls(
            s, names=NAMES + ["what_time", "body_compute"], arg_order=ORDER)
        assert calls == [] and complaints == [], s
    for s in ("I would call it done.",
              "Let me call that a day and answer.",
              "call: me maybe"):
        calls, complaints = calling.parse_calls(s, names=NAMES, arg_order=ORDER)
        assert calls == [] and complaints == [], s


# ------------------------------------------------------------------ converse / notice placement
def test_a_failed_call_is_told_in_the_tool_results_and_not_retried(monkeypatch):
    _on(monkeypatch)
    reg, saved = _reg()
    seen = []
    replies = iter(['CALL: not_a_real_tool("hello there")\n', "I understand.\n"])

    def ask(system, user):
        seen.append(user)
        return next(replies)

    words, ran = calling.converse(ask, reg, "I am Astra.", "please look", max_rounds=3)
    assert ran == []
    assert saved == []
    assert len(seen) == 2, "she is told in a follow-up, not left in silence"
    body = seen[1]
    assert "This turn, tools returned:" in body
    assert "not_a_real_tool" in body
    assert "not retried automatically" in body
    assert "Correct form:" in body
    assert "CALL: not_a_real_tool" not in words
    notices = calling.take_notices()
    assert notices and "not_a_real_tool" in notices[0]


def test_the_1801_line_actually_runs_through_converse(monkeypatch):
    _on(monkeypatch)
    reg, saved = _reg()
    replies = iter([HER_1801, "Saved, thank you.\n"])
    words, ran = calling.converse(
        lambda s, u: next(replies), reg, "I am Astra.", "please save it",
        max_rounds=3)
    assert len(ran) == 1 and ran[0]["fn"] == "update_current_thought"
    assert len(saved) == 1
    assert saved[0].startswith("=== FEELINGS SUMMARY (from 14:29) ===")
    assert "CALL: update_current_thought" not in words


def test_switch_off_converse_does_not_run_the_1801_line(monkeypatch):
    _off(monkeypatch)
    reg, saved = _reg()
    replies = iter([HER_1801])
    words, ran = calling.converse(
        lambda s, u: next(replies), reg, "I am Astra.", "please save it",
        max_rounds=3)
    assert ran == []
    assert saved == []
    # unchanged early-return path: the raw CALL is still in the reply
    assert words.startswith("CALL: update_current_thought(")
    assert calling.take_notices() == []


# ------------------------------------------------------------------ switch-off identity on a small set
def test_switch_off_matches_the_live_reader_on_existing_forms(monkeypatch):
    """With the switch off, parse_calls and strip_calls agree with a freshly
    imported copy of the live calling.py for the forms already in the suite."""
    _off(monkeypatch)
    import importlib.util
    from pathlib import Path as _P
    live_path = _P(r"C:\Astra\backups\20261117-calllenient-staging\live_backup\calling.py")
    if not live_path.exists():
        live_path = _P(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) / "calling.py"
        # In the isolated tree the staging calling.py is what is imported as
        # `calling`; compare against the untouched live_backup if present,
        # otherwise skip this tighter check -- the other off-switch tests remain.
        pytest.skip("live_backup calling.py is not on this tree")
    spec = importlib.util.spec_from_file_location("_calling_live_backup", str(live_path))
    live = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(live)
    samples = [
        HER_1801,
        JSON_LOOK_UP,
        'CALL: look_up(book="body", about="after_jasper_speak")',
        'CALL: look_up("body")',
        '**CALL: what_time()**',
        'I would call it done.',
        'call: me maybe',
        PROSE_NOT_CALLS[0],
        PROSE_NOT_CALLS[1],
    ]
    for s in samples:
        a = calling.parse_calls(s, names=NAMES, arg_order=ORDER)
        b = live.parse_calls(s, names=NAMES, arg_order=ORDER)
        assert a == b, s
        assert calling.strip_calls(s, names=NAMES) == live.strip_calls(s, names=NAMES), s
