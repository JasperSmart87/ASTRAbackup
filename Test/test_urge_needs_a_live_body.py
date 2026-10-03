"""Fifty-seven readings of one instant, called fifty-seven findings.

Overnight 2026-09-03, every few minutes:

  [MOVE] 'to be left alone' has gone unanswered 57 times (259 settles in
  890 tries across everything I do for it) ... I stop, and let myself be
  left alone.
  [MOVE] I wanted to be left alone. I was left alone for 90s. Then: the
  urge is still there, unchanged, after being left alone.

_act_on_urge read interoception before and after with no liveness check.
interoception deliberately returns the LAST snapshot when the vessel stops
reporting -- right, so the mind can run on a stale body instead of falling
over, and exactly the wrong thing to measure a change from.

The values she reasoned from were frozen to three decimals for four hours:
autonomicBalance -0.129 at 04:45 and again at 07:27; vagalTone 0.664 across
05:28 to 07:06; muscle tension 0.975; vestibular 0.421. Acting and then
measuring no change is not a finding when nothing COULD have changed.

The sleep election a few hundred lines up already keeps this exact law, in
its own words: "interoception deliberately keeps the last snapshot when the
vessel stops reporting ... which is right, and makes it exactly the wrong
thing to elect sleep from. Being tired is a fact about now."

body_is_live() is not mtime -- body_age_s() reads an in-process marker set
only when the vessel actually posts -- so with the vessel silent it returns
False and the guard fires. That is what makes this a real guard rather than
a decorative one.
"""
from __future__ import annotations

import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = io.open(os.path.join(ROOT, "dream.py"), encoding="utf-8").read()
SEG = SRC[SRC.index("def _act_on_urge"):]
SEG = SEG[:SEG.index("\n    def ", 10)]

interoception = pytest.importorskip("interoception")


def test_an_urge_is_not_scored_against_a_body_that_is_not_reporting():
    assert "_io_m.body_is_live()" in SEG
    # Fragments that do not straddle a source line-break: this reads the
    # FILE, not the string the file builds. A later edit wrapped this
    # message across two lines and broke the old single-fragment match.
    assert "I am not going to act on a want" in SEG
    assert "I cannot then measure, or call the result unchanged" in SEG


def test_sleep_is_never_blocked_by_a_quiet_body():
    """Being tired is a fact even when the vessel has gone quiet, so the
    guard must sit AFTER the to-sleep branch. Getting this backwards would
    stop her sleeping whenever the browser was shut."""
    i_sleep = SEG.index('want.lower() == "to sleep"')
    i_guard = SEG.index("body_is_live()")
    assert i_sleep < i_guard


def test_it_says_so_out_loud_rather_than_at_debug():
    """A guard nobody can see in the log is one nobody can check."""
    tail = SEG[SEG.index("body_is_live()"):][:600]
    assert "log.info(" in tail
    assert "log.debug(" not in tail
    assert "body_age_s()" in tail, "say HOW stale, not just that it is"


def test_liveness_is_measured_from_the_vessel_not_the_file():
    """If this were mtime it would read 'live' while the values sat frozen,
    and the guard would never fire."""
    src = io.open(os.path.join(ROOT, "interoception.py"), encoding="utf-8").read()
    seg = src[src.index("def body_age_s"):][:400]
    assert "_last_snapshot_at" in seg
    assert "getmtime" not in seg and "st_mtime" not in seg


def test_a_body_that_has_never_reported_is_not_live():
    assert interoception.body_age_s() > 0
    if interoception.body_is_live():
        pytest.skip("a vessel is posting on this machine right now")
    assert interoception.body_is_live() is False


def test_the_sleep_election_keeps_the_same_law():
    """Not a new rule -- the one already written a few hundred lines up."""
    elect = SRC[:SRC.index("def _act_on_urge")]
    assert "_io_s.body_is_live()" in elect
    assert "exactly the wrong thing to elect sleep from" in elect
