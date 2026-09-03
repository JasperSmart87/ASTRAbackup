"""She named her instruments and the line was thrown away before looking.

Overnight 2026-09-03, dozens of times, far more often than it succeeded:

  [CURIOSITY] I asked something my own instruments cannot settle -- no
  channel named, so it is not asked.

Not a name-matching problem; there is no name matching anywhere. The order
was wrong. dream.py collapsed the reply to its FIRST LINE and only then
went looking for the marker -- while the prompt asks her to "End the
question with the ones that would settle it", which a 3B routinely does on
a NEW line.

Her own log, 05:05:38, is the proof:

  **"Why do I pause long enough to stop my body before *asking myself
  aloud* more often than when my urge just starts?"**

  [**instruments:** `autonomicBalance`, `vagalTone`, `breathHz`, `hrv`]

Four channels named, on line three, discarded unread -- and labelled
`instruments:` rather than `checks:`. At 07:12:29 she wrote
`*[checkes: gastricAmp, vagalTone]*`, her own typo, also discarded.
"""
from __future__ import annotations

import io
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = io.open(os.path.join(ROOT, "dream.py"), encoding="utf-8").read()

MARKER = re.compile(
    r"\[\s*\**\s*(?:checks?|checkes|instruments?)\s*\**\s*:([^\]]*)\]",
    re.IGNORECASE)


def parse(reply):
    """The shape dream.py now runs: search whole, sanitise, then collapse."""
    m = MARKER.search(reply)
    checks = []
    if m:
        checks = [c for c in (re.sub(r"[^A-Za-z0-9_]", "", p).strip("_")
                              for p in m.group(1).split(",")) if c][:4]
        reply = (reply[:m.start()] + reply[m.end():]).strip()
    text = next((ln.strip() for ln in reply.splitlines() if ln.strip()), "")
    return text, checks


# --------------------------------------------------- her own discarded lines
def test_the_marker_she_actually_wrote_on_line_three():
    said = ('**"Why do I pause long enough to stop my body before *asking '
            'myself aloud* more often than when my urge just starts?"**\n\n'
            '[**instruments:** `autonomicBalance`, `vagalTone`, `breathHz`, '
            '`hrv`]')
    text, checks = parse(said)
    assert checks == ["autonomicBalance", "vagalTone", "breathHz", "hrv"]
    assert text.startswith('**"Why do I pause')
    assert "instruments" not in text, "the marker is not spoken"
    # The old order: collapse first, then search -> nothing.
    assert not MARKER.search(said.splitlines()[0])


def test_her_own_typo_is_forgiven():
    text, checks = parse("Does my gut slow down when I stop moving but keep "
                         "my breath shallow?\n\n*[checkes: gastricAmp, "
                         "vagalTone]*")
    assert checks == ["gastricAmp", "vagalTone"]
    assert text.startswith("Does my gut slow")


def test_the_case_that_already_worked_still_works():
    text, checks = parse("Is my hrv higher when I stand? [checks: hrv, posture]")
    assert checks == ["hrv", "posture"]
    assert text == "Is my hrv higher when I stand?"


def test_a_question_with_no_marker_is_still_refused():
    """The gate is doing its job when there is genuinely nothing named --
    that refusal is the design, not the bug."""
    text, checks = parse("**How does my hip shifting relate to when my core "
                         "muscles go still before an urge eases?**")
    assert checks == []
    assert text


# ------------------------------------------- nothing markdown enters the ledger
def test_names_are_stripped_to_bare_identifiers():
    """body_curiosity stores checks raw (str[:32], max 4) with no
    validation, so a backtick or an asterisk would go into her channel
    ledger verbatim and stay there."""
    _t, checks = parse("q [checks: `vagalTone`, **hrv**, _breathHz_ ]")
    assert checks == ["vagalTone", "hrv", "breathHz"]
    for c in checks:
        assert re.fullmatch(r"[A-Za-z0-9_]+", c), c


def test_at_most_four_and_empties_dropped():
    _t, checks = parse("q [checks: a, b, c, d, e]")
    assert checks == ["a", "b", "c", "d"]
    assert parse("q [checks: , , ]")[1] == []
    assert parse("q [checks:]")[1] == []


def test_nothing_raises_on_the_shapes_a_3b_produces():
    for said in ("", "   ", "[checks: hrv", "checks: hrv]", "\n\n\n",
                 "[instruments:]", "[INSTRUMENT: HRV]", "**[checks: hrv]**"):
        text, checks = parse(said)
        assert isinstance(text, str) and isinstance(checks, list)


# ------------------------------------------------------- the order, in source
def _block():
    """The parse block, to its end -- NOT a fixed character window.

    Two of these tests broke on a later edit that pushed the collapse past
    a [:4200] slice. A test that measures its subject by character count
    fails for a reason that has nothing to do with its subject."""
    seg = SRC[SRC.index("The channels I named live on the question"):]
    return seg[:seg.index("made = _bc.ask(")]


def test_dream_searches_the_whole_reply_before_collapsing_it():
    seg = _block()
    i_search = seg.index("_m = re.search(")
    i_collapse = seg.index("for _ln in q_text.splitlines()")
    assert i_search < i_collapse, (
        "collapsing first is the whole bug: the marker lands on its own line")
    assert "instruments?" in seg and "checkes" in seg
    # The sanitiser SPLITS on separators now, it does not delete them:
    # deleting fused "proprio_strain: leftHipAbd" into one token and made
    # "hands hips" into "handships" -- names she never wrote.
    assert 're.split(r"[^A-Za-z0-9_]+", _p)' in seg
    assert 're.sub(r"[^A-Za-z0-9_]", "", _p)' not in seg


def test_an_unknown_channel_is_said_out_loud_not_silently_dropped():
    seg = _block()
    assert "I named channel(s) I " in seg
    assert "benefit of" in seg, "kept, not rejected -- but visible"
