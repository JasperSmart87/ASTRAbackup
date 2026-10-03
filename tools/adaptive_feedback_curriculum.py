"""Worked correction turns for the three-axis logic curriculum.

Every answer comes from an existing training-only oracle. The first answer is
deliberately wrong; a checker identifies the failed operation without supplying
the answer. The target is the complete corrected answer after that feedback.
Fresh repair probes use different entities, graph shapes and job IDs.
"""
from __future__ import annotations

import copy
import json
from typing import Any

from tools import (adapter_train, adaptive_allocation_curriculum as allocation,
                   adaptive_logic_transfer as transfer, logic_curriculum as logic)


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _wrong_proof(answer: dict[str, Any], side: str) -> str:
    current = answer[side]
    if current["status"] == "proven":
        answer[side] = {"status": "not_proven", "sources": []}
        return (f"Checker: {side} omitted a derivation. Start again with the "
                "facts active at that point; apply every required IF premise.")
    answer[side] = {"status": "proven", "sources": ["E99"]}
    return (f"Checker: {side} cites a source absent from the supplied evidence. "
            "Derive only from listed facts and rules, or report not_proven.")


def _graph_pair(case: logic.Case) -> dict[str, Any]:
    correct = logic.oracle(case)
    wrong = copy.deepcopy(correct)
    variant = int(case.id.rsplit("-", 1)[-1])
    if variant == 0:
        feedback = _wrong_proof(wrong, "before")
    elif variant == 1:
        feedback = _wrong_proof(wrong, "after")
    else:
        wrong["revised"] = not wrong["revised"]
        feedback = ("Checker: revised disagrees with the before and after results. "
                    "Recompute the proof on both sides of the update, then compare them.")
    return _pair(f"feedback-{case.id}", "graph_repair", logic.prompt(case),
                 wrong, feedback, correct)


def _allocation_pair(case: transfer.AllocationCase) -> dict[str, Any]:
    correct = transfer.allocation_oracle(case)
    wrong = copy.deepcopy(correct)
    variant = int(case.id.rsplit("-", 1)[-1])
    if variant in (0, 1):
        side = "before" if variant == 0 else "after"
        wrong[side] = {"chosen": [], "total": 0, "effort": 0}
        feedback = (f"Checker: the {side} plan is feasible but does not maximise "
                    "value. Enumerate feasible subsets with the applicable jobs "
                    "and capacity, then apply the stated tie rule.")
    elif variant == 2:
        wrong["revised"] = not wrong["revised"]
        feedback = ("Checker: revised disagrees with the before and after plans. "
                    "Recompute both optima under their respective constraints, then compare.")
    else:
        # In most update cases every job together exceeds the new capacity.
        replacement = {job.id: job for job in case.replace}
        after_jobs = tuple(replacement.get(job.id, job) for job in case.jobs
                           if job.id not in case.remove) + case.add
        capacity = case.capacity if case.new_capacity is None else case.new_capacity
        if sum(job.effort for job in after_jobs) > capacity:
            wrong["after"] = {"chosen": sorted(job.id for job in after_jobs),
                              "total": sum(job.value for job in after_jobs),
                              "effort": sum(job.effort for job in after_jobs)}
            feedback = ("Checker: the after plan exceeds the updated capacity. "
                        "Recompute the optimum from feasible subsets of the updated jobs.")
        else:
            wrong["after"] = {"chosen": [], "total": 0, "effort": 0}
            feedback = ("Checker: the after plan is feasible but not optimal. "
                        "Recompute from the updated jobs and capacity.")
    return _pair(f"feedback-{case.id}", "allocation_repair",
                 transfer.allocation_prompt(case), wrong, feedback, correct)


def _pair(case_id: str, skill: str, problem: str, wrong: dict[str, Any],
          feedback: str, correct: dict[str, Any]) -> dict[str, Any]:
    if wrong == correct:
        raise ValueError(f"correction example has no error: {case_id}")
    return {"kind": "reasoning_feedback", "skill": skill, "case_id": case_id,
            "problem": problem,
            "messages": [
                {"role": "system", "content": adapter_train.REASONING_SYSTEM_PROMPT},
                {"role": "user", "content": problem},
                {"role": "assistant", "content": _json(wrong)},
                {"role": "user", "content": feedback + " Return only corrected JSON with the original schema."},
            ], "completion": _json(correct)}


def training_pairs() -> list[dict[str, Any]]:
    """Use three graph seeds per family and all training allocation variants."""
    return ([_graph_pair(case) for case in logic.training_cases()
             if int(case.id.rsplit("-", 1)[-1]) < 3]
            + [_allocation_pair(case) for case in allocation.training_cases()])


def validate_splits() -> dict[str, Any]:
    logic.validate_splits()
    allocation.validate_splits()
    transfer.validate()
    pairs = training_pairs()
    ids = [pair["case_id"] for pair in pairs]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate feedback training case ID")
    held_graph = tuple(logic.held_out_cases()) + transfer.graph_cases()
    held_allocation = transfer.allocation_cases()
    graph_atoms = set().union(*(logic._case_atoms(case) for case in logic.training_cases()))
    held_atoms = set().union(*(logic._case_atoms(case) for case in held_graph))
    if graph_atoms & held_atoms:
        raise ValueError("feedback training graph atoms overlap held-out cases")
    train_jobs = {job.id for case in allocation.training_cases()
                  for job in case.jobs + case.replace + case.add}
    held_jobs = {job.id for case in held_allocation
                 for job in case.jobs + case.replace + case.add}
    if train_jobs & held_jobs:
        raise ValueError("feedback training job IDs overlap held-out cases")
    held_prompts = ({logic.prompt(case) for case in held_graph}
                    | {transfer.allocation_prompt(case) for case in held_allocation})
    if any(pair["problem"] in held_prompts for pair in pairs):
        raise ValueError("feedback training problem overlaps held-out case")
    try:
        from tools import adaptive_feedback_repair as repair
    except ImportError:
        repair = None
    if repair is not None:
        repair.validate()
        probes = repair.cases()
        probe_prompts = {repair.prompt(case) for case in probes}
        if set(ids) & {case.id for case in probes} or any(
                pair["problem"] in probe_prompts for pair in pairs):
            raise ValueError("feedback training overlaps repair evaluation")
    return {"training": len(pairs),
            "graph_repair": sum(pair["skill"] == "graph_repair" for pair in pairs),
            "allocation_repair": sum(pair["skill"] == "allocation_repair" for pair in pairs),
            "heldout_repair": len(repair.cases()) if repair is not None else None}


__all__ = ["training_pairs", "validate_splits"]
