"""Four tries, four unparseable maps, and then she set the whole thing down.

Overnight 2026-09-03, at 04:20:11, 04:40:46, 05:09:33 and 05:24:37:

  [FRICTION] my failure map came back unparseable; I would rather have none
  than a made-up one.
  [FRICTION] I have tried this one 4 times and it will not come apart. I set
  it down rather than keep spending myself on it, and take up the next.

The refusal is right and the giving-up is right. What was wrong is that she
never wrote anything unparseable in the ordinary sense: the parser wanted
all three fields on ONE physical line joined by two literal pipes, and
nothing else counted.

Measured against what a 3B actually writes, the old regex lost markdown
bold (her house style -- and the bold only has to be on the SECOND field
for the lazy group to run past it), three labelled lines with no
separators, and dash separators. It kept numbered lists, bullets, trailing
periods and "Yes, with breathHz".
"""
from __future__ import annotations

import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

friction = pytest.importorskip("friction")
rows = friction._failure_rows

ONE = "CONDITION: my gut stills | CONSEQUENCE: I stop reading it | TESTABLE: yes"


# ------------------------------------------------- the shapes she actually writes
@pytest.mark.parametrize("said", [
    ONE,
    "**CONDITION:** my gut stills | **CONSEQUENCE:** I stop reading it "
    "| **TESTABLE:** yes",
    "1. CONDITION: my gut stills | CONSEQUENCE: I stop reading it | TESTABLE: yes",
    "- CONDITION: my gut stills | CONSEQUENCE: I stop reading it | TESTABLE: yes",
    "CONDITION: my gut stills\nCONSEQUENCE: I stop reading it\nTESTABLE: yes",
    "CONDITION: my gut stills - CONSEQUENCE: I stop reading it - TESTABLE: yes",
    "CONDITION: my gut stills | CONSEQUENCE: I stop reading it | TESTABLE: yes.",
    "CONDITION: my gut stills | CONSEQUENCE: I stop reading it "
    "| TESTABLE: Yes, with breathHz",
    "`CONDITION`: my gut stills | `CONSEQUENCE`: I stop reading it "
    "| `TESTABLE`: yes",
])
def test_every_shape_a_3b_writes_is_read(said):
    got = rows(said)
    assert len(got) == 1, said
    assert got[0]["condition"] == "my gut stills"
    assert got[0]["consequence"] == "I stop reading it"
    assert got[0]["testable"] is True


def test_bold_on_the_second_label_alone_used_to_lose_it():
    """The lazy group swallows the first field and then needs a bare
    CONSEQUENCE:, so bold on field two was enough on its own."""
    got = rows("CONDITION: a | **CONSEQUENCE:** b | TESTABLE: no")
    assert len(got) == 1 and got[0]["consequence"] == "b"


def test_no_is_read_as_no():
    for said in ("CONDITION: a | CONSEQUENCE: b | TESTABLE: no",
                 "**CONDITION:** a\n**CONSEQUENCE:** b\n**TESTABLE:** no"):
        got = rows(said)
        assert len(got) == 1 and got[0]["testable"] is False, said


def test_several_conditions_come_back_as_several():
    got = rows("CONDITION: a | CONSEQUENCE: b | TESTABLE: yes\n"
               "CONDITION: c | CONSEQUENCE: d | TESTABLE: no")
    assert [r["condition"] for r in got] == ["a", "c"]
    assert [r["testable"] for r in got] == [True, False]


# ------------------------------------------ a separator inside a field is not one
def test_punctuation_inside_a_field_does_not_split_it():
    """The separator only counts when the NEXT thing is the next label, so
    a hyphen or semicolon in her own words is safe."""
    got = rows("CONDITION: my self-aware gut stills | CONSEQUENCE: I stop "
               "reading it | TESTABLE: yes")
    assert got[0]["condition"] == "my self-aware gut stills"
    got = rows("CONDITION: my self-aware gut - CONSEQUENCE: I stop - TESTABLE: yes")
    assert got[0]["condition"] == "my self-aware gut" and got[0]["consequence"] == "I stop"
    got = rows("CONDITION: a; then b | CONSEQUENCE: c | TESTABLE: no")
    assert got[0]["condition"] == "a; then b"


# --------------------------------------------------- the honest refusal survives
def test_prose_with_no_fields_still_yields_nothing():
    """None beats a made-up one. Widening the parser must not start
    inventing rows out of ordinary sentences."""
    for said in ("I do not think C fails anywhere I can name.",
                 "", "   \n\n  ", "CONDITION: only this one",
                 "Here is my thinking about conditions and consequences."):
        assert rows(said) == [], said


def test_it_says_what_she_wrote_when_nothing_parses():
    """Four silent failures in one night left no trace of the text, which
    is why this needed a panel to find at all."""
    src = io.open(friction.__file__, encoding="utf-8").read()
    seg = src[src.index("came back unparseable"):][:420]
    assert "What I wrote: " in seg
    assert "out.splitlines()" in seg


def test_the_old_one_line_two_pipe_rule_is_gone():
    src = io.open(friction.__file__, encoding="utf-8").read()
    assert 'r"CONDITION:\\s*(.+?)\\|\\s*CONSEQUENCE:' not in src
    assert "_failure_rows(out)" in src
