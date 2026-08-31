# -*- coding: utf-8 -*-
"""Do not force RECORD with placeholder evidence when EXPERIMENT is proposed."""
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

from continuity import (
    take_committed_next_step,
    _is_placeholder_record_evidence,
    record_handoff_allowed,
)


def test_placeholder_detector():
    assert _is_placeholder_record_evidence("result from latest experiment")
    assert not _is_placeholder_record_evidence("n=40000 box_dim=1.5901")


def test_record_handoff_allowed_structural_rule():
    """Run-7: never allow RECORD handoff without a real measured digit."""
    assert not record_handoff_allowed("result from latest experiment")
    assert not record_handoff_allowed("")
    assert not record_handoff_allowed("dim=nan")
    assert not record_handoff_allowed("something failed")
    assert not record_handoff_allowed(
        "result from latest experiment",
        "RECORD: C1 | result from latest experiment | experiment",
    )
    assert record_handoff_allowed("box_dim=1.5901")
    assert record_handoff_allowed(
        "box_dim=1.5901",
        "RECORD: C1 | box_dim=1.5901 | experiment",
    )


def test_take_does_not_force_placeholder_record():
    led = {
        "active_obligation": {
            "mode": "record_experiment",
            "claim_id": "C1",
            "result_hint": "result from latest experiment",
            "required_next_move": "RECORD: C1 | result from latest experiment | experiment",
        }
    }
    out = take_committed_next_step(
        "EXPERIMENT: koch | print(1)",
        workspace="",
        ledger_data=led,
    )
    assert out is None


def test_take_does_not_force_empty_hint_record():
    """Empty result_hint must not invent placeholder RECORD over EXPERIMENT."""
    led = {
        "active_obligation": {
            "mode": "record_experiment",
            "claim_id": "C1",
            "result_hint": "",
            "required_next_move": "RECORD: C1 | result from latest experiment | experiment",
        }
    }
    out = take_committed_next_step(
        "EXPERIMENT: golden_box_dim | print(1)",
        workspace="",
        ledger_data=led,
    )
    assert out is None


def test_take_forces_real_record():
    led = {
        "active_obligation": {
            "mode": "record_experiment",
            "claim_id": "C1",
            "result_hint": "koch_dim=1.26 sierp_dim=1.59",
            "required_next_move": "RECORD: C1 | koch_dim=1.26 sierp_dim=1.59 | experiment",
        }
    }
    out = take_committed_next_step(
        "EXPERIMENT: other | print(2)",
        workspace="",
        ledger_data=led,
    )
    assert out is not None
    assert out.upper().startswith("RECORD: C1")
    assert "1.59" in out
