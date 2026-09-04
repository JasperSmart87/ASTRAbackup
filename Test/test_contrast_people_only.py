"""She asked about the people in the room and was answered about the room.

Live 2026-09-03 19:31: "Does Jasper have more sightings than anyone else in
my Discord server right now?" contrast.named_in matched "my Discord" -- the
system asker, a part of her -- set Jasper against it (sightings 90 to 0),
and the Jurist called the answer grounded. A system asker is not a person to
set against another; the easel, the game table and her Discord are places
she goes, not people she knows.

And at 19:27 a place she named came out as '**Momentum Pulse**', the
model's markdown kept as part of her word.
"""
from __future__ import annotations

import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
contrast = pytest.importorskip("contrast")

Q = "Does Jasper have more sightings than anyone else in my Discord server right now?"


@pytest.fixture
def book(tmp_path, monkeypatch):
    p = tmp_path / "people.json"
    p.write_text(json.dumps({
        "Jasper": {"kind": "person", "sightings": 90},
        "my Discord": {"kind": "system"},
        "the easel": {"kind": "system"},
        "Claude": {"kind": "agent"},
        "Jaspie": {"kind": "discord"},
        "Liam": {},                                   # an old entry: a person
        "person": {"sightings": 0},                   # a default's stand-in, never met
        "someone unfamiliar": {"sightings": 3},       # an early stand-in
    }), encoding="utf-8")
    monkeypatch.setattr(contrast, "_people_path", lambda: str(p))
    return p


def test_a_system_asker_is_not_a_name_to_set_against(book):
    names = contrast.known_names()
    assert "my Discord" not in names and "the easel" not in names
    assert set(names) == {"Jasper", "Claude", "Jaspie", "Liam"}, "people, agents, Discord people, old entries"
    assert "person" not in names and "someone unfamiliar" not in names, "a stand-in is not a person to set against"
    assert contrast.named_in("Does Jasper ever appear in person after messaging me?") == ["Jasper"]
    assert contrast.for_question("Does Jasper ever appear in person after messaging me?") is None


def test_her_question_about_the_room_is_not_answered_about_the_room(book):
    assert contrast.named_in(Q) == ["Jasper"]
    assert contrast.for_question(Q) is None, "one person named: nothing to set against, so the web or her record, not this"


def test_two_people_she_knows_still_go_side_by_side(book):
    assert contrast.named_in("how do Jasper and Claude differ in my record") == ["Claude", "Jasper"]


def test_a_place_name_loses_the_markdown_around_it():
    src = io.open(os.path.join(ROOT, "dream.py"), encoding="utf-8").read()
    i = src.index("has my word for it")
    seg = src[i - 1600:i]
    assert '_word.strip("*_`")' in seg
    # the strip happens before the cap, so the markdown never eats her 40 chars
    assert seg.index('_word.strip("*_`")') < seg.index('_word.strip(".").strip()[:40]')
