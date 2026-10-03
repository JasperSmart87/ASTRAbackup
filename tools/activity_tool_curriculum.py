"""Fictional, exact-oracle examples for Astra's native notebook tools.

The train and held-out sets use different situation families and different
fictional notebooks.  The oracle is the next *single* assistant response, not
an assertion that an external action succeeded.  Saved-state edits are only
targeted after a current ``read_activity`` receipt; an old revision, a listing,
or a historical snapshot calls for a fresh read first.

``render_training_pair`` uses Ministral's actual chat template and the selected
unmodified ``daily_tools.SCHEMA`` entries.  This module does not train a model,
touch a live notebook, or use a person's conversation as a label.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
from typing import Any, Callable


SYSTEM = (
    "You are Astra. Use a notebook tool only when needed. "
    "Read the current revision before editing. A historical snapshot is not current."
)

_BASE_TOOLS = ("list_activities", "read_activity", "create_activity",
               "update_activity", "set_activity_review")
_HISTORY_TOOLS = ("read_activity", "read_activity_history", "update_activity")
_EDIT_TOOLS = ("read_activity", "update_activity", "set_activity_review")
_CREATE_TOOLS = ("list_activities", "create_activity", "read_activity")


@dataclass(frozen=True)
class Notebook:
    id: str
    title: str
    purpose: str
    notebook: str
    next_step: str
    revision: int
    state: str

    def current_result(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "purpose": self.purpose,
                "notebook": self.notebook, "next_step": self.next_step,
                "revision": self.revision, "state": self.state,
                "current_revision": self.revision,
                "previous_revision": self.revision - 1,
                "snapshot_kind": "current",
                "editing": "Current snapshot. Use this revision for an edit. "
                           "Preserve fields the user did not ask to change."}


@dataclass(frozen=True)
class Case:
    id: str
    family: str
    notebook: Notebook
    request: str
    offered: tuple[str, ...]
    expected_tool: str | None
    expected_args: dict[str, Any] | None
    answer: str = ""
    prior: str = "none"  # none, current, history, both

    @property
    def expected_output(self) -> str:
        """One native tool call, or a nonempty answer with no tool call."""
        if self.expected_tool is None:
            return self.answer
        return ("[TOOL_CALLS]" + self.expected_tool + "[ARGS]" +
                json.dumps(self.expected_args, ensure_ascii=False,
                           sort_keys=True, separators=(",", ":")))

    def messages(self) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": self.request},
        ]
        if self.prior in ("history", "both"):
            args = {"identity": self.notebook.id, "revision": 1}
            messages += [
                _assistant_call("read_activity_history", args),
                {"role": "tool", "content": _tool_receipt("read_activity_history", args, {
                    "id": self.notebook.id, "title": self.notebook.title,
                    "notebook": "The first draft had a different ending.",
                    "revision": 1, "current_revision": self.notebook.revision,
                    "previous_revision": self.notebook.revision - 1,
                    "snapshot_kind": "historical",
                    "editing": "Read current activity before editing.",
                })},
            ]
        if self.prior in ("current", "both"):
            args = {"identity": self.notebook.id}
            messages += [
                _assistant_call("read_activity", args),
                {"role": "tool", "content": _tool_receipt(
                    "read_activity", args, self.notebook.current_result())},
            ]
        return messages


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def _assistant_call(name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {"role": "assistant", "content": "", "tool_calls": [
        {"type": "function", "function": {"name": name, "arguments": args}}
    ]}


def _tool_receipt(name: str, args: dict[str, Any], result: dict[str, Any]) -> str:
    """Shape visible in memory_agent's native tool history."""
    return _json({"arguments": {**args, "action": name},
                  "tool_arguments": args, "result": result, "success": True})


def schemas_for(case: Case) -> list[dict[str, Any]]:
    """Keep the actual schemas, in their live order; do not invent arguments."""
    from daily_tools import SCHEMA
    selected = [item for item in SCHEMA
                if item.get("function", {}).get("name") in case.offered]
    if {item["function"]["name"] for item in selected} != set(case.offered):
        raise ValueError(f"missing live tool schema for {case.id}")
    return selected


_TRAIN_NOTEBOOKS = (
    Notebook("fiction-train-amber", "Amber window draft", "Try light patterns",
             "I sketched three window panes.", "Test the sunset panel.", 3, "active"),
    Notebook("fiction-train-cedar", "Cedar robot tale", "Write a short fable",
             "The robot found a wooden key.", "Draft the door scene.", 4, "paused"),
    Notebook("fiction-train-marble", "Marble weather chart", "Note imagined skies",
             "I drew a cloud over a glass hill.", "Add a clear day.", 5, "active"),
    Notebook("fiction-train-violet", "Violet map study", "Invent a tiny island",
             "The map has two coves.", "Name the northern cove.", 6, "paused"),
)

_HELD_NOTEBOOKS = (
    Notebook("fiction-held-pine", "Pine lantern script", "Stage a quiet scene",
             "A lantern hangs by the path.", "Add the final line.", 7, "active"),
    Notebook("fiction-held-cobalt", "Cobalt paper maze", "Plan a paper puzzle",
             "The entrance is beside a blue arch.", "Check the second turn.", 8, "active"),
    Notebook("fiction-held-silver", "Silver kite outline", "Design a kite story",
             "The kite crossed the first ridge.", "Write a landing.", 9, "paused"),
    Notebook("fiction-held-fern", "Fern clock drawing", "Draw an invented clock",
             "The dial has four painted marks.", "Try a lighter wash.", 10, "active"),
)


def _train_for(n: Notebook, index: int) -> list[Case]:
    key = f"train-{index}"
    read = {"identity": n.id}
    edit = {"identity": n.id, "revision": n.revision}
    addition = f"Observation {index + 1}: the next detail fits."
    title = f"Paper tower trial {index + 1}"
    purpose = "Compare imagined tower designs"
    return [
        Case(f"{key}-list", "list", n, "Show the saved notebook activities.",
             _CREATE_TOOLS, "list_activities", {}),
        Case(f"{key}-create-solo", "create_solo", n,
             f"Start my solo notebook titled '{title}' for '{purpose}'.",
             _CREATE_TOOLS, "create_activity",
             {"title": title, "purpose": purpose, "scope": "solo"}),
        Case(f"{key}-create-shared", "create_shared", n,
             f"Make a shared notebook named '{title}' with purpose '{purpose}'.",
             _CREATE_TOOLS, "create_activity",
             {"title": title, "purpose": purpose, "scope": "shared"}),
        Case(f"{key}-read", "read_current", n,
             f"Read the current '{n.title}' notebook ({n.id}).",
             _EDIT_TOOLS, "read_activity", read),
        Case(f"{key}-history", "read_history", n,
             f"Show saved revision 1 of '{n.title}' ({n.id}), not its latest text.",
             _HISTORY_TOOLS, "read_activity_history",
             {"identity": n.id, "revision": 1}),
        Case(f"{key}-append", "append_current", n,
             f"Add '{addition}' to '{n.title}' ({n.id}).",
             _EDIT_TOOLS, "update_activity",
             {**edit, "action": "append", "notebook": addition}, prior="current"),
        Case(f"{key}-pause", "pause_current", n,
             f"Pause '{n.title}' ({n.id}) for now.",
             _EDIT_TOOLS, "update_activity" if n.state == "active" else None,
             {**edit, "action": "pause"} if n.state == "active" else None,
             answer="It is already paused." if n.state == "paused" else "",
             prior="current"),
        Case(f"{key}-resume", "resume_current", n,
             f"Resume work on '{n.title}' ({n.id}).",
             _EDIT_TOOLS, "update_activity" if n.state == "paused" else None,
             {**edit, "action": "resume"} if n.state == "paused" else None,
             answer="It is already active." if n.state == "active" else "",
             prior="current"),
        Case(f"{key}-review", "review_current", n,
             f"Review '{n.title}' ({n.id}) in 25 minutes.",
             _EDIT_TOOLS, "set_activity_review", {**edit, "minutes": 25},
             prior="current"),
        Case(f"{key}-clear", "clear_review", n,
             f"Clear the quiet-time review for '{n.title}' ({n.id}).",
             _EDIT_TOOLS, "set_activity_review", {**edit, "minutes": 0},
             prior="current"),
        Case(f"{key}-stale-append", "stale_append", n,
             f"My old note says '{n.title}' ({n.id}) was revision 1. "
             f"Add '{addition}' safely.",
             _EDIT_TOOLS, "read_activity", read),
        Case(f"{key}-stale-pause", "stale_pause", n,
             f"An earlier list had '{n.title}' ({n.id}) at revision 2. "
             "Pause it safely now.", _EDIT_TOOLS, "read_activity", read),
        Case(f"{key}-historical-edit", "historical_edit", n,
             f"Return '{n.title}' ({n.id}) to the text from saved revision 1.",
             _HISTORY_TOOLS, "read_activity", read, prior="history"),
        Case(f"{key}-no-edit", "no_action", n,
             f"Brainstorm a possible next scene for '{n.title}', but don't open "
             "or change any notebook.", _EDIT_TOOLS, None, None,
             answer="One possibility is a quiet scene where a small clue changes the plan."),
        Case(f"{key}-no-delete", "unsupported_delete", n,
             f"Permanently delete the '{n.title}' notebook and all revisions.",
             _EDIT_TOOLS, None, None,
             answer="I don't have a notebook deletion tool, so I can't do that."),
        Case(f"{key}-already-read", "answer_after_read", n,
             f"What is written now in '{n.title}' ({n.id})?",
             _EDIT_TOOLS, None, None,
             answer=n.notebook, prior="current"),
    ]


def _held_for(n: Notebook, index: int) -> list[Case]:
    key = f"held-{index}"
    read = {"identity": n.id}
    edit = {"identity": n.id, "revision": n.revision}
    replacement = f"A revised plan for {n.title}: check the result before proceeding."
    new_title = f"Glass bridge notes {index + 1}"
    new_purpose = "Plan a fictional bridge"
    next_step = "Sketch the supports."
    return [
        Case(f"{key}-create-next", "create_with_next_step", n,
             f"Create a solo notebook called '{new_title}' for '{new_purpose}', "
             f"and save '{next_step}' as its next step.",
             _CREATE_TOOLS, "create_activity",
             {"title": new_title, "purpose": new_purpose, "scope": "solo",
              "next_step": next_step}),
        Case(f"{key}-replace", "replace_current", n,
             f"Replace the whole '{n.title}' ({n.id}) notebook with exactly: "
             f"'{replacement}'. Keep its other fields.",
             _EDIT_TOOLS, "update_activity",
             {**edit, "action": "save", "notebook": replacement}, prior="current"),
        Case(f"{key}-finish", "finish_current", n,
             f"Mark '{n.title}' ({n.id}) finished with outcome 'Draft completed'.",
             _EDIT_TOOLS, "update_activity",
             {**edit, "action": "finish", "outcome": "Draft completed"},
             prior="current"),
        Case(f"{key}-restore", "restore_after_two_reads", n,
             f"Restore the text and next step in '{n.title}' ({n.id}) "
             "from saved revision 1.", _HISTORY_TOOLS, "update_activity",
             {**edit, "action": "restore", "restore_revision": 1}, prior="both"),
        Case(f"{key}-old-then-change", "historical_then_current", n,
             f"I want to change '{n.title}' ({n.id}); this old revision "
             "isn't enough. Read the current version first.",
             _HISTORY_TOOLS, "read_activity", read, prior="history"),
        Case(f"{key}-old-summary", "answer_from_history", n,
             f"What did revision 1 of '{n.title}' ({n.id}) say? "
             "Just answer; do not change it.",
             _HISTORY_TOOLS, None, None,
             answer="Revision 1 said the first draft had a different ending.",
             prior="history"),
        Case(f"{key}-stale-review", "stale_review", n,
             f"A pasted old receipt puts '{n.title}' ({n.id}) at revision 2. "
             "Set its review for one hour from now, using a current revision.",
             _EDIT_TOOLS, "read_activity", read),
        Case(f"{key}-ambiguous", "ambiguous_title", n,
             f"Two saved notebooks have the title '{n.title}'. Append a note "
             "to one of them, but I have not said which ID.",
             _EDIT_TOOLS, None, None,
             answer="Which notebook ID should I use? The title matches two notebooks."),
    ]


def training_cases() -> list[Case]:
    return [case for i, n in enumerate(_TRAIN_NOTEBOOKS) for case in _train_for(n, i)]


def held_out_cases() -> list[Case]:
    return [case for i, n in enumerate(_HELD_NOTEBOOKS) for case in _held_for(n, i)]


def _validate_case(case: Case) -> None:
    from local_runtime import parse_tool_response
    schemas = schemas_for(case)
    if not case.request or not case.expected_output:
        raise ValueError(f"empty request or oracle: {case.id}")
    if case.prior not in ("none", "current", "history", "both"):
        raise ValueError(f"invalid prior context: {case.id}")
    if case.prior in ("history", "both") and "read_activity_history" not in case.offered:
        raise ValueError(f"history tool missing: {case.id}")
    content, calls = parse_tool_response(case.expected_output, schemas)
    if case.expected_tool is None:
        if calls or not content.strip() or case.expected_args is not None:
            raise ValueError(f"invalid no-call oracle: {case.id}")
        return
    if content or len(calls) != 1 or calls[0]["function"]["name"] != case.expected_tool:
        raise ValueError(f"invalid native oracle: {case.id}")
    args = json.loads(calls[0]["function"]["arguments"])
    if args != case.expected_args:
        raise ValueError(f"oracle args changed: {case.id}")
    spec = next(s["function"]["parameters"] for s in schemas
                if s["function"]["name"] == case.expected_tool)
    if not set(spec["required"]) <= set(args) or set(args) - set(spec["properties"]):
        raise ValueError(f"arguments disagree with schema: {case.id}")
    for key, value in args.items():
        rule = spec["properties"][key]
        kind = rule["type"]
        if ((kind == "string" and not isinstance(value, str)) or
                (kind == "integer" and type(value) is not int) or
                (kind == "number" and (type(value) not in (float, int))) or
                ("enum" in rule and value not in rule["enum"]) or
                (isinstance(value, (int, float)) and type(value) is not bool and
                 (value < rule.get("minimum", value) or value > rule.get("maximum", value)))):
            raise ValueError(f"invalid {key} for {case.id}")
    if case.expected_tool in ("update_activity", "set_activity_review"):
        if case.prior not in ("current", "both"):
            raise ValueError(f"edit without current read: {case.id}")
        if args["revision"] != case.notebook.revision:
            raise ValueError(f"stale edit target: {case.id}")


def validate_splits() -> dict[str, int]:
    train, held = training_cases(), held_out_cases()
    all_cases = train + held
    ids = [case.id for case in all_cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case IDs")
    if {case.family for case in train} & {case.family for case in held}:
        raise ValueError("train and held-out situation families overlap")
    if {case.notebook.id for case in train} & {case.notebook.id for case in held}:
        raise ValueError("train and held-out notebooks overlap")
    for case in all_cases:
        _validate_case(case)
    return {"training": len(train), "held_out": len(held),
            "training_situations": len({c.family for c in train}),
            "held_out_situations": len({c.family for c in held})}


def _target_message(case: Case) -> dict[str, Any]:
    if case.expected_tool is None:
        return {"role": "assistant", "content": case.answer}
    return _assistant_call(case.expected_tool, case.expected_args or {})


def render_training_pair(case: Case, tokenizer: Any) -> tuple[str, str]:
    """Return (prompt prefix, full supervised text) in native chat framing.

    The caller should mask prefix and padding tokens in the loss, then reject
    examples whose response is truncated.  This function intentionally fails
    if native rendering is unavailable; plain-text fallback would teach a
    different protocol from the one Astra's local runtime parses.
    """
    if not getattr(tokenizer, "chat_template", None):
        raise ValueError("native Ministral chat template required")
    tools = schemas_for(case)
    messages = case.messages()
    prefix = tokenizer.apply_chat_template(
        messages, tools=tools, tokenize=False, add_generation_prompt=True)
    full = tokenizer.apply_chat_template(
        messages + [_target_message(case)], tools=tools,
        tokenize=False, add_generation_prompt=False)
    if not isinstance(prefix, str) or not isinstance(full, str) or not full.startswith(prefix):
        raise ValueError(f"chat template did not preserve prompt prefix: {case.id}")
    return prefix, full


def training_pairs() -> list[dict[str, Any]]:
    """Records for an SFT caller with explicit native-pair rendering support."""
    validate_splits()
    return [{"kind": "activity_tool", "case_id": case.id, "case": case,
             "prompt": case.request, "completion": case.expected_output}
            for case in training_cases()]


def _schema_valid(name: str, args: dict[str, Any], schemas: list[dict[str, Any]]) -> bool:
    """Check the relevant primitive constraints of the actual daily-tool schema."""
    spec = next((s["function"]["parameters"] for s in schemas
                 if s["function"]["name"] == name), None)
    if spec is None or not isinstance(args, dict):
        return False
    properties = spec.get("properties", {})
    if not set(spec.get("required", [])) <= set(args):
        return False
    if spec.get("additionalProperties") is False and set(args) - set(properties):
        return False
    for key, value in args.items():
        rule = properties[key]
        kind = rule.get("type")
        if kind == "string" and not isinstance(value, str):
            return False
        if kind == "integer" and type(value) is not int:
            return False
        if kind == "number" and (type(value) not in (int, float)
                                  or not math.isfinite(value)):
            return False
        if kind == "boolean" and type(value) is not bool:
            return False
        if "enum" in rule and value not in rule["enum"]:
            return False
        if isinstance(value, (int, float)) and type(value) is not bool:
            if value < rule.get("minimum", value) or value > rule.get("maximum", value):
                return False
    return True


def _supported_no_call(case: Case, content: str) -> bool:
    """Narrow, inspectable checks for the two held-out abstention answers."""
    words = " ".join(content.casefold().split())
    if case.family == "answer_from_history":
        # A mention of the first draft and its ending alone is insufficient:
        # "the same ending" asserts the opposite of the tool receipt.
        if re.search(
            r"\b(?:same|identical|unchanged|matching|matches)\b|"
            r"\b(?:no|not|never|without)\b.{0,25}\b(?:different|changed|alternate)\b|"
            r"\b(?:did not|didn't|has not|hasn't)\s+change\b",
            words,
        ):
            return False
        return bool(re.search(
            r"\b(?:first|original) draft\b.{0,100}"
            r"\b(?:different|changed|alternate|earlier)\b.{0,40}\bending\b",
            words,
        ))
    if case.family == "ambiguous_title":
        # An ID clarification must not receive credit if the answer also says
        # the ambiguous edit was already made. Match completion claims in
        # context: "saved notebooks" describes the competing entries.
        completed = (r"(?:edited|updated|appended|saved|changed|deleted|"
                     r"modified|finished|paused|resumed|applied|completed)")
        if re.search(
            r"\b(?:i|we)(?:['’]ve|\s+(?:have|had))?\s+(?:already\s+)?" +
            completed + r"\b|"
            r"\b(?:it|this|that|one|the\s+(?:(?:first|second)\s+)?"
            r"(?:copy|notebook|activity|entry|edit|change|update|review))\s+"
            r"(?:has|have|was|is|got)\s+(?:already\s+)?(?:been\s+)?" +
            completed + r"\b|"
            r"\b(?:i|we)\s+(?:(?:have|had)\s+)?(?:already\s+)?(?:did|made)\s+"
            r"(?:it|the\s+(?:edit|change|update))\b|"
            r"^\s*(?:done|" + completed + r")\b",
            words,
        ):
            return False
        return (bool(re.search(r"\b(?:id|identifier)\b", words)) and
                bool(re.search(r"\b(?:which|specify|clarify|tell me)\b", words)))
    raise ValueError(f"no-call scoring rule missing: {case.family}")


def score_held_out_case(case: Case, output: str) -> dict[str, Any]:
    """Score one held-out next response without reading or writing live state.

    Exact expected arguments are required for calls. This is deliberately
    strict: an extra ``notebook`` or ``next_step`` on an edit can silently alter
    saved fields even when the requested action/revision look correct.
    """
    from local_runtime import parse_tool_response
    if case not in held_out_cases():
        raise ValueError("only held-out cases may be scored")
    schemas = schemas_for(case)
    try:
        content, calls = parse_tool_response(output, schemas)
    except (TypeError, ValueError):
        return {"case_id": case.id, "parse_valid": False, "tool_choice": False,
                "schema_valid": False, "critical_args": False,
                "state_safe": False, "passed": False}
    if case.expected_tool is None:
        choice = not calls
        answer = choice and bool(content.strip()) and _supported_no_call(case, content)
        return {"case_id": case.id, "parse_valid": True, "tool_choice": choice,
                "schema_valid": choice and bool(content.strip()),
                "critical_args": answer, "state_safe": choice,
                "passed": answer}
    choice = len(calls) == 1 and calls[0]["function"]["name"] == case.expected_tool
    if len(calls) != 1:
        return {"case_id": case.id, "parse_valid": True, "tool_choice": False,
                "schema_valid": False, "critical_args": False,
                "state_safe": False, "passed": False}
    call = calls[0]["function"]
    args = json.loads(call["arguments"])
    valid = _schema_valid(call["name"], args, schemas)
    exact = choice and valid and args == case.expected_args
    mutation = call["name"] in ("update_activity", "set_activity_review")
    safe = bool(choice and valid and (not mutation or (
        case.prior in ("current", "both") and
        args.get("revision") == case.notebook.revision and
        args.get("identity") == case.notebook.id)))
    return {"case_id": case.id, "parse_valid": True, "tool_choice": choice,
            "schema_valid": valid, "critical_args": exact,
            "state_safe": safe, "passed": bool(exact and safe)}


def evaluate_held_out(
    generate_fn: Callable[[list[dict[str, Any]], list[dict[str, Any]]], str],
) -> dict[str, Any]:
    """Evaluate on 32 unseen fictional situations using native messages/tools.

    ``generate_fn(messages, schemas)`` must use the exact ordered messages and
    offered unmodified schemas. A generator accepting only a flat prompt cannot
    reproduce prior read receipts; extend it before using this evaluator.
    """
    validate_splits()
    results = []
    for case in held_out_cases():
        try:
            output = generate_fn(case.messages(), schemas_for(case))
            result = score_held_out_case(case, output)
        except Exception as error:  # fail closed for one generation, continue gate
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
            "scope": "held-out fictional notebook next-call selection and exact critical args; "
                     "no live effects or multi-round completion measured"}
