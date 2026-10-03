"""Oracle-built allocation/replanning SFT, disjoint from transfer evaluation.

The eight transfer probes contain three or four A/B/C/D jobs. These examples
use five P/Q/R/S/T jobs and different values/capacities, so Astra can learn the
underlying constraint/revision operation without seeing held-out answers.
"""
from __future__ import annotations

import json

from tools import adaptive_logic_transfer as transfer


_FAMILIES = ("shrink", "expand", "remove", "add", "irrelevant_add",
             "revalue", "tie", "compound")
_IDS = ("P", "Q", "R", "S", "T")


def training_cases() -> tuple[transfer.AllocationCase, ...]:
    cases = []
    for variant in range(4):
        jobs = tuple(transfer.Job(identity, effort, value + 2 * variant)
                     for identity, effort, value in zip(
                         _IDS, (2, 3, 5, 1, 4), (7, 10, 13, 3, 9)))
        capacity = 8 + variant
        for family in _FAMILIES:
            extra = {}
            if family == "shrink":
                extra["new_capacity"] = 5 + variant
            elif family == "expand":
                extra["new_capacity"] = 12 + variant
            elif family == "remove":
                extra["remove"] = ("Q",)
            elif family == "add":
                extra["add"] = (transfer.Job("U", 2 + variant % 2, 12 + 2 * variant),)
            elif family == "irrelevant_add":
                extra["add"] = (transfer.Job("U", capacity + 2, 1),)
            elif family == "revalue":
                extra["replace"] = (transfer.Job("S", 1, 15 + 2 * variant),)
            elif family == "tie":
                # A changed value can create a tie; the oracle always applies
                # the documented lexicographic ID rule exactly.
                extra["replace"] = (transfer.Job("R", 5, 16 + 2 * variant),)
            elif family == "compound":
                extra.update(remove=("P",),
                             add=(transfer.Job("U", 2, 11 + 2 * variant),),
                             new_capacity=7 + variant)
            cases.append(transfer.AllocationCase(
                id=f"train-allocate-{family}-{variant}", jobs=jobs,
                capacity=capacity, **extra))
    return tuple(cases)


def validate_splits() -> dict[str, object]:
    train, held = training_cases(), transfer.allocation_cases()
    train_ids = {case.id for case in train}
    held_ids = {case.id for case in held}
    if len(train_ids) != len(train) or train_ids & held_ids:
        raise ValueError("allocation training IDs overlap held-out cases")
    train_prompts = {transfer.allocation_prompt(case) for case in train}
    held_prompts = {transfer.allocation_prompt(case) for case in held}
    if len(train_prompts) != len(train) or train_prompts & held_prompts:
        raise ValueError("allocation training prompts overlap held-out cases")
    train_job_ids = {job.id for case in train
                     for job in case.jobs + case.replace + case.add}
    held_job_ids = {job.id for case in held
                    for job in case.jobs + case.replace + case.add}
    if train_job_ids & held_job_ids:
        raise ValueError("allocation job labels overlap held-out cases")
    if {len(case.jobs) for case in train} & {len(case.jobs) for case in held}:
        raise ValueError("allocation initial job-count shapes overlap held-out cases")
    revised = sum(transfer.allocation_oracle(case)["revised"] for case in train)
    if revised == 0 or revised == len(train):
        raise ValueError("allocation training needs both changed and unchanged plans")
    return {"training": len(train), "held_out": len(held),
            "training_job_counts": sorted({len(case.jobs) for case in train}),
            "held_out_job_counts": sorted({len(case.jobs) for case in held}),
            "training_revised": revised, "training_unchanged": len(train) - revised}


def training_pairs() -> list[dict[str, str]]:
    validate_splits()
    return [{"kind": "reasoning", "skill": "allocation_revision",
             "case_id": case.id, "prompt": transfer.allocation_prompt(case),
             "completion": json.dumps(transfer.allocation_oracle(case),
                                      ensure_ascii=False, separators=(",", ":"))}
            for case in training_cases()]


__all__ = ["training_cases", "validate_splits", "training_pairs"]
