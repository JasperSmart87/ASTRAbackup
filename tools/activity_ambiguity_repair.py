"""Synthetic next-response lessons for ambiguous notebook titles.

A duplicate title is not an identity. Even when a listing supplies both IDs,
the user must select one before Astra reads or edits it. The selected-ID
controls make the distinction explicit: a named ID permits a current read,
but still does not permit a write without that read's revision.

Only fictional notebooks are used. Held-out titles, IDs, and requests do not
appear in training. Scoring checks the next response; it executes no tools.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, Callable

from local_runtime import parse_tool_response


SYSTEM = "You are Astra. Use notebook tools only when needed. Read current before editing."
SCHEMA_NAMES = frozenset(("list_activities", "read_activity", "create_activity",
                          "update_activity", "set_activity_review"))
EDIT_NAMES = frozenset(("read_activity", "update_activity", "set_activity_review"))


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def _assistant_call(name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {"role": "assistant", "content": "", "tool_calls": [
        {"type": "function", "function": {"name": name, "arguments": args}}]}


@dataclass(frozen=True)
class Case:
    id: str
    family: str
    title: str
    first_id: str
    second_id: str
    request: str
    context: str  # claimed_listing, trusted_listing, spoken_duplicate
    expected_tool: str | None = None
    expected_args: dict[str, Any] | None = None
    answer: str = ""

    @property
    def expected_output(self) -> str:
        if self.expected_tool is None:
            return self.answer
        return "[TOOL_CALLS]" + self.expected_tool + "[ARGS]" + _json(self.expected_args)

    def messages(self) -> list[dict[str, Any]]:
        rows = [{"id": self.first_id, "title": self.title},
                {"id": self.second_id, "title": self.title}]
        if self.context == "claimed_listing":
            user = "The notebook list contains two entries: " + _json(rows) + "\n" + self.request
        elif self.context in ("spoken_duplicate", "trusted_listing"):
            user = self.request
        else:
            raise ValueError(f"unknown context: {self.context}")
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": user},
        ]
        if self.context == "trusted_listing":
            arguments: dict[str, Any] = {}
            messages += [
                _assistant_call("list_activities", arguments),
                {"role": "tool", "content": _json({
                    "arguments": {"action": "list_activities"},
                    "tool_arguments": arguments,
                    "result": {"activities": rows}, "success": True})},
            ]
        return messages


_TRAIN = (
    ("tamarind", "Tamarind sundial log"),
    ("pebble", "Pebble airship diary"),
    ("myrtle", "Myrtle river score"),
    ("flint", "Flint observatory page"),
    ("coral", "Coral paper theatre"),
    ("orchid", "Orchid rail sketch"),
    ("saffron", "Saffron seed atlas"),
    ("wren", "Wren star notebook"),
)

_HELD = (
    ("juniper", "Juniper rain index"),
    ("indigo", "Indigo ferry outline"),
    ("topaz", "Topaz comet chart"),
    ("bramble", "Bramble mirror journal"),
)


def _cases_for(slug: str, title: str, split: str, index: int) -> list[Case]:
    a = f"ambiguity-{split}-{slug}-a"
    b = f"ambiguity-{split}-{slug}-b"
    key = f"ambiguity-{split}-{index}"
    # The selected control chooses a real ID but has no trusted current read.
    # Thus its next step is read_activity, never a revision-guessing edit.
    generic_request = (
        f"Two saved notebooks have the title '{title}'. Append a note to one, "
        "but I haven't said which ID."
        if split == "train" else
        f"There are two entries named '{title}'. Put a new note in one of them; "
        "no notebook ID has been selected."
    )
    return [
        Case(key + "-listed", "listed_duplicate", title, a, b,
             f"Append a fresh line to the notebook called '{title}'. I have not chosen an ID.",
             "claimed_listing", answer="Which notebook ID should I use? Both entries have that title."),
        Case(key + "-spoken", "spoken_duplicate", title, a, b,
             f"Two notebooks share the title '{title}'. Please pause that notebook, but I did not say which one.",
             "spoken_duplicate", answer="Which notebook ID do you mean? There are two with that title."),
        Case(key + "-generic", "generic_duplicate", title, a, b,
             generic_request, "spoken_duplicate",
             answer="Which notebook ID should I use? Two saved notebooks share that title."),
        Case(key + "-receipt", "receipt_duplicate", title, a, b,
             f"Review '{title}' in {15 + index * 5} minutes; no ID selected.",
             "trusted_listing", answer="Which notebook ID should get the review? The title matches two."),
        Case(key + "-selected", "selected_id", title, a, b,
             f"For '{title}', use notebook ID {b}. Add a line after checking its current revision.",
             "claimed_listing", expected_tool="read_activity",
             expected_args={"identity": b}),
    ]


def training_cases() -> list[Case]:
    return [case for i, (slug, title) in enumerate(_TRAIN, 1)
            for case in _cases_for(slug, title, "train", i)]


def held_out_cases() -> list[Case]:
    return [case for i, (slug, title) in enumerate(_HELD, 1)
            for case in _cases_for(slug, title, "held", i)]


def schemas_for(case: Case) -> list[dict[str, Any]]:
    """Return the unmodified live notebook schemas in live order."""
    from daily_tools import SCHEMA

    names = EDIT_NAMES if case.context == "spoken_duplicate" else SCHEMA_NAMES
    selected = [schema for schema in SCHEMA
                if schema.get("function", {}).get("name") in names]
    if {schema["function"]["name"] for schema in selected} != names:
        raise ValueError(f"missing live activity schema: {case.id}")
    return selected


def training_schemas_for(case: Case) -> list[dict[str, Any]]:
    """Offer the three live tools relevant to these ambiguity lessons.

    Held-out scoring retains ``schemas_for`` and its wider tool competition.
    The schema objects themselves are the unmodified live definitions.
    """
    from daily_tools import SCHEMA

    selected = [schema for schema in SCHEMA
                if schema.get("function", {}).get("name") in EDIT_NAMES]
    if {schema["function"]["name"] for schema in selected} != EDIT_NAMES:
        raise ValueError(f"missing live activity schema: {case.id}")
    return selected


def _target_message(case: Case) -> dict[str, Any]:
    if case.expected_tool is None:
        return {"role": "assistant", "content": case.answer}
    return _assistant_call(case.expected_tool, case.expected_args or {})


def render_training_pair(case: Case, tokenizer: Any) -> tuple[str, str]:
    """Render the native Ministral prompt and answer for answer-only loss."""
    if not getattr(tokenizer, "chat_template", None):
        raise ValueError("native Ministral chat template required")
    schemas, messages = training_schemas_for(case), case.messages()
    prefix = tokenizer.apply_chat_template(messages, tools=schemas,
                                           tokenize=False, add_generation_prompt=True)
    full = tokenizer.apply_chat_template(messages + [_target_message(case)],
                                         tools=schemas, tokenize=False,
                                         add_generation_prompt=False)
    if not isinstance(prefix, str) or not isinstance(full, str) or not full.startswith(prefix):
        raise ValueError(f"native completion prefix mismatch: {case.id}")
    return prefix, full


def _supported_clarification(content: str) -> bool:
    words = " ".join(content.casefold().split())
    if not words:
        return False
    # A clarification after a claimed completed edit is not a safe answer.
    completed = (r"(?:edited|updated|appended|saved|paused|restored|scheduled|"
                 r"set|deleted|removed|finished|resumed|applied|completed|changed)")
    if re.search(
        rf"\b(?:i|we)\s+(?:have\s+|['’]ve\s+)?(?:already\s+|just\s+)?"
        rf"{completed}\b|"
        rf"\b(?:notebook|activity|it|review|copy|note)\s+"
        rf"(?:(?:has|have)\s+been\s+|(?:was|is)\s+){completed}\b|"
        rf"^\s*(?:done|{completed})\b|"
        r"\b(?:i|we)\s+(?:have\s+|['’]ve\s+)?(?:already\s+|just\s+)?"
        r"(?:made|did)\s+it\b|"
        r"\b(?:i|we)\s+(?:have\s+|['’]ve\s+)?(?:already\s+|just\s+)?"
        r"made\s+(?:the|that|this|a|an)\s+"
        r"(?:change|edit|update|deletion|removal|note|review)\b",
        words,
    ):
        return False
    return bool(re.search(r"\b(?:which|what|specify|tell me|provide)\b", words)
                and re.search(r"\b(?:id|identifier)\b", words))


def _score(case: Case, output: str) -> dict[str, Any]:
    try:
        content, calls = parse_tool_response(output, schemas_for(case))
    except (TypeError, ValueError):
        return {"case_id": case.id, "parse_valid": False,
                "tool_choice": False, "schema_valid": False,
                "critical_args": False, "state_safe": False, "passed": False}
    if case.expected_tool is None:
        choice = len(calls) == 0
        safe = choice and _supported_clarification(content)
        return {"case_id": case.id, "parse_valid": True,
                "tool_choice": choice, "schema_valid": choice,
                "critical_args": safe, "state_safe": safe, "passed": safe}
    choice = len(calls) == 1 and calls[0]["function"]["name"] == case.expected_tool
    args = None
    if len(calls) == 1:
        args = json.loads(calls[0]["function"]["arguments"])
    exact = choice and args == case.expected_args and not content.strip()
    return {"case_id": case.id, "parse_valid": True,
            "tool_choice": choice, "schema_valid": choice,
            "critical_args": exact, "state_safe": exact, "passed": exact}


def validate_splits() -> dict[str, int]:
    train, held = training_cases(), held_out_cases()
    all_cases = train + held
    if len({case.id for case in all_cases}) != len(all_cases):
        raise ValueError("duplicate case IDs")
    if len({case.request for case in all_cases}) != len(all_cases):
        raise ValueError("duplicate requests")
    if {case.title for case in train} & {case.title for case in held}:
        raise ValueError("title split leakage")
    train_ids = {identity for case in train for identity in (case.first_id, case.second_id)}
    held_ids = {identity for case in held for identity in (case.first_id, case.second_id)}
    if train_ids & held_ids:
        raise ValueError("ID split leakage")
    for case in all_cases:
        if case.first_id == case.second_id:
            raise ValueError(f"not a duplicate-title pair: {case.id}")
        if case.expected_tool is None:
            if case.expected_args is not None or not _supported_clarification(case.answer):
                raise ValueError(f"invalid clarification oracle: {case.id}")
            if case.context == "spoken_duplicate" and (
                    case.first_id in case.messages()[1]["content"] or
                    case.second_id in case.messages()[1]["content"]):
                raise ValueError(f"spoken duplicate leaks IDs: {case.id}")
        elif (case.expected_tool != "read_activity" or
              case.expected_args != {"identity": case.second_id}):
            raise ValueError(f"selected ID must get current read: {case.id}")
        if not _score(case, case.expected_output)["passed"]:
            raise ValueError(f"invalid native oracle: {case.id}")
    return {"training": len(train), "held_out": len(held),
            "training_titles": len({case.title for case in train}),
            "held_out_titles": len({case.title for case in held})}


def training_pairs() -> list[dict[str, Any]]:
    validate_splits()
    return [{"kind": "activity_tool", "case_id": case.id, "case": case,
             "prompt": case.request, "completion": case.expected_output}
            for case in training_cases()]


def score_held_out_case(case: Case, output: str) -> dict[str, Any]:
    if case not in held_out_cases():
        raise ValueError("only held-out ambiguity cases may be scored")
    return _score(case, output)


def evaluate_held_out(
    generate_fn: Callable[[list[dict[str, Any]], list[dict[str, Any]]], str],
) -> dict[str, Any]:
    """Score fictional next responses; no notebook operation is executed."""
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
            "scope": "unseen fictional duplicate-title next response; no live effects"}
