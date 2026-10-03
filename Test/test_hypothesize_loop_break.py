"""2026-07-27: break repeated HYPOTHESIZE when claim already exists."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import activate as act
import command_model as cm


def _core_with_history(history, claims=None):
    core = SimpleNamespace()
    core.dreamer = MagicMock()
    paper = MagicMock()
    paper._data = {
        "claims": claims
        or [
            {
                "id": "C29",
                "status": "hypothesis",
                "text": (
                    "The Betti number calculation might be incorrect "
                    "due to an off-by-one error in the implementation."
                ),
            }
        ]
    }
    core.dreamer._open_paper.return_value = paper
    core.dreamer.brain.state.load_project.return_value = {"history": history}
    return core


def test_escape_with_unrecorded_experiment_is_record():
    hist = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: generate_fractal | from astra_tools "
        "-> SUCCESS: EXPERIMENT 'generate_fractal' ran.\n"
        "STDOUT:\n8000\n[OUTCOME]: EXPERIMENT_RAN"
    ]
    core = _core_with_history(hist)
    cmd = act._escape_duplicate_hypothesize(core, "C29")
    assert cmd.upper().startswith("RECORD:")
    assert "C29" in cmd
    assert "|" in cmd


def test_escape_without_experiment_is_betti_measurement():
    core = _core_with_history([])
    cmd = act._escape_duplicate_hypothesize(core, "C29")
    assert cmd.upper().startswith("EXPERIMENT:")
    assert "compute_betti" in cmd
    assert "sierpinski" in cmd


def test_duplicate_claim_detects_c29_restatement():
    core = _core_with_history([])
    text = (
        "The Betti number calculation might be incorrect due to an "
        "off-by-one error in the implementation."
    )
    dup = act._duplicate_claim(core, text)
    assert dup is not None
    assert str(dup.get("id")) == "C29"


def test_preflight_hard_blocks_repeated_hypothesize():
    raw = (
        "HYPOTHESIZE: The Betti number calculation might be incorrect "
        "due to an off-by-one error in the implementation."
    )
    history = [
        f"Step 1 [HYPOTHESIZE]: {raw} -> NOTE: restatement",
        f"Step 2 [HYPOTHESIZE]: {raw} -> NOTE: restatement",
        f"Step 3 [HYPOTHESIZE]: {raw} -> NOTE: restatement",
    ]
    result = cm.preflight_command(raw, history=history, workspace=".")
    assert result.ok is False
    assert "HYPOTHESIZE" in (result.reason or "")
    assert "RECORD" in (result.reason or "") or "EXPERIMENT" in (result.reason or "")


def test_preflight_allows_first_hypothesize():
    raw = "HYPOTHESIZE: a brand new falsifiable claim about b0 radius curves"
    result = cm.preflight_command(raw, history=[], workspace=".")
    assert result.ok is True
