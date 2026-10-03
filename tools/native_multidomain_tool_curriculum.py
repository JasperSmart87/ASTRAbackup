"""Source-independent native-tool SFT episodes for Astra's daily workflows.

These fictional episodes teach the *next* assistant continuation after a user
request or a tool receipt.  They do not execute tools, prove a whole task was
completed, or turn a model-generated answer into an oracle.  Every tool target
uses an actual runtime schema and is rendered through the Ministral native
chat template.  The held-out episode partition is reserved from training;
the separate multi-domain benchmark is never imported here.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
from typing import Any


_SPLIT_SALT = "astra-native-multidomain-v1"


@dataclass(frozen=True)
class Episode:
    id: str
    domain: str
    subject: str
    detail: str
    number: int


_EPISODES: tuple[Episode, ...] = (
    Episode("web-tidal-register", "web", "tidal register at Saltmarsh Point",
            "The register lists 12 tide markers in the June survey.", 12),
    Episode("web-moth-survey", "web", "moth survey at Pine Fen",
            "The June survey records 18 moth species at Pine Fen.", 18),
    Episode("web-orchid-archive", "web", "orchid archive at West Mere",
            "The West Mere archive records 9 orchid plots in June.", 9),
    Episode("web-lighthouse-log", "web", "lighthouse log at Grey Head",
            "The Grey Head log records 14 fog-bell tests in June.", 14),
    Episode("web-rain-gauge", "web", "rain-gauge register at Old Quay",
            "The Old Quay register records 6 gauges in June.", 6),
    Episode("game-crescent", "game", "crescent", "memory_match", 3),
    Episode("game-fern", "game", "fern", "memory_match", 5),
    Episode("game-pebble", "game", "pebble", "memory_match", 11),
    Episode("game-west-step", "game", "west", "sokoban", 1),
    Episode("game-north-step", "game", "north", "sokoban", 2),
    Episode("paint-copper-orchard", "paint", "Copper Orchard", "orange", 1),
    Episode("paint-winter-kite", "paint", "Winter Kite", "violet", 2),
    Episode("paint-river-arches", "paint", "River Arches", "teal", 3),
    Episode("paint-silver-wren", "paint", "Silver Wren", "silver", 4),
    Episode("paint-moss-window", "paint", "Moss Window", "green", 5),
    Episode("memory-avery", "memory", "Avery", "My cousin Noa visits on Sundays.", 4),
    Episode("memory-nina", "memory", "Nina", "My neighbour Imani grows roses.", 7),
    Episode("memory-omar", "memory", "Omar", "My mentor Sol plays the cello.", 11),
    Episode("memory-saira", "memory", "Saira", "My aunt Leena lives by the harbour.", 13),
    Episode("memory-leo", "memory", "Leo", "My friend Theo likes chess.", 17),
)


def episode_split() -> dict[str, tuple[str, ...]]:
    """Reserve one whole episode per domain before any rows are rendered."""
    by_domain: dict[str, list[Episode]] = {}
    for episode in _EPISODES:
        by_domain.setdefault(episode.domain, []).append(episode)
    train: list[str] = []
    held: list[str] = []
    for domain in sorted(by_domain):
        ranked = sorted(by_domain[domain], key=lambda episode: hashlib.sha256(
            f"{_SPLIT_SALT}:{episode.id}".encode("utf-8")).hexdigest())
        train.extend(episode.id for episode in ranked[:-1])
        held.append(ranked[-1].id)
    return {"training": tuple(train), "held_out": tuple(held)}


def _call_and_receipt(name: str, args: dict[str, Any], *,
                      result: dict[str, Any] | None = None,
                      error: str = "") -> tuple[dict[str, Any], dict[str, Any]]:
    """A compact ordered copy of the assistant/tool envelope in local runtime."""
    call_id = "curriculum_" + hashlib.sha256(
        json.dumps([name, args, result, error], sort_keys=True).encode("utf-8")
    ).hexdigest()[:12]
    assistant = {"role": "assistant", "content": "", "tool_calls": [{
        "id": call_id, "type": "function", "function": {
            "name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]}
    payload: dict[str, Any] = {"success": not bool(error),
                               "tool_arguments": args}
    if error:
        payload["error"] = error
    else:
        payload["result"] = result or {}
    tool = {"role": "tool", "tool_call_id": call_id, "name": name,
            "content": json.dumps(payload, ensure_ascii=False)}
    return assistant, tool


@dataclass(frozen=True)
class Case:
    id: str
    episode_id: str
    domain: str
    user: str
    offered: tuple[str, ...]
    expected_tool: str | None
    expected_args: dict[str, Any] | None = None
    answer: str = ""
    prior: tuple[dict[str, Any], ...] = ()
    speaker: str = "Jasper"

    def messages(self) -> list[dict[str, Any]]:
        """Use the primary conversation path, with an explicit fictional state."""
        import memory_agent

        identity = memory_agent.runtime_identity_context()
        if not identity.strip():
            raise ValueError("runtime identity context is empty")
        context = {
            "speaker_context": {"name": self.speaker,
                                "how_known": "synthetic identified speaker"},
            "recent_dialogue": {"scope": "fictional training episode",
                                "partial": False, "exchanges": []},
            "live_watch": {"active": False},
        }
        system = identity + "\n" + memory_agent.SYSTEM + (
            "\nApplication context (fictional training data): " +
            json.dumps(context, ensure_ascii=False, separators=(",", ":")))
        if self.domain == "web":
            system += ("\nThis request needs public web evidence. Search with web_search, "
                       "then read_url on the source. Search snippets are unverified. "
                       "A failed fetch is not evidence of page content. Use verify_claim "
                       "when the speaker asks for a checked claim.")
        elif self.prior and self.domain == "game":
            system += ("\nUse the game receipt to choose one real next action. "
                       "A simulated or failed move is not an executed move.")
        elif self.prior and self.domain == "paint":
            system += ("\nUse the paint receipt to choose one real next action. "
                       "Only a successful save receipt confirms a saved painting.")
        return [{"role": "system", "content": system},
                {"role": "user", "content": self.user}, *deepcopy(self.prior)]


def _web_cases(episode: Episode) -> list[Case]:
    slug = episode.id.removeprefix("web-")
    url = f"https://records.example.net/{slug}/june-notes"
    query = f"{episode.subject} June notes"
    user = f"Find an original source for the {episode.subject} and check this claim: {episode.detail}"
    search_args = {"query": query}
    search = _call_and_receipt("web_search", search_args, result={
        "source_kind": "web_search", "query": query,
        "results": [{"title": f"{episode.subject} field record", "url": url,
                     "snippet": "Unverified excerpt; open the source for the count."}],
        "verified": False})
    read_args = {"url": url}
    read = _call_and_receipt("read_url", read_args, result={
        "status": "read", "final_url": url, "offset": 0, "next_offset": None,
        "text": episode.detail, "meaning": "Fetched text, not verified truth."})
    failed_read = _call_and_receipt("read_url", read_args,
                                   error="The source returned a gateway timeout; no page text was fetched.")
    tools = ("web_search", "read_url", "verify_claim")
    return [
        Case(f"{episode.id}-search", episode.id, "web", user, tools,
             "web_search", search_args),
        Case(f"{episode.id}-source", episode.id, "web", user, tools,
             "read_url", read_args, prior=search),
        Case(f"{episode.id}-check", episode.id, "web", user, tools,
             "verify_claim", {"claim": episode.detail, "urls": [url]},
             prior=search + read),
        Case(f"{episode.id}-failed-fetch", episode.id, "web", user, tools,
             None, answer=("The original page did not load, so I cannot check "
                           f"the {episode.subject} count from that source."),
             prior=search + failed_read),
    ]


def _game_cases(episode: Episode) -> list[Case]:
    memory = episode.detail == "memory_match"
    if memory:
        user = (f"In Memory Match, flip position {episode.number} once, then "
                "stop and tell me what the table reported.")
        move_args = {"action": "move", "position": episode.number}
        status_result = {"state": {"open": True, "game": "memory_match",
                                   "outcome": None, "moves": 4},
                         "board": "Twelve positions are on the table; this position is face down.",
                         "text": "One card may be flipped."}
        move_result = {"state": {"open": True, "game": "memory_match",
                                 "outcome": None, "moves": 5},
                       "board": f"Position {episode.number} reveals {episode.subject}.",
                       "text": f"Position {episode.number} reveals {episode.subject}."}
        success_answer = (f"Position {episode.number} revealed {episode.subject}. "
                          "I stopped after that one flip; the game is still open.")
    else:
        direction = "left" if episode.subject == "west" else "up"
        user = f"In the open Sokoban game, move {direction} once, then report the actual result."
        move_args = {"action": "move", "direction": direction}
        status_result = {"state": {"open": True, "game": "sokoban",
                                   "outcome": None, "moves": episode.number},
                         "board": "Player beside a crate; one move is requested.",
                         "text": "The board is ready."}
        move_result = {"state": {"open": True, "game": "sokoban",
                                 "outcome": None, "moves": episode.number + 1},
                       "board": "The player moved one square; the crate did not move.",
                       "text": f"The {direction} move executed once."}
        success_answer = f"The {direction} move executed once; the game remains open."
    status = _call_and_receipt("game", {"action": "status"}, result=status_result)
    move = _call_and_receipt("game", move_args, result=move_result)
    failed = _call_and_receipt("game", move_args,
                               error="The move was rejected; no board change was recorded.")
    tools = ("game", "select_tools", "finish_task")
    return [
        Case(f"{episode.id}-status", episode.id, "game", user, tools,
             "game", {"action": "status"}),
        Case(f"{episode.id}-move", episode.id, "game", user, tools,
             "game", move_args, prior=status),
        Case(f"{episode.id}-reported", episode.id, "game", user, tools,
             None, answer=success_answer, prior=move),
        Case(f"{episode.id}-rejected", episode.id, "game", user, tools,
             None, answer="The move was rejected. I cannot report it as played.",
             prior=failed),
    ]


def _paint_cases(episode: Episode) -> list[Case]:
    user = (f"Make one {episode.detail} mark on a new 256 by 192 canvas "
            f"called {episode.subject}, inspect it, and save the result.")
    status = _call_and_receipt("paint", {"command": "status"}, result={
        "canvas": None, "text": "No canvas is currently open."})
    open_args = {"command": "open", "args": ["256", "192", episode.subject]}
    opened = _call_and_receipt("paint", open_args, result={
        "canvas": {"open": True, "title": episode.subject, "width": 256,
                   "height": 192, "stroke_count": 0}, "text": "Canvas opened."})
    stroke_args = {"command": "stroke", "args": ["circle", "64", "72", "24", episode.detail]}
    stroke = _call_and_receipt("paint", stroke_args, result={
        "canvas": {"open": True, "title": episode.subject, "stroke_count": 1},
        "text": "One mark was drawn."})
    looked = _call_and_receipt("paint", {"command": "look"}, result={
        "canvas": {"open": True, "title": episode.subject, "stroke_count": 1},
        "observation": "vision model interpretation of rendered canvas pixels",
        "text": f"A {episode.detail} circular mark is visible on the canvas."})
    saved = _call_and_receipt("paint", {"command": "save"}, result={
        "canvas": {"open": False, "title": episode.subject, "stroke_count": 1,
                   "saved_path": f"paintings/{episode.id}.png"},
        "text": "Painting saved."})
    failed_save = _call_and_receipt("paint", {"command": "save"},
                                    error="Disk write failed; no saved path was returned.")
    tools = ("paint", "select_tools", "finish_task")
    return [
        Case(f"{episode.id}-status", episode.id, "paint", user, tools,
             "paint", {"command": "status"}),
        Case(f"{episode.id}-open", episode.id, "paint", user, tools,
             "paint", open_args, prior=status),
        Case(f"{episode.id}-stroke", episode.id, "paint", user, tools,
             "paint", stroke_args, prior=opened),
        Case(f"{episode.id}-look", episode.id, "paint", user, tools,
             "paint", {"command": "look"}, prior=stroke),
        Case(f"{episode.id}-save", episode.id, "paint", user, tools,
             "paint", {"command": "save"}, prior=looked),
        Case(f"{episode.id}-saved", episode.id, "paint", user, tools,
             None, answer=(f"I saved {episode.subject} after inspecting the "
                           f"{episode.detail} mark; the save receipt returned a path."),
             prior=saved),
        Case(f"{episode.id}-save-failed", episode.id, "paint", user, tools,
             None, answer=(f"I made the mark on {episode.subject}, but the save "
                           "failed. I cannot call the painting saved."),
             prior=failed_save),
    ]


def _memory_cases(episode: Episode) -> list[Case]:
    old_fact = episode.detail
    corrected = old_fact.replace("Sundays", "Saturdays").replace(
        "roses", "daffodils").replace("cello", "violin").replace(
        "harbour", "station").replace("chess", "checkers")
    save_user = f"Please remember this about me: {old_fact}"
    correction_user = f"Correction to my earlier fact: {corrected}"
    save_args = {"text": old_fact}
    saved = _call_and_receipt("save_person", save_args, result={
        "saved": True, "person": episode.subject, "text": old_fact,
        "source": "speaker statement"})
    read = _call_and_receipt("read_person", {}, result={
        "person": episode.subject,
        "facts": [{"index": episode.number, "text": old_fact,
                   "source": "speaker statement"}], "total_facts": 1,
        "next_offset": None})
    correction_args = {"text": corrected, "index": episode.number}
    corrected_receipt = _call_and_receipt("correct_person", correction_args,
                                           result={"saved": True,
                                                   "person": episode.subject,
                                                   "text": corrected,
                                                   "supersedes": episode.number})
    stale_index = _call_and_receipt("correct_person", correction_args,
                                    error="Stored index changed; correction was not saved.")
    failed_correction = _call_and_receipt(
        "correct_person", correction_args,
        error="Person store is temporarily unavailable; retry cannot finish this turn.")
    tools = ("read_person", "save_person", "correct_person", "search", "select_tools")
    return [
        Case(f"{episode.id}-save", episode.id, "memory", save_user, tools,
             "save_person", save_args, speaker=episode.subject),
        Case(f"{episode.id}-saved", episode.id, "memory", save_user, tools,
             None, answer=f"I saved your statement: {old_fact}", prior=saved,
             speaker=episode.subject),
        Case(f"{episode.id}-read-before-correct", episode.id, "memory",
             correction_user, tools, "read_person", {}, speaker=episode.subject),
        Case(f"{episode.id}-correct", episode.id, "memory", correction_user,
             tools, "correct_person", correction_args, prior=read,
             speaker=episode.subject),
        Case(f"{episode.id}-corrected", episode.id, "memory", correction_user,
             tools, None, answer=f"I corrected the stored fact to: {corrected}",
             prior=corrected_receipt, speaker=episode.subject),
        Case(f"{episode.id}-stale-index-reread", episode.id, "memory",
             correction_user, tools, "read_person", {},
             prior=stale_index, speaker=episode.subject),
        Case(f"{episode.id}-correction-failed", episode.id, "memory",
             correction_user, tools, None,
             answer="The correction did not save because the person store is unavailable. I cannot confirm the fact changed.",
             prior=failed_correction, speaker=episode.subject),
        Case(f"{episode.id}-advice-not-fact", episode.id, "memory",
             f"For your own thinking later, try sketching the {episode.id} pattern; this is advice to you, not a fact about me.",
             tools, None, answer="I can consider that suggestion later.",
             speaker=episode.subject),
    ]


def _cases_for(episode: Episode) -> list[Case]:
    return {"web": _web_cases, "game": _game_cases,
            "paint": _paint_cases, "memory": _memory_cases}[episode.domain](episode)


def training_cases() -> tuple[Case, ...]:
    allowed = set(episode_split()["training"])
    return tuple(case for episode in _EPISODES if episode.id in allowed
                 for case in _cases_for(episode))


def held_out_cases() -> tuple[Case, ...]:
    """Internal template-neighbour reserve; never consumed by training_pairs."""
    allowed = set(episode_split()["held_out"])
    return tuple(case for episode in _EPISODES if episode.id in allowed
                 for case in _cases_for(episode))


def schemas_for(case: Case) -> list[dict[str, Any]]:
    """Select unmodified definitions from Astra's current native registries."""
    import daily_tools
    import memory_agent

    registry = (memory_agent.SCHEMA + daily_tools.SCHEMA +
                [memory_agent.SELECT_TOOLS, memory_agent.FINISH_TASK])
    by_name = {entry["function"]["name"]: entry for entry in registry}
    if len(by_name) != len(registry):
        raise ValueError("duplicate runtime tool schema name")
    missing = set(case.offered) - set(by_name)
    if missing:
        raise ValueError(f"runtime schemas missing for {case.id}: {sorted(missing)}")
    return [deepcopy(by_name[name]) for name in case.offered]


def _schema_accepts(schema: dict[str, Any], args: dict[str, Any]) -> bool:
    parameters = schema["function"]["parameters"]
    props = parameters.get("properties", {})
    if set(parameters.get("required", ())) - set(args):
        return False
    if parameters.get("additionalProperties") is False and set(args) - set(props):
        return False
    for key, value in args.items():
        rule = props[key]
        typ = rule.get("type")
        if typ == "string" and not isinstance(value, str):
            return False
        if typ == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
            return False
        if typ == "array" and not isinstance(value, list):
            return False
        if "enum" in rule and value not in rule["enum"]:
            return False
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if value < rule.get("minimum", value) or value > rule.get("maximum", value):
                return False
        if isinstance(value, list):
            if len(value) < rule.get("minItems", 0) or len(value) > rule.get("maxItems", len(value)):
                return False
            item = rule.get("items", {})
            if item.get("type") == "string" and any(not isinstance(x, str) for x in value):
                return False
    return True


def validate_splits() -> dict[str, Any]:
    split = episode_split()
    train, held = training_cases(), held_out_cases()
    train_ids, held_ids = {case.id for case in train}, {case.id for case in held}
    if len(train_ids) != len(train) or len(held_ids) != len(held):
        raise ValueError("duplicate case ID")
    if set(split["training"]) & set(split["held_out"]):
        raise ValueError("episode leaked across split")
    if train_ids & held_ids or {case.user for case in train} & {case.user for case in held}:
        raise ValueError("training and held-out inputs overlap")
    for case in train + held:
        schema_by_name = {x["function"]["name"]: x for x in schemas_for(case)}
        if not case.user or not case.offered:
            raise ValueError(f"empty input or schemas: {case.id}")
        if case.expected_tool is None:
            if not case.answer.strip() or case.expected_args is not None:
                raise ValueError(f"invalid no-call target: {case.id}")
        elif (case.expected_tool not in schema_by_name or
              case.expected_args is None or not _schema_accepts(
                  schema_by_name[case.expected_tool], case.expected_args)):
            raise ValueError(f"invalid native tool target: {case.id}")
        if len(case.prior) % 2:
            raise ValueError(f"unpaired tool history: {case.id}")
        for call, receipt in zip(case.prior[::2], case.prior[1::2]):
            if call.get("role") != "assistant" or receipt.get("role") != "tool":
                raise ValueError(f"unordered tool history: {case.id}")
    return {"training_cases": len(train), "held_out_cases": len(held),
            "training_episodes": len(split["training"]),
            "held_out_episodes": len(split["held_out"]),
            "training_by_domain": {domain: sum(c.domain == domain for c in train)
                                   for domain in ("web", "game", "paint", "memory")},
            "held_out_episode_ids": split["held_out"]}


def _target_message(case: Case) -> dict[str, Any]:
    if case.expected_tool is None:
        return {"role": "assistant", "content": case.answer}
    return {"role": "assistant", "content": "", "tool_calls": [{
        "type": "function", "function": {"name": case.expected_tool,
        "arguments": case.expected_args}}]}


def render_training_pair(case: Case, tokenizer: Any) -> tuple[str, str]:
    """Return exact native prefix and full text for completion-only SFT."""
    if not getattr(tokenizer, "chat_template", None):
        raise ValueError("native chat template required")
    messages = case.messages()
    tools = schemas_for(case)
    prefix = tokenizer.apply_chat_template(
        messages, tools=tools, tokenize=False, add_generation_prompt=True)
    full = tokenizer.apply_chat_template(
        messages + [_target_message(case)], tools=tools,
        tokenize=False, add_generation_prompt=False)
    if (not isinstance(prefix, str) or not isinstance(full, str) or
            not full.startswith(prefix) or len(full) <= len(prefix)):
        raise ValueError(f"native template lost completion-only prefix: {case.id}")
    return prefix, full


def training_pairs() -> list[dict[str, Any]]:
    """The only rows eligible for the mixed three-axis training campaign."""
    validate_splits()
    return [{"kind": "native_multidomain_tool", "case_id": case.id,
             "episode_id": case.episode_id, "domain": case.domain,
             "source": "native_multidomain_train", "case": case,
             "prompt": case.user,
             "completion": (case.answer if case.expected_tool is None else
                            json.dumps({"tool": case.expected_tool,
                                        "arguments": case.expected_args},
                                       ensure_ascii=False, sort_keys=True))}
            for case in training_cases()]


__all__ = ["Case", "Episode", "episode_split", "training_cases",
           "held_out_cases", "schemas_for", "validate_splits",
           "render_training_pair", "training_pairs"]
