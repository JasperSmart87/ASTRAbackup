"""C1: typed arguments, and the correction in the same turn.

Neuro's SDK registers every action with a JSON schema, and a failed action
returns with the error so the next pick can be right ("be painfully
explicit"). Here a Tool carries a rule per argument; with ASTRA_CALL_SCHEMAS
on, run_call checks it and answers with the rule and the legal values, and
converse() puts that in front of her for the next round. The manual shows the
legal values inline, because she cannot pick a value she has never seen.

Forgiving about form ("3" is 3, "Body" is body, a long subject is cut),
strict about what is missing or outside the rule.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

calling = pytest.importorskip("calling")


@pytest.fixture
def schemas_on(monkeypatch):
    monkeypatch.setenv("ASTRA_CALL_SCHEMAS", "1")


def _registry():
    reg = calling.Registry()
    seen = {}

    def look_up(book="learned", about="", verdict="", limit="3"):
        seen.update(book=book, about=about, verdict=verdict, limit=limit)
        return "BOOK {} limit {!r}".format(book, limit)

    reg.add(calling.Tool(
        "look_up", look_up,
        {"book": "b", "about": "a", "verdict": "v", "limit": "l"}, "my record",
        schema={"book": {"enum": ("learned", "wondering", "body")},
                "verdict": {"enum": ("grounded", "unsupported")},
                "limit": {"type": "int", "min": 1, "max": 5}}))
    reg.add(calling.Tool(
        "paint", lambda subject="": "PAINT " + subject, {"subject": "s"}, "paint",
        schema={"subject": {"required": True, "max_chars": 10}}))
    return reg, seen


def test_a_wrong_book_is_refused_with_the_legal_list(schemas_on):
    reg, seen = _registry()
    out, ran = calling.run_call(reg, {"fn": "look_up", "args": {"book": "feelings"}})
    assert ran is False
    assert "book='feelings'" in out
    assert "Legal: learned, wondering, body." in out
    assert seen == {}, "the function must not run on a bad value"


def test_case_is_forgiven_and_the_legal_spelling_is_used(schemas_on):
    reg, seen = _registry()
    out, ran = calling.run_call(reg, {"fn": "look_up", "args": {"book": "Body"}})
    assert ran is True, out
    assert seen["book"] == "body"


def test_a_number_written_as_text_is_a_number(schemas_on):
    reg, seen = _registry()
    _, ran = calling.run_call(reg, {"fn": "look_up", "args": {"limit": "3"}})
    assert ran and seen["limit"] == 3 and isinstance(seen["limit"], int)
    _, ran = calling.run_call(reg, {"fn": "look_up", "args": {"limit": "4.0"}})
    assert ran and seen["limit"] == 4
    out, ran = calling.run_call(reg, {"fn": "look_up", "args": {"limit": "many"}})
    assert ran is False and "whole number" in out


def test_out_of_range_is_refused_with_the_range(schemas_on):
    reg, _ = _registry()
    out, ran = calling.run_call(reg, {"fn": "look_up", "args": {"limit": 9}})
    assert ran is False
    assert "between 1 and 5" in out


def test_a_missing_required_argument_is_named(schemas_on):
    reg, _ = _registry()
    out, ran = calling.run_call(reg, {"fn": "paint", "args": {}})
    assert ran is False
    assert "without subject" in out
    out, ran = calling.run_call(reg, {"fn": "paint", "args": {"subject": "  "}})
    assert ran is False and "without subject" in out


def test_a_long_value_is_cut_not_refused(schemas_on):
    reg, _ = _registry()
    out, ran = calling.run_call(reg, {"fn": "paint", "args": {"subject": "a" * 30}})
    assert ran is True
    assert out == "PAINT " + "a" * 10


def test_an_empty_optional_value_is_not_checked(schemas_on):
    reg, seen = _registry()
    _, ran = calling.run_call(reg, {"fn": "look_up", "args": {"book": "learned", "verdict": ""}})
    assert ran is True and seen["verdict"] == ""


def test_an_unknown_argument_is_still_refused_with_the_list(schemas_on):
    reg, _ = _registry()
    out, ran = calling.run_call(reg, {"fn": "look_up", "args": {"query": "x"}})
    assert ran is False
    assert "does not take" in out and "book, about, verdict, limit" in out


def test_with_the_flag_off_nothing_is_checked(monkeypatch):
    """The kill-switch: off, a bad value reaches the function as before."""
    monkeypatch.setenv("ASTRA_CALL_SCHEMAS", "0")
    reg, seen = _registry()
    _, ran = calling.run_call(reg, {"fn": "look_up", "args": {"book": "feelings"}})
    assert ran is True and seen["book"] == "feelings"


def test_the_manual_shows_legal_values_inline(monkeypatch):
    reg, _ = _registry()
    monkeypatch.setenv("ASTRA_CALL_SCHEMAS", "1")
    on = reg.manual()
    assert ("  look_up(book: learned|wondering|body, about, "
            "verdict: grounded|unsupported, limit: 1-5) -- my record") in on
    assert "  paint(subject) -- paint" in on
    monkeypatch.setenv("ASTRA_CALL_SCHEMAS", "0")
    off = reg.manual()
    assert "  look_up(book, about, verdict, limit) -- my record" in off


def test_she_corrects_a_bad_call_in_the_same_turn(schemas_on):
    """Round one: a book that does not exist. She is shown the legal list.
    Round two: the corrected call runs. Round three: her answer."""
    reg, _ = _registry()
    replies = ['CALL: {"fn": "look_up", "args": {"book": "feelings"}}',
               'CALL: look_up(book="learned", limit="2")',
               "I looked, and here it is."]
    asks = []

    def ask(system, user):
        asks.append(user)
        return replies[len(asks) - 1]

    final, ran = calling.converse(ask, reg, "identity", "what have you learned?",
                                  max_rounds=3)
    assert final == "I looked, and here it is."
    assert [r["fn"] for r in ran] == ["look_up"], "only the corrected call ran"
    assert "Legal: learned, wondering, body." in asks[1]
    assert "BOOK learned limit 2" in asks[2]


def test_the_live_registry_carries_the_schemas():
    """Not a synthetic registry: the one brain.py builds. Source-checked the
    way test_brush_ask checks paint, because building a Brain needs the
    whole of her."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "brain.py"), encoding="utf-8") as fh:
        src = fh.read()
    body = src[src.index("def _build_registry"):][:24000]
    assert 'schema={"book": {"enum": _book_enum}' in body
    assert '"limit": {"type": "int", "min": 1, "max": 5}' in body
    assert 'schema={"subject": {"required": True, "max_chars": 70}}' in body
    assert 'schema={"pattern": {"required": True}}' in body
    assert 'schema={"target": {"required": True}}' in body
    assert "_lk_names.VERDICTS" in body, "verdicts come from lookup, not a copy"
