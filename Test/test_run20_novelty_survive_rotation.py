# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN20: signatures survive rotation; named prior; exports."""
from __future__ import annotations

from pathlib import Path

import novelty_reward as _nov


SIER = (
    "EXPERIMENT: box_dimension_scaling | from astra_tools.fractals import "
    "sierpinski, box_count_dimension; pts = sierpinski(40000); "
    "dim = box_count_dimension(pts); print(f'box_dimension={dim:.4f}')"
)
SIER_RENAME = (
    "EXPERIMENT: dominant_b0_scaling | from astra_tools.fractals import "
    "sierpinski, box_count_dimension; pts = sierpinski(40000); "
    "dim = box_count_dimension(pts); print(f'box_dimension={dim:.4f}')"
)
MAND = (
    "EXPERIMENT: box_dimension_scaling | from astra_tools.fractals import "
    "mandelbrot, box_count_dimension; pts = mandelbrot(40000); "
    "dim = box_count_dimension(pts); print(f'mandelbrot_box_dimension={dim:.4f}')"
)


def test_same_sig_rename_blocked_with_prior_name():
    sig = _nov.experiment_body_signature(SIER)
    assert sig == _nov.experiment_body_signature(SIER_RENAME)
    msg = _nov.should_block_experiment(
        SIER_RENAME,
        history=[],
        ran_keys={sig},
        prior_names={sig: "box_dimension_scaling"},
    )
    assert msg is not None
    assert "ALREADY MEASURED" in msg
    assert "box_dimension_scaling" in msg
    assert "Renaming does not make it a new measurement" in msg


def test_new_generator_not_blocked():
    sig_s = _nov.experiment_body_signature(SIER)
    msg = _nov.should_block_experiment(
        MAND, history=[], ran_keys={sig_s}, prior_names={sig_s: "box_dimension_scaling"}
    )
    assert msg is None


def test_rotation_keeps_signatures_in_activate():
    src = Path("activate.py").read_text(encoding="utf-8")
    assert "do NOT clear ran_signatures" in src or "NOT clear ran_signatures" in src
    assert "ran_signature_names" in src
    assert "auto-issuing deferred handoff" in src
    # must not clear signatures on rotate
    rot = src[src.find("project rotated"):src.find("project rotated") + 800]
    # the clear of ran_signatures should be gone near rotation
    block = src[src.find("ran_this_session.clear()"):src.find("ran_this_session.clear()") + 400]
    assert "ran_signatures.clear()" not in block


def test_v4_state_persists_signatures():
    src = Path("astra_v4/v4_state.py").read_text(encoding="utf-8")
    assert "ran_signatures" in src
    assert "ran_signature_names" in src


def test_forge_lists_available_no_close_match():
    from dream_exec import ChainExecutorMixin
    from types import SimpleNamespace
    t = ChainExecutorMixin.__new__(ChainExecutorMixin)
    t.brain = SimpleNamespace(
        artificer=SimpleNamespace(workspace=".", tools_dir="astra_tools"),
        coder=SimpleNamespace(),
    )
    t._root = str(Path(".").resolve())
    body = "from astra_tools.fractals import square\npoints = square(10000)"
    msg = t._missing_astra_tools_symbol(body)
    assert msg is not None
    assert "FORGE NEEDED" in msg or "has no `square`" in msg
    assert "No close match" in msg
    assert "Available:" in msg
    assert "sierpinski" in msg
    assert "mandelbrot" in msg


def test_deferred_auto_issue_wired():
    src = Path("activate.py").read_text(encoding="utf-8")
    assert "_deferred_handoff_offers" in src
    assert "auto-issuing deferred handoff" in src
