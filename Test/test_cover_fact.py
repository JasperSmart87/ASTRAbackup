"""ASTRA_COVER_FACT (27 Oct 2026; staged): after a stroke that visibly changed at least half the canvas, its
result names the share it changed and how many earlier strokes are now wholly under it. Only "1" turns it on;
otherwise the result is today's, byte for byte. Nothing is refused, delayed or undone by it."""
from __future__ import annotations

import os
import shlex
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
brush = pytest.importorskip("astra_tools.brush")
cover_fact = pytest.importorskip("cover_fact")
Image = pytest.importorskip("PIL.Image")
np = pytest.importorskip("numpy")

LIVE = {"ASTRA_PAINT_STROKES_PLUS": "1", "ASTRA_WASH_FORMS": "1", "ASTRA_WASH_HER_CALL": "1",
        "ASTRA_BRUSH_HER_VALUES": "1", "ASTRA_BRUSH_ALL_POINTS": "1"}

CALLS = ["dot 64 64 5 red", "line 10 20 200 40 blue 4", "circle 100 100 40 orange 3", "poly 10,10 90,20 50,80 teal",
         "rect 0 0 300 512 black", "wash gold 200", "ellipse 256 256 250 250 pink", "fill 5 5 yellow",
         "text 40 60 24 black \"hi\"", "wash #0d47a1 255", "gradient 0 0 512 512 navy white", "dot 10 10 3 red",
         "nonsense 1 2 3"]


def _easel(tmp_path, monkeypatch, switch, live=True):
    for k in list(os.environ):
        if k.startswith("ASTRA_"):
            monkeypatch.delenv(k, raising=False)
    if live:
        for k, v in LIVE.items():
            monkeypatch.setenv(k, v)
    if switch is not None:
        monkeypatch.setenv("ASTRA_COVER_FACT", switch)
    d = tmp_path / ("brush_%s_%s" % (switch, live))
    d.mkdir()
    for name, val in (("_DIR", str(d)), ("_STATE", str(d / "canvas.json")), ("_PNG", str(d / "canvas.png")),
                      ("_SAVED", str(d / "paintings")), ("_RENDER_CACHE", str(d / "render_cache.png")),
                      ("_RENDER_CHECKPOINT", str(d / "render_cache_100.png"))):
        monkeypatch.setattr(brush, name, val)
    monkeypatch.setattr(brush, "_look", lambda *a, **k: "")
    try:
        import brush_predictor as bp
        for name, val in (("_DIR", str(d)), ("_MODEL", str(d / "p.joblib")), ("_LOCK", str(d / "p.lock")),
                          ("_LOG", str(d / "sensorimotor.jsonl"))):
            monkeypatch.setattr(bp, name, val)
    except Exception:
        pass
    try:
        import canvas_state as cs
        monkeypatch.setattr(cs, "_DIR", str(d))
        monkeypatch.setattr(cs, "_STATE", str(d / "canvas_state.json"))
    except Exception:
        pass
    return d


def _run(tmp_path, monkeypatch, switch, live=True):
    d = _easel(tmp_path, monkeypatch, switch, live)
    brush.cmd_open(["512", "512", "t"])
    outs = [brush.cmd_stroke(shlex.split(c)) for c in CALLS]
    return outs, (d / "canvas.png").read_bytes()


@pytest.mark.parametrize("live", [True, False])
@pytest.mark.parametrize("switch", [None, "0", "on", "true", " 1", "yes"])
def test_off_is_todays_text(tmp_path, monkeypatch, switch, live):
    (tmp_path / "ref").mkdir()
    ref, ref_png = _run(tmp_path / "ref", monkeypatch, None, live)
    got, png = _run(tmp_path, monkeypatch, switch, live)
    assert got == ref
    assert png == ref_png
    assert not any("of the canvas" in o for o in got)


def test_on_adds_only_the_fact(tmp_path, monkeypatch):
    (tmp_path / "off").mkdir()
    off, off_png = _run(tmp_path / "off", monkeypatch, None)
    on, on_png = _run(tmp_path, monkeypatch, "1")
    assert on_png == off_png
    added = []
    for a, b in zip(off, on):
        if a == b:
            continue
        first_a, rest_a = a.split("\n", 1) if "\n" in a else (a, "")
        first_b, rest_b = b.split("\n", 1) if "\n" in b else (b, "")
        assert rest_a == rest_b
        assert first_b.startswith(first_a + " This ")
        added.append(first_b[len(first_a) + 1:])
    assert "This wash changed 100% of the canvas; 9 earlier strokes are now hidden under it." in added
    for t in added:
        assert t.startswith("This ") and " changed " in t and "% of the canvas" in t and t.endswith(".")
        for word in ("consider", "should", "maybe", "warning", "undo", "I ", "my ", "you"):
            assert word not in t


def test_small_stroke_gets_nothing(tmp_path, monkeypatch):
    _easel(tmp_path, monkeypatch, "1")
    brush.cmd_open(["512", "512", "t"])
    out = brush.cmd_stroke(["rect", "0", "0", "200", "200", "black"])
    assert "of the canvas" not in out


def test_undo_and_strokes_untouched(tmp_path, monkeypatch):
    _easel(tmp_path, monkeypatch, "1")
    brush.cmd_open(["512", "512", "t"])
    brush.cmd_stroke(["dot", "64", "64", "5", "red"])
    out = brush.cmd_stroke(["wash", "#0d47a1", "255"])
    assert "1 earlier stroke is now hidden under it." in out
    st = brush._load()
    assert len(st["strokes"]) == 2 and st["strokes"][1]["shape"] == "wash"
    assert all("cover" not in str(k) for s in st["strokes"] for k in s)
    brush.cmd_undo([])
    assert len(brush._load()["strokes"]) == 1


def _draw(w, h):
    return lambda im, s: brush._draw_stroke(im, s, w, h)


def _hidden_is_sound(strokes, w=128, h=128):
    """Removing every stroke counted as hidden leaves each canvas exactly as it was."""
    draw = _draw(w, h)
    img = Image.new("RGB", (w, h), "white")
    for i, s in enumerate(strokes):
        after = draw(img, s)
        share, idx = cover_fact.hidden_strokes(img, after, s, strokes[:i], w, h, draw)
        if idx:
            c = Image.new("RGB", (w, h), "white")
            for j, t in enumerate(strokes[:i + 1]):
                if j not in set(idx):
                    c = draw(c, t)
            assert np.array_equal(np.asarray(c), np.asarray(after)), (i, s)
        img = after


def test_counts_are_never_too_many():
    S = [{"shape": "dot", "args": [20, 20, 6], "colour": "red", "alpha": 255},
         {"shape": "rect", "args": [100, 100, 127, 127], "colour": "blue", "alpha": 255},
         {"shape": "line", "args": [0, 0, 127, 127], "colour": "green", "alpha": 255, "width": 3},
         {"shape": "rect", "args": [0, 0, 90, 127], "colour": "black", "alpha": 255},     # hides the dot, not the rest
         {"shape": "wash", "args": [], "colour": "gold", "alpha": 120},                    # changes all, hides none
         {"shape": "rect", "args": [0, 0, 127, 127], "colour": "white", "alpha": 255},    # hides all five
         {"shape": "circle", "args": [64, 64, 20], "colour": "red", "alpha": 255},
         {"shape": "wash", "args": [], "colour": "navy", "alpha": 255}]
    _hidden_is_sound(S)
    draw = _draw(128, 128)
    img = Image.new("RGB", (128, 128), "white")
    facts = []
    for i, s in enumerate(S):
        after = draw(img, s)
        facts.append(cover_fact.for_stroke(img, after, s, S[:i], 128, 128, draw))
        img = after
    assert facts[3] == "This rect changed 71% of the canvas; 1 earlier stroke is now hidden under it."
    assert facts[4] == "This wash changed 100% of the canvas."
    assert facts[5] == "This rect changed 100% of the canvas; 5 earlier strokes are now hidden under it."
    assert facts[7] == "This wash changed 100% of the canvas; 7 earlier strokes are now hidden under it."


def test_fact_text():
    assert cover_fact.fact("wash", 0.49, 10) == ""
    assert cover_fact.fact("wash", 1.0, 3869) == "This wash changed 100% of the canvas; 3,869 earlier strokes are now hidden under it."
    assert cover_fact.fact("fill", 0.999, 1) == "This fill changed 99% of the canvas; 1 earlier stroke is now hidden under it."
    assert cover_fact.fact("rect", 0.5, 0) == "This rect changed 50% of the canvas."


def test_never_raises():
    assert cover_fact.for_stroke(None, None, {}, [], 10, 10, None) == ""
    im = Image.new("RGB", (10, 10), "white")
    assert cover_fact.for_stroke(im, Image.new("RGB", (10, 10), "black"), {"shape": "x"}, [], 10, 10, None) == ""
