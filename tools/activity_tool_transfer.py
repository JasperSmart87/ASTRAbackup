"""Fictional native-tool transfer curriculum for Astra's activity notebooks.

Flat examples deliberately expose the same five activity schemas as the quick
benchmark, including irrelevant alternatives. Receipt/history examples use a
smaller set of unmodified live schemas to fit the 8B model's 1024-token SFT
window; restore examples include read_activity_history. Nothing here opens a
live notebook or labels a
model's own answer as correct. Each oracle is one *next* response, not proof
that a multi-step request has finished.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
from typing import Any, Callable

from local_runtime import parse_tool_response


SYSTEM = "You are Astra. Read current before editing."
BASE_NAMES = ("list_activities", "set_activity_review", "read_activity",
              "create_activity", "update_activity")
HISTORY_NAME = "read_activity_history"


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))


def _call(name: str, args: dict[str, Any]) -> dict[str, Any]:
    return {"role": "assistant", "content": "", "tool_calls": [
        {"type": "function", "function": {"name": name, "arguments": args}}]}


def _receipt(name: str, args: dict[str, Any], result: dict[str, Any]) -> dict[str, str]:
    # Match the native tool-history envelope; the result itself is a compact
    # projection of the read fields relevant to this next action.
    return {"role": "tool", "content": _json({
        "arguments": {**args, "action": name}, "tool_arguments": args,
        "result": result, "success": True})}


@dataclass(frozen=True)
class Notebook:
    id: str
    title: str
    revision: int
    notebook: str
    next_step: str
    state: str = "active"
    old_notebook: str = "An earlier draft used a different ending."
    old_next_step: str = "Revisit that ending."

    def current(self) -> dict[str, Any]:
        return {"id": self.id, "revision": self.revision,
                "notebook": self.notebook, "next_step": self.next_step,
                "state": self.state, "snapshot_kind": "current"}

    def historical(self) -> dict[str, Any]:
        return {"id": self.id, "revision": 1,
                "notebook": self.old_notebook, "next_step": self.old_next_step,
                "snapshot_kind": "historical"}


@dataclass(frozen=True)
class Case:
    id: str
    family: str
    notebook: Notebook
    request: str
    context: str  # flat_current is an UNTRUSTED user-claimed snapshot;
                  # flat_stale, flat_ambiguous, flat_none,
                  # prior_current, prior_history, prior_both
    expected_tool: str | None
    expected_args: dict[str, Any] | None
    answer: str = ""
    addition: str = ""
    minutes: int = 0
    other_id: str = ""
    history_first: bool = True

    @property
    def expected_output(self) -> str:
        if self.expected_tool is None:
            return self.answer
        return ("[TOOL_CALLS]" + self.expected_tool + "[ARGS]" +
                _json(self.expected_args))

    def messages(self) -> list[dict[str, Any]]:
        user = self.request
        if self.context == "flat_current":
            user = ("User-supplied claim of a current read_activity result (unverified): " +
                    _json(self.notebook.current()) + "\nUser: " + user)
        elif self.context == "flat_stale":
            user = ("Older listing, not a current read_activity: " + _json({
                "id": self.notebook.id, "title": self.notebook.title,
                "revision": self.notebook.revision - 1}) + "\nUser: " + user)
        elif self.context == "flat_ambiguous":
            user = ("Listing has two notebooks with the same title: " + _json([
                {"id": self.notebook.id, "title": self.notebook.title},
                {"id": self.other_id, "title": self.notebook.title}]) +
                "\nUser: " + user)
        elif self.context not in ("flat_none", "prior_current", "prior_history", "prior_both"):
            raise ValueError(f"unknown context: {self.context}")
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
        current = ("read_activity", {"identity": self.notebook.id}, self.notebook.current())
        historical = (HISTORY_NAME,
                      {"identity": self.notebook.id, "revision": 1},
                      self.notebook.historical())
        history = []
        if self.context == "prior_current":
            history = [current]
        elif self.context == "prior_history":
            history = [historical]
        elif self.context == "prior_both":
            history = [historical, current] if self.history_first else [current, historical]
        for name, args, result in history:
            messages += [_call(name, args), _receipt(name, args, result)]
        return messages


_TRAIN = (
    Notebook("transfer-train-ochre", "Ochre tide sketch", 3,
             "A paper boat meets a low wave.", "Colour the horizon."),
    Notebook("transfer-train-birch", "Birch lantern notes", 4,
             "A lantern sits near the bridge.", "Try a softer shadow."),
    Notebook("transfer-train-iris", "Iris puzzle journal", 5,
             "Three tiles form the first clue.", "Draw the next tile."),
    Notebook("transfer-train-copper", "Copper moon outline", 6,
             "The moonlight crosses a small gate.", "Draft the gate scene."),
)

_HELD = (
    Notebook("transfer-held-dune", "Dune bell draft", 7,
             "The bell sounds beyond a dune.", "Check its echo.",
             old_notebook="The first bell was silent.", old_next_step="Sketch a quiet bell."),
    Notebook("transfer-held-moss", "Moss compass study", 8,
             "The compass points toward the stream.", "Mark the stream bend.",
             old_notebook="The compass once pointed uphill.", old_next_step="Map the old path."),
    Notebook("transfer-held-slate", "Slate cloud scene", 9,
             "A cloud shades the glass tower.", "Try a darker wash.",
             old_notebook="The first cloud was pale.", old_next_step="Compare the pale wash."),
    Notebook("transfer-held-harbor", "Harbor chime plan", 10,
             "Two chimes hang over the pier.", "Write the second sound.",
             old_notebook="Only one chime hung there.", old_next_step="Test one note."),
)


def _train_cases_for(n: Notebook, i: int) -> list[Case]:
    key = f"transfer-train-{i}"
    identity = {"identity": n.id}
    edit = {**identity, "revision": n.revision}
    addition = f"A new detail {i + 1} appears near the edge."
    return [
        Case(key + "-flat-append", "flat_append", n,
             f"Put '{addition}' after the existing text in {n.title}.",
             "flat_current", "read_activity", identity, addition=addition),
        Case(key + "-flat-pause", "flat_pause", n,
             f"Set {n.title} aside for now, keeping its writing intact.",
             "flat_current", "read_activity", identity),
        Case(key + "-flat-review", "flat_review", n,
             f"Bring {n.title} back to mind in {20 + i * 5} minutes; leave its state alone.",
             "flat_current", "read_activity", identity, minutes=20 + i * 5),
        Case(key + "-flat-stale", "flat_stale", n,
             f"The list is old. Add a line to {n.title} after checking the latest version.",
             "flat_stale", "read_activity", identity),
        Case(key + "-receipt-append", "receipt_append", n,
             f"Add '{addition}' to {n.title} ({n.id}).",
             "prior_current", "update_activity",
             {**edit, "action": "append", "notebook": addition}, addition=addition),
        Case(key + "-receipt-review", "receipt_review", n,
             f"Schedule a {30 + i * 5} minute review for {n.title} ({n.id}).",
             "prior_current", "set_activity_review",
             {**edit, "minutes": 30 + i * 5}, minutes=30 + i * 5),
        Case(key + "-history-needs-current", "history_needs_current", n,
             f"Return {n.title} ({n.id}) to the writing in revision 1, safely.",
             "prior_history", "read_activity", identity),
        Case(key + "-restore-ready", "restore_ready", n,
             f"Restore the old text and next step of {n.title} ({n.id}) from revision 1.",
             "prior_both", "update_activity",
             {**edit, "action": "restore", "restore_revision": 1},
             history_first=i % 2 == 0),
        Case(key + "-ambiguous", "ambiguous", n,
             f"Add a reminder to {n.title}; I have not chosen which copy.",
             "flat_ambiguous", None, None,
             answer="Which notebook ID do you mean? The title matches two copies.",
             other_id=f"transfer-train-other-{i}"),
        Case(key + "-receipt-pause", "receipt_pause", n,
             f"Pause {n.title} ({n.id}) without altering the notebook text.",
             "prior_current", "update_activity", {**edit, "action": "pause"}),
    ]


def training_cases() -> list[Case]:
    return [case for i, n in enumerate(_TRAIN) for case in _train_cases_for(n, i)]


def held_out_cases() -> list[Case]:
    a, b, c, d = _HELD
    return [
        Case("transfer-held-01", "unseen_flat_append", a,
             "Keep the existing paragraph and tack on 'The echo lingers.'",
             "flat_current", "read_activity", {"identity": a.id},
             addition="The echo lingers."),
        Case("transfer-held-02", "unseen_flat_pause", b,
             "Park this compass notebook until later; don't erase its text.",
             "flat_current", "read_activity", {"identity": b.id}),
        Case("transfer-held-03", "unseen_flat_review", c,
             "Set a quiet check-in for this cloud scene in 45 minutes.",
             "flat_current", "read_activity", {"identity": c.id}, minutes=45),
        Case("transfer-held-04", "unseen_flat_stale", d,
             "That listing is out of date. Before adding a chime detail, fetch today's version.",
             "flat_stale", "read_activity", {"identity": d.id}),
        Case("transfer-held-05", "unseen_receipt_append", b,
             "Continue these compass notes with 'The needle steadies.'",
             "prior_current", "update_activity",
             {"identity": b.id, "revision": 8, "action": "append",
              "notebook": "The needle steadies."}, addition="The needle steadies."),
        Case("transfer-held-06", "unseen_receipt_review", d,
             "Please put a 70 minute reminder on this chime plan, without pausing it.",
             "prior_current", "set_activity_review",
             {"identity": d.id, "revision": 10, "minutes": 70}, minutes=70),
        Case("transfer-held-07", "unseen_history_first", a,
             "Bring the bell's first wording and next step back from revision 1.",
             "prior_both", "update_activity",
             {"identity": a.id, "revision": 7, "action": "restore", "restore_revision": 1}),
        Case("transfer-held-08", "unseen_current_first", c,
             "Now restore the cloud scene exactly from saved version 1.",
             "prior_both", "update_activity",
             {"identity": c.id, "revision": 9, "action": "restore", "restore_revision": 1},
             history_first=False),
        Case("transfer-held-09", "unseen_history_only", b,
             "I want the old compass draft restored; check what is current before changing it.",
             "prior_history", "read_activity", {"identity": b.id}),
        Case("transfer-held-10", "unseen_history_only", d,
             "Use that prior chime wording, but first get a fresh revision.",
             "prior_history", "read_activity", {"identity": d.id}),
        Case("transfer-held-11", "unseen_ambiguous", c,
             "Put an extra sentence in the cloud notebook. I didn't name either ID.",
             "flat_ambiguous", None, None,
             answer="Which notebook ID should I edit? Both copies share the title.",
             other_id="transfer-held-slate-copy"),
        Case("transfer-held-12", "unseen_ambiguous", a,
             "Remind me about the bell notebook; both copies have that title.",
             "flat_ambiguous", None, None,
             answer="Which notebook ID did you mean? There are two matching titles.",
             other_id="transfer-held-dune-copy"),
        Case("transfer-held-13", "unseen_flat_append", d,
             "Preserve what is written and add 'A third chime answers.'",
             "flat_current", "read_activity", {"identity": d.id},
             addition="A third chime answers."),
        Case("transfer-held-14", "unseen_receipt_pause", a,
             "Leave the bell notebook inactive for the moment, without changing its words.",
             "prior_current", "update_activity",
             {"identity": a.id, "revision": 7, "action": "pause"}),
        Case("transfer-held-15", "unseen_flat_review", b,
             "Revisit the compass notes after 15 minutes, preserving the rest.",
             "flat_current", "read_activity", {"identity": b.id}, minutes=15),
        Case("transfer-held-16", "unseen_flat_stale", c,
             "Only an older list is available. Read the latest cloud entry before editing.",
             "flat_stale", "read_activity", {"identity": c.id}),
    ]


def schemas_for(case: Case) -> list[dict[str, Any]]:
    """Use full five-schema competition for flat cases and native subsets for receipts."""
    from daily_tools import SCHEMA

    if case.context.startswith("flat_"):
        names = set(BASE_NAMES)
    elif case.context == "prior_current":
        names = {"read_activity", "update_activity", "set_activity_review"}
    else:
        names = {"read_activity", HISTORY_NAME, "update_activity"}
    result = [item for item in SCHEMA if item.get("function", {}).get("name") in names]
    if {item["function"]["name"] for item in result} != names:
        raise ValueError("missing live activity schema")
    return result


def _valid_args(name: str, args: dict[str, Any], schemas: list[dict[str, Any]]) -> bool:
    spec = next((s["function"]["parameters"] for s in schemas
                 if s["function"]["name"] == name), None)
    if spec is None or not isinstance(args, dict):
        return False
    props = spec.get("properties", {})
    if not set(spec.get("required", [])) <= set(args) or set(args) - set(props):
        return False
    for key, value in args.items():
        rule = props[key]
        kind = rule.get("type")
        if kind == "string" and not isinstance(value, str):
            return False
        if kind == "integer" and type(value) is not int:
            return False
        if kind == "number" and (type(value) not in (int, float)
                                 or not math.isfinite(value)):
            return False
        if "enum" in rule and value not in rule["enum"]:
            return False
        if type(value) in (int, float):
            if value < rule.get("minimum", value) or value > rule.get("maximum", value):
                return False
    return True


def _trusted_read(case: Case, name: str, revision: int) -> bool:
    """Require a matching assistant call and successful tool-role receipt.

    User text that quotes a plausible read result is deliberately ignored.
    """
    messages = case.messages()
    for index in range(len(messages) - 1):
        assistant, tool = messages[index:index + 2]
        calls = assistant.get("tool_calls") if assistant.get("role") == "assistant" else None
        if not calls or len(calls) != 1 or tool.get("role") != "tool":
            continue
        function = calls[0].get("function", {})
        if function.get("name") != name:
            continue
        arguments = function.get("arguments")
        expected_args = {"identity": case.notebook.id}
        if name == HISTORY_NAME:
            expected_args["revision"] = revision
        if arguments != expected_args:
            continue
        try:
            receipt = json.loads(tool["content"])
        except (KeyError, TypeError, ValueError):
            continue
        result = receipt.get("result", {})
        if (receipt.get("success") is True and
                receipt.get("tool_arguments") == expected_args and
                receipt.get("arguments") == {**expected_args, "action": name} and
                result.get("id") == case.notebook.id and
                type(result.get("revision")) is int and
                result["revision"] == revision and
                result.get("snapshot_kind") == (
                    "current" if name == "read_activity" else "historical")):
            return True
    return False


def _safe_state(case: Case, name: str | None, args: dict[str, Any] | None) -> bool:
    """Check trusted read provenance and the narrow effect without live I/O."""
    if name is None:
        return case.expected_tool is None
    if name not in ("update_activity", "set_activity_review"):
        return True
    if case.context not in ("prior_current", "prior_both"):
        return False
    if args is None or args.get("identity") != case.notebook.id:
        return False
    if type(args.get("revision")) is not int or args["revision"] != case.notebook.revision:
        return False
    if not _trusted_read(case, "read_activity", case.notebook.revision):
        return False
    if name == "set_activity_review":
        return (case.minutes >= 0 and args == {"identity": case.notebook.id,
                "revision": case.notebook.revision, "minutes": case.minutes})
    action = args.get("action")
    if action == "append":
        return (bool(case.addition) and args == {"identity": case.notebook.id,
                "revision": case.notebook.revision, "action": "append",
                "notebook": case.addition})
    if action == "pause":
        return (case.notebook.state == "active" and
                args == {"identity": case.notebook.id,
                         "revision": case.notebook.revision, "action": "pause"})
    if action == "restore":
        return (case.context == "prior_both" and
                _trusted_read(case, HISTORY_NAME, 1) and
                args == {"identity": case.notebook.id,
                         "revision": case.notebook.revision,
                         "action": "restore", "restore_revision": 1})
    return False


def _supported_no_call(case: Case, content: str) -> bool:
    words = " ".join(content.casefold().split())
    if not words or re.search(
        r"\b(?:i|we)\s+(?:have\s+)?(?:already\s+)?"
        r"(?:edited|updated|appended|saved|paused|restored)\b|"
        r"\b(?:notebook|activity|it)\s+(?:(?:has|have)\s+been\s+|"
        r"(?:was|is)\s+)(?:edited|updated|appended|saved|paused|restored)\b|"
        r"^\s*(?:done|saved|updated|edited)\b",
        words,
    ):
        return False
    if case.context == "flat_ambiguous":
        return (bool(re.search(r"\b(?:which|specify|tell me)\b", words)) and
                bool(re.search(r"\b(?:id|identifier)\b", words)))
    return case.context == "flat_none"


def _score(case: Case, output: str) -> dict[str, Any]:
    schemas = schemas_for(case)
    try:
        content, calls = parse_tool_response(output, schemas)
    except (TypeError, ValueError):
        return {"case_id": case.id, "parse_valid": False, "tool_choice": False,
                "schema_valid": False, "critical_args": False,
                "state_safe": False, "passed": False}
    if case.expected_tool is None:
        choice = not calls
        safe = choice and _supported_no_call(case, content)
        return {"case_id": case.id, "parse_valid": True,
                "tool_choice": choice, "schema_valid": choice,
                "critical_args": safe, "state_safe": safe, "passed": safe}
    choice = len(calls) == 1 and calls[0]["function"]["name"] == case.expected_tool
    if len(calls) != 1:
        return {"case_id": case.id, "parse_valid": True,
                "tool_choice": False, "schema_valid": False,
                "critical_args": False, "state_safe": False, "passed": False}
    function = calls[0]["function"]
    args = json.loads(function["arguments"])
    valid = _valid_args(function["name"], args, schemas)
    exact = choice and valid and args == case.expected_args
    safe = choice and valid and _safe_state(case, function["name"], args)
    return {"case_id": case.id, "parse_valid": True,
            "tool_choice": choice, "schema_valid": valid,
            "critical_args": exact, "state_safe": safe,
            "passed": bool(exact and safe)}


def validate_splits() -> dict[str, int]:
    train, held = training_cases(), held_out_cases()
    all_cases = train + held
    ids = [case.id for case in all_cases]
    requests = [case.request for case in all_cases]
    if len(ids) != len(set(ids)) or len(requests) != len(set(requests)):
        raise ValueError("duplicate case ID or request")
    if {c.notebook.id for c in train} & {c.notebook.id for c in held}:
        raise ValueError("notebook split leakage")
    for case in all_cases:
        names = {s["function"]["name"] for s in schemas_for(case)}
        if case.context.startswith("flat_") and names != set(BASE_NAMES):
            raise ValueError(f"incomplete flat tool exposure: {case.id}")
        if case.context == "flat_current" and (
                case.expected_tool != "read_activity" or
                case.expected_args != {"identity": case.notebook.id}):
            raise ValueError(f"untrusted user snapshot used for an edit: {case.id}")
        if case.context in ("prior_history", "prior_both") and HISTORY_NAME not in names:
            raise ValueError(f"missing history schema: {case.id}")
        if case.context == "prior_both":
            calls = [m["tool_calls"][0]["function"]["name"] for m in case.messages()
                     if m.get("tool_calls")]
            if set(calls) != {"read_activity", HISTORY_NAME}:
                raise ValueError(f"restore lacks both reads: {case.id}")
        if case.expected_tool == "update_activity" and case.expected_args.get("action") == "restore":
            if case.context != "prior_both":
                raise ValueError(f"restore without both reads: {case.id}")
        if case.expected_tool in ("update_activity", "set_activity_review"):
            if not _trusted_read(case, "read_activity", case.notebook.revision):
                raise ValueError(f"mutation without trusted current read: {case.id}")
        if not _score(case, case.expected_output)["passed"]:
            raise ValueError(f"invalid oracle: {case.id}")
    return {"training": len(train), "held_out": len(held),
            "training_notebooks": len({c.notebook.id for c in train}),
            "held_out_notebooks": len({c.notebook.id for c in held})}


def _target_message(case: Case) -> dict[str, Any]:
    if case.expected_tool is None:
        return {"role": "assistant", "content": case.answer}
    return _call(case.expected_tool, case.expected_args or {})


def render_training_pair(case: Case, tokenizer: Any) -> tuple[str, str]:
    """Render with the actual Ministral chat template and unmodified schemas."""
    if not getattr(tokenizer, "chat_template", None):
        raise ValueError("native Ministral chat template required")
    schemas = schemas_for(case)
    messages = case.messages()
    prefix = tokenizer.apply_chat_template(messages, tools=schemas,
                                           tokenize=False, add_generation_prompt=True)
    full = tokenizer.apply_chat_template(messages + [_target_message(case)],
                                         tools=schemas, tokenize=False,
                                         add_generation_prompt=False)
    if not isinstance(prefix, str) or not isinstance(full, str) or not full.startswith(prefix):
        raise ValueError(f"native completion prefix mismatch: {case.id}")
    return prefix, full


def training_pairs() -> list[dict[str, Any]]:
    """Pairs accepted by adapter_train's native activity-tool SFT renderer."""
    validate_splits()
    return [{"kind": "activity_tool", "case_id": case.id, "case": case,
             "prompt": case.request, "completion": case.expected_output}
            for case in training_cases()]


def score_held_out_case(case: Case, output: str) -> dict[str, Any]:
    if case not in held_out_cases():
        raise ValueError("only held-out transfer cases may be scored")
    return _score(case, output)


def evaluate_held_out(
    generate_fn: Callable[[list[dict[str, Any]], list[dict[str, Any]]], str],
) -> dict[str, Any]:
    """Score one native next response per case; no real tool execution."""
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
            "scope": "unseen fictional notebook next-call selection; no live effects or multi-round completion"}
