# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN18: symbol near-match, novelty-claim contradiction."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from dream_exec import ChainExecutorMixin, collect_experiment_static_issues


def _mixin():
    t = ChainExecutorMixin.__new__(ChainExecutorMixin)
    t.brain = SimpleNamespace(
        artificer=SimpleNamespace(workspace=".", tools_dir="astra_tools"),
        coder=SimpleNamespace(),
    )
    t._root = str(Path(".").resolve())
    return t


def test_dominant_betti_suggests_dominant_b0():
    t = _mixin()
    body = "from astra_tools.topology import dominant_betti\nx = dominant_betti(pts)"
    msg = t._missing_astra_tools_symbol(body)
    assert msg is not None
    assert "SYMBOL NOT FOUND" in msg
    assert "dominant_b0" in msg
    assert "FORGE NEEDED" not in msg
    assert "Module exports:" in msg
    assert "b0_curve" in msg
    assert "Do NOT FORGE" in msg


def test_real_missing_symbol_still_forge():
    t = _mixin()
    body = "from astra_tools.topology import totally_fake_xyz99\nx = totally_fake_xyz99()"
    msg = t._missing_astra_tools_symbol(body)
    assert msg is not None
    assert "FORGE NEEDED" in msg


def test_label_mismatch_one_liner_still_caught():
    body = (
        "from astra_tools.fractals import sierpinski, box_count_dimension; "
        "pts = sierpinski(40000); dim = box_count_dimension(pts); "
        "print(f\"mandelbrot_box_dimension={dim:.4f}\")"
    )
    issues = collect_experiment_static_issues(body)
    assert any("mandelbrot" in i.lower() for i in issues)


def test_novelty_claim_gate_in_dream():
    src = Path("dream.py").read_text(encoding="utf-8")
    assert "NOVELTY_CLAIM_CONTRADICTION" in src
    assert "_last_success_command" in src
    assert "byte-identical" in src
    assert "avoids?\\s+repeating" in src or "avoids repeating" in src or "avoids?" in src


def test_symbol_not_found_tag_in_dream_exec():
    src = Path("dream_exec.py").read_text(encoding="utf-8")
    assert "SYMBOL NOT FOUND" in src
    assert "get_close_matches" in src
    assert "dominant_betti" in src  # alias map
