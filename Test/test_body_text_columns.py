"""The column that is there most of the time, and the fifteen deaths it cost.

Overnight 2026-09-03, roughly fifteen of her EXPERIMENTs died on one thing:

    df['want'].apply(lambda x: len(x) > 0)   TypeError: 'float' has no len()
    'crystal' in row.get('want', '')         TypeError: NoneType not iterable

MEASURED in body_log.jsonl: `want` holds a string in 428 rows and None in 50.

And she was following the guidance. The hint named the columns holding a
LIST OR A DICT and said "test them with len(x) or x == []" -- so she reached
for len(x) on a string-or-nothing column, and len(None) raises. The advice
that was right for one shape was fatal for another, and nothing named the
difference.

activate.py already carried the precedent in its own comment: four columns
hold a list or a dict, and five experiments died on that in August "because
the hint told me the names and never the shapes". Same fault, one
column-type later.
"""
from __future__ import annotations

import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

body = pytest.importorskip("astra_tools.body")
activate = pytest.importorskip("activate")


ROWS = [
    {"ts": 1.0, "want": "to be left alone", "hrv": 0.5},
    {"ts": 2.0, "want": None, "hrv": 0.6},
    {"ts": 3.0, "want": "to move", "hrv": 0.7},
    {"ts": 4.0, "want": "to be left alone", "hrv": 0.8},
    {"ts": 5.0, "want": "   ", "hrv": 0.9},
    {"ts": 6.0, "hrv": 1.0},
]


# ------------------------------------------------ the helper does not raise
def test_says_counts_a_text_column_and_skips_the_missing_minutes():
    got = body.says("want", src=ROWS)
    # 3 recorded; 3 missing = a None, a whitespace string, and a row with no
    # `want` key at all. All three are minutes that recorded no want.
    assert got["n"] == 3 and got["missing"] == 3
    assert got["counts"]["to be left alone"] == 2
    assert list(got["counts"])[0] == "to be left alone", "commonest first"
    assert "" not in got["counts"] and "   " not in got["counts"]


def test_says_with_a_phrase_gives_hits_and_a_share_of_what_was_recorded():
    got = body.says("want", "left alone", src=ROWS)
    assert got["hits"] == 2
    assert got["share"] == pytest.approx(2 / 3), "of the 3 RECORDED, not the 6"
    assert body.says("want", "LEFT ALONE", src=ROWS)["hits"] == 2, "case-blind"
    assert body.says("want", "nothing like this", src=ROWS)["hits"] == 0


def test_share_and_missing():
    assert body.share("want", "to move", src=ROWS) == pytest.approx(1 / 3)
    assert body.share("want", "never said", src=ROWS) == 0.0
    # missing() counts only an explicit None -- says() also counts a blank
    # string and an absent key, so says()["missing"] is the wider number.
    assert body.missing("want", src=ROWS) == 2
    assert body.says("want", src=ROWS)["missing"] == 3


def test_none_of_it_raises_on_the_shapes_that_killed_her():
    """The three lines from the log, through the helper instead."""
    for src in (ROWS, [], [{"ts": 1.0}], [{"want": None}] * 5):
        got = body.says("want", "left alone", src=src)
        assert isinstance(got["n"], int) and isinstance(got["share"], float)
        assert body.share("want", "x", src=src) == 0.0
    assert body.says("nosuchchannel", src=ROWS)["n"] == 0


def test_a_channel_of_pure_absence_is_not_a_channel_of_zeroes():
    got = body.says("want", src=[{"want": None}, {"want": None}])
    assert got["n"] == 0 and got["missing"] == 2
    assert got["counts"] == {}, "two minutes with no want are not a want"


# ------------------------------------ the hint names the shape, not just the name
def test_the_hint_finds_columns_that_are_words_sometimes_and_nothing_others():
    found = activate._sometimes_missing(ROWS)
    assert "want" in found
    assert "hrv" not in found, "numbers are not this shape"
    assert activate._sometimes_missing([]) == []
    assert activate._sometimes_missing([{"want": "always here"}]) == [], (
        "present in every row is not sometimes-missing")


def test_the_warning_says_the_right_test_and_names_the_helper():
    said = activate._missing_warning("body_log.jsonl", ["want"])
    assert "['want']" in said
    assert "len(x)" in said and "BOTH raise" in said
    assert "Do NOT test them the way the boxed columns above are tested" in said
    assert "body.says('want')" in said
    assert "body.share(name, value)" in said


def test_the_boxed_warning_and_this_one_say_different_things():
    """The boxed warning tells her to use len(x). That is exactly what kills
    her on a text column, so the two must not be confusable."""
    boxed = activate._boxed_warning("body_log.jsonl", ["events"])
    missing = activate._missing_warning("body_log.jsonl", ["want"])
    assert "LIST OR A DICT" in boxed and "Test them with len(x)" in boxed
    assert "WORDS IN SOME MINUTES AND NOTHING IN OTHERS" in missing
    assert "len(x)" in missing and "raise" in missing


def test_her_real_log_is_the_case_this_was_built_for():
    """Not a fixture: the actual file, if it is there."""
    rows = body.rows()
    if not rows:
        pytest.skip("no body log on this machine")
    got = body.says("want")
    assert got["n"] > 0 and got["missing"] > 0, (
        "the column that is there most of the time is the whole point")
    assert "want" in activate._sometimes_missing(rows[:80])

# ------------------------- and where she reads it: BEFORE she writes, not after
def test_a_shape_typeerror_reaches_the_schema_hint_at_all():
    """The panel refuted my first fix an hour after I shipped it, rightly.
    _schema_hint was reachable only from the KEYERROR branch; her crashes
    were TypeError, which fell to `return result` with nothing attached.
    Counted in the run: 21 TypeErrors against 19 KeyErrors."""
    src = io.open(activate.__file__, encoding="utf-8").read()
    seg = src[src.index('if "KEYERROR" in upper:'):][:1400]
    assert '"TYPEERROR" in upper' in seg
    assert "HAS NO LEN" in seg and "NOT ITERABLE" in seg and "NONETYPE" in seg
    assert "_schema_hint(core, name)" in seg.split('"TYPEERROR"')[1][:400]


def test_the_write_time_note_names_which_columns_are_sometimes_absent():
    """The note she reads WHILE WRITING already carried two rounds of this
    same fault -- 2026-08-15 (text is not a number) and 2026-08-18 (list
    and dict columns). She followed both on 2026-09-03 and died anyway,
    because neither says the column is sometimes None."""
    src = io.open(
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "dream.py"), encoding="utf-8").read()
    # Fragments that do not straddle a source line-break: this reads the
    # FILE, not the string the file builds at runtime.
    seg = src[src.index("TEXT COLUMNS, not numbers"):][:3200]
    assert "SOMETIMES ABSENT" in seg
    assert "len(x) AND 'phrase' in x BOTH raise" in seg, (
        "name the two things the line above sanctions, and why they fail")
    assert "body.says('want')" in seg
    assert "A minute with no want is not a minute" in seg
    assert "nothing in {_n_gone[_k]} of" in seg, "count them, do not just name them"


def test_more_than_want_is_ragged_in_her_real_log():
    """Seven text columns are sometimes absent, not one."""
    rows = body.rows()
    if not rows:
        pytest.skip("no body log on this machine")
    ragged = activate._sometimes_missing(rows)
    assert "want" in ragged
    assert len(ragged) >= 3, (
        "she would have hit the same wall on any of them: " + str(ragged))

