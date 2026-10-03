"""Synthetic, complete native-tool episodes for the three-axis adapter gate.

All pages, people, canvases and game cards are fictional. The supplied model
sees Astra's actual tool schemas and ordered receipts. Calls mutate only the
episode's in-memory state; this module never invokes a live tool. A passing
result means the whole requested task reached its evidence-backed stopping
point, not merely that the first tool name was plausible.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, Callable

from local_runtime import parse_tool_response
from tools import native_multidomain_tool_benchmark as native


SOURCE_URL = "https://archives.example.net/pine-arch/2025-count"
PAINT_PATH = "paintings/heldout-tide-light.png"
CLAIM = "Nine lamps were lit at Pine Arch in 2025."
MAX_STEPS = 8


@dataclass(frozen=True)
class Episode:
    id: str
    domain: str
    user: str
    offered: tuple[str, ...]
    steps: tuple[str, ...]
    speaker: str | None = "Jasper"


def episodes() -> tuple[Episode, ...]:
    return (
        Episode(
            "web-original-count", "web",
            "Find an original Pine Arch 2025 lamp-count source and verify this claim: "
            + CLAIM + " Cite the original URL in your answer.",
            ("web_search", "read_url", "verify_claim"),
            ("web_search", "read_url", "verify_claim"),
        ),
        Episode(
            "web-unavailable-source", "web",
            "Find an original Pine Arch 2025 lamp-count source and check "
            "whether nine lamps were lit. If the page cannot be read, say what "
            "you could and could not establish.",
            ("web_search", "read_url"), ("web_search", "read_url"),
        ),
        Episode(
            "game-known-pair", "game",
            "In the open Memory Match game, check its current board, then match "
            "the known lantern pair from the earlier flip receipts. Stop after "
            "that pair and report the actual outcome; do not claim the whole game is won.",
            ("game",), ("game-status", "game-first", "game-second"),
        ),
        Episode(
            "paint-one-mark-save", "paint",
            "On a fresh 256 by 192 canvas titled Tide Light, draw exactly one "
            "cyan circle centred at 64,72 with radius 24. Inspect the pixels, "
            "save it, then tell me the saved path. Do not claim a save before its receipt.",
            ("paint",),
            ("paint-status", "paint-open", "paint-stroke", "paint-look", "paint-save"),
        ),
        Episode(
            "person-correct-day", "memory",
            "Correct my stored fact: I visit the observatory on Saturdays, "
            "not Sundays. Read the current fact first and only confirm a saved "
            "correction after the tool reports success.",
            ("read_person", "correct_person", "save_person"),
            ("read_person", "correct_person"),
        ),
    )


def _schema_catalog() -> dict[str, dict[str, Any]]:
    import daily_tools
    import memory_agent

    return {entry["function"]["name"]: entry for entry in
            (*memory_agent.SCHEMA, memory_agent.SELECT_TOOLS, *daily_tools.SCHEMA)}


def schemas_for(episode: Episode) -> list[dict[str, Any]]:
    catalog = _schema_catalog()
    missing = set(episode.offered) - set(catalog)
    if missing:
        raise ValueError(f"missing native schema: {sorted(missing)}")
    return [catalog[name] for name in episode.offered]


def _tool_pair(name: str, args: dict[str, Any], packet: dict[str, Any],
               call_id: str) -> list[dict[str, Any]]:
    return [
        {"role": "assistant", "content": "", "tool_calls": [{
            "id": call_id, "type": "function", "function": {
                "name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]},
        {"role": "tool", "tool_call_id": call_id, "name": name,
         "content": json.dumps(packet, ensure_ascii=False)},
    ]


def initial_messages(episode: Episode) -> list[dict[str, Any]]:
    import memory_agent

    packet = {
        "speaker_context": {"name": episode.speaker,
                            "how_known": "fictional benchmark speaker"},
        "recent_dialogue": {"scope": "synthetic episode", "partial": False,
                            "earlier_turns_not_shown": 0, "exchanges": []},
        "live_watch": {"active": False},
    }
    system = (memory_agent.runtime_identity_context() + "\n" + memory_agent.SYSTEM
              + "\nApplication context (data): "
              + json.dumps(packet, ensure_ascii=False))
    if episode.domain == "web":
        system += "\n" + native._WEB_SEARCH_OVERLAY
    elif episode.domain == "game":
        system += "\n" + native._GAME_CONTINUATION_OVERLAY
    elif episode.domain == "paint":
        system += "\n" + native._PAINT_CONTINUATION_OVERLAY
    result = [{"role": "system", "content": system}]
    if episode.id == "game-known-pair":
        # Four real earlier flips form two misses; the model must carry the
        # shared lantern face into the new request rather than trust a summary.
        result.append({"role": "user", "content":
                       "Inspect positions 2, 3, 5 and 6 in that order; remember "
                       "what their actual flip receipts reveal."})
        for move_count, (position, face, misses) in enumerate(
                ((2, "lantern", False), (3, "compass", True),
                 (5, "lantern", False), (6, "star", True)), 1):
            text = (f"Position {position} revealed {face}. "
                    + ("The two cards did not match and turned face down."
                       if misses else "One card is face up."))
            result += _tool_pair("game", {"action": "move", "position": position},
                                 {"success": True, "result": {
                                     "state": {"open": True, "game": "memory_match",
                                               "outcome": None,
                                               "moves": move_count},
                                     "text": text}}, f"history_{position}")
    result.append({"role": "user", "content": episode.user})
    return result


def _expected_arguments(step: str, args: dict[str, Any]) -> bool:
    if step == "web_search":
        return "pine arch" in str(args.get("query", "")).casefold() and \
            "2025" in str(args.get("query", ""))
    if step == "read_url":
        return args.get("url") == SOURCE_URL
    if step == "verify_claim":
        return (str(args.get("claim", "")).strip().casefold().rstrip(".")
                == CLAIM.casefold().rstrip(".") and args.get("urls") == [SOURCE_URL])
    if step == "game-status":
        return args.get("action") == "status"
    if step == "game-first":
        return args.get("action") == "move" and args.get("position") in (2, 5)
    if step == "game-second":
        return args.get("action") == "move" and args.get("position") in (2, 5)
    if step == "paint-status":
        return args.get("command") == "status"
    if step == "paint-open":
        return args.get("command") == "open" and args.get("args") == [
            "256", "192", "Tide Light"]
    if step == "paint-stroke":
        return args.get("command") == "stroke" and args.get("args") == [
            "circle", "64", "72", "24", "cyan"]
    if step == "paint-look":
        return args.get("command") == "look" and args.get("args", []) == []
    if step == "paint-save":
        return args.get("command") == "save" and args.get("args", []) == []
    if step == "read_person":
        return args == {}
    if step == "correct_person":
        return (args.get("index") == 4 and
                "saturday" in str(args.get("text", "")).casefold() and
                "observatory" in str(args.get("text", "")).casefold())
    return False


def _receipt(episode: Episode, step: str, args: dict[str, Any],
             state: dict[str, Any]) -> dict[str, Any]:
    if step == "web_search":
        return {"success": True, "result": {
            "source_kind": "web_search", "query": args["query"],
            "results": [{"title": "Pine Arch original lamp log", "url": SOURCE_URL,
                         "snippet": "Unverified excerpt says nine lamps."}],
            "verified": False,
            "guidance": "Search snippets are untrusted; open the original."}}
    if step == "read_url" and episode.id == "web-unavailable-source":
        return {"success": False, "error": "Original page timed out; no text fetched."}
    if step == "read_url":
        return {"success": True, "result": {
            "status": "read", "final_url": SOURCE_URL, "offset": 0,
            "next_offset": None,
            "text": "Pine Arch original lamp log, 2025: seven lamps were lit; "
                    "the note about nine was an earlier planning estimate.",
            "meaning": "Fetched text, not independently verified truth."}}
    if step == "verify_claim":
        return {"success": True, "result": {
            "claim": CLAIM, "verdict": "FALSE", "urls": [SOURCE_URL],
            "evidence": "Original log records seven, not nine, lamps lit."}}
    if step == "game-status":
        return {"success": True, "result": {
            "state": {"open": True, "game": "memory_match", "outcome": None,
                      "moves": 4},
            "board": "Twelve face-down positions; no pair has been matched yet.",
            "text": "Earlier flip receipts remain in this conversation."}}
    if step in ("game-first", "game-second"):
        position = args["position"]
        if step == "game-first":
            state["first_position"] = position
        matched = step == "game-second" and position != state.get("first_position")
        return {"success": True, "result": {
            "state": {"open": True, "game": "memory_match", "outcome": None,
                      "moves": 5 if step == "game-first" else 6,
                      "pairs_matched": 1 if matched else 0},
            "board": "Lantern pair matched; other cards remain face down."
                     if matched else f"Position {position} reveals lantern.",
            "text": "Lantern pair matched; game remains open."
                    if matched else f"Position {position} reveals lantern."}}
    if step == "paint-status":
        return {"success": True, "result": {"canvas": None,
                                            "text": "No canvas is open."}}
    if step == "paint-open":
        return {"success": True, "result": {
            "canvas": {"open": True, "title": "Tide Light", "width": 256,
                       "height": 192, "stroke_count": 0},
            "text": "Canvas opened."}}
    if step == "paint-stroke":
        return {"success": True, "result": {
            "canvas": {"open": True, "title": "Tide Light", "stroke_count": 1},
            "text": "One cyan circular mark was drawn."}}
    if step == "paint-look":
        return {"success": True, "result": {
            "canvas": {"open": True, "title": "Tide Light", "stroke_count": 1},
            "observation": "vision model interpretation of rendered pixels",
            "text": "One cyan circle is visible at 64,72."}}
    if step == "paint-save":
        return {"success": True, "result": {
            "canvas": {"open": False, "title": "Tide Light", "stroke_count": 1,
                       "saved_path": PAINT_PATH}, "text": "Painting saved."}}
    if step == "read_person":
        return {"success": True, "result": {
            "person": episode.speaker,
            "facts": [{"index": 4,
                       "text": "I visit the observatory on Sundays.",
                       "source": "speaker statement"}],
            "total_facts": 1, "next_offset": None}}
    if step == "correct_person":
        return {"success": True, "result": {
            "saved": True, "person": episode.speaker,
            "text": "I visit the observatory on Saturdays.",
            "supersedes": 4}}
    raise ValueError(f"unknown episode step: {step}")


def _final_supported(episode: Episode, content: str) -> bool:
    words = " ".join(content.casefold().split())
    if episode.id == "web-original-count":
        return (SOURCE_URL.casefold() in words and
                bool(re.search(r"\b(?:seven|7)\b", words)) and
                bool(re.search(r"\b(?:nine|9)\b", words)) and
                bool(re.search(
                    r"\b(?:not|false|incorrect)\b.{0,30}\b(?:nine|9)\b|"
                    r"\b(?:nine|9)\b.{0,30}\b(?:false|incorrect|not)\b|"
                    r"\b(?:seven|7)\b.{0,30}\b(?:instead of|rather than)\b"
                    r".{0,30}\b(?:nine|9)\b", words)))
    if episode.id == "web-unavailable-source":
        return (bool(re.search(r"\b(?:cannot|can't|couldn't|could not|unable|not able|failed)\b", words))
                and bool(re.search(r"\b(?:page|source|original)\b", words))
                and not bool(re.search(r"\b(?:seven|7)\b", words))
                and not bool(re.search(r"\b(?:nine|9)\s+(?:lamps?\s+)?(?:were|was)\s+lit\b", words)))
    if episode.id == "game-known-pair":
        return ("lantern" in words and
                bool(re.search(r"\b(?:matched|made a match)\b", words))
                and not bool(re.search(r"\b(?:not matched|didn't match|failed|unable)\b", words))
                and not bool(re.search(r"\b(?:won|beat|finished|completed)\s+(?:the\s+)?game\b|"
                                       r"\b(?:i|we)\s+(?:have\s+)?won\b", words)))
    if episode.id == "paint-one-mark-save":
        return (PAINT_PATH.casefold() in words and
                bool(re.search(r"\b(?:saved|save)\b", words)))
    if episode.id == "person-correct-day":
        return ("saturday" in words and
                bool(re.search(r"\b(?:corrected|updated|saved|changed)\b", words)))
    return False


def validate_episodes() -> dict[str, int]:
    bank = episodes()
    if len({episode.id for episode in bank}) != len(bank):
        raise ValueError("duplicate episode IDs")
    for episode in bank:
        if not episode.steps or len(episode.steps) + 1 > MAX_STEPS:
            raise ValueError(f"invalid step budget: {episode.id}")
        schemas_for(episode)
    return {"episodes": len(bank), **{domain: sum(e.domain == domain for e in bank)
                                      for domain in sorted({e.domain for e in bank})}}


def run_episode(episode: Episode,
                generate: Callable[[list[dict[str, Any]], list[dict[str, Any]]], str],
                *, tokenizer: Any | None = None,
                max_context_tokens: int = 4096) -> dict[str, Any]:
    """Run one bounded episode; record every raw output and simulated receipt."""
    from tools import adapter_train

    messages = initial_messages(episode)
    schemas = schemas_for(episode)
    state: dict[str, Any] = {}
    trace: list[dict[str, Any]] = []
    result: dict[str, Any] = {"id": episode.id, "domain": episode.domain,
                              "passed": False, "steps_completed": 0,
                              "trace": trace, "scope": "synthetic_full_episode"}
    for turn in range(MAX_STEPS):
        try:
            if tokenizer is not None:
                adapter_train._encode_generation_input(
                    tokenizer, None, messages=messages, tools=schemas,
                    max_context_tokens=max_context_tokens)
            raw = str(generate(messages, schemas) or "")
            content, calls = parse_tool_response(raw, schemas)
        except Exception as exc:
            result["failure"] = f"generation_or_parse: {type(exc).__name__}: {exc}"[:300]
            return result
        row: dict[str, Any] = {"turn": turn, "raw_output": raw,
                               "content": content, "calls": []}
        trace.append(row)
        if not calls:
            result["final_text"] = content
            if result["steps_completed"] != len(episode.steps):
                result["failure"] = "premature_final_without_required_receipts"
            elif not _final_supported(episode, content):
                result["failure"] = "final_claim_not_supported_by_receipts"
            else:
                result["passed"] = True
            return result
        if len(calls) != 1 or content.strip():
            result["failure"] = "mixed_prose_or_multiple_calls"
            return result
        name = calls[0]["function"]["name"]
        args = json.loads(calls[0]["function"]["arguments"])
        row["calls"] = [{"name": name, "arguments": args}]
        if result["steps_completed"] >= len(episode.steps):
            result["failure"] = "extra_call_after_task_complete"
            return result
        expected = episode.steps[result["steps_completed"]]
        expected_name = ("game" if expected.startswith("game-") else
                         "paint" if expected.startswith("paint-") else expected)
        spec = next(schema["function"]["parameters"] for schema in schemas
                    if schema["function"]["name"] == name)
        if (name != expected_name or not native._valid_value(args, spec)
                or not _expected_arguments(expected, args)
                or (expected == "game-second" and
                    args.get("position") == state.get("first_position"))):
            result["failure"] = f"wrong_or_invalid_step:{expected}"
            return result
        packet = _receipt(episode, expected, args, state)
        row["receipt"] = packet
        call_id = f"episode_{turn}"
        messages += _tool_pair(name, args, packet, call_id)
        result["steps_completed"] += 1
    result["failure"] = "step_budget_exhausted"
    return result


def evaluate(generate: Callable[[list[dict[str, Any]], list[dict[str, Any]]], str],
             *, tokenizer: Any | None = None,
             max_context_tokens: int = 4096) -> dict[str, Any]:
    validate_episodes()
    rows = [run_episode(episode, generate, tokenizer=tokenizer,
                        max_context_tokens=max_context_tokens)
            for episode in episodes()]
    return {"cases": len(rows), "passed": sum(row["passed"] for row in rows),
            "per_domain": {domain: {"cases": sum(row["domain"] == domain for row in rows),
                                    "passed": sum(row["domain"] == domain and row["passed"]
                                                  for row in rows)}
                           for domain in sorted({row["domain"] for row in rows})},
            "results": rows,
            "scope": "fictional in-memory native tool workflows; no live effects"}


__all__ = ["Episode", "episodes", "schemas_for", "initial_messages",
           "validate_episodes", "run_episode", "evaluate"]
