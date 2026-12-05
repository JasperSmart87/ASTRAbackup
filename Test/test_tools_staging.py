"""Tests for tool_words.py and its callers (T1-T4, T6). Wren, 18 Nov 2026. Table sentences are real lines from the turn journal
(or the 18 Nov planning chat); 'use' = the tool word is meant, 'mention' = it is only talked about."""
from __future__ import annotations

import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
tw = pytest.importorskip("tool_words")

SWITCHES = ("ASTRA_TOOL_WHY_LOG", "ASTRA_TOOL_MENTION_FILTER", "ASTRA_CAMERA_FIRE_COMMAND_ONLY",
            "ASTRA_BODY_DECISION_COMMAND_ONLY", "ASTRA_WEB_ASK_ANCHORED", "ASTRA_LIFT_UPPERCASE_VERB")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for s in SWITCHES:
        monkeypatch.delenv(s, raising=False)


def _all_on(monkeypatch):
    for s in SWITCHES:
        monkeypatch.setenv(s, "1")


# (sentence, expected): camera = True when the room view SHOULD run by itself
CAMERA = [
    ("look at my face silly lol", True),                                                   # 27 Sep Jasper
    ("Can you see anything in front of your camera right now?", True),                     # 13 Oct
    ("where are you and what can you see?", True),                                          # 13 Oct
    ("where are you right now and what can you see around you?", True),                     # 13 Oct
    ("Use observe_room to capture a fresh camera image. Describe only the main objects.", True),   # 7 Sep
    ("what do you think happens when you look at me for a minuet haha?", False),           # 29 Oct: the false fire
    ("you said you would look at my face later", False),
    ("I wonder if the camera would show my room", False),
]
WEB = [
    ("can you search what counts as alive please Astra?", True),
    ("can you search about slime mould sentience please", True),
    ("look up what make slime mold intelligent", True),
    ("Can you google the internet to find out more about it?", True),
    ("run a search on the anime so you can see the plot , we started this morning haha, what are you up to today?", True),
    ("a few words bring in a search, the camera or the other tools", False),                 # 18 Nov 15:05: my own message
    ("I did a search yesterday and it was boring", False),
    ('you said "search the web for it" earlier', False),
]
BODY = [
    ("Decide whether to rest now. Use read_body first.", True),
    ("Please decide for yourself whether to rest.", True),
    ("Can you choose whether to rest or not?", True),
    ("Last time I asked you to decide whether to rest and you did not answer.", False),
    ('He wrote "decide whether to rest" in the note.', False),
]
# paint/literal names: expected = tool offered (True) or not (False) with the filter on and no canvas open
OFFER = [
    ("let's paint something now", True),                                                   # her own line: a clear plan
    ("I want to paint the garden", True),
    ("can you paint a tree?", True),
    ("Paint a small tree please", True),
    ("Create a new practice painting. Choose your own subject.", True),                     # 7 Sep
    ("Save the current painting now using the paint tool with command save.", True),       # 7 Sep
    ("I liked that painting", False),                                                       # her own example
    ("what did you think of the picture you drew?", False),                                 # 26 Sep (closed canvas)
    ("the brush is clunky", False),
    ('you said "let\'s paint" earlier', False),
    ("My `brush` idea is that it feels like a command", False),
    ("Can you remind me what body_choice is?", False),                                      # a mention of a tool name
    ("Please use body_choice for this one.", True),
]


def test_camera_table(monkeypatch):
    _all_on(monkeypatch)
    bad = [(s, want) for s, want in CAMERA if tw.camera_fire_ok(s) is not want]
    assert not bad, bad


def test_web_table(monkeypatch):
    _all_on(monkeypatch)
    bad = [(s, want) for s, want in WEB if tw.web_word_ok(s) is not want]
    assert not bad, bad


def test_body_decision_table(monkeypatch):
    _all_on(monkeypatch)
    pat = re.compile(r'\b(?:decide|choose)\b(?:[,\s]+\w+){0,4}?[,\s]+(?:whether\s+(?:you\s+(?:should|want\s+to)\s+|to\s+)?|to\s+)?rest\b', re.I)
    bad = [(s, want) for s, want in BODY if tw.body_decision_ok(pat, s) is not want]
    assert not bad, bad


def _offered(text):
    t = tw.mention_free(text, canvas_open=False)
    paint = bool(tw._PAINT_WORDS.search(t))
    lit = bool(tw._LITERAL.search(t))
    return paint or lit


def test_offer_table(monkeypatch):
    _all_on(monkeypatch)
    bad = [(s, want) for s, want in OFFER if _offered(s) is not want]
    assert not bad, bad


def test_open_canvas_keeps_painting_words_offered(monkeypatch):
    _all_on(monkeypatch)
    assert tw.mention_free("what did you think of the picture you drew?", canvas_open=True)
    assert tw._PAINT_WORDS.search(tw.mention_free("what did you think of the picture you drew?", canvas_open=True))


def test_use_span_with_backticks_is_kept(monkeypatch):
    _all_on(monkeypatch)
    assert "echo_tool" in tw.intent_text("Please run `echo_tool` now")
    assert "echo_tool" not in tw.intent_text("The name `echo_tool` is odd")
    assert tw.intent_text("you said brush is clunky and I agree") .strip() == ""


def test_fenced_code_is_left_alone(monkeypatch):
    _all_on(monkeypatch)
    t = "trace this:\n```\nx = 1\n```"
    assert "x = 1" in tw.intent_text(t)


def test_switches_off_are_identical():
    old_web = re.compile(r"\b(?:search|look\s+up|look\s+it\s+up|google|browse)\b", re.I)
    pat = re.compile(r'\b(?:decide|choose)\b(?:[,\s]+\w+){0,4}?[,\s]+(?:whether\s+(?:you\s+(?:should|want\s+to)\s+|to\s+)?|to\s+)?rest\b', re.I)
    for s, _ in CAMERA + WEB + BODY + OFFER:
        assert tw.web_word_ok(s) is bool(old_web.search(s))
        assert tw.camera_fire_ok(s) is True
        assert tw.body_decision_ok(pat, s) is bool(pat.search(s))
    assert tw.lift_verb_written_ok("Test") is True
    assert tw.log_why("x", ["a"]) is None


def test_lift_uppercase(monkeypatch):
    cm = pytest.importorskip("command_model")
    raw = "Some reasoning about it.\nTest: this works because the data is clean\n"
    assert cm.lift_bare_verb_command(raw) == "Test: this works because the data is clean"       # off: as before
    monkeypatch.setenv("ASTRA_LIFT_UPPERCASE_VERB", "1")
    assert cm.lift_bare_verb_command(raw) is None
    assert cm.lift_bare_verb_command("Thinking.\nTEST: run it\n") == "TEST: run it"
    assert cm.lift_bare_verb_command("EXPERIMENT: demo | print(1)") == "EXPERIMENT: demo | print(1)"


def test_why_log_line_names_rule_and_words(monkeypatch):
    monkeypatch.setenv("ASTRA_TOOL_WHY_LOG", "1")
    got = []
    tw.log_why("let's rest and paint", {"rest", "paint"}, None, got.append)
    assert len(got) == 1 and got[0].startswith("[TOOL_WHY] offered=paint,rest")
    assert "'paint': ['paint']" in got[0] and "'rest': ['rest']" in got[0]
    got.clear()
    monkeypatch.setenv("ASTRA_TOOL_MENTION_FILTER", "1")
    seen = tw.mention_free("I liked that painting", canvas_open=False)
    tw.log_why("I liked that painting", set(), seen, got.append)
    assert "filtered_out=paint" in got[0]


def test_selective_named_tools_filter_and_identity(monkeypatch):
    ma = pytest.importorskip("memory_agent")
    text = 'you said "paint" and the brush is clunky, I liked that painting'
    off = ma.selective_named_tools(text, None, conversation=True)
    again = ma.selective_named_tools(text, None, conversation=True)
    assert off == again and "paint" in off
    monkeypatch.setenv("ASTRA_TOOL_MENTION_FILTER", "1")
    on = ma.selective_named_tools(text, None, conversation=True)
    assert "paint" not in on
    use = ma.selective_named_tools("let's paint something now", None, conversation=True)
    assert "paint" in use
    # an autonomous (solo) instruction is never filtered
    solo = ma.selective_named_tools(text, None, autonomous=True)
    assert "paint" in solo


def test_wants_web_search_routing(monkeypatch):
    ma = pytest.importorskip("memory_agent")
    s = "a few words bring in a search, the camera or the other tools"
    assert ma.wants_web_search(s) is True
    monkeypatch.setenv("ASTRA_WEB_ASK_ANCHORED", "1")
    assert ma.wants_web_search(s) is False
    assert ma.wants_web_search("can you search about slime mould sentience please") is True