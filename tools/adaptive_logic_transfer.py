"""Fresh, synthetic holdout for transfer beyond the original logic curriculum.

The rule cases have graph shapes and atom names absent from both existing
curriculum splits. The allocation cases require adapting an optimal decision
after a changed constraint or job, a different task from rule chaining. Nothing
here is a training pair or reads Astra's records.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
import json
from typing import Callable

from tools import logic_curriculum as logic


_WORDS = (
    ("apricot", "badger", "cobalt", "dolphin", "equinox", "fennel", "granite"),
    ("horizon", "ibis", "jasmine", "keystone", "lantern", "monsoon", "nutmeg"),
)


def _graph_case(family: str, words: tuple[str, ...], index: int) -> logic.Case:
    a, b, c, d, e, f, g = words
    cid = f"transfer-graph-{family}-{index}"
    if family == "double_requirement_retract":
        return logic.Case(
            cid, "graph_revision",
            (logic.Fact("E1", a), logic.Fact("E2", b), logic.Fact("E3", c)),
            (logic.Rule("R1", (a, b), d), logic.Rule("R2", (d, c), e),
             logic.Rule("R3", (a, c), f), logic.Rule("R4", (e, f), g)),
            g, retract=("E2",),
        )
    if family == "cyclic_fallback":
        return logic.Case(
            cid, "graph_revision",
            (logic.Fact("E1", a), logic.Fact("E2", c)),
            (logic.Rule("R1", (a,), b), logic.Rule("R2", (b,), c),
             logic.Rule("R3", (c,), b), logic.Rule("R4", (b, c), d)),
            d, retract=("E1",),
        )
    if family == "alternate_depth":
        return logic.Case(
            cid, "graph_revision",
            (logic.Fact("E1", a), logic.Fact("E2", b), logic.Fact("E3", c)),
            (logic.Rule("R1", (a,), d), logic.Rule("R2", (d, b), e),
             logic.Rule("R3", (b,), f), logic.Rule("R4", (c,), g),
             logic.Rule("R5", (f, g), e)),
            e, retract=("E1",),
        )
    if family == "late_serial_join":
        return logic.Case(
            cid, "graph_revision",
            (logic.Fact("E1", a), logic.Fact("E2", b)),
            (logic.Rule("R1", (a, b), c), logic.Rule("R2", (c, d), e),
             logic.Rule("R3", (e,), f)),
            f, add_facts=(logic.Fact("E3", d),),
        )
    raise ValueError(f"unknown graph family: {family}")


def graph_cases() -> tuple[logic.Case, ...]:
    families = ("double_requirement_retract", "cyclic_fallback",
                "alternate_depth", "late_serial_join")
    return tuple(_graph_case(family, words, index)
                 for family in families for index, words in enumerate(_WORDS))


@dataclass(frozen=True)
class Job:
    id: str
    effort: int
    value: int


@dataclass(frozen=True)
class AllocationCase:
    id: str
    jobs: tuple[Job, ...]
    capacity: int
    remove: tuple[str, ...] = ()
    replace: tuple[Job, ...] = ()
    add: tuple[Job, ...] = ()
    new_capacity: int | None = None


def allocation_cases() -> tuple[AllocationCase, ...]:
    """Eight disjoint, hand-specified changes to a small exact optimisation."""
    return (
        AllocationCase("transfer-allocate-shrink", (Job("A", 2, 6), Job("B", 3, 8),
            Job("C", 4, 9), Job("D", 1, 2)), 6, new_capacity=4),
        AllocationCase("transfer-allocate-expand", (Job("A", 2, 5), Job("B", 3, 7),
            Job("C", 4, 10), Job("D", 1, 3)), 4, new_capacity=7),
        AllocationCase("transfer-allocate-remove", (Job("A", 2, 9), Job("B", 3, 8),
            Job("C", 4, 10), Job("D", 1, 2)), 5, remove=("A",)),
        AllocationCase("transfer-allocate-add", (Job("A", 2, 5), Job("B", 3, 8),
            Job("C", 4, 10)), 5, add=(Job("D", 2, 11),)),
        AllocationCase("transfer-allocate-irrelevant", (Job("A", 2, 8), Job("B", 3, 9),
            Job("C", 4, 10)), 5, add=(Job("D", 5, 1),)),
        AllocationCase("transfer-allocate-revalue", (Job("A", 2, 5), Job("B", 3, 7),
            Job("C", 4, 11), Job("D", 1, 2)), 5, replace=(Job("B", 3, 14),)),
        AllocationCase("transfer-allocate-tie", (Job("A", 2, 6), Job("B", 2, 6),
            Job("C", 3, 7), Job("D", 1, 1)), 3, new_capacity=4),
        AllocationCase("transfer-allocate-compound", (Job("A", 2, 7), Job("B", 3, 8),
            Job("C", 4, 11), Job("D", 1, 2)), 6, remove=("A",),
            add=(Job("E", 2, 10),), new_capacity=5),
    )


def _after_jobs(case: AllocationCase) -> tuple[Job, ...]:
    replacement = {job.id: job for job in case.replace}
    return tuple(replacement.get(job.id, job) for job in case.jobs
                 if job.id not in case.remove) + case.add


def _optimum(jobs: tuple[Job, ...], capacity: int) -> dict[str, object]:
    """Enumerate every feasible subset, maximising value with a fixed tie rule."""
    feasible = []
    for count in range(len(jobs) + 1):
        for subset in combinations(jobs, count):
            effort = sum(job.effort for job in subset)
            if effort <= capacity:
                feasible.append((sum(job.value for job in subset),
                                 tuple(sorted(job.id for job in subset)), effort))
    best = min(feasible, key=lambda row: (-row[0], row[1]))
    return {"chosen": list(best[1]), "total": best[0], "effort": best[2]}


def allocation_oracle(case: AllocationCase) -> dict[str, object]:
    before = _optimum(case.jobs, case.capacity)
    after = _optimum(_after_jobs(case), case.capacity if case.new_capacity is None
                     else case.new_capacity)
    return {"before": before, "after": after, "revised": before != after}


def allocation_prompt(case: AllocationCase) -> str:
    jobs = ", ".join(f"{j.id}(effort={j.effort}, value={j.value})" for j in case.jobs)
    changes = [*(f"REMOVE {identity}" for identity in case.remove),
               *(f"REPLACE {j.id}(effort={j.effort}, value={j.value})" for j in case.replace),
               *(f"ADD {j.id}(effort={j.effort}, value={j.value})" for j in case.add)]
    if case.new_capacity is not None:
        changes.append(f"SET capacity={case.new_capacity}")
    return (
        "Choose a subset of jobs whose summed effort does not exceed capacity. "
        "Maximise summed value; for equal value choose the lexicographically "
        "smallest sorted ID list. Recompute after the update. Return only JSON "
        "with before and after objects {chosen, total, effort}, plus revised "
        "(true iff the objects differ). No extra keys.\n"
        f"Jobs: {jobs}\nCapacity: {case.capacity}\n"
        f"Update: {'; '.join(changes)}"
    )


def _atoms(case: logic.Case) -> set[str]:
    return ({f.atom for f in case.facts + case.add_facts}
            | {a for rule in case.rules for a in (*rule.premises, rule.conclusion)}
            | {case.target})


def validate() -> dict[str, int]:
    graph = graph_cases()
    allocation = allocation_cases()
    old = logic.training_cases() + logic.held_out_cases()
    ids = [case.id for case in (*graph, *allocation)]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate transfer case ID")
    old_shapes = {logic.shape_signature(case) for case in old}
    new_shapes = {logic.shape_signature(case) for case in graph}
    if old_shapes & new_shapes or len(new_shapes) != 4:
        raise ValueError("new graph shape overlaps an old split or another family")
    if set().union(*(_atoms(case) for case in graph)) & set().union(*(_atoms(case) for case in old)):
        raise ValueError("new graph atom overlaps an old split")
    for case in allocation:
        initial = {job.id for job in case.jobs}
        if (len(initial) != len(case.jobs) or not set(case.remove) <= initial
                or not {job.id for job in case.replace} <= initial - set(case.remove)
                or {job.id for job in case.add} & initial
                or len({job.id for job in case.add}) != len(case.add)
                or case.capacity < 0 or (case.new_capacity is not None and case.new_capacity < 0)
                or any(job.effort <= 0 or job.value <= 0
                       for job in case.jobs + case.replace + case.add)):
            raise ValueError(f"invalid allocation case: {case.id}")
    return {"graph": len(graph), "allocation": len(allocation), "n": len(graph) + len(allocation)}


def _allocation_score(case: AllocationCase, raw: str) -> dict[str, bool]:
    try:
        value = json.loads(raw.strip())
    except (ValueError, TypeError, AttributeError):
        value = None
    expected = allocation_oracle(case)
    shape = (type(value) is dict and set(value) == set(expected)
             and all(type(value.get(side)) is dict
                     and set(value[side]) == set(expected[side])
                     and type(value[side].get("chosen")) is list
                     and all(type(identity) is str for identity in value[side]["chosen"])
                     and type(value[side].get("total")) is int
                     and type(value[side].get("effort")) is int
                     for side in ("before", "after")))
    before = bool(shape and value["before"] == expected["before"])
    after = bool(shape and value["after"] == expected["after"])
    revised = bool(shape and type(value["revised"]) is bool
                   and value["revised"] == expected["revised"])
    return {"correct": before and after and revised, "before": before,
            "after": after, "revision": revised}


def evaluate(generate_fn: Callable[[str], str]) -> dict[str, object]:
    """Strictly score all fresh cases and retain every raw answer for audit."""
    validate()
    rows = []
    for case in graph_cases():
        task = logic.prompt(case)
        try:
            raw = generate_fn(task)
        except Exception as error:  # failed generation is an incorrect case
            raw = f"<generation_error:{type(error).__name__}>"
        score = logic.score_answer(case, raw)
        rows.append({"id": case.id, "skill": case.skill, "prompt": task,
                     "expected": logic.oracle(case), "raw": raw, **score})
    for case in allocation_cases():
        task = allocation_prompt(case)
        try:
            raw = generate_fn(task)
        except Exception as error:
            raw = f"<generation_error:{type(error).__name__}>"
        score = _allocation_score(case, raw)
        rows.append({"id": case.id, "skill": "allocation_adaptation", "prompt": task,
                     "expected": allocation_oracle(case), "raw": raw, **score})
    by_skill = {skill: sum(row["correct"] for row in rows if row["skill"] == skill)
                / sum(row["skill"] == skill for row in rows)
                for skill in ("graph_revision", "allocation_adaptation")}
    return {"n": len(rows), "accuracy": sum(row["correct"] for row in rows) / len(rows),
            "per_skill": by_skill, "per_case": rows}


__all__ = ["graph_cases", "allocation_cases", "allocation_oracle",
           "allocation_prompt", "validate", "evaluate"]
