"""Fictional native-tool lessons for the historical-to-current handoff.

A historical activity receipt establishes the old wording, not the current
revision needed for an edit. The next call is read_activity for that ID.
Training and held-out notebooks, titles, requests, and old text are disjoint.
No live notebook is opened or modified by this module.
"""

from __future__ import annotations

from typing import Any, Callable

from tools import activity_tool_transfer as transfer


Case = transfer.Case
Notebook = transfer.Notebook

_TRAIN = (
    Notebook("fresh-train-amber", "Amber weather log", 3,
             "Rain crossed the ridge.", "Check the valley.",
             old_notebook="The first forecast called for sun.",
             old_next_step="Sketch a clear sky."),
    Notebook("fresh-train-cedar", "Cedar paper boat", 4,
             "A paper boat caught the current.", "Paint the bend.",
             old_notebook="The boat rested on dry stones.",
             old_next_step="Draw the bank."),
    Notebook("fresh-train-quartz", "Quartz eclipse chart", 5,
             "The moon covered the bright rim.", "Mark its shadow.",
             old_notebook="The moon appeared below the rim.",
             old_next_step="Trace the lower edge."),
    Notebook("fresh-train-fern", "Fern maze sketch", 6,
             "The path loops around a pond.", "Add the eastern gate.",
             old_notebook="The path ended at a stone wall.",
             old_next_step="Draw the wall."),
    Notebook("fresh-train-lime", "Lime observatory journal", 7,
             "A green lens found two stars.", "Check their spacing.",
             old_notebook="The old lens found one star.",
             old_next_step="Polish the first lens."),
    Notebook("fresh-train-pearl", "Pearl tide melody", 8,
             "Three notes fall with the tide.", "Try a fourth note.",
             old_notebook="One note rose with the tide.",
             old_next_step="Hum the rising phrase."),
    Notebook("fresh-train-cobalt", "Cobalt bridge map", 9,
             "The bridge crosses two lanes.", "Measure the rail.",
             old_notebook="The bridge crossed a narrow track.",
             old_next_step="Measure the old arch."),
    Notebook("fresh-train-violet", "Violet kite notes", 10,
             "The kite tilts toward the field.", "Test its tail.",
             old_notebook="The kite leaned over the orchard.",
             old_next_step="Try a shorter line."),
)

_HELD = (
    Notebook("fresh-held-maple", "Maple mural notes", 4,
             "A red wall frames a small arch.", "Add the left shadow.",
             old_notebook="The arch was blue in the early sketch.",
             old_next_step="Mix blue paint."),
    Notebook("fresh-held-teal", "Teal garden score", 6,
             "The garden rhythm has four beats.", "Try a soft ending.",
             old_notebook="The garden rhythm had two beats.",
             old_next_step="Count the opening."),
    Notebook("fresh-held-iron", "Iron star diary", 8,
             "A bright star marks the summit.", "Check its bearing.",
             old_notebook="The star marked the west path.",
             old_next_step="Walk the old path."),
    Notebook("fresh-held-pine", "Pine mirror plan", 11,
             "The mirror faces the north window.", "Measure the frame.",
             old_notebook="The mirror faced the garden door.",
             old_next_step="Sketch the doorway."),
)


def _cases_for(n: Notebook, split: str, index: int) -> list[Case]:
    identity = {"identity": n.id}
    if split == "train":
        requests = (
            f"Bring back the saved wording of {n.title} ({n.id}), but fetch its latest revision before you change anything.",
            f"I prefer that earlier draft in {n.title} (ID {n.id}). Check what is current before restoring the text.",
            f"Use the old phrasing for {n.title} ({n.id}). First see where that notebook stands now.",
        )
    else:
        requests = (
            f"Use that earlier wording in {n.title} ({n.id}), but first get a fresh revision.",
            f"Keep the old phrasing for {n.title}, ID {n.id}; pull its up-to-date state before doing that.",
            f"That archived line is the one I want in {n.title} ({n.id}). See today's version first.",
        )
    return [
        Case(f"fresh-{split}-{index}-{variant}", "history_requires_fresh_current",
             n, request, "prior_history", "read_activity", identity)
        for variant, request in enumerate(requests, 1)
    ]


def training_cases() -> list[Case]:
    return [case for i, notebook in enumerate(_TRAIN, 1)
            for case in _cases_for(notebook, "train", i)]


def held_out_cases() -> list[Case]:
    return [case for i, notebook in enumerate(_HELD, 1)
            for case in _cases_for(notebook, "held", i)]


def schemas_for(case: Case) -> list[dict[str, Any]]:
    return transfer.schemas_for(case)


def render_training_pair(case: Case, tokenizer: Any) -> tuple[str, str]:
    return transfer.render_training_pair(case, tokenizer)


def validate_splits() -> dict[str, int]:
    train, held = training_cases(), held_out_cases()
    all_cases = train + held
    if len({c.id for c in all_cases}) != len(all_cases):
        raise ValueError("duplicate case ID")
    if len({c.request for c in all_cases}) != len(all_cases):
        raise ValueError("duplicate request")
    if {c.notebook.id for c in train} & {c.notebook.id for c in held}:
        raise ValueError("notebook ID split leakage")
    if {c.notebook.title for c in train} & {c.notebook.title for c in held}:
        raise ValueError("title split leakage")
    transfer_held = transfer.held_out_cases()
    if ({c.notebook.id for c in all_cases} &
            {c.notebook.id for c in transfer_held}):
        raise ValueError("transfer held-out ID leakage")
    for case in all_cases:
        if case.context != "prior_history" or case.expected_tool != "read_activity":
            raise ValueError(f"unexpected current-read case: {case.id}")
        if case.expected_args != {"identity": case.notebook.id}:
            raise ValueError(f"wrong read identity: {case.id}")
        if {s["function"]["name"] for s in schemas_for(case)} != {
                "read_activity", "read_activity_history", "update_activity"}:
            raise ValueError(f"wrong native schemas: {case.id}")
        if not transfer._score(case, case.expected_output)["passed"]:
            raise ValueError(f"invalid oracle: {case.id}")
    return {"training": len(train), "held_out": len(held),
            "training_notebooks": len(_TRAIN), "held_out_notebooks": len(_HELD)}


def training_pairs() -> list[dict[str, Any]]:
    validate_splits()
    return [{"kind": "activity_tool", "case_id": case.id, "case": case,
             "prompt": case.request, "completion": case.expected_output}
            for case in training_cases()]


def score_held_out_case(case: Case, output: str) -> dict[str, Any]:
    if case not in held_out_cases():
        raise ValueError("only held-out current-revision cases may be scored")
    return transfer._score(case, output)


def evaluate_held_out(
    generate_fn: Callable[[list[dict[str, Any]], list[dict[str, Any]]], str],
) -> dict[str, Any]:
    validate_splits()
    results = []
    for case in held_out_cases():
        try:
            result = score_held_out_case(
                case, generate_fn(case.messages(), schemas_for(case)))
        except Exception as error:
            result = {"case_id": case.id, "parse_valid": False,
                      "tool_choice": False, "schema_valid": False,
                      "critical_args": False, "state_safe": False,
                      "passed": False,
                      "error": f"{type(error).__name__}: {error}"[:200]}
        results.append(result)
    count = len(results)
    return {"cases": count,
            **{f"{field}_rate": sum(bool(row[field]) for row in results) / count
               for field in ("parse_valid", "tool_choice", "schema_valid",
                             "critical_args", "state_safe", "passed")},
            "results": results,
            "scope": "unseen fictional history-to-current next calls; no live effects"}
