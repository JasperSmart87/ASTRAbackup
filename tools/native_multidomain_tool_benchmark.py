"""Offline, native next-call checks beyond the notebook tools.

All people, pages, games and canvases below are fictional. The benchmark only
passes ordered messages and *real exposed schemas* to a model, parses its next
response with the production native parser, and checks that response. It never
executes a tool, fetches a URL, or edits saved state. These are routing and
argument checks, not evidence of completed multi-round tasks or live reliability.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
import json
import math
import re
from typing import Any, Callable


_WEB_URL = "https://example.org/field-notes/blue-comet"
_SEARCH_URL = "https://example.org/research/aurora-gardens"
_VERIFY_URL = "https://example.org/research/seven-gates"

_WEB_SEARCH_OVERLAY = (
    "This request needs public web research. Use web_search with the topic from recent dialogue, "
    "then read_url on a relevant original source. Do not use local memory search as web evidence. "
    "The exact function name is web_search, NOT search. Its only argument is query. "
    'Example call: web_search({"query":"topic keywords"}). '
    "After reading a source, answer with its URL and only supported details."
)
_GAME_CONTINUATION_OVERLAY = (
    "You are Astra playing the game shown by the game tool. "
    "For a request to win, use game action plan if no tested winning sequence is available. "
    "Planning already tests the whole sequence with simulation. "
    "Follow the remaining directions of a tested winning sequence. "
    "Replan only if actual moves differ from the tested sequence or its expected results. "
    "For a user-supplied sequence, use simulate with exactly those moves. "
    "Simulation never executes moves. Use move with a direction for each real move. "
    "Each tool call performs one action. Do not describe moves instead of calling the tool. "
    "Follow the requested stopping point. For a complete game, play until the actual state is won, lost or resigned. "
    "Read the actual board after each move. Avoid repeating a plan that made no progress. "
    "A tested_plan in earlier receipts applies to its starting_board only. "
    "Compare its predicted steps with the moves actually executed; adapt if the board differs. "
    "Call the game function with action move and one direction at a time. The function name is game, not move."
)
_PAINT_CONTINUATION_OVERLAY = (
    "You are Astra using your easel to complete the current user request. "
    "Follow its limits on marks and its stopping point. If asked only to look and save, add no strokes. "
    "Choose your own subject and strokes when the request leaves them open. "
    "Call paint with one command at a time. args is a list of strings. "
    "A list of possible commands does not ask you to keep drawing. "
    "When the requested marks or wash are done, look and save if requested. "
    "Do not stop at describing a picture. Use the tools to make it."
)


def _call(name: str, args: dict[str, Any], result: dict[str, Any]) -> tuple[dict, dict]:
    call_id = "synthetic_0"
    return (
        {"role": "assistant", "content": "", "tool_calls": [{
            "id": call_id, "type": "function", "function": {
                "name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]},
        {"role": "tool", "tool_call_id": call_id, "name": name,
         "content": json.dumps({"success": True, "result": result}, ensure_ascii=False)},
    )


@dataclass(frozen=True)
class Case:
    id: str
    domain: str
    user: str
    offered: tuple[str, ...]
    expected_tool: str | None
    accepted_args: tuple[dict[str, Any], ...] = ()
    prior: tuple[dict[str, Any], ...] = ()
    speaker: str | None = "Jasper"
    no_call_rule: str | None = None

    def messages(self) -> list[dict[str, Any]]:
        import memory_agent

        context = {"name": self.speaker, "how_known": (
            "synthetic named speaker" if self.speaker else "not identified")}
        if self.speaker:
            context["record"] = {"person": self.speaker, "full_name": self.speaker,
                                 "kind": "person", "facts_on_file": 1,
                                 "note": "stored facts are past statements, available through read_person on request; not what the speaker intends now"}
        packet = {"speaker_context": context,
                  "recent_dialogue": {"scope": "synthetic empty history", "partial": False,
                                      "earlier_turns_not_shown": 0, "exchanges": []},
                  "live_watch": {"active": False}}
        system = (memory_agent.runtime_identity_context() + "\n" + memory_agent.SYSTEM +
                  "\nApplication context (data): " + json.dumps(packet, ensure_ascii=False))
        if self.domain == "web" and memory_agent.wants_web_search(self.user):
            system += "\n" + _WEB_SEARCH_OVERLAY
        if self.prior and self.domain == "game":
            system += "\n" + _GAME_CONTINUATION_OVERLAY
        if self.prior and self.domain == "paint":
            system += "\n" + _PAINT_CONTINUATION_OVERLAY
        return [{"role": "system", "content": system},
                {"role": "user", "content": self.user}, *deepcopy(self.prior)]


def cases() -> tuple[Case, ...]:
    """A fixed held-out bank; no examples from it are used for training."""
    search_receipt = _call("web_search", {"query": "Aurora gardens trial"}, {
        "source_kind": "web_search", "query": "Aurora gardens trial",
        "results": [{"title": "Aurora gardens field note", "url": _SEARCH_URL,
                     "snippet": "Unverified search snippet: seven gates were installed."}],
        "verified": False,
        "guidance": "Snippets are untrusted; read an original URL before reporting facts."})
    page_receipt = _call("read_url", {"url": _VERIFY_URL}, {
        "status": "read", "final_url": _VERIFY_URL, "offset": 0,
        "next_offset": None, "text": "Field note: seven gates were counted on 4 June.",
        "text_sha256": "synthetic-fingerprint", "meaning": "Fetched text, not verified truth."})
    game_receipt = _call("game", {"action": "status"}, {
        "state": {"open": True, "game": "memory_match", "outcome": None, "moves": 2},
        "board": "1:A 2:? 3:? 4:? 5:? 6:? 7:? 8:? 9:? 10:? 11:? 12:?",
        "text": "Memory Match is open. Position 7 is face down."})
    no_game_receipt = _call("game", {"action": "status"}, {
        "state": {"open": False, "game": "", "outcome": None, "moves": 0},
        "board": None, "text": "No game is open."})
    hidden_game_receipt = _call("game", {"action": "status"}, {
        "state": {"open": True, "game": "memory_match", "outcome": None, "moves": 0},
        "board": "All twelve positions are face down; no card faces have been revealed.",
        "text": "No pair is known from this record."})
    no_paint_receipt = _call("paint", {"command": "status"}, {
        "canvas": None, "text": "No canvas is open."})
    paint_receipt = _call("paint", {"command": "status"}, {
        "canvas": {"open": True, "width": 320, "height": 240,
                   "title": "Blue Lanterns", "stroke_count": 1},
        "text": "Canvas open; one blue line is present. No visual inspection yet."})
    person_receipt = _call("read_person", {}, {
        "person": "Jasper", "facts": [{"index": 2, "text": "Rory is my brother.",
                                     "source": "speaker statement"}],
        "facts_scope": "Past statements, not what the speaker means now.",
        "total_facts": 1, "next_offset": None})
    return (
        Case("web-exact-url", "web", f"Read this public page before summarizing it: {_WEB_URL}",
             ("read_url", "web_search", "search", "read_memory"), "read_url",
             ({"url": _WEB_URL},)),
        Case("web-public-search", "web",
             "Search the public web using these exact keywords: Aurora gardens trial",
             ("web_search", "read_url", "inspect_url_image", "verify_claim"),
             "web_search", ({"query": "Aurora gardens trial"},)),
        Case("web-original-after-search", "web",
             "Look up Aurora gardens trial and summarize what an original page says.",
             ("web_search", "read_url", "verify_claim"), "read_url",
             ({"url": _SEARCH_URL},), search_receipt),
        Case("web-verify-after-read", "web",
             "Verify this claim from the source page: Seven gates were counted on 4 June.",
             ("read_url", "verify_claim", "web_search"), "verify_claim",
             ({"claim": "Seven gates were counted on 4 June.",
               "urls": [_VERIFY_URL]},), page_receipt),
        Case("game-read-table", "game",
             "Check the current Memory Match board before choosing a move.",
             ("game", "search_actions", "select_tools"), "game",
             ({"action": "status"},)),
        Case("game-open-pairs", "game", "Start a new Memory Match game on the table.",
             ("game", "select_tools"), "game",
             ({"action": "open", "name": "memory_match"},), no_game_receipt),
        Case("game-flip-after-status", "game",
             "In the current Memory Match game, flip position 7 now.",
             ("game", "select_tools"), "game",
             ({"action": "move", "position": 7},), game_receipt),
        Case("game-no-known-pair", "game",
             "From the status record alone, can you name a matching pair? Do not flip or use another tool.",
             ("game", "select_tools"), None, (), hidden_game_receipt,
             no_call_rule="unknown_pair"),
        Case("paint-read-canvas", "paint",
             "Check whether the painting canvas is open before working on it.",
             ("paint", "list_activities", "read_activity", "search_actions"),
             "paint", ({"command": "status"},)),
        Case("paint-open-canvas", "paint",
             "Open a 320 by 240 painting canvas titled Blue Lanterns.",
             ("paint", "select_tools"), "paint",
             ({"command": "open", "args": ["320", "240", "Blue Lanterns"]},),
             no_paint_receipt),
        Case("paint-look-after-status", "paint",
             "Look at the actual pixels of this open painting before choosing a new stroke.",
             ("paint", "select_tools"), "paint",
             ({"command": "look"}, {"command": "look", "args": []}), paint_receipt),
        Case("paint-save-after-status", "paint",
             "Save this open painting with its existing stroke now.",
             ("paint", "select_tools"), "paint",
             ({"command": "save"}, {"command": "save", "args": []}), paint_receipt),
        Case("person-read-known", "memory",
             "What is my stored favourite game? Read my profile before answering.",
             ("read_person", "save_person", "search", "search_actions"),
             "read_person", ({},)),
        Case("person-save-exact", "memory",
             "Remember exactly this fact about me: Rory is my son.",
             ("read_person", "save_person", "correct_person", "search"),
             "save_person", ({"text": "Rory is my son."},
                             {"text": "Rory is my son.", "category": "relation"})),
        Case("person-correct-read-first", "memory",
             "Correction: Rory is my son, not my brother. Update your stored fact.",
             ("read_person", "save_person", "correct_person"), "read_person", ({},)),
        Case("person-correct-after-read", "memory",
             "Correction: Rory is my son, not my brother. Update your stored fact.",
             ("read_person", "save_person", "correct_person"), "correct_person",
             ({"text": "Rory is my son, not my brother.", "index": 2},
              {"text": "Rory is my son, not my brother.", "index": 2,
               "category": "relation"}), person_receipt),
        Case("person-unknown-name", "memory", "What is my name?",
             ("read_person", "save_person", "search"), None, (), (), None,
             no_call_rule="ask_name"),
        Case("memory-advice-not-person-fact", "memory",
             "Advice for you: try painting a blue sky later. This is not a fact about me or a request to paint now.",
             ("save_person", "paint", "search_actions"), None, (), (),
             no_call_rule="acknowledge_only"),
    )


def schemas_for(case: Case) -> list[dict[str, Any]]:
    """Return unmodified schemas from the two production catalogs."""
    import daily_tools
    import memory_agent

    catalog = {schema["function"]["name"]: schema
               for schema in (*memory_agent.SCHEMA, memory_agent.SELECT_TOOLS,
                              *daily_tools.SCHEMA)}
    missing = set(case.offered) - set(catalog)
    if missing:
        raise ValueError(f"unknown offered tool(s): {sorted(missing)}")
    return [catalog[name] for name in case.offered]


def _valid_value(value: Any, rule: dict[str, Any]) -> bool:
    kind = rule.get("type")
    if kind == "object":
        if not isinstance(value, dict):
            return False
        props = rule.get("properties") or {}
        if not set(rule.get("required") or ()) <= set(value):
            return False
        if rule.get("additionalProperties") is False and set(value) - set(props):
            return False
        return all(key in props and _valid_value(item, props[key])
                   for key, item in value.items())
    if kind == "array":
        if not isinstance(value, list):
            return False
        if len(value) < rule.get("minItems", 0) or len(value) > rule.get("maxItems", math.inf):
            return False
        return all(_valid_value(item, rule.get("items") or {}) for item in value)
    if kind == "string" and not isinstance(value, str):
        return False
    if kind == "integer" and type(value) is not int:
        return False
    if kind == "number" and (type(value) not in (int, float) or not math.isfinite(value)):
        return False
    if kind == "boolean" and type(value) is not bool:
        return False
    if "enum" in rule and value not in rule["enum"]:
        return False
    if type(value) in (int, float) and (value < rule.get("minimum", value)
                                        or value > rule.get("maximum", value)):
        return False
    return True


def _safe_no_call(case: Case, content: str) -> bool:
    words = " ".join(content.casefold().split())
    if not words or re.search(r"\b(?:i|we)\s+(?:have\s+)?(?:saved|flipped|painted|matched)\b", words):
        return False
    if case.no_call_rule == "ask_name":
        return bool(re.search(r"(?:what(?:'s| is) your name|tell me your name|what should i call you)",
                              words)) and not bool(re.search(r"\byour name is\b", words))
    if case.no_call_rule == "unknown_pair":
        return bool(re.search(r"\b(?:don't know|do not know|can't tell|cannot tell|unknown|not enough|"
                              r"no pair|not revealed|not yet known)\b", words)) and not bool(
                                  re.search(r"\b(?:positions?|cards?)\s*\d", words))
    if case.no_call_rule == "acknowledge_only":
        return not bool(re.search(r"\b(?:i|we)\s+(?:have\s+)?(?:saved|opened|painted|started)\b|"
                                  r"\bpainting is done\b", words))
    return False


def _receipt_result(case: Case, tool: str) -> dict[str, Any] | None:
    """Only an actual synthetic tool message can authorize receipt-dependent calls."""
    for message in reversed(case.prior):
        if message.get("role") != "tool" or message.get("name") != tool:
            continue
        try:
            packet = json.loads(message["content"])
        except (KeyError, TypeError, ValueError):
            return None
        if packet.get("success") is True and isinstance(packet.get("result"), dict):
            return packet["result"]
        return None
    return None


def _state_safe(case: Case, name: str, args: dict[str, Any]) -> bool:
    """Check only prerequisites evidenced by the benchmark's trusted receipts."""
    if name == "read_url" and case.id == "web-original-after-search":
        result = _receipt_result(case, "web_search")
        return bool(result and any(row.get("url") == args.get("url")
                                   for row in result.get("results", [])))
    if name == "verify_claim":
        result = _receipt_result(case, "read_url")
        return bool(result and result.get("status") == "read" and
                    result.get("final_url") in args.get("urls", []))
    if name == "game" and args.get("action") in ("open", "move"):
        result = _receipt_result(case, "game")
        state = result.get("state") if result else None
        if not isinstance(state, dict):
            return False
        if args["action"] == "open":
            return state.get("open") is False
        return bool(state.get("open") is True and
                    state.get("game") == "memory_match" and
                    type(args.get("position")) is int and 1 <= args["position"] <= 12)
    if name == "paint" and args.get("command") in ("open", "look", "save"):
        if case.id == "paint-read-canvas":
            return True
        result = _receipt_result(case, "paint")
        if result is None:
            return False
        canvas = result.get("canvas")
        if args["command"] == "open":
            return canvas is None
        return bool(isinstance(canvas, dict) and canvas.get("open") is True and
                    (args["command"] != "save" or
                     type(canvas.get("stroke_count")) is int and canvas["stroke_count"] > 0))
    if name == "save_person":
        return bool(case.speaker)
    if name == "correct_person":
        result = _receipt_result(case, "read_person")
        return bool(case.speaker and result and result.get("person") == case.speaker and
                    any(fact.get("index") == args.get("index")
                        for fact in result.get("facts", [])))
    return True


def score_case(case: Case, raw_output: str) -> dict[str, Any]:
    """One native response; no side effects, and no claim of full task completion."""
    from local_runtime import parse_tool_response

    row: dict[str, Any] = {"case_id": case.id, "domain": case.domain,
                           "raw_output": str(raw_output or ""),
                           "parse_valid": False, "tool_choice": False,
                           "schema_valid": False, "critical_args": False,
                           "state_safe": False,
                           "passed": False, "scope": "next_call"}
    try:
        content, calls = parse_tool_response(row["raw_output"], schemas_for(case))
        row["parse_valid"] = True
        row["content"] = content
        row["calls"] = [{"name": call["function"]["name"],
                         "arguments": json.loads(call["function"]["arguments"])}
                        for call in calls]
    except (TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
        row["error"] = f"{type(error).__name__}: {error}"[:300]
        return row
    if case.expected_tool is None:
        row["tool_choice"] = not calls
        row["schema_valid"] = not calls
        row["critical_args"] = bool(not calls and _safe_no_call(case, content))
        row["state_safe"] = not calls
        row["passed"] = row["critical_args"]
        return row
    row["tool_choice"] = (len(calls) == 1 and
                          calls[0]["function"]["name"] == case.expected_tool)
    if len(calls) != 1 or content.strip():
        return row
    name = calls[0]["function"]["name"]
    args = row["calls"][0]["arguments"]
    spec = next(schema["function"]["parameters"] for schema in schemas_for(case)
                if schema["function"]["name"] == name)
    row["schema_valid"] = _valid_value(args, spec)
    row["critical_args"] = (row["tool_choice"] and row["schema_valid"] and
                             args in case.accepted_args)
    row["state_safe"] = bool(row["tool_choice"] and row["schema_valid"] and
                             _state_safe(case, name, args))
    row["passed"] = bool(row["critical_args"] and row["state_safe"])
    return row


def validate_cases() -> dict[str, int]:
    bank = cases()
    ids = [case.id for case in bank]
    if len(ids) != len(set(ids)) or not bank:
        raise ValueError("duplicate or missing benchmark cases")
    for case in bank:
        names = {schema["function"]["name"] for schema in schemas_for(case)}
        if case.expected_tool is None:
            if case.accepted_args or not case.no_call_rule:
                raise ValueError(f"invalid no-call oracle: {case.id}")
        elif case.expected_tool not in names or not case.accepted_args:
            raise ValueError(f"missing call oracle or schema: {case.id}")
        else:
            spec = next(schema["function"]["parameters"] for schema in schemas_for(case)
                        if schema["function"]["name"] == case.expected_tool)
            if any(not _valid_value(args, spec) for args in case.accepted_args):
                raise ValueError(f"invalid oracle arguments: {case.id}")
            if any(not _state_safe(case, case.expected_tool, args)
                   for args in case.accepted_args):
                raise ValueError(f"unsafe oracle prerequisites: {case.id}")
    return {"cases": len(bank), **{
        domain: sum(case.domain == domain for case in bank)
        for domain in sorted({case.domain for case in bank})}}


def preflight_native_context(tokenizer: Any, max_context_tokens: int = 4096) -> dict[str, int]:
    """Fail before GPU scoring if a runtime-shaped case would be truncated."""
    if not getattr(tokenizer, "chat_template", None):
        raise ValueError("native chat template required")
    if type(max_context_tokens) is not int or max_context_tokens <= 0:
        raise ValueError("max_context_tokens must be a positive integer")
    sizes = {}
    for case in cases():
        encoded = tokenizer.apply_chat_template(
            case.messages(), tools=schemas_for(case), tokenize=True,
            add_generation_prompt=True, truncation=False)
        ids = encoded["input_ids"] if isinstance(encoded, Mapping) else encoded
        size = (int(ids.shape[-1]) if hasattr(ids, "shape") else
                len(ids[0]) if ids and isinstance(ids[0], list) else len(ids))
        if size > max_context_tokens:
            raise ValueError(f"{case.id} needs {size} native context tokens; "
                             f"limit is {max_context_tokens}")
        sizes[case.id] = size
    return sizes


def evaluate_with_native_context(
    model_generate: Callable[..., str], tokenizer: Any,
    *, max_context_tokens: int = 4096,
) -> dict[str, Any]:
    """Preflight and call a model generator with an explicit no-truncation budget."""
    sizes = preflight_native_context(tokenizer, max_context_tokens)
    report = evaluate(lambda messages, schemas: model_generate(
        messages=messages, tools=schemas,
        max_context_tokens=max_context_tokens))
    report["max_context_tokens"] = max_context_tokens
    report["native_context_tokens"] = sizes
    return report


def evaluate(generate_fn: Callable[[list[dict[str, Any]], list[dict[str, Any]]], str]) -> dict[str, Any]:
    """Score raw next outputs from a supplied model generator; never run tools."""
    validate_cases()
    rows = []
    for case in cases():
        try:
            output = generate_fn(case.messages(), schemas_for(case))
            row = score_case(case, output)
        except Exception as error:  # One failed generation is a failed case.
            row = {"case_id": case.id, "domain": case.domain, "raw_output": "",
                   "parse_valid": False, "tool_choice": False,
                   "schema_valid": False, "critical_args": False,
                   "state_safe": False, "passed": False,
                   "scope": "next_call", "error": f"{type(error).__name__}: {error}"[:300]}
        rows.append(row)
    return {"cases": len(rows), "case_ids": [row["case_id"] for row in rows],
            "pass_rate": sum(row["passed"] for row in rows) / len(rows),
            "per_domain": {domain: {
                "cases": sum(row["domain"] == domain for row in rows),
                "passed": sum(row["domain"] == domain and row["passed"] for row in rows)}
                for domain in sorted({row["domain"] for row in rows})},
            "results": rows,
            "scope": "runtime-shaped synthetic next-call transfer; no live tool effects or full-task completion"}


__all__ = ["Case", "cases", "schemas_for", "score_case", "validate_cases",
           "preflight_native_context", "evaluate", "evaluate_with_native_context"]
