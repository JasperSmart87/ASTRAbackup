"""ASTRA_STROKE_REFUSAL_COUNTS (Wren, 27 Oct 2026; staged): bezier odd counts, short arcs and rgb()/rgba() colours
are refused with her numbers, how they were read and what the shape takes. Off: today's text, byte for byte.

The strokes are her refused calls of 27 Oct 2026 (logs/astra.log, GMT). OLD is the first line she got (the text
before the forms list), as the live tree gives it today with the live paint switches.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
brush = pytest.importorskip("astra_tools.brush")
brush_plus = pytest.importorskip("brush_plus")

LIVE = {"ASTRA_PAINT_STROKES_PLUS": "1", "ASTRA_WASH_FORMS": "1", "ASTRA_WASH_HER_CALL": "1",
        "ASTRA_BRUSH_HER_VALUES": "1", "ASTRA_BRUSH_ALL_POINTS": "1"}
NOTHING = "Nothing was painted; no number was dropped or moved."

# (time, call as she sent it, first part of the refusal she got)
HERS = [
    ("15:26:13", "bezier 300 100,50 400,100 450,50 #ffd700 3",
     "bezier got an odd count of coordinates (7): every point is an x and a y"),
    ("14:35:58", "bezier 300 200,180 260,160 280,140 #ff6b6b",
     "bezier got an odd count of coordinates (7): every point is an x and a y"),
    ("12:36:11", "arc 100 160 75 4 #b2bec3", "arc needs cx cy r start_angle end_angle, e.g. arc 64 64 30 0 180 {c} 3"),
    ("11:50:56", "arc 390 100 5 DarkSlateGrey 3 180 270",
     "arc needs cx cy r start_angle end_angle, e.g. arc 64 64 30 0 180 {c} 3"),
    ("14:46:40", "arc 450,200 30 180 #FF8C00 3", "arc needs cx cy r start_angle end_angle, e.g. arc 64 64 30 0 180 {c} 3"),
    ("15:27:32", "arc 400 420 60 300 #f0e68c 2", "arc needs cx cy r start_angle end_angle, e.g. arc 64 64 30 0 180 {c} 3"),
    ("11:53:56", "curve 200 400 180 500 200 600 rgba(93,162,214) 2",
     "There is no colour called 'rgba(93,162,214)': a colour is any CSS colour name or a #rrggbb value, and this is "
     "neither, so it was not painted. `colours` lists the 148 CSS names."),
    ("14:03:23", "curve 70 90 150 180 230 90 rgba(135,206,235,0.2)",
     "There is no colour called 'rgba(135,206,235,0.2)': a colour is any CSS colour name or a #rrggbb value, and this "
     "is neither, so it was not painted. `colours` lists the 148 CSS names."),
    ("13:50:23", "arc 120 400 240 300 300 rgba(51,204,191) 5",
     "There is no colour called 'rgba(51': a colour is any CSS colour name or a #rrggbb value, and this is neither, "
     "so it was not painted. `colours` lists the 148 CSS names."),
]


@pytest.fixture(params=["neutral", "original"])
def easel(request, tmp_path, monkeypatch):
    for k, v in LIVE.items():
        monkeypatch.setenv(k, v)
    if request.param == "original":   # the real-colour FORMS list (neutral examples are always on live since 22 Oct)
        monkeypatch.setattr(brush, "_neutral_on", lambda: False)
        monkeypatch.setattr(brush_plus, "neutral_on", lambda: False)
    monkeypatch.delenv("ASTRA_STROKE_REFUSAL_COUNTS", raising=False)
    d = tmp_path / "brush"
    d.mkdir()
    monkeypatch.setattr(brush, "_DIR", str(d))
    monkeypatch.setattr(brush, "_STATE", str(d / "canvas.json"))
    monkeypatch.setattr(brush, "_PNG", str(d / "canvas.png"))
    monkeypatch.setattr(brush, "_look", lambda *a, **k: "")
    try:
        import brush_predictor
        monkeypatch.setattr(brush_predictor, "log_refusal", lambda *a, **k: None)
    except Exception:
        pass
    brush.cmd_open(["512", "512", "test"])
    return "<colour>" if request.param == "neutral" else "steelblue"


def say(call):
    out = brush.cmd_stroke(call.split())
    assert out.startswith("That stroke did not parse: "), out[:300]
    head, _, forms = out[len("That stroke did not parse: "):].partition("\n\n")
    assert brush._load()["strokes"] == []
    return head, forms


@pytest.mark.parametrize("value", [None, "0", "", "true", "on", "yes", " 1x", "2"])
@pytest.mark.parametrize("when,call,old", HERS)
def test_off_is_todays_text(easel, monkeypatch, value, when, call, old):
    if value is not None:
        monkeypatch.setenv("ASTRA_STROKE_REFUSAL_COUNTS", value)
    head, _ = say(call)
    assert head == old.format(c=easel)


@pytest.mark.parametrize("when,call,old", HERS)
def test_forms_list_after_the_refusal_is_unchanged(easel, monkeypatch, when, call, old):
    _, before = say(call)
    monkeypatch.setenv("ASTRA_STROKE_REFUSAL_COUNTS", "1")
    head, after = say(call)
    assert after == before and after.startswith("STROKES I CAN USE")
    assert head != old.format(c=easel)


def test_on_bezier_1526(easel, monkeypatch):
    monkeypatch.setenv("ASTRA_STROKE_REFUSAL_COUNTS", "1")
    head, _ = say("bezier 300 100,50 400,100 450,50 #ffd700 3")
    assert head.startswith("bezier got 7 numbers before the colour (300 100 50 400 100 450 50). Points are read as x y "
                           "pairs from the first number, so these are 3 points (300,100 50,400 100,450) and the last "
                           "number, 50, is left without a pair.")
    assert "4 numbers (two points, drawn straight), 6 (start, one control point, end: a quadratic curve), 8 (start, " \
           "two control points, end: a cubic curve)" in head
    assert head.endswith(NOTHING)


def test_on_bezier_1435(easel, monkeypatch):
    monkeypatch.setenv("ASTRA_STROKE_REFUSAL_COUNTS", "1")
    head, _ = say("bezier 300 200,180 260,160 280,140 #ff6b6b")
    assert "(300 200 180 260 160 280 140)" in head and "the last number, 140, is left without a pair" in head
    assert head.endswith(NOTHING)


@pytest.mark.parametrize("call,count,read,missing,after", [
    ("arc 100 160 75 4 #b2bec3", 4, "cx 100, cy 160, r 75, start 4", "end is missing", None),
    ("arc 390 100 5 DarkSlateGrey 3 180 270", 3, "cx 390, cy 100, r 5", "start and end are missing", "(3 180 270)"),
    ("arc 450,200 30 180 #FF8C00 3", 4, "cx 450, cy 200, r 30, start 180", "end is missing", "(3)"),
    ("arc 400 420 60 300 #f0e68c 2", 4, "cx 400, cy 420, r 60, start 300", "end is missing", "(2)"),
])
def test_on_arc_names_the_fields(easel, monkeypatch, call, count, read, missing, after):
    monkeypatch.setenv("ASTRA_STROKE_REFUSAL_COUNTS", "1")
    head, _ = say(call)
    assert head.startswith("arc got {} numbers before the colour".format(count))
    assert "read in order as {}; {}.".format(read, missing) in head
    assert "cx cy r start end" in head
    if after:
        assert "after the colour {} ".format(after) in head and "the first number is read as the width" in head
    else:
        assert "after the colour (" not in head
    assert head.endswith(NOTHING)


@pytest.mark.parametrize("call,whole,hexv,extra", [
    ("curve 200 400 180 500 200 600 rgba(93,162,214) 2", "rgba(93,162,214)", "#5da2d6", "It has three values"),
    ("curve 70 90 150 180 230 90 rgba(135,206,235,0.2)", "rgba(135,206,235,0.2)", "#87ceeb", "Its fourth value, 0.2,"),
    ("curve 50 80 200 30 450 100 rgba(20,90,255,0.8) 6", "rgba(20,90,255,0.8)", "#145aff", "Its fourth value, 0.8,"),
    ("arc 120 400 240 300 300 rgba(51,204,191) 5", "rgba(51,204,191)", "#33ccbf", "cut at its commas"),
    ("curve 100 40 130 20 120 60 rgba(255,215,0) 2", "rgba(255,215,0)", "#ffd700", "It has three values"),
])
def test_on_rgba_named_whole_with_the_forms(easel, monkeypatch, call, whole, hexv, extra):
    monkeypatch.setenv("ASTRA_STROKE_REFUSAL_COUNTS", "1")
    head, _ = say(call)
    assert head.startswith("{!r} was not read as a colour".format(whole))
    assert "CSS colour name (`colours` lists the 148) or #rrggbb" in head
    assert "is {}.".format(hexv) in head and extra in head
    assert head.endswith("Nothing was painted.")


def test_on_other_unknown_colours_keep_todays_text(easel, monkeypatch):
    head0, _ = say("curve 10 20 30 40 50 60 charcoal 2")
    monkeypatch.setenv("ASTRA_STROKE_REFUSAL_COUNTS", "1")
    head1, _ = say("curve 10 20 30 40 50 60 charcoal 2")
    assert head1 == head0


def test_on_curve_and_line_odd_counts_through_brush_plus(monkeypatch):
    monkeypatch.setenv("ASTRA_STROKE_REFUSAL_COUNTS", "1")
    for shape, takes in (("curve", "8, 10, 12 ... (a smooth curve through every point)"),
                         ("line", "6, 8, 10 ... (a path of straight pieces through every point)")):
        with pytest.raises(brush_plus.Refusal) as e:
            brush_plus.parse([shape, "1", "2", "3", "4", "5", "teal"], 512, 512)
        assert "the last number, 5, is left without a pair" in str(e.value) and takes in str(e.value)


def test_on_strokes_that_paint_still_paint(easel, monkeypatch):
    monkeypatch.setenv("ASTRA_STROKE_REFUSAL_COUNTS", "1")
    for call in ("bezier 10 90 40 10 120 10 150 90 teal 2", "arc 64 64 30 0 180 teal 3",
                 "curve 20 80 100 10 180 80 teal 3", "line 10 20 200 40 #5da2d6 4"):
        brush.cmd_stroke(call.split())
    assert len(brush._load()["strokes"]) == 4


def test_no_her_voice_no_wants():
    import re
    import inspect
    src = inspect.getsource(brush_plus._odd_count_text) + inspect.getsource(brush_plus._arc_short_text) + \
        inspect.getsource(brush._rgb_refusal)
    for w in ("I want", "I meant", "I should", "you should", "try ", "please", "feel"):
        assert w not in src, w
    assert not re.search(r"\bI\b", src.replace("I meant", ""))


def test_the_two_forms_variants_differ_after_the_refusal(monkeypatch):
    neutral = brush._plus_forms()
    monkeypatch.setattr(brush, "_neutral_on", lambda: False)
    monkeypatch.setattr(brush_plus, "neutral_on", lambda: False)
    assert brush._plus_forms() != neutral and "steelblue" in brush._plus_forms() and "steelblue" not in neutral
