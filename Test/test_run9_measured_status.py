# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN9: MEASURED vs SYSTEM STATUS + measurement-destroy PATCH."""
from __future__ import annotations

import re
from pathlib import Path

from dream_prompts import (
    format_last_action_ground_truth,
    is_system_status_evidence,
    split_measured_vs_system_output,
)


def test_split_keeps_dim_in_measured():
    out = (
        "SUCCESS: EXPERIMENT 'x' ran.\n"
        "=== RUN exp_x.py -> SUCCESS (rc=0) ===\n"
        "STDOUT:\n"
        "dim=1.5901\n"
        "STDERR:\n"
        "\n"
        "RESULT_REF: paper/artifacts/x.json\n"
        "SUCCESS: recorded experiment evidence (conf now 0.96)."
    )
    measured, system = split_measured_vs_system_output(out)
    assert "1.5901" in measured
    assert "conf now" in system.lower() or "recorded" in system.lower()
    assert "0.96" not in measured or "conf now" in system.lower()


def test_format_has_explicit_sections():
    block = format_last_action_ground_truth(
        command="EXPERIMENT: x",
        status="ok",
        stdout="STDOUT:\ndim=1.5901\nSUCCESS: recorded experiment evidence (conf now 0.96).",
    )
    assert "MEASURED OUTPUT" in block
    assert "SYSTEM STATUS" in block
    assert "never evidence" in block.lower()
    assert "1.5901" in block


def test_system_status_evidence_detector():
    assert is_system_status_evidence(
        "SUCCESS: recorded experiment evidence (conf now 0.96)."
    )
    assert is_system_status_evidence("conf now 0.96")
    assert is_system_status_evidence(
        "[checkpoint] autonomy=0.4987 require_contract=False blast=0.5"
    )
    assert not is_system_status_evidence("box_dim=1.5901 n=40000")


def test_handoff_refuses_checkpoint_autonomy_hint():
    """Live 16:31: RECORD: C1 | [checkpoint] autonomy=0.4987 must not TAKE."""
    from continuity import record_handoff_allowed, take_committed_next_step

    hint = "[checkpoint] autonomy=0.4987 require_contract=False blast=0.5"
    assert not record_handoff_allowed(hint)
    led = {
        "active_obligation": {
            "mode": "record_experiment",
            "claim_id": "C1",
            "result_hint": hint,
            "required_next_move": f"RECORD: C1 | {hint} | experiment",
        }
    }
    out = take_committed_next_step(
        "EXPERIMENT: varying_radii | print(1)",
        workspace="",
        ledger_data=led,
    )
    assert out is None

def test_measurement_destroy_patch_blocked(tmp_path):
    from types import SimpleNamespace
    from dream_exec import ChainExecutorMixin

    t = ChainExecutorMixin.__new__(ChainExecutorMixin)
    t.brain = SimpleNamespace(
        artificer=SimpleNamespace(workspace=str(tmp_path), tools_dir="astra_tools"),
    )
    # The real executor checks apprentice autocompletion before PATCH guards.
    # A fork-root fixture would consume the enclosing --post's live snapshot.
    t._root = str(tmp_path)
    out = t._execute_architect_command(
        "PATCH: paper/experiments/exp_simpler_fractal.py | "
        "dim = box_count_dimension(pts) | dim = len(pts)"
    )
    assert "measurement-destroying" in out.lower() or "BLOCKED" in out
    assert "len" in out.lower()


def test_golden_si_stages_still_in_suite():
    """Stages 4–6 live in test_golden_path.py (SI open / patch / post)."""
    # Sibling lookup, not CWD-relative: both files moved into Test/ on
    # 2026-08-03, so a bare "test_golden_path.py" no longer resolves from
    # the repo root where pytest runs.
    src = Path(__file__).with_name("test_golden_path.py").read_text(encoding="utf-8")
    assert "test_golden_path_si_opens_snapshot" in src
    assert "test_golden_path_patch_applies" in src
    assert "test_golden_path_post_commits_with_delta" in src
