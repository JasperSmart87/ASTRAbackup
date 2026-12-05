"""ASTRA_BRUSH_HER_VALUES (Wren, 25 Oct 2026): a value she wrote in form brackets is the value.

All 21 strokes below were refused live on 25 Oct 2026 (GMT, logs/astra.log '[BRUSH] refused'). Her sitting menu showed
`stroke line <x1> <y1> <x2> <y2> <colour> [<width>]` every round; the refusal showed `wash <colour> <alpha 0-255>`.
"""
from __future__ import annotations

import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
brush = pytest.importorskip("astra_tools.brush")
brush_plus = pytest.importorskip("brush_plus")

# (time, stroke as she sent it, what it reads as with the switch on; None = still refused)
REAL = [
    ("06:19:58", "line 180 450 300 350 #696969 <width> 2", "line 180 450 300 350 #696969 2"),
    ("06:20:00", "line 120 400 80 350 #696969 <width> 2", "line 120 400 80 350 #696969 2"),
    ("06:20:02", "line 340 350 380 400 #696969 <width> 2", "line 340 350 380 400 #696969 2"),
    ("06:35:23", "line 80 80 50 40 #ffffff <width> 1.5", "line 80 80 50 40 #ffffff 1.5"),
    ("06:36:32", "spray 290,330 300,370 310,340 330,360 #e8d5a3 <width> 2",
     "spray 290,330 300,370 310,340 330,360 #e8d5a3 2"),
    ("11:21:58", "line 20 20 490 20 #6b6b6b <width> 1", "line 20 20 490 20 #6b6b6b 1"),
    ("11:21:58", "line 20 20 20 490 #6b6b6b <width> 1", "line 20 20 20 490 #6b6b6b 1"),
    ("11:22:51", "rect 300,250 470,380 #ffffff <0.2>", "rect 300,250 470,380 #ffffff 0.2"),
    ("11:22:59", "poly 390,40 420,60 410,80 380,70 #b39ddb <0.3>", "poly 390,40 420,60 410,80 380,70 #b39ddb 0.3"),
    ("11:23:24", "line 200,90 400,90 #d8bfd8 <1>", "line 200,90 400,90 #d8bfd8 1"),
    ("11:24:53", "line 20,300 200,100 10 #000000 <width>", None),
    ("11:24:59", "line 350,20 350,300 #d8bfd8 <width>", None),
    ("11:25:05", "curve 200,300 230,270 280,250 340,270 #96ceb4 <width>", None),
    ("19:45:53", "line 40,200 60,220 #ffffff <width> <!-- faint vertical ghost", None),
    ("19:45:57", "curve 40,170 60,150 80,200 100,190 120,160 #b3a28e <width>", None),
    ("19:47:41", "line 350,200 400,150 #b0bec5 <width> 2", "line 350,200 400,150 #b0bec5 2"),
    ("19:47:45", "line 260,100 320,120 #e81d23 <width> 3", "line 260,100 320,120 #e81d23 3"),
    ("19:49:51", "line 220 80 270 120 #d83b3b <width> 3", "line 220 80 270 120 #d83b3b 3"),
    ("19:54:54", "arc 70 200 180 300 45 #b3d9ff <2>", "arc 70 200 180 300 45 #b3d9ff 2"),
    ("19:54:57", "curve 90,300 150,250 200,180 220,120 #d8bfd8 <10>", "curve 90,300 150,250 200,180 220,120 #d8bfd8 10"),
    ("19:55:05", "line 250,450 370,390 #4682b4 <3>", "line 250,450 370,390 #4682b4 3"),
]
LIVE_SWITCHES = {"ASTRA_PAINT_STROKES_PLUS": "1", "ASTRA_WASH_FORMS": "1", "ASTRA_WASH_HER_CALL": "1"}


@pytest.fixture(autouse=True)
def easel(tmp_path, monkeypatch):
    for k, v in LIVE_SWITCHES.items():
        monkeypatch.setenv(k, v)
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
    return d


def on(monkeypatch):
    monkeypatch.setenv("ASTRA_BRUSH_HER_VALUES", "1")


def strokes():
    return len(brush._load()["strokes"])


@pytest.mark.parametrize("at,sent,reads", REAL)
def test_off_her_real_strokes_are_refused_as_live(monkeypatch, at, sent, reads):
    monkeypatch.delenv("ASTRA_BRUSH_HER_VALUES", raising=False)
    out = brush.cmd_stroke(sent.split())
    assert out.startswith("That stroke did not parse:") and "placeholder" in out
    assert strokes() == 0


@pytest.mark.parametrize("at,sent,reads", [r for r in REAL if r[2]])
def test_on_her_real_strokes_paint_what_she_wrote(monkeypatch, at, sent, reads):
    on(monkeypatch)
    out = brush.cmd_stroke(sent.split())
    assert strokes() == 1, out[:400]
    assert "did not parse" not in out
    assert "was read as" in out                     # the reading is named in her result
    # identical to the stroke written without brackets
    got = brush._load()["strokes"][0]
    brush.cmd_undo([]) if hasattr(brush, "cmd_undo") else None
    brush.cmd_open(["512", "512", "test2"])
    brush.cmd_stroke(reads.split())
    want = brush._load()["strokes"][0]
    assert got == want


@pytest.mark.parametrize("at,sent,reads", [r for r in REAL if not r[2] and r[1].endswith("<width>")])
def test_on_bare_width_still_refused_and_shows_her_stroke_without_it(monkeypatch, at, sent, reads):
    on(monkeypatch)
    out = brush.cmd_stroke(sent.split())
    assert out.startswith("That stroke did not parse:") and strokes() == 0
    plain = " ".join(t for t in sent.split() if t != "<width>")
    assert "EXECUTE_TOOL: brush.py | stroke " + plain in out
    assert brush.cmd_stroke(plain.split()) and strokes() == 1     # and that line paints


@pytest.mark.parametrize("tok", ["<x1>", "<colour>", "<width>", "<shape>", "<outline width>", "<words>"])
def test_words_in_brackets_are_left_alone(tok):
    args = ["line", "10", "10", "50", "50", "red", tok]
    assert brush.her_values(args) == (args, [])


def test_label_before_a_non_number_is_left_alone():
    args = ["line", "10", "10", "50", "50", "<width>", "red"]
    assert brush.her_values(args) == (args, [])


def test_bracketed_colour_is_read():
    out, facts = brush.her_values(["dot", "10", "10", "5", "<teal>"])
    assert out == ["dot", "10", "10", "5", "teal"] and facts


def test_quoted_text_is_hers():
    args = ["text", "40", "60", "24", "navy", '"<2>', 'apples>"']
    assert brush.her_values(args) == (args, [])


def test_menu_off_is_unchanged(monkeypatch):
    monkeypatch.delenv("ASTRA_BRUSH_HER_VALUES", raising=False)
    m = brush._menu(brush._load())
    assert "stroke line   <x1> <y1> <x2> <y2> <colour> [<width>]" in m


def test_menu_on_has_numbers_and_only_colour_left_open(monkeypatch):
    on(monkeypatch)
    m = brush._menu(brush._load())
    left = set(re.findall(r"<[^<>]+>", m))
    assert left <= {"<colour>", "<...>"}, left
    assert "[<" not in m and "[0-1]" not in m


def test_every_menu_example_paints_with_a_colour_put_in(monkeypatch):
    on(monkeypatch)
    m = brush._menu(brush._load())
    lines = [l.split("|", 1)[1].split("(")[0].strip() for l in m.splitlines() if "brush.py | stroke " in l]
    lines = [l for l in lines if "/" not in l]
    assert len(lines) == 7, lines
    for i, l in enumerate(lines):
        before = strokes()
        out = brush.cmd_stroke(l.replace("<colour>", "#4682b4").split()[1:])
        assert strokes() == before + 1, (l, out[:300])


def test_menu_names_no_colour(monkeypatch):
    on(monkeypatch)
    m = brush._menu(brush._load()).split("COLOURS:")[0]
    for name in ("navy", "crimson", "teal", "gold", "plum", "green", "blue", "steelblue"):
        assert not re.search(r"\b%s\b" % name, m), name


def test_plus_forms_on_have_no_number_placeholders(monkeypatch):
    on(monkeypatch)
    f = brush._plus_forms()
    assert "<alpha" not in f and "<one of these>" not in f
    assert "stroke wash <colour> 60" in f


def test_plus_forms_off_unchanged(monkeypatch):
    monkeypatch.delenv("ASTRA_BRUSH_HER_VALUES", raising=False)
    assert "<alpha 0-255>" in brush._plus_forms()


def test_on_width_before_her_note_still_refused_honestly(monkeypatch):
    # 19:45:53: '<width>' then her note '<!-- faint vertical ghost'; no value of hers to read, nothing guessed.
    on(monkeypatch)
    out = brush.cmd_stroke("line 40,200 60,220 #ffffff <width> <!-- faint vertical ghost".split())
    assert out.startswith("That stroke did not parse:") and strokes() == 0
    assert "without it runs" not in out
