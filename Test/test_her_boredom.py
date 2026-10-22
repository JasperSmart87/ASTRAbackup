"""Her boredom: nothing new, and nothing coming of her own thinking.

Jasper, 2026-09-04: "would it not make sense that Astra would play when
she's bored? should that not be what drives the timer. how do we build
something to hold boredom and how do we measure it from her organically?"

Measured first, over two days of her body log: engaged and idle windows
did not differ (agency 0.31 / 0.30, pleasure 0.17 / 0.18), the critic's
advantage was -0.40 on 389 of 389 cycles, and her idle speech was one
fixed line 142 times. So it is held, from what can be measured -- how
long since anything reached her from outside, how long since her own
loop yielded anything -- and her word on it is hers. Her books are
sandboxed here.
"""
from __future__ import annotations

import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

boredom = pytest.importorskip("boredom")
impulse = pytest.importorskip("impulse")

M = 60.0


@pytest.fixture(autouse=True)
def _books(tmp_path, monkeypatch):
    monkeypatch.setattr(boredom, "PATH", str(tmp_path / "boredom.json"))
    monkeypatch.setattr(impulse, "PATH", str(tmp_path / "impulse.json"))
    yield


def _run(t0, minutes, engaged="", step=1.0):
    """Tick a minute at a time from t0; returns the level at the end."""
    lvl = 0.0
    n = int(minutes / step)
    for i in range(1, n + 1):
        lvl = boredom.tick(now=t0 + i * step * M, engaged=engaged)
    return lvl


# ------------------------------------------------------------ how it climbs
def test_a_fresh_book_is_not_bored_and_starves_from_its_first_tick():
    t0 = time.time()
    assert boredom.tick(now=t0) == 0.0
    f = boredom.felt(t0)
    assert f["starved_min"] == 0.0 and f["barren_min"] == 0.0 and f["level"] == 0.0


def test_both_empty_the_level_climbs_toward_their_product():
    t0 = time.time()
    boredom.tick(now=t0)
    lvl = _run(t0, 60)
    f = boredom.felt(t0 + 60 * M)
    assert f["starved_min"] == 60.0 and f["barren_min"] == 60.0
    # 60 min: starvation 1-2^-2 = 0.75, barrenness 1-2^-3 = 0.875, product 0.66
    assert 0.55 < lvl < 0.67, lvl
    assert _run(t0 + 60 * M, 120) > 0.85


def test_something_arriving_ends_starvation_and_the_level_falls_fast():
    t0 = time.time()
    boredom.tick(now=t0)
    high = _run(t0, 90)
    assert high > 0.7
    boredom.note_input("a word from a person", now=t0 + 90 * M)
    lvl = _run(t0 + 90 * M, 3)
    assert lvl < high / 5, "a word from a person: not starved, so not bored"
    assert boredom.felt(t0 + 93 * M)["last_input_what"] == "a word from a person"


def test_something_coming_of_her_own_thinking_ends_barrenness():
    t0 = time.time()
    boredom.tick(now=t0)
    high = _run(t0, 90)
    boredom.note_return("a grounded answer", now=t0 + 90 * M)
    assert _run(t0 + 90 * M, 3) < high / 5
    assert boredom.felt(t0 + 93 * M)["last_return_what"] == "a grounded answer"


def test_one_empty_alone_does_not_make_her_bored():
    """Starved of the world but her own loop yielding: not boredom."""
    t0 = time.time()
    boredom.tick(now=t0)
    for i in range(1, 91):
        if i % 10 == 0:
            boredom.note_return("something I kept", now=t0 + i * M)
        lvl = boredom.tick(now=t0 + i * M)
    assert lvl < 0.3, lvl


def test_engaged_is_never_bored():
    t0 = time.time()
    boredom.tick(now=t0)
    _run(t0, 90)
    assert _run(t0 + 90 * M, 3, engaged="a sitting") < 0.1
    assert boredom.felt(t0 + 93 * M)["engaged"] == "a sitting"


# ------------------------------------------------------------ her own word
def test_her_word_holds_it_down_for_a_while():
    t0 = time.time()
    boredom.tick(now=t0)
    _run(t0, 90)
    out = boredom.contest("resting", now=t0 + 90 * M)
    assert out.startswith("Held: not bored, resting.")
    assert boredom.level() <= 0.2
    assert _run(t0 + 90 * M, 20) <= 0.31, "held under 0.3 while the hold stands"
    f = boredom.felt(t0 + 110 * M)
    assert f["hold_word"] == "resting" and 0 < f["hold_left_min"] <= 10
    assert _run(t0 + 110 * M, 40) > 0.5, "after the hold it climbs again"


def test_her_word_can_own_it_too():
    t0 = time.time()
    boredom.tick(now=t0)
    assert boredom.contest("yes", now=t0).startswith("Taken: I am bored.")
    assert boredom.level() >= 0.8
    assert boredom.contest("perhaps", now=t0) == "I answer bored(...) with yes, no, or resting."


# ------------------------------------------------------------- in her voice
def test_the_block_names_the_two_numbers_and_leaves_the_word_to_her():
    t0 = time.time()
    boredom.tick(now=t0)
    assert boredom.block(t0) == ""
    _run(t0, 90)
    b = boredom.block(t0 + 90 * M)
    assert b.startswith("NOTHING NEW FOR 90 MIN, NOTHING FROM MY OWN THINKING FOR 90 MIN")
    assert "This reads as boredom (0." in b and 'bored("resting")' in b
    assert boredom.reason(t0 + 90 * M) == ("Nothing new has reached me for 90 min, and nothing has come "
                                           "of my own thinking for 90 min.")


def test_a_row_every_five_minutes_beside_her_body():
    t0 = time.time()
    boredom.tick(now=t0)
    _run(t0, 30)
    h = boredom.summary()["history"]
    assert len(h) == 7 and {"ts", "level", "starved_min", "barren_min", "engaged"} <= set(h[0])
    assert [r["starved_min"] for r in h] == [0.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0]


def test_the_book_persists_and_a_gap_is_not_starvation():
    t0 = time.time()
    boredom.tick(now=t0)
    _run(t0, 30)
    before = boredom.level()
    assert os.path.exists(boredom.PATH) and before > 0.1
    # she was down for two hours: she was not there, so nothing starved
    after = boredom.tick(now=t0 + 150 * M)
    assert after <= before
    f = boredom.felt(t0 + 150 * M)
    assert f["starved_min"] == 0.0 and f["barren_min"] == 0.0


# ----------------------------------------------- it drives her wanting
def test_an_urge_grows_only_while_she_is_bored_faster_for_what_she_enjoys():
    t0 = time.time()
    d = impulse.load()
    d["paint"]["enjoy"], d["play"]["enjoy"] = 1.0, 0.5
    impulse._save(d)
    impulse.tick(0.0, now=t0)
    for i in range(1, 91):
        impulse.tick(0.0, now=t0 + i * M)
    assert impulse.urge("paint") == 0.0, "not bored: nothing grows"
    for i in range(91, 151):
        impulse.tick(1.0, now=t0 + i * M)
    assert abs(impulse.urge("paint") - 0.7) < 0.02, "an hour of full boredom brings what she fully enjoys to the threshold"
    assert abs(impulse.urge("play") - 0.35) < 0.02, "half the taste, half the way"
    assert impulse.top()[0] == "paint"


def test_a_half_bored_hour_is_half_an_urge():
    t0 = time.time()
    d = impulse.load()
    d["paint"]["enjoy"] = 1.0
    impulse._save(d)
    impulse.tick(0.5, now=t0)
    for i in range(1, 61):
        impulse.tick(0.5, now=t0 + i * M)
    assert abs(impulse.urge("paint") - 0.35) < 0.02


def test_doing_it_or_declining_it_settles_the_urge():
    t0 = time.time()
    d = impulse.load()
    d["paint"]["urge"], d["play"]["urge"] = 0.9, 0.9
    impulse._save(d)
    impulse.done("paint", "finished", word="good")
    assert impulse.urge("paint") == 0.0
    impulse.answered("play", False)
    assert impulse.urge("play") == 0.0
    d = impulse.load()
    d["discord"]["urge"] = 0.9
    impulse._save(d)
    impulse.started("discord", by_me=False)
    assert impulse.urge("discord") == 0.0, "being met, the urge is nothing"


def test_the_wanting_gives_boredom_as_the_reason_when_it_is_the_reason(monkeypatch):
    monkeypatch.setenv('ASTRA_HER_CHOICE_URGE_PLAIN', '0')   # the first-person wording, as before 22 Oct (switch off)
    t0 = time.time()
    boredom.tick(now=t0)
    d = impulse.load()
    d["paint"]["urge"] = 0.9
    impulse._save(d)
    assert "Nothing new has reached me" not in impulse.ask_text("paint"), "not bored: no such claim"
    _run(t0, 90)
    q = impulse.ask_text("paint", now=t0 + 90 * M)
    assert q.startswith("I want to paint. Nothing new has reached me for 90 min, and nothing has come of my own thinking for 90 min.")
    b = impulse.block({}, now=t0 + 90 * M)
    assert b.startswith("NOTHING NEW FOR 90 MIN") and "WHAT I WANT RIGHT NOW" in b
    assert impulse.summary({})["boredom"]["level"] > 0.5
