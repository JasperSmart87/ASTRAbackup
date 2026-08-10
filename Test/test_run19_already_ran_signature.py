# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN19: ALREADY RAN consults body signature."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import novelty_reward as _nov


SIER = (
    "EXPERIMENT: box_dimension_scaling | from astra_tools.fractals import "
    "sierpinski, box_count_dimension; pts = sierpinski(40000); "
    "dim = box_count_dimension(pts); print(f'box_dimension={dim:.4f}')"
)
MAND = (
    "EXPERIMENT: box_dimension_scaling | from astra_tools.fractals import "
    "mandelbrot, box_count_dimension; pts = mandelbrot(40000); "
    "dim = box_count_dimension(pts); print(f'mandelbrot_box_dimension={dim:.4f}')"
)


def test_signatures_differ_sierpinski_vs_mandelbrot():
    assert _nov.experiment_body_signature(SIER) != _nov.experiment_body_signature(MAND)


def test_activate_has_signature_aware_already_ran():
    src = Path("activate.py").read_text(encoding="utf-8")
    assert "ADVICE_FOR_GROK_RUN19" in src
    assert "name collision" in src
    assert "_different_body" in src
    assert "already recorded" in src
    assert "running as" in src.lower() or "Ran as" in src


def test_same_signature_still_blocks_conceptually():
    """Same tools+params → signature in prior → not different_body."""
    sig = _nov.experiment_body_signature(SIER)
    prior = {sig}
    body = SIER.split("|", 1)[1]
    different = bool(body.strip() and sig and sig not in prior)
    assert different is False


def test_mandelbrot_is_different_body():
    sig_m = _nov.experiment_body_signature(MAND)
    prior = {_nov.experiment_body_signature(SIER)}
    body = MAND.split("|", 1)[1]
    different = bool(body.strip() and sig_m and sig_m not in prior)
    assert different is True


def test_already_measured_clamp_only_on_refusal_text():
    """When experiment actually runs, no [ALREADY RAN] in result → no clamp."""
    clamp = _nov.reward_clamp_for(
        MAND,
        "SUCCESS: EXPERIMENT 'box_dimension_scaling_2' ran.\n"
        "STDOUT:\nmandelbrot_box_dimension=1.9123\n",
        history=[],
    )
    # fresh number, not known — None or not already_measured
    if clamp is not None:
        assert clamp[0] != "already_measured"


def test_already_ran_result_still_clamps():
    clamp = _nov.reward_clamp_for(
        SIER,
        "[ALREADY RAN] 'box_dimension_scaling' already ran successfully",
        history=[],
    )
    assert clamp is not None
    assert clamp[0] == "already_measured"
