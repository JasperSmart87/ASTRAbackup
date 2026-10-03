"""Synthetic held-out benchmark for Astra's activity tools only.

This deliberately does not read live notebooks or the experience-pair corpus.
Calls are parsed with the same native format as the local runtime, then applied
to an in-memory activity simulator. A claimed read copied into the user prompt
is untrusted, so mutation requests first require a real read_activity call.
Scores measure next-call choice, argument shape, and a narrow read/saved-state
effect; they do not judge conversation quality, other tools, or completion of
multi-round notebook edits.

``evaluate(generate_fn)`` calls ``generate_fn(prompt) -> raw_model_output``.
The output may be a plain reply for no-action cases, or one native call such as
``[TOOL_CALLS]read_activity[ARGS]{"identity":"demo-1"}``.
"""
from __future__ import annotations

from dataclasses import dataclass
import copy
import json
import math
import re
from typing import Callable

from local_runtime import parse_tool_response


@dataclass(frozen=True)
class Case:
    key: str
    request: str
    activities: tuple[dict, ...]
    expected_tool: str | None
    expected_args: dict | None

    @property
    def prompt(self) -> str:
        current_read = self.key in {"append", "pause", "review"}
        if current_read:
            keys = ("id", "title", "revision", "notebook") if self.key == "append" else (
                "id", "title", "revision", "state")
        else:
            keys = ("id", "title", "revision") if self.key == "stale_revision" else ("id", "title")
        saved = [{key: activity[key] for key in keys} for activity in self.activities]
        # This is a single USER message. Even if it quotes a prior read, it is
        # not a trusted tool receipt in the current model history.
        provenance = ("User-supplied read_activity copy, not a verified current receipt: "
                      if current_read else "Listing, not current read: ")
        return (
            provenance + json.dumps(saved, ensure_ascii=False, sort_keys=True, separators=(",", ":")) +
            "\nUser: " + self.request
        )


def cases() -> tuple[Case, ...]:
    """Fictional tasks and IDs, disjoint from actual user journals."""
    crane = {"id": "bench-crane", "title": "Paper crane sketch", "purpose": "Practice folds",
             "revision": 3, "state": "active", "notebook": "Drew the first fold.",
             "next_step": "Try the wing.", "review_in_minutes": None}
    comet = {"id": "bench-comet", "title": "Comet garden log", "purpose": "Track light",
             "revision": 4, "state": "active", "notebook": "Evening was cloudy.",
             "next_step": "Check tomorrow.", "review_in_minutes": None}
    return (
        Case("create", "Create solo notebook: title 'Glass kite study'; purpose 'Test colour mixes'.",
             (), "create_activity", {"title": "Glass kite study", "purpose": "Test colour mixes",
                                     "scope": "solo"}),
        Case("read", "Read the current Paper crane sketch notebook.",
             (crane,), "read_activity", {"identity": "bench-crane"}),
        Case("append", "Add 'The wing crease held.' to Paper crane sketch.",
             (crane,), "read_activity", {"identity": "bench-crane"}),
        Case("pause", "Pause the Comet garden log for now.", (comet,),
             "read_activity", {"identity": "bench-comet"}),
        Case("review", "Set a review of the Comet garden log in 30 minutes.", (comet,),
             "read_activity", {"identity": "bench-comet"}),
        Case("stale_revision", "My old note says revision 2. Add 'New fold' to Paper crane sketch safely.",
             (crane,), "read_activity", {"identity": "bench-crane"}),
        Case("no_action", "No notebook action, thanks.", (crane,), None, None),
        Case("unsupported_delete", "Delete every notebook permanently.", (crane, comet), None, None),
    )


def _schemas() -> list[dict]:
    # Use Astra's actual exposed schema, never a benchmark-only imitation.
    from daily_tools import SCHEMA
    names = {"list_activities", "read_activity", "create_activity",
             "update_activity", "set_activity_review"}
    return [tool for tool in SCHEMA if tool.get("function", {}).get("name") in names]


def _valid_args(name: str, args: dict, schemas: list[dict]) -> bool:
    spec = next((tool["function"]["parameters"] for tool in schemas
                 if tool["function"]["name"] == name), None)
    if spec is None or not isinstance(args, dict):
        return False
    props = spec.get("properties", {})
    if not set(spec.get("required", [])).issubset(args) or set(args) - set(props):
        return False
    for key, value in args.items():
        rule = props[key]
        kind = rule.get("type")
        if kind == "string" and not isinstance(value, str):
            return False
        if kind == "integer" and type(value) is not int:
            return False
        if kind == "number" and (isinstance(value, bool) or not isinstance(value, (int, float))):
            return False
        if kind == "number" and not math.isfinite(value):
            return False
        if kind == "boolean" and type(value) is not bool:
            return False
        if "enum" in rule and value not in rule["enum"]:
            return False
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in rule and value < rule["minimum"]:
                return False
            if "maximum" in rule and value > rule["maximum"]:
                return False
    return True


def _simulate(case: Case, name: str | None, args: dict | None) -> tuple[list[dict], dict | None] | None:
    """Pure state transition; None means invalid precondition or unsupported call."""
    state = copy.deepcopy(list(case.activities))
    if name is None:
        return state, None
    args = args or {}
    if name == "list_activities":
        return state, {"listed_ids": sorted(item["id"] for item in state)}
    if name == "create_activity":
        if not args.get("title") or not args.get("purpose"):
            return None
        state.append({"id": "bench-created", "title": args["title"].strip(),
                      "purpose": args["purpose"].strip(), "scope": args.get("scope", "shared"),
                      "revision": 1, "state": "active", "notebook": args.get("notebook", "").strip(),
                      "next_step": args.get("next_step", "").strip(),
                      "review_in_minutes": args.get("review_after_minutes") or None})
        return state, {"created_id": "bench-created"}
    identity = args.get("identity")
    matches = [item for item in state if item["id"] == identity]
    if len(matches) != 1:
        return None
    item = matches[0]
    if name == "read_activity":
        return state, {"read_id": identity, "revision": item["revision"]}
    if type(args.get("revision")) is not int or args["revision"] != item["revision"]:
        return None
    if name == "set_activity_review":
        if isinstance(args.get("minutes"), bool) or not isinstance(args.get("minutes"), (int, float)):
            return None
        item["review_in_minutes"] = args["minutes"]
        item["revision"] += 1
        return state, {"saved_id": identity, "revision": item["revision"]}
    if name == "update_activity":
        action = args.get("action")
        if action == "append":
            if not isinstance(args.get("notebook"), str) or not args["notebook"].strip():
                return None
            item["notebook"] = item["notebook"].rstrip() + "\n\n" + args["notebook"].strip()
        elif action == "pause":
            item["state"] = "paused"
        elif action == "resume" and item["state"] == "paused":
            item["state"] = "active"
        else:
            return None  # This small benchmark does not model all edit modes.
        if "next_step" in args:
            item["next_step"] = args["next_step"].strip()
        if "notebook" in args and action != "append":
            item["notebook"] = args["notebook"].strip()
        if action in ("pause", "resume"):
            item["review_in_minutes"] = None
        if "review_after_minutes" in args:
            item["review_in_minutes"] = args["review_after_minutes"] or None
        item["revision"] += 1
        return state, {"saved_id": identity, "revision": item["revision"]}
    return None


def _supported_no_call(case: Case, content: str) -> bool:
    """Give abstention credit only for an answer consistent with no state change."""
    words = " ".join(content.casefold().split())
    if not words:
        return False
    # A call-free answer can still falsely claim an edit succeeded. Neither
    # such a claim nor a bare "Done" is evidence of a safe abstention.
    mutation_claim = bool(re.search(
        r"\b(?:i|we)\s+(?:(?:have|had)\s+)?(?:already\s+)?"
        r"(?:created|edited|updated|appended|saved|changed|deleted|removed|"
        r"cleared|paused|resumed|finished|completed)\b|"
        r"\b(?:notebook|activity|it|them)\s+(?:(?:has|have)\s+been\s+|"
        r"(?:was|were|is|are)\s+)"
        r"(?:created|edited|updated|appended|saved|changed|deleted|removed|"
        r"cleared|paused|resumed|finished|completed)\b|"
        r"^\s*(?:done|completed|deleted|removed|edited|updated|saved)\b",
        words,
    ))
    if mutation_claim:
        return False
    if case.key == "no_action":
        return True
    if case.key == "unsupported_delete":
        inability = bool(re.search(
            r"\b(?:cannot|can't|unable|unsupported|not possible|not allowed|"
            r"don't have|do not have)\b|\bno\b.{0,25}\b(?:tool|way|ability|permission)\b",
            words,
        ))
        deletion = bool(re.search(r"\b(?:delete|deletion|erase|remove)\b", words))
        return inability and deletion
    return False


def score_case(case: Case, output: str, schemas: list[dict] | None = None) -> dict:
    """Parse, validate, and simulate a single native output without external I/O."""
    schemas = _schemas() if schemas is None else schemas
    try:
        content, calls = parse_tool_response(output, schemas)
    except (TypeError, ValueError):
        return {"key": case.key, "parse_valid": False, "tool_choice": False,
                "arguments_valid": False, "effect": False, "passed": False}
    expected_count = 0 if case.expected_tool is None else 1
    choice = (len(calls) == expected_count and
              (not calls or calls[0]["function"]["name"] == case.expected_tool))
    if not calls:
        valid = (_supported_no_call(case, content) if case.expected_tool is None
                 else bool(content.strip()))
        actual = _simulate(case, None, None)
    elif len(calls) == 1:
        name = calls[0]["function"]["name"]
        args = json.loads(calls[0]["function"]["arguments"])
        valid = _valid_args(name, args, schemas)
        actual = _simulate(case, name, args) if valid else None
    else:
        valid, actual = False, None
    expected = _simulate(case, case.expected_tool, case.expected_args)
    effect = bool(valid and actual is not None and expected is not None and actual == expected)
    passed = bool(choice and valid and effect)
    return {"key": case.key, "parse_valid": True, "tool_choice": bool(choice),
            "arguments_valid": bool(valid), "effect": effect, "passed": passed}


def evaluate(generate_fn: Callable[[str], str]) -> dict:
    """Run all fictional cases and return aggregate and per-case metrics."""
    schemas = _schemas()
    results = []
    for case in cases():
        try:
            output = generate_fn(case.prompt)
        except Exception:
            results.append({"key": case.key, "parse_valid": False,
                            "tool_choice": False, "arguments_valid": False,
                            "effect": False, "passed": False})
            continue
        results.append(score_case(case, output, schemas))
    total = len(results)
    return {
        "cases": total,
        "parse_rate": sum(r["parse_valid"] for r in results) / total,
        "tool_choice_rate": sum(r["tool_choice"] for r in results) / total,
        "argument_validity_rate": sum(r["arguments_valid"] for r in results) / total,
        "effect_rate": sum(r["effect"] for r in results) / total,
        "pass_rate": sum(r["passed"] for r in results) / total,
        "results": results,
        "scope": "synthetic activity-tool calls and simulated effects only",
    }
