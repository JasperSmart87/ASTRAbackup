"""Next-step handoff: end of cycle commits a command; next cycle can take it."""
from __future__ import annotations

import os
import tempfile

from continuity import (
    format_next_step_for_prompt,
    propose_next_step,
    save_next_step_file,
    load_next_step_file,
    take_committed_next_step,
)
from outcome import Outcome


def test_propose_record_after_experiment_with_open_claim(tmp_path):
    hist = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: koch_vs_sierp | code -> "
        "SUCCESS: EXPERIMENT 'koch_vs_sierp' ran.\n"
        "STDOUT:\nkoch_dim=0.91 sierp_dim=1.56\n[OUTCOME]: EXPERIMENT_RAN"
    ]
    claims = [{"id": "C29", "status": "hypothesis", "text": "dims differ", "evidence": []}]
    step = propose_next_step(
        command="EXPERIMENT: koch_vs_sierp | print(1)",
        outcome=Outcome(
            label="EXPERIMENT_RAN",
            success=True,
            command_verb="EXPERIMENT",
            summary="ok",
            step_advanced=True,
        ),
        history=hist,
        claims=claims,
        workspace=str(tmp_path),
    )
    assert step is not None
    assert step["command"].upper().startswith("RECORD: C29")
    assert step["status"] == "pending"
    block = format_next_step_for_prompt(step)
    assert "COMMITTED NEXT STEP" in block
    assert "RECORD: C29" in block


def test_propose_verify_after_record():
    step = propose_next_step(
        command="RECORD: C29 | koch_dim=0.91 | experiment",
        outcome=Outcome(
            label="PAPER_UPDATED",
            success=True,
            command_verb="RECORD",
            summary="ok",
            step_advanced=True,
        ),
        history=["Step 2 [RECORD]: RECORD: C29 | koch_dim=0.91 | experiment -> SUCCESS"],
        claims=[{"id": "C29", "status": "hypothesis", "text": "x", "evidence": [{}]}],
        workspace="",
    )
    assert step is not None
    assert step["command"].upper().startswith("VERIFY: C29")


def test_take_committed_rewrites_hypothesize_to_record(tmp_path):
    step = {
        "command": "RECORD: C29 | koch_dim=0.91 | experiment",
        "status": "pending",
        "reason": "test",
    }
    save_next_step_file(str(tmp_path), step)
    taken = take_committed_next_step(
        "HYPOTHESIZE: Betti off-by-one error again",
        workspace=str(tmp_path),
    )
    assert taken is not None
    assert taken.startswith("RECORD: C29")


def test_take_committed_allows_same_verb(tmp_path):
    step = {
        "command": "RECORD: C29 | x | experiment",
        "status": "pending",
    }
    save_next_step_file(str(tmp_path), step)
    assert take_committed_next_step(
        "RECORD: C29 | other evidence | experiment",
        workspace=str(tmp_path),
    ) is None


def test_take_committed_rewrites_experiment_to_record(tmp_path):
    """Live 2026-07-28: arbiter blocked EXPERIMENT 4x in record_experiment mode.

    The committed RECORD carries a real measurement.  The fixture used to
    read `dimension=nan`, picked before run-7 taught the ledger that a
    nan / placeholder RECORD must NEVER pre-empt the EXPERIMENT that
    would produce the number -- continuity.record_handoff_allowed, whose
    own suite pins `not record_handoff_allowed("dim=nan")`.  The
    invariant here is the verb rewrite itself, so the fixture now carries
    evidence the handoff is actually permitted to move; the nan case is
    asserted below as the deliberate NON-rewrite it has become.
    """
    step = {
        "command": "RECORD: C1 | dimension=1.26 | experiment",
        "status": "pending",
        "reason": "unrecorded experiment",
    }
    save_next_step_file(str(tmp_path), step)
    taken = take_committed_next_step(
        "EXPERIMENT: validate_betti | print(1)",
        workspace=str(tmp_path),
    )
    assert taken is not None
    assert taken.startswith("RECORD: C1")


def test_take_committed_will_not_rewrite_experiment_to_a_nan_record(tmp_path):
    """The other half of run-7's structural rule: a guard may not swap
    verb B for verb A when A is what satisfies B's precondition.  RECORD
    needs a measurement; EXPERIMENT is what makes one.  So a RECORD with
    no number must let the EXPERIMENT run (65x deadlock, run 7)."""
    step = {
        "command": "RECORD: C1 | dimension=nan | experiment",
        "status": "pending",
        "reason": "unrecorded experiment",
    }
    save_next_step_file(str(tmp_path), step)
    assert take_committed_next_step(
        "EXPERIMENT: validate_betti | print(1)",
        workspace=str(tmp_path),
    ) is None


def test_take_uses_obligation_when_next_step_is_frontier_experiment(tmp_path):
    """After VERIFY, next_step may be EXPERIMENT while RECORD still open."""
    cont = tmp_path / "continuity"
    cont.mkdir()
    import json
    ledger = {
        "active_obligation": {
            "mode": "record_experiment",
            "claim_id": "C1",
            "result_hint": "dominant_b0=3",
            "required_next_move": "RECORD: C1 | dominant_b0=3 | experiment",
        },
        "next_step": {
            "command": "EXPERIMENT: koch_vs_sierp | print(1)",
            "status": "pending",
            "source": "claim_frontier",
        },
    }
    (cont / "ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
    (cont / "next_step.json").write_text(
        json.dumps(ledger["next_step"]), encoding="utf-8"
    )
    taken = take_committed_next_step(
        "EXPERIMENT: box_dimension_scaling | print(2)",
        workspace=str(tmp_path),
    )
    assert taken is not None
    assert taken.upper().startswith("RECORD: C1")


def test_persist_roundtrip(tmp_path):
    step = {"command": "VERIFY: C1", "status": "pending", "reason": "r"}
    save_next_step_file(str(tmp_path), step)
    loaded = load_next_step_file(str(tmp_path))
    assert loaded["command"] == "VERIFY: C1"


def test_format_skips_non_pending():
    assert format_next_step_for_prompt({"command": "RECORD: C1 | x | experiment", "status": "taken"}) == ""
    assert format_next_step_for_prompt(None) == ""
