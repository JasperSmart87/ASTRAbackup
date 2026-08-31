# -*- coding: utf-8 -*-
"""dim=nan must not open record_experiment wall."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

import continuity as cont


def test_nan_hint_unrecordable():
    assert cont._result_hint_unrecordable("dim=nan")
    assert cont._result_hint_unrecordable("n=500 box_dim=nan")
    assert cont._result_hint_unrecordable("under-sampled: n=100 needs n>=1024")
    assert not cont._result_hint_unrecordable("n=40000 box_dim=1.5901")


def test_nan_experiment_no_obligation():
    entries = [
        "[EXPERIMENT] box_dimension_scaling EXPERIMENT_RAN SUCCESS: EXPERIMENT\n"
        "OUTPUT: dim=nan\n"
    ]
    ob = cont._unrecorded_experiment(entries, claims=[])
    assert ob is None


def test_hypothesize_not_meta_boilerplate():
    h = cont._hypothesize_for_experiment("box_dimension_scaling", "box_dim=1.59")
    assert h.upper().startswith("HYPOTHESIZE:")
    assert "testable claim worth recording" not in h.lower()
