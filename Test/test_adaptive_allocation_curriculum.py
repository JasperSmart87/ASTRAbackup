"""Unseen allocation/replan shapes for the three-axis training corpus."""
from __future__ import annotations

import json

from tools import adaptive_allocation_curriculum as curriculum
from tools import adaptive_logic_transfer as transfer


def test_train_and_heldout_allocation_are_disjoint_and_oracle_checked():
    split = curriculum.validate_splits()
    assert split["training"] == 32
    assert split["held_out"] == 8
    assert split["training_job_counts"] == [5]
    assert split["held_out_job_counts"] == [3, 4]
    assert split["training_revised"] > 0 and split["training_unchanged"] > 0
    held_prompts = {transfer.allocation_prompt(case)
                    for case in transfer.allocation_cases()}
    rows = curriculum.training_pairs()
    assert all(row["kind"] == "reasoning" and row["skill"] == "allocation_revision"
               for row in rows)
    assert not held_prompts & {row["prompt"] for row in rows}
    for case, row in zip(curriculum.training_cases(), rows):
        assert json.loads(row["completion"]) == transfer.allocation_oracle(case)


def test_oracle_has_changed_and_unchanged_plans_after_updates():
    by_family = {}
    for case in curriculum.training_cases():
        family = case.id.removeprefix("train-allocate-").rsplit("-", 1)[0]
        by_family.setdefault(family, []).append(transfer.allocation_oracle(case))
    assert set(by_family) == {"shrink", "expand", "remove", "add",
                              "irrelevant_add", "revalue", "tie", "compound"}
    assert all(not answer["revised"] for answer in by_family["irrelevant_add"])
    assert any(answer["revised"] for answer in by_family["compound"])
