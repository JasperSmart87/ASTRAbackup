# -*- coding: utf-8 -*-
"""Offline aggregate must accept int top_n only (not a path str)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT / "tools"))

from pattern_aggregator import aggregate


def test_aggregate_top_n_int():
    data = aggregate(top_n=3)
    assert isinstance(data, dict)


def test_aggregate_coerces_bad_top_n():
    # Path-like string used to crash comparisons (offline dream bug)
    data = aggregate(top_n="not-an-int")  # type: ignore[arg-type]
    assert isinstance(data, dict)
