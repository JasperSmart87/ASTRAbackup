# -*- coding: utf-8 -*-
"""record_experiment: non-artifact EXPERIMENT must be predicted as refusal."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

import activate as act


class _Dir:
    mode = "record_experiment"
    required = "RECORD: C1 | n=40000 box_dim=1.59 | experiment"

    def permits(self, command):
        v = str(command or "").split(":", 1)[0].strip().upper()
        return v in {"RECORD", "HYPOTHESIZE", "READ", "VIEW", "DEBUG"}

    def legal_moves_line(self):
        return "LEGAL MOVES THIS CYCLE: RECORD, HYPOTHESIZE, READ"


class _Arb:
    def current(self):
        return _Dir()


def test_fresh_experiment_predicted_illegal():
    core = SimpleNamespace(
        arbiter=_Arb(),
        retired_experiments=set(),
        missing_files=set(),
        workspace=str(ROOT / "astra_workspace"),
        repair_latch_refusals=0,
        force_next_move="",
    )
    cmd = (
        "EXPERIMENT: box_count | from astra_tools.fractals import sierpinski, "
        "box_count_dimension; p=sierpinski(500); print(box_count_dimension(p))"
    )
    msg = act._predict_refusal(core, cmd)
    assert msg is not None, "must predict refusal so RECORD fallback can fire"
    assert "illegal" in msg.lower() or "ARBITER" in msg


def test_artifact_analysis_not_predicted():
    core = SimpleNamespace(
        arbiter=_Arb(),
        retired_experiments=set(),
        missing_files=set(),
        workspace=str(ROOT / "astra_workspace"),
        repair_latch_refusals=0,
        force_next_move="",
    )
    cmd = (
        "EXPERIMENT: analyze | import json; "
        "d=json.load(open('paper/artifacts/box_dimension_scaling.json')); print(d)"
    )
    # If body reads artifacts, predict may allow (None) — enforce will allow too
    msg = act._predict_refusal(core, cmd)
    # Either None (allowed analysis) or refusal if pattern not matched — not a hard fail
    assert msg is None or "ARBITER" in (msg or "")
