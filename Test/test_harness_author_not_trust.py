# -*- coding: utf-8 -*-
"""Harness auto-complete must not advance trust (author != astra)."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT / "tools"))


def _load_sc():
    p = ROOT / "tools" / "self_checkpoint.py"
    spec = importlib.util.spec_from_file_location("sc_trust", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_harness_positive_delta_not_in_trust(tmp_path, monkeypatch):
    sc = _load_sc()
    hist = [
        {"delta": 0.0119, "author": "harness", "description": "auto"},
        {"delta": 0.0118, "author": "harness", "description": "auto2"},
        {"delta": 0.0119, "author": "harness", "description": "auto3"},
    ]
    hp = tmp_path / "self_mod_history.json"
    hp.write_text(json.dumps(hist), encoding="utf-8")
    monkeypatch.setattr(sc, "HISTORY_FILE", hp)
    level, successful = sc._compute_trust_level()
    assert level == 0
    assert successful == []


def test_astra_positive_counts(tmp_path, monkeypatch):
    sc = _load_sc()
    hist = [
        {"delta": 0.02, "author": "astra", "description": "real"},
        {"delta": 0.02, "author": "astra", "description": "real2"},
        {"delta": 0.02, "author": "astra", "description": "real3"},
    ]
    hp = tmp_path / "self_mod_history.json"
    hp.write_text(json.dumps(hist), encoding="utf-8")
    monkeypatch.setattr(sc, "HISTORY_FILE", hp)
    level, successful = sc._compute_trust_level()
    assert len(successful) == 3
    assert level >= 1
