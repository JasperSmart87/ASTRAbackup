# -*- coding: utf-8 -*-
"""Pin set must be constitution only — not open plan / developing files."""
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

import immutable_check as ic


def test_default_pin_is_six_constitution():
    pins = ic.default_pin_paths()
    assert pins == [
        "tools/immutable_check.py",
        "tools/blast_radius.py",
        "tools/resource_budget.py",
        "tools/kill_switch.py",
        "tools/self_eval.py",
        "tools/self_checkpoint.py",
    ]


def test_developing_files_not_in_default_pins():
    pins = set(ic.default_pin_paths())
    for rel in ic.DEVELOPING_NOT_PINNED:
        assert rel not in pins, rel


def test_live_manifest_matches_constitution():
    data = ic.load_manifest()
    files = {p.get("file") for p in (data.get("pins") or []) if isinstance(p, dict)}
    assert files == set(ic.default_pin_paths())
    rep = ic.verify()
    assert rep.get("ok") is True
    assert rep.get("checked") == 6
    assert rep.get("halt") is False
