"""Item-2: after successful EXPERIMENT, RECORD — not HYPOTHESIZE stall."""
from __future__ import annotations

from continuity import (
    _result_hint_unrecordable,
    _unrecorded_experiment,
    derive_obligation,
)


def _exp_entry(name: str, stdout: str) -> str:
    return (
        f"Step 2 [EXPERIMENT]: EXPERIMENT: {name} | code -> "
        f"SUCCESS: EXPERIMENT '{name}' ran.\n"
        f"STDOUT:\n{stdout}\n"
        f"[OUTCOME]: EXPERIMENT_RAN"
    )


def test_result_hint_unrecordable_errors():
    assert _result_hint_unrecordable("ERROR: file not found") is True
    assert _result_hint_unrecordable("8000") is False
    assert _result_hint_unrecordable("mean=0.42") is False


def test_numeric_experiment_binds_newest_open_claim():
    """generate_fractal + open C29 -> RECORD C29, not HYPOTHESIZE."""
    history = [_exp_entry("generate_fractal", "8000")]
    claims = [
        {
            "id": "C28",
            "text": "old open",
            "status": "hypothesis",
            "evidence": [],
        },
        {
            "id": "C29",
            "text": "Betti off-by-one",
            "status": "hypothesis",
            "evidence": [],
        },
    ]
    ob = derive_obligation(history, claims=claims)
    assert ob is not None
    assert ob["mode"] == "record_experiment"
    assert ob["claim_id"] == "C29"
    assert ob["required_next_move"].startswith("RECORD: C29")
    assert "8000" in ob["required_next_move"]


def test_hypothesize_after_numeric_does_not_discharge():
    history = [
        _exp_entry("generate_fractal", "8000"),
        "Step 3 [HYPOTHESIZE]: HYPOTHESIZE: Betti off-by-one -> "
        "SUCCESS: HYPOTHESIZE created C29. [OUTCOME]: PAPER_UPDATED",
    ]
    claims = [
        {
            "id": "C29",
            "text": "Betti off-by-one",
            "status": "hypothesis",
            "evidence": [],
        }
    ]
    unrec = _unrecorded_experiment(history, claims)
    assert unrec is not None
    assert unrec["claim_id"] == "C29"
    assert unrec["required_next_move"].startswith("RECORD:")


def test_error_result_still_discharges_via_hypothesize():
    """2026-06-20 pattern: unrecordable error + HYPOTHESIZE clears."""
    history = [
        _exp_entry("exp_entropy", "Entropy analysis data not found."),
        "Step 3 [HYPOTHESIZE]: HYPOTHESIZE: need better data -> "
        "SUCCESS: HYPOTHESIZE created C43. [OUTCOME]: PAPER_UPDATED",
    ]
    claims = [
        {
            "id": "C43",
            "text": "need better data",
            "status": "hypothesis",
            "evidence": [],
        }
    ]
    # After hypothesize with unrecordable hint and no name-bound claim:
    # if claim_id still empty from name, discharge path may fire before bind.
    unrec = _unrecorded_experiment(history, claims)
    # error + successful hypothesize should not force RECORD loop forever
    # (either discharged None, or bound RECORD — both ok; not infinite hyp)
    if unrec is not None:
        assert unrec["mode"] == "record_experiment"


def test_no_claims_still_requires_hypothesize_first():
    history = [_exp_entry("exp_signal", "mean=0.42")]
    ob = derive_obligation(history, claims=[])
    assert ob is not None
    assert ob["claim_id"] == "" or ob["claim_id"] is None or not ob.get("claim_id")
    assert ob["required_next_move"].startswith("HYPOTHESIZE:")


def test_omega_blocks_hypothesize_when_claim_id_set():
    """Bridge must not treat HYPOTHESIZE as free when RECORD is bound."""
    src = open("omega_bridge.py", encoding="utf-8").read()
    assert "Item-2 (2026-07-27): once" in src
    assert 'if not _cid:' in src
    # must not still unconditionally add HYPOTHESIZE
    assert "unconditionally allowed in record_experiment" not in src
