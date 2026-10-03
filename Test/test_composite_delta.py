# -*- coding: utf-8 -*-
"""A2: composite delta can be positive when graded is flat."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT / "tools"))


def _load():
    p = ROOT / "tools" / "self_checkpoint.py"
    spec = importlib.util.spec_from_file_location("sc_comp", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_composite_weights():
    sc = _load()
    # 0.3 * 1.0 + 0.7 * 0.5 = 0.65
    c = sc._composite_delta_score(1.0, 0.5)
    assert abs(c - 0.65) < 1e-6


def test_composite_missing_cap_is_graded():
    sc = _load()
    assert sc._composite_delta_score(0.9, None) == 0.9


def test_positive_delta_when_cap_rises():
    sc = _load()
    pre = sc._composite_delta_score(1.0, 0.80)
    post = sc._composite_delta_score(1.0, 0.90)
    assert post - pre > 0.001
