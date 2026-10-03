"""Calls the way she actually writes them.

On 2026-09-02 Jasper asked "how does it feel when I speak to you?" and she
answered:

    CALL: look_up(book="body", about="after_jasper_speak")

look_up is real; book="body" is a real book, and it held the answer. But only
the JSON shape was parsed, so the call did not run -- and because strip_calls
also needed braces, it was not removed from speech either. She read a raw
function call out loud to him instead of answering.

These tests pin: the function form parses into the same {fn, args} shape,
positional arguments come back as a complaint, prose does not match, the JSON
form still works, nothing in any form is ever spoken, and -- end to end --
her exact line reaches her body book and comes back with her body in it.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

calling = pytest.importorskip("calling")

# Verbatim from logs/astra.log, 00:41:47, two calls on one line and DONE after.
HER_LINE = (
    'CALL: look_up(book="body", about="after_jasper_speak") '
    '`CALL: look_up(book="body", about="after Jasper\'s speech")`\n\nDONE'
)


def test_her_line_parses_into_two_real_calls():
    calls, complaints = calling.parse_calls(HER_LINE)
    assert complaints == []
    assert [c["fn"] for c in calls] == ["look_up", "look_up"]
    assert calls[0]["args"] == {"book": "body", "about": "after_jasper_speak"}
    assert calls[1]["args"]["about"] == "after Jasper's speech", \
        "an apostrophe inside a double-quoted value must survive"


def test_a_function_call_is_never_spoken():
    """Ran or not. This is how it reached her mouth."""
    assert calling.strip_calls(HER_LINE) == "DONE"
    assert calling.strip_calls('CALL: look_up(book="body")') == ""
    assert calling.strip_calls("Fine. CALL: what_time() Then.") == "Fine.  Then."


def test_the_json_form_still_works():
    calls, complaints = calling.parse_calls(
        'CALL: {"fn": "look_up", "args": {"book": "body"}}')
    assert complaints == []
    assert calls == [{"fn": "look_up", "args": {"book": "body"}}]


def test_the_same_call_in_both_forms_is_one_call():
    text = ('CALL: look_up(book="body")\n'
            'CALL: {"fn": "look_up", "args": {"book": "body"}}')
    calls, _ = calling.parse_calls(text)
    assert len(calls) == 1


def test_a_bare_value_is_a_complaint_that_names_the_fix():
    """Forgive how it is written, never what is missing. A value with no name
    cannot be mapped to an argument, so it comes back as a correction rather
    than as nothing happening."""
    calls, complaints = calling.parse_calls('CALL: look_up("body")')
    assert calls == []
    assert len(complaints) == 1
    assert 'NAME="VALUE"' in complaints[0]


def test_an_unquoted_value_is_a_complaint_not_a_crash():
    """look_up(book=body): the likeliest slip. A name is not a value."""
    calls, complaints = calling.parse_calls("CALL: look_up(book=body)")
    assert calls == []
    assert len(complaints) == 1
    assert "book" in complaints[0]


def test_an_odd_literal_does_not_crash_the_parser():
    """ast.literal_eval can return things json cannot dump. The dedup key
    must not be the place the whole reply is lost."""
    calls, complaints = calling.parse_calls("CALL: f(x={1, 2})")
    assert complaints == []
    assert len(calls) == 1 and calls[0]["fn"] == "f"


def test_prose_that_says_call_is_not_a_call():
    for s in ("I would call it done.",
              "Let me call that a day and answer.",
              "call: me maybe"):
        calls, complaints = calling.parse_calls(s)
        assert calls == [] and complaints == [], s


def test_markdown_around_a_function_call_comes_off():
    for s in ('**CALL: what_time()**', '*(Call: what_time())*',
              '`CALL: what_time()`'):
        calls, complaints = calling.parse_calls(s)
        assert calls == [{"fn": "what_time", "args": {}}], s
        assert complaints == []
        assert calling.strip_calls(s) == "", s


def test_her_syntax_reaches_her_body_book(monkeypatch):
    """End to end, through the real lookup and the real body book.

    The registry entry mirrors brain._build_registry's _look_up (the spec it
    builds, argument for argument). The suite isolates her state, so the
    body book sees no body; one is put in front of it here, using the line
    her own body gave when this was run against her real state on
    2026-09-02. _book_body ignores `about`, so her literal
    about="after_jasper_speak" is not what stood between her and the answer;
    the parser was.
    """
    lookup = pytest.importorskip("lookup")
    interoception = pytest.importorskip("interoception")
    BODY = ("I can feel my own body resting against itself: chest-left "
            "(14% for 6.6s). My left shoulder has been holding this too long.")
    monkeypatch.setattr(interoception, "read", lambda: {"present": True})
    monkeypatch.setattr(interoception, "describe", lambda: BODY)

    def _look_up(book="learned", about="", verdict="", limit="3"):
        spec = f"book={book}"
        if about:
            spec += f" | about={about}"
        if verdict:
            spec += f" | verdict={verdict}"
        spec += f" | limit={limit}"
        if book in ("learned", "questions"):
            spec += " | agg=verdict"
        return str(lookup.look(spec))

    reg = calling.Registry()
    reg.add(calling.Tool("look_up", _look_up,
                         {"book": "b", "about": "a", "verdict": "v", "limit": "l"},
                         "my own record"))
    calls, complaints = calling.parse_calls(HER_LINE)
    assert complaints == []
    for call in calls:
        shown, ran = calling.run_call(reg, call)
        assert ran is True, shown
        assert "I LOOKED IN MY OWN BOOKS" in shown, shown
        assert "now: " + BODY in shown, shown
