"""What the fixes uncovered on the very next run.

The liveness guard fired, the curiosity marker parsed, and the crashes
changed shape. Three things the new log showed, all mine.

1. "my body is not reporting (1000000000s since the last reading)".
   body_age_s returns 1e9 as its sentinel for "nothing has ever arrived",
   and my guard printed it as seconds. Thirty-one years, in a log meant to
   be read.

2. body.autonomicQuadrant and body.log -- AttributeError, twice in eight
   experiments. The want-column crashes are gone and this took their place:
   she now reaches for astra_tools.body, which is exactly what the guidance
   asks, and then guesses that a CHANNEL is a module attribute. A bare
   AttributeError teaches her nothing.

3. "[CURIOSITY] I named channel(s) I cannot read: leftalone, rest, sit",
   "offer", "handships", "curious". Measured against her 63 real channels:
   `curious` is one suffix off her own `curiosity`, and leftalone / rest /
   sit / offer are not channels at all -- they are VALUES of the `want`
   channel ("to be left alone", "to move"). She is naming what her body
   wants as if it were an instrument.
"""
from __future__ import annotations

import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
body = pytest.importorskip("astra_tools.body")
SRC = io.open(os.path.join(ROOT, "dream.py"), encoding="utf-8").read()


# ------------------------------------------------- thirty-one years of seconds
def test_a_body_that_never_reported_is_not_reported_as_a_number():
    seg = SRC[SRC.index("my body said {want!r}, and my body is not"):]
    seg = SRC[SRC.index("_age = _io_m.body_age_s()"):][:700]
    assert "it has not reported at all this run" in seg
    assert "1e8" in seg, "the sentinel is recognised, not printed"


def test_the_sentinel_is_what_i_thought_it_was():
    io_m = pytest.importorskip("interoception")
    if io_m.body_is_live():
        pytest.skip("a vessel is posting on this machine right now")
    assert io_m.body_age_s() >= 1e8, (
        "if this stops being the sentinel, the message above needs revisiting")


# ------------------------------------------ a channel is not a module attribute
def test_a_numeric_channel_says_which_call_to_use():
    with pytest.raises(AttributeError) as e:
        body.hrv
    said = str(e.value)
    assert "is a CHANNEL, not an attribute" in said
    assert "body.series('hrv')" in said and "body.describe('hrv')" in said


def test_a_text_channel_points_at_says():
    ch = body.channels()
    if not ch["categorical"]:
        pytest.skip("no text channels on this machine")
    name = "autonomicQuadrant" if "autonomicQuadrant" in ch["categorical"] \
        else ch["categorical"][0]
    with pytest.raises(AttributeError) as e:
        getattr(body, name)
    said = str(e.value)
    assert "TEXT CHANNEL" in said and f"body.says({name!r})" in said


def test_a_name_that_is_neither_lists_the_module_and_some_channels():
    """body.log, from her log. Not a channel and not a function."""
    with pytest.raises(AttributeError) as e:
        body.log
    said = str(e.value)
    assert "is not part of this module and is not one of my channels" in said
    assert "body.channels() lists them all" in said
    for fn in ("rows", "series", "says", "describe"):
        assert fn in said, fn


def test_dunder_lookups_stay_ordinary():
    """A helpful message on __wrapped__ or __path__ would break import
    machinery and pickling."""
    for name in ("__wrapped__", "__path__", "__all__x", "_private"):
        with pytest.raises(AttributeError) as e:
            getattr(body, name)
        assert "is a CHANNEL" not in str(e.value)


def test_the_real_functions_still_resolve():
    for fn in ("rows", "channels", "series", "column", "paired", "when",
               "describe", "says", "share", "missing"):
        assert callable(getattr(body, fn)), fn


# ------------------------------- a near-miss is a typo; a want is not a channel
def test_a_near_miss_is_corrected_rather_than_only_reported():
    seg = SRC[SRC.index("A NEAR MISS IS A TYPO"):][:2000]
    assert "get_close_matches" in seg
    assert "cutoff=0.75" in seg, "the tightest that catches the typo"
    assert "I meant: " in seg
    assert "_checks[_i] = _byl[_near[0]]" in seg, "corrected, not just logged"


def test_curious_really_is_one_suffix_from_a_real_channel():
    """The case from her log, measured -- not assumed."""
    import difflib
    ch = body.channels()
    known = [n.lower() for n in (ch["numeric"] + ch["categorical"])]
    if "curiosity" not in known:
        pytest.skip("this machine has no curiosity channel")
    assert difflib.get_close_matches("curious", known, n=1, cutoff=0.75) \
        == ["curiosity"]


def test_an_invented_name_is_not_dragged_onto_a_real_one():
    """handships and reachcrystal3 have no near match, and must not get
    one. Correcting too eagerly would be worse than not correcting."""
    import difflib
    ch = body.channels()
    known = [n.lower() for n in (ch["numeric"] + ch["categorical"])]
    for made_up in ("handships", "reachcrystal3", "grounded", "unchecked"):
        assert difflib.get_close_matches(made_up, known, n=1, cutoff=0.75) == [], \
            made_up


def test_a_want_is_named_as_a_want():
    seg = SRC[SRC.index("AND A WANT IS NOT AN INSTRUMENT"):][:2000]
    assert "is something I WANT, not " in seg
    assert "It lives in the " in seg and "'want' channel" in seg
    assert 'says("want")' in seg


def test_her_wants_really_do_contain_those_names():
    """leftalone / rest / sit / offer against the actual want values."""
    got = body.says("want")
    if not got["counts"]:
        pytest.skip("no want values recorded on this machine")
    flat = {"".join(c for c in w.lower() if c.isalnum()) for w in got["counts"]}
    assert any("leftalone" in w for w in flat), sorted(flat)[:6]
