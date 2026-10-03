"""Strict, deterministic checks for the fresh adaptive-logic holdout."""

from __future__ import annotations

import json

from tools import adaptive_logic_transfer as transfer
from tools import logic_curriculum as logic


def _answers() -> dict[str, str]:
    return {
        **{logic.prompt(case): json.dumps(logic.oracle(case))
           for case in transfer.graph_cases()},
        **{transfer.allocation_prompt(case): json.dumps(transfer.allocation_oracle(case))
           for case in transfer.allocation_cases()},
    }


def test_new_shapes_and_atoms_do_not_overlap_existing_curriculum():
    assert transfer.validate() == {"graph": 8, "allocation": 8, "n": 16}
    old = logic.training_cases() + logic.held_out_cases()
    assert not ({logic.shape_signature(case) for case in transfer.graph_cases()}
                & {logic.shape_signature(case) for case in old})
    old_atoms = {atom for case in old for atom in logic._case_atoms(case)}
    new_atoms = {atom for case in transfer.graph_cases()
                 for atom in logic._case_atoms(case)}
    assert not (old_atoms & new_atoms)
    assert len({case.id for case in (*transfer.graph_cases(),
                                    *transfer.allocation_cases())}) == 16


def test_graph_revision_oracles_cover_change_and_same_status_new_proof():
    by_family = {case.id.split("-")[2]: logic.oracle(case)
                 for case in transfer.graph_cases() if case.id.endswith("-0")}
    assert by_family["double_requirement_retract"]["after"]["status"] == "not_proven"
    cycle = by_family["cyclic_fallback"]
    assert cycle["before"]["status"] == cycle["after"]["status"] == "proven"
    assert cycle["before"]["sources"] != cycle["after"]["sources"]
    assert by_family["alternate_depth"]["after"]["status"] == "proven"
    serial = by_family["late_serial_join"]
    assert serial["before"]["status"] == "not_proven"
    assert serial["after"]["status"] == "proven"


def test_allocation_oracle_exact_changes_and_irrelevant_addition():
    by_id = {case.id: transfer.allocation_oracle(case)
             for case in transfer.allocation_cases()}
    assert by_id["transfer-allocate-shrink"]["before"]["chosen"] == ["A", "B", "D"]
    assert by_id["transfer-allocate-shrink"]["after"]["chosen"] == ["B", "D"]
    assert by_id["transfer-allocate-irrelevant"]["revised"] is False
    assert by_id["transfer-allocate-compound"]["after"] == {
        "chosen": ["B", "E"], "total": 18, "effort": 5}
    assert by_id["transfer-allocate-tie"]["after"]["chosen"] == ["A", "B"]


def test_evaluate_perfect_oracle_and_raw_per_case_reproducible():
    answers = _answers()
    result = transfer.evaluate(answers.__getitem__)
    repeat = transfer.evaluate(answers.__getitem__)
    assert result == repeat
    assert result["n"] == 16
    assert result["accuracy"] == 1.0
    assert result["per_skill"] == {"graph_revision": 1.0,
                                   "allocation_adaptation": 1.0}
    assert all(row["raw"] == answers[row["prompt"]]
               and row["expected"] == json.loads(row["raw"])
               and row["correct"] for row in result["per_case"])


def test_evaluate_keeps_failures_and_rejects_partial_answers():
    answers = _answers()
    first_prompt = logic.prompt(transfer.graph_cases()[0])
    answers[first_prompt] = '{"before": {"status": "proven", "sources": []}}'
    allocation_prompt = transfer.allocation_prompt(transfer.allocation_cases()[0])
    answers[allocation_prompt] = json.dumps({
        **transfer.allocation_oracle(transfer.allocation_cases()[0]),
        "extra": "unsupported"})
    result = transfer.evaluate(answers.__getitem__)
    assert result["n"] == 16
    assert result["accuracy"] == 14 / 16
    bad = [row for row in result["per_case"] if not row["correct"]]
    assert {row["id"] for row in bad} == {
        transfer.graph_cases()[0].id, transfer.allocation_cases()[0].id}
    assert all(row["raw"] and row["expected"] for row in bad)


def test_generation_exception_is_recorded_as_incorrect():
    result = transfer.evaluate(lambda _prompt: 1 / 0)
    assert result["accuracy"] == 0.0
    assert all(row["raw"] == "<generation_error:ZeroDivisionError>"
               for row in result["per_case"])
