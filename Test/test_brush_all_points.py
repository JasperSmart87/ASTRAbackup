"""ASTRA_BRUSH_ALL_POINTS (Wren, 25 Oct 2026): every point she gives is drawn; no coordinate becomes a width.

Before (switch 0, as live): an old-shape stroke with more numbers than the form takes kept the first k, a number
sat in the colour's place, the colour was found further on, and the number after the first k+1 became the width.
19:54:57 GMT `curve 90,300 150,250 200,180 220,120 #d8bfd8 <10>` drew 3 points at width 120; 220 and her 10 were lost.
Strokes below are hers, from astra_workspace/brush/sensorimotor.jsonl, the turn journal and logs/astra.log (GMT).
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
brush = pytest.importorskip("astra_tools.brush")
pytest.importorskip("brush_plus")

LIVE = {"ASTRA_PAINT_STROKES_PLUS": "1", "ASTRA_WASH_FORMS": "1", "ASTRA_WASH_HER_CALL": "1",
        "ASTRA_BRUSH_HER_VALUES": "1"}

# (when, stroke as she sent it, the points, colour, width) -- each drawn through every point with the switch on
ALL = [
    ("10-25 19:54", "curve 90,300 150,250 200,180 220,120 #d8bfd8 <10>",
     [[90, 300], [150, 250], [200, 180], [220, 120]], "#d8bfd8", 10),
    ("10-18 14:54", "curve 50,10 200,40 200,60 350,10 blue 1", [[50, 10], [200, 40], [200, 60], [350, 10]], "blue", 1),
    ("10-18 15:57", "curve 230, 145 240, 135 250, 145 260, 145 #000000",
     [[230, 145], [240, 135], [250, 145], [260, 145]], "#000000", 3),
    ("10-18 02:35", "line 100,50 300,50 300,250 black 1", [[100, 50], [300, 50], [300, 250]], "black", 1),
    # 1.5 is drawn at 2: brush_plus rounds widths to whole pixels (as before, unchanged here)
    ("10-24 09:14", "line 170,25 240,90 190,130 #ffffff <width> 1.5", [[170, 25], [240, 90], [190, 130]], "#ffffff", 2),
    ("10-18 13:26", "curve 0 85 50 75 100 90 140 65 #indigo 3", [[0, 85], [50, 75], [100, 90], [140, 65]], "indigo", 3),
    ("10-18 01:57", "curve 320 80 350 40 370 60 390 40 colour #ffa500 [width=2]",
     [[320, 80], [350, 40], [370, 60], [390, 40]], "#ffa500", 2),
    ("10-18 15:14", "curve 185 37 190 30 195 40 200 37 205 40 #000000",
     [[185, 37], [190, 30], [195, 40], [200, 37], [205, 40]], "#000000", 3),
]


@pytest.fixture(autouse=True)
def easel(tmp_path, monkeypatch):
    for k, v in LIVE.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("ASTRA_BRUSH_ALL_POINTS", raising=False)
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
    brush.cmd_open(["800", "600", "test"])
    return d


def on(monkeypatch):
    monkeypatch.setenv("ASTRA_BRUSH_ALL_POINTS", "1")


def strokes():
    return brush._load()["strokes"]


def points(s):
    return [p for op in s.get("ops", []) for p in (op.get("points") or [])]


def test_off_the_1954_curve_is_misread_as_live():
    out = brush.cmd_stroke("curve 90,300 150,250 200,180 220,120 #d8bfd8 <10>".split())
    s = strokes()[0]
    assert s["args"] == [90, 300, 150, 250, 200, 180] and s["width"] == 120, out[:300]


@pytest.mark.parametrize("at,sent,pts,col,width", ALL)
def test_on_every_point_is_drawn_and_her_width_kept(monkeypatch, at, sent, pts, col, width):
    on(monkeypatch)
    out = brush.cmd_stroke(sent.split())
    assert len(strokes()) == 1, out[:400]
    s = strokes()[0]
    assert s.get("plus") and points(s) == pts, (s, out[:300])
    assert s["colour"] == col and s["width"] == width
    assert "drawn through all {} points".format(len(pts)) in out      # she is told how it was read
    assert not any(p in str(s.get("width")) for p in ("120", "130", "250", "145"))


def test_on_old_form_strokes_are_unchanged(monkeypatch):
    for sent in ("curve 10 10 50 50 90 10 red 4", "line 10 10 50 50 red", "rect 10 10 50 50 red 2",
                 "circle 40 40 10 red", "dot 5 5 3 red", "curve 10,10 50,50 90,10 red"):
        monkeypatch.delenv("ASTRA_BRUSH_ALL_POINTS", raising=False)
        brush.cmd_open(["800", "600", "a"]) if not brush._load().get("open") else None
        n = len(strokes())
        brush.cmd_stroke(sent.split())
        off = strokes()[n]
        on(monkeypatch)
        out = brush.cmd_stroke(sent.split())
        assert strokes()[n + 1] == off, (sent, out[:200])


def test_on_lone_number_after_pairs_is_the_width_and_she_is_told(monkeypatch):
    # 10-25 11:24 'line 20,300 200,100 10 #000000 <width>', written without the bare <width>
    on(monkeypatch)
    out = brush.cmd_stroke("line 20,300 200,100 10 #000000".split())
    s = strokes()[0]
    assert s["args"] == [20, 300, 200, 100] and s["width"] == 10 and not s.get("plus")
    assert "the last number, 10, as the width" in out


def test_on_lone_number_with_a_width_after_the_colour_is_not_guessed(monkeypatch):
    # 10-25 11:27: nine numbers, then a colour, then 5
    on(monkeypatch)
    out = brush.cmd_stroke("curve 150 300 160 400 200 370 230 400 300 #7bc8c8 5".split())
    assert out.startswith("That stroke did not parse:") and strokes() == []
    assert "150 300 160 400 200 370 230 400 300" in out and "no number was dropped" in out


def test_on_circle_extra_number_is_named_not_dropped(monkeypatch):
    on(monkeypatch)
    out = brush.cmd_stroke("circle 400 300 50 2 #ffffff".split())
    s = strokes()[0]
    assert s["args"] == [400, 300, 50] and s["width"] == 2
    assert "was read as the outline width" in out


def test_on_dot_extra_number_is_told_not_dropped(monkeypatch):
    on(monkeypatch)
    out = brush.cmd_stroke("dot 10 10 5 2 red".split())
    assert out.startswith("That stroke did not parse:") and strokes() == []
    assert "dot got 4 numbers before the colour (10 10 5 2)" in out


def test_on_rect_with_four_corners_keeps_all_four(monkeypatch):
    # 10-17 04:33
    on(monkeypatch)
    out = brush.cmd_stroke("rect 400,100 480,150 460,200 420,150 #saddlebrown 2".split())
    assert len(strokes()) == 1, out[:300]
    assert points(strokes()[0]) == [[400, 100], [480, 150], [460, 200], [420, 150]]


def test_on_plus_off_says_exactly_what_it_got(monkeypatch):
    on(monkeypatch)
    monkeypatch.setenv("ASTRA_PAINT_STROKES_PLUS", "0")
    out = brush.cmd_stroke("curve 90,300 150,250 200,180 220,120 #d8bfd8 10".split())
    assert out.startswith("That stroke did not parse:") and strokes() == []
    assert "curve got 4 points (90,300 150,250 200,180 220,120)" in out and "no point was dropped" in out


def test_on_no_colour_is_still_refused(monkeypatch):
    # 09-04 09:18
    on(monkeypatch)
    out = brush.cmd_stroke("line 320 360 350 320 -80 50".split())
    assert out.startswith("That stroke did not parse:") and strokes() == []
    assert "colour" in out
