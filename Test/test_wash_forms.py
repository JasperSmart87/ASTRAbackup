"""ASTRA_WASH_FORMS (Wren, 25 Oct 2026): her own wash commands from 25 Oct run as she wrote them.

Live 25 Oct: `wash lightblue 170` (sent without `stroke`, as the PLUS help listed it), `lightblue!50`,
`#b0c4de!20`, `#A8E6CF!30`, `#D8E2F3!40` (xcolor tints) and `paleblue` were all refused.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
brush = pytest.importorskip("astra_tools.brush")
brush_plus = pytest.importorskip("brush_plus")


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("ASTRA_WASH_FORMS", "1")


@pytest.fixture
def off(monkeypatch):
    monkeypatch.delenv("ASTRA_WASH_FORMS", raising=False)


@pytest.mark.parametrize("tok,hx", [("lightblue!50", "#d6ecf3"), ("#b0c4de!20", "#eff3f8"),
                                    ("#A8E6CF!30", "#e5f8f1"), ("#D8E2F3!40", "#eff3fa"),
                                    ("blue!100", "#0000ff"), ("blue!0", "#ffffff"),
                                    ("colour=lightblue!50", "colour=#d6ecf3")])
def test_tint_is_xcolor_mix_with_white(tok, hx):
    assert brush.xcolor_tint(tok)[0] == hx


@pytest.mark.parametrize("tok", ["lightblue", "blue!150", "blue!30!black", "paleblue!50", "#b0c4de", "170"])
def test_not_a_tint_is_left_as_written(tok):
    assert brush.xcolor_tint(tok) is None


def test_paleblue_close_names(on):
    near = brush.nearest_colours("paleblue")
    for name in ("lightblue", "powderblue", "paleturquoise"):
        assert name in near
    assert all(brush.colour_is_real(n) for n in near)


def test_close_names_unchanged_when_off(off):
    assert brush.nearest_colours("paleblue") == ["aliceblue", "slateblue", "royalblue"]
    assert "gold" in brush.nearest_colours("golden")


def test_golden_still_finds_gold(on):
    assert "gold" in brush.nearest_colours("golden") or "goldenrod" in brush.nearest_colours("golden")


def test_bang_form_that_is_not_a_tint_says_how_to_write_it(on):
    msg = str(brush._no_such_colour("blue!30!black"))
    assert "xcolor" in msg and "stroke wash blue 128" in msg


def test_bare_shape_runs_as_stroke(on, monkeypatch):
    seen = []
    monkeypatch.setattr(brush, "cmd_stroke", lambda a: seen.append(a) or "Stroke 1 laid down: wash lightblue.")
    out = brush.main(["wash", "lightblue", "170"])
    assert seen == [["wash", "lightblue", "170"]]
    assert "EXECUTE_TOOL: brush.py | stroke wash lightblue 170" in out and "laid down" in out


def test_bare_shape_refused_when_off(off, monkeypatch):
    monkeypatch.setattr(brush, "cmd_stroke", lambda a: pytest.fail("ran"))
    assert "I do not know the brush command 'wash'" in brush.main(["wash", "lightblue", "170"])


def test_unknown_word_still_unknown(on):
    assert "I do not know the brush command 'paint'" in brush.main(["paint", "lightblue"])


def test_plus_help_shows_runnable_wash(on):
    f = brush_plus.forms()
    assert "EXECUTE_TOOL: brush.py | stroke wash <colour> <alpha 0-255>" in f
    assert "each runs as EXECUTE_TOOL: brush.py | stroke <one of these>" in f
    assert brush_plus._example("wash").startswith("wash <colour>")
    assert "green blue" not in f and "teal" not in f   # still names no colour of its own


def test_plus_help_unchanged_when_off(off):
    assert brush_plus.forms() == (brush_plus.FORMS_NEUTRAL if brush_plus.neutral_on() else brush_plus.FORMS)
