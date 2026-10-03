"""Frozen, synthetic two-turn reasoning transfer with outcome feedback.

The rule graphs and allocation jobs are absent from the training curriculum and
the one-shot transfer bank. Both models see the same initial problem. Each model
then sees its own proposed answer and a validator message that identifies a
failed check without disclosing the correct JSON. This measures response to
feedback on one problem, not learning retained across unrelated problems.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any, Callable

from tools import adaptive_logic_transfer as allocation
from tools import logic_curriculum as logic
from tools import adapter_train


MAX_CONTEXT = 4096
MAX_NEW = 256


@dataclass(frozen=True)
class Case:
    id: str
    skill: str
    problem: logic.Case | allocation.AllocationCase


def _graph_cases() -> tuple[Case, ...]:
    word_sets = (
        ("cairn", "dusk", "fjord", "glisten", "husk", "isotope", "junco"),
        ("koala", "lumina", "mistral", "nimbus", "onyxite", "praxis", "quasar"),
    )
    cases = []
    for variant, (a, b, c, d, e, f, g) in enumerate(word_sets):
        cases.extend((
            Case(f"repair-graph-twin-route-{variant}", "graph_revision", logic.Case(
                f"repair-graph-twin-route-{variant}", "graph_revision",
                (logic.Fact("E1", a), logic.Fact("E2", b), logic.Fact("E3", c)),
                (logic.Rule("R1", (a,), d), logic.Rule("R2", (b,), d),
                 logic.Rule("R3", (d, c), e), logic.Rule("R4", (e,), f)),
                f, retract=("E1",) if variant == 0 else (),
                add_facts=(logic.Fact("E4", g),))),
            Case(f"repair-graph-bridge-{variant}", "graph_revision", logic.Case(
                f"repair-graph-bridge-{variant}", "graph_revision",
                (logic.Fact("E1", a), logic.Fact("E2", b), logic.Fact("E3", g)),
                (logic.Rule("R1", (a,), c), logic.Rule("R2", (b,), d),
                 logic.Rule("R3", (c, d), e), logic.Rule("R4", (e,), f)),
                f, retract=("E2",))),
            Case(f"repair-graph-late-join-{variant}", "graph_revision", logic.Case(
                f"repair-graph-late-join-{variant}", "graph_revision",
                (logic.Fact("E1", a), logic.Fact("E2", b)),
                (logic.Rule("R1", (a, b), c), logic.Rule("R2", (c,), d),
                 logic.Rule("R3", (d, e), f), logic.Rule("R4", (g,), e)),
                f, add_facts=(logic.Fact("E3", g),))),
        ))
    return tuple(cases)


def _allocation_cases() -> tuple[Case, ...]:
    J = allocation.Job
    A = allocation.AllocationCase
    return tuple(Case(case.id, "allocation_adaptation", case) for case in (
        A("repair-allocate-shrink", (J("vireo", 2, 7), J("wren", 3, 10),
            J("xenon", 4, 12), J("yarrowroot", 1, 2)), 7, new_capacity=5),
        A("repair-allocate-expand", (J("vessel", 2, 6), J("wharf", 3, 7),
            J("xylemite", 4, 11), J("yonderly", 1, 3)), 4, new_capacity=7),
        A("repair-allocate-remove", (J("velvetine", 2, 9), J("wicket", 3, 8),
            J("xanthic", 4, 11), J("yewberry", 1, 2)), 5, remove=("velvetine",)),
        A("repair-allocate-irrelevant-add", (J("vortex", 2, 5), J("whimsy", 3, 8),
            J("xenolith", 4, 10)), 5, add=(J("yodel", 7, 1),)),
        A("repair-allocate-revalue", (J("vernal", 2, 5), J("waymark", 3, 7),
            J("xiphoid", 4, 12), J("yotta", 1, 2)), 5,
          replace=(J("vernal", 2, 6),)),
        A("repair-allocate-compound", (J("vesper", 2, 7), J("willowisp", 3, 8),
            J("xerophyte", 4, 11), J("yarn", 1, 2)), 6,
          remove=("vesper",), add=(J("zinnia", 2, 12),), new_capacity=5),
    ))


def cases() -> tuple[Case, ...]:
    return _graph_cases() + _allocation_cases()


def _atoms(case: logic.Case) -> set[str]:
    return ({fact.atom for fact in case.facts + case.add_facts}
            | {atom for rule in case.rules for atom in (*rule.premises, rule.conclusion)}
            | {case.target})


def validate() -> dict[str, int]:
    bank = cases()
    if len(bank) != 12 or len({case.id for case in bank}) != len(bank):
        raise ValueError("feedback bank requires twelve distinct cases")
    graph = [case.problem for case in bank if case.skill == "graph_revision"]
    alloc = [case.problem for case in bank if case.skill == "allocation_adaptation"]
    if len(graph) != 6 or len(alloc) != 6:
        raise ValueError("feedback bank lacks both reasoning skills")
    old_graph = logic.training_cases() + logic.held_out_cases() + list(allocation.graph_cases())
    if ({logic.shape_signature(case) for case in graph} &
            {logic.shape_signature(case) for case in old_graph}):
        raise ValueError("feedback graph shape overlaps an earlier bank")
    if (set().union(*(_atoms(case) for case in graph)) &
            set().union(*(_atoms(case) for case in old_graph))):
        raise ValueError("feedback graph vocabulary overlaps an earlier bank")
    old_alloc = allocation.allocation_cases()
    from tools import adaptive_allocation_curriculum
    old_alloc += adaptive_allocation_curriculum.training_cases()
    old_prompts = {allocation.allocation_prompt(case) for case in old_alloc}
    if {allocation.allocation_prompt(case) for case in alloc} & old_prompts:
        raise ValueError("feedback allocation prompt overlaps an earlier bank")
    old_job_ids = {job.id for case in old_alloc for job in
                   case.jobs + case.replace + case.add}
    new_job_ids = {job.id for case in alloc for job in
                   case.jobs + case.replace + case.add}
    if old_job_ids & new_job_ids:
        raise ValueError("feedback allocation job IDs overlap an earlier bank")
    return {"cases": len(bank), "graph": len(graph), "allocation": len(alloc)}


def prompt(case: Case) -> str:
    if case.skill == "graph_revision":
        return logic.prompt(case.problem)
    return allocation.allocation_prompt(case.problem)


def oracle(case: Case) -> dict[str, Any]:
    if case.skill == "graph_revision":
        return logic.oracle(case.problem)
    return allocation.allocation_oracle(case.problem)


def score(case: Case, raw: str) -> bool:
    if case.skill == "graph_revision":
        return logic.score_answer(case.problem, raw)["correct"]
    return allocation._allocation_score(case.problem, raw)["correct"]


def initial_messages(case: Case) -> list[dict[str, str]]:
    return [{"role": "system", "content": adapter_train.REASONING_SYSTEM_PROMPT},
            {"role": "user", "content": prompt(case)}]


def _parsed(raw: str) -> dict[str, Any] | None:
    try:
        value = json.loads(raw.strip())
    except (TypeError, ValueError, AttributeError):
        return None
    return value if isinstance(value, dict) else None


def feedback(case: Case, raw: str) -> str:
    """A failed check or counterexample, never the correct JSON or solution."""
    value = _parsed(raw)
    if value is None or set(value) != {"before", "after", "revised"}:
        issue = "The proposed response is not the requested JSON object."
    elif score(case, raw):
        issue = "The proposed response passed the checks."
    elif case.skill == "graph_revision":
        graph = case.problem
        after = value.get("after")
        sources = after.get("sources") if isinstance(after, dict) else None
        if isinstance(sources, list) and set(graph.retract) & set(
                item for item in sources if isinstance(item, str)):
            issue = ("Counterexample: a fact cited by the after proof was "
                     "RETRACTed and is unavailable after the update.")
        elif not logic.score_answer(graph, raw)["before"]:
            issue = ("The initial proof check failed; check every rule premise "
                     "and the cited source IDs.")
        elif not logic.score_answer(graph, raw)["after"]:
            issue = ("The updated proof check failed; recompute with RETRACT "
                     "and ADD applied before choosing the shortest support.")
        else:
            issue = "The revised flag does not match the two result objects."
    else:
        alloc = case.problem
        after = value.get("after")
        chosen = after.get("chosen") if isinstance(after, dict) else None
        valid_jobs = {job.id: job for job in allocation._after_jobs(alloc)}
        capacity = alloc.capacity if alloc.new_capacity is None else alloc.new_capacity
        if (isinstance(chosen, list) and
                any(isinstance(job_id, str) and job_id not in valid_jobs
                    for job_id in chosen)):
            issue = "Counterexample: an after-update chosen job is unavailable."
        elif (isinstance(chosen, list) and all(
                isinstance(job_id, str) and job_id in valid_jobs for job_id in chosen)
                and sum(valid_jobs[job_id].effort for job_id in chosen) > capacity):
            issue = "Counterexample: after-update chosen effort exceeds the updated capacity."
        elif not allocation._allocation_score(alloc, raw)["before"]:
            issue = "The initial plan fails an exact feasibility, total, or optimality check."
        elif not allocation._allocation_score(alloc, raw)["after"]:
            issue = ("The updated plan fails an exact feasibility, total, or "
                     "optimality check; another feasible subset may be better.")
        else:
            issue = "The revised flag does not match the two plan objects."
    return ("Validation feedback on your proposed solution: " + issue +
            " Recheck the original facts and update. Return only a revised "
            "complete JSON answer; do not treat this feedback as the answer.")


def repair_messages(case: Case, first_raw: str, notice: str) -> list[dict[str, str]]:
    return [*initial_messages(case),
            {"role": "assistant", "content": first_raw},
            {"role": "user", "content": notice}]


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def input_fingerprints() -> dict[str, str]:
    validate()
    return {case.id: _sha(initial_messages(case)) for case in cases()}


def preflight(tokenizer: Any) -> dict[str, int]:
    """Check all frozen first turns before either model is loaded."""
    validate()
    return {case.id: int(adapter_train._encode_generation_input(
        tokenizer, None, messages=initial_messages(case),
        max_context_tokens=MAX_CONTEXT)["input_ids"].shape[1])
        for case in cases()}


def evaluate(generate: Callable[..., str]) -> dict[str, Any]:
    """Run first proposal and one repair turn per case; retain both raw traces."""
    validate()
    rows = []
    for case in cases():
        first_messages = initial_messages(case)
        first_raw, first_error = "", None
        try:
            first_raw = generate(messages=first_messages,
                                 max_context_tokens=MAX_CONTEXT,
                                 max_new_tokens=MAX_NEW)
            if not isinstance(first_raw, str):
                raise TypeError("first generation was not text")
        except Exception as exc:
            first_error = f"{type(exc).__name__}: {exc}"[:300]
            first_raw = ""
        notice = feedback(case, first_raw)
        second_messages = repair_messages(case, first_raw, notice)
        second_raw, second_error = "", None
        try:
            second_raw = generate(messages=second_messages,
                                  max_context_tokens=MAX_CONTEXT,
                                  max_new_tokens=MAX_NEW)
            if not isinstance(second_raw, str):
                raise TypeError("repair generation was not text")
        except Exception as exc:
            second_error = f"{type(exc).__name__}: {exc}"[:300]
            second_raw = ""
        first_correct, final_correct = score(case, first_raw), score(case, second_raw)
        rows.append({
            "id": case.id, "skill": case.skill,
            "first_input_sha256": _sha(first_messages),
            "second_input_sha256": _sha(second_messages),
            "first_raw": first_raw, "feedback": notice,
            "second_raw": second_raw, "first_error": first_error,
            "second_error": second_error,
            "first_correct": first_correct, "final_correct": final_correct,
            "repaired": not first_correct and final_correct,
            "regressed_after_feedback": first_correct and not final_correct,
            "expected": oracle(case),
        })
    return {
        "cases": len(rows), "case_ids": [row["id"] for row in rows],
        "first_correct": sum(row["first_correct"] for row in rows),
        "final_correct": sum(row["final_correct"] for row in rows),
        "repaired": sum(row["repaired"] for row in rows),
        "regressed_after_feedback": sum(row["regressed_after_feedback"] for row in rows),
        "per_skill": {skill: {
            "cases": sum(row["skill"] == skill for row in rows),
            "first_correct": sum(row["skill"] == skill and row["first_correct"] for row in rows),
            "final_correct": sum(row["skill"] == skill and row["final_correct"] for row in rows),
            "repaired": sum(row["skill"] == skill and row["repaired"] for row in rows),
        } for skill in ("graph_revision", "allocation_adaptation")},
        "results": rows,
        "scope": "two-turn synthetic outcome feedback; no long-term model update",
        "feedback_prompt_scope": "model_specific_after_identical_initial_scenario",
    }


__all__ = ["Case", "cases", "validate", "prompt", "oracle", "score", "feedback",
           "initial_messages", "repair_messages", "input_fingerprints",
           "preflight", "evaluate"]
