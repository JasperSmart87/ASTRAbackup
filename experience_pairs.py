"""Read-only, evidence-gated adaptation examples from completed Astra turns.

The journal's ``success`` flag means that a tool returned, not that its intended
effect happened. This extractor currently accepts only activity mutations whose
returned snapshot matches a separately committed activity revision event. It
does not train, write a corpus, or assert that the user's larger goal was met.
The request and tool arguments can contain personal text: review examples before
putting them into a model or exporting them.
"""
from __future__ import annotations

import hashlib
import json
import math
from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Any
from urllib.parse import quote


ROOT = Path(__file__).resolve().parent
JOURNAL = ROOT / "turn_journal.sqlite3"
ACTIVITIES = ROOT / "activities.sqlite3"
_MUTATIONS = {"create_activity", "update_activity", "set_activity_review"}
_SNAPSHOT_LIMIT = 8000
_REQUEST_LIMIT = 2500
_CALL_LIMIT = 12000


def _open_read_only(path: Path) -> sqlite3.Connection:
    uri = "file:" + quote(str(path.resolve()).replace("\\", "/"), safe="/:") + "?mode=ro"
    db = sqlite3.connect(uri, uri=True, timeout=10)
    db.execute("PRAGMA query_only=ON")
    return db


def _tool_name(receipt: dict) -> str:
    args = receipt.get("arguments")
    call = receipt.get("call")
    return str((args.get("action") if isinstance(args, dict) else None)
               or (call.get("name") if isinstance(call, dict) else None) or "")


def _arguments(receipt: dict) -> dict | None:
    args = receipt.get("tool_arguments")
    if isinstance(args, dict):
        return args
    args = receipt.get("arguments")
    if not isinstance(args, dict):
        return None
    return {key: value for key, value in args.items() if key != "action"}


def _event(db: sqlite3.Connection, result: dict) -> dict | None:
    identity, revision = result.get("id"), result.get("revision")
    if not isinstance(identity, str) or not identity or type(revision) is not int:
        return None
    try:
        row = db.execute("SELECT data FROM events WHERE activity=? AND revision=?",
                         (identity, revision)).fetchone()
        event = json.loads(row[0]) if row else None
    except (sqlite3.DatabaseError, TypeError, ValueError):
        return None
    if not isinstance(event, dict) or not isinstance(event.get("snapshot"), dict):
        return None
    snapshot = event["snapshot"]
    # A receipt can add display metadata, but it must contain every persisted
    # field with exactly the same value. A matching ID/revision alone is weak.
    if any(result.get(key) != value for key, value in snapshot.items()):
        return None
    if event.get("activity") != identity or event.get("revision") != revision:
        return None
    return event


def _verified_mutation(db: sqlite3.Connection, turn: dict, receipt: dict,
                       previous: dict | None) -> dict | None:
    name, args = _tool_name(receipt), _arguments(receipt)
    result = receipt.get("result")
    if (name not in _MUTATIONS or receipt.get("success") is not True
            or not isinstance(args, dict) or not isinstance(result, dict)
            or result.get("unchanged") is True):
        return None
    event = _event(db, result)
    if event is None:
        return None
    timestamp = event.get("at")
    start = turn.get("at")
    end = turn.get("updated_at", start)
    try:
        invalid_time = any(type(value) not in (int, float) or not math.isfinite(value)
                           for value in (timestamp, start, end))
    except OverflowError:
        return None
    if invalid_time or end < start or not start - 2 <= timestamp <= end + 2:
        return None
    revision = result["revision"]
    if name == "create_activity":
        title, purpose = args.get("title"), args.get("purpose")
        if (event.get("action") != "created" or revision != 1
                or not isinstance(title, str) or not isinstance(purpose, str)
                or title.strip() != result.get("title")
                or purpose.strip() != result.get("purpose")):
            return None
    else:
        expected_action = "save" if name == "set_activity_review" else args.get("action")
        if expected_action in ("append", "restore"):
            expected_action = "save"
        if (event.get("action") != expected_action or type(args.get("revision")) is not int
                or args["revision"] != revision - 1 or previous is None
                or previous.get("id") != result["id"]
                or previous.get("revision") != revision - 1):
            return None
    return event


def _failed_call(receipt: dict) -> dict | None:
    if receipt.get("success") is not False:
        return None
    name = _tool_name(receipt)
    if name not in _MUTATIONS:
        return None
    call = receipt.get("call")
    args = _arguments(receipt)
    if args is None and isinstance(call, dict):
        raw = call.get("arguments")
        try:
            args = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            pass
    error = receipt.get("error")
    if not isinstance(args, dict) or not isinstance(error, str) or not error.strip():
        return None
    return {"tool": name, "arguments": args, "error": error[:1000]}


def extract_pairs(journal_path: Path = JOURNAL, activities_path: Path = ACTIVITIES,
                  *, limit_turns: int = 1000, include_solo: bool = False) -> list[dict]:
    """Return verified activity-call pairs; never mutate either database.

    A pair proves a saved revision existed at that turn. It does not certify
    the notebook's claims, appropriateness of the action, or later outcomes.
    Solo decisions are opt-in because their prompts were model-generated.
    """
    journal_path, activities_path = Path(journal_path), Path(activities_path)
    if not journal_path.is_file() or not activities_path.is_file():
        return []
    try:
        with closing(_open_read_only(journal_path)) as journal, closing(_open_read_only(activities_path)) as activity:
            rows = journal.execute("SELECT data FROM turns ORDER BY at DESC LIMIT ?",
                                   (max(1, min(100000, int(limit_turns))),)).fetchall()
            pairs: list[dict] = []
            for (raw,) in reversed(rows):
                try:
                    turn = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if not isinstance(turn, dict):
                    continue
                origin = turn.get("origin")
                if (turn.get("completed") is not True
                        or turn.get("interrupted") or origin not in
                        (("human turn", "solo activity continuation") if include_solo else ("human turn",))):
                    continue
                request = turn.get("request")
                receipts = turn.get("receipts")
                if (not isinstance(request, str) or not request.strip()
                        or len(request) > _REQUEST_LIMIT or not isinstance(receipts, list)):
                    continue
                known: dict[str, dict] = {}
                failed: list[tuple[int, dict]] = []
                for index, receipt in enumerate(receipts):
                    if not isinstance(receipt, dict):
                        continue
                    name, args, result = _tool_name(receipt), _arguments(receipt), receipt.get("result")
                    if (name == "read_activity" and receipt.get("success") is True
                            and isinstance(result, dict) and _event(activity, result)):
                        known[result["id"]] = result
                        continue
                    if name not in _MUTATIONS:
                        continue
                    if receipt.get("success") is False:
                        failure = _failed_call(receipt)
                        if failure:
                            failed.append((index, failure))
                        continue
                    if not isinstance(result, dict) or not isinstance(args, dict):
                        continue
                    if not isinstance(result.get("id"), str):
                        continue
                    previous = known.get(result["id"])
                    event = _verified_mutation(activity, turn, receipt, previous)
                    if event is None:
                        continue
                    prior = None if name == "create_activity" else previous
                    if prior is not None and len(json.dumps(prior, ensure_ascii=False)) > _SNAPSHOT_LIMIT:
                        continue
                    recovered = next((failure for step, failure in reversed(failed)
                                      if index - step <= 5 and failure["tool"] == name
                                      and failure["arguments"] != args), None)
                    prompt_data: dict[str, Any] = {"request": request}
                    if prior is not None:
                        prompt_data["prior_verified_activity"] = prior
                    if recovered is not None:
                        prompt_data["failed_attempt"] = recovered
                    completion = {"tool": name, "arguments": args}
                    if len(json.dumps(completion, ensure_ascii=False)) > _CALL_LIMIT:
                        continue
                    pairs.append({
                        "kind": "adaptation", "skill": "activity_tool_call",
                        "subtype": "recovery" if recovered else "persisted_mutation",
                        "prompt": json.dumps(prompt_data, ensure_ascii=False, sort_keys=True),
                        "completion": json.dumps(completion, ensure_ascii=False, sort_keys=True),
                        "evidence": {"turn_id": turn.get("id"), "receipt_index": index,
                                     "activity_id": result["id"], "revision": result["revision"],
                                     "event_id": event.get("id"),
                                     "scope": "persisted revision, not factual or task correctness"},
                    })
                    known[result["id"]] = result
            return pairs
    except (OSError, sqlite3.DatabaseError, ValueError):
        return []


def split_held_out(pairs: list[dict], *, percent: int = 20) -> tuple[list[dict], list[dict]]:
    """Stable subject-level split: every revision of one activity stays together."""
    if not 0 <= percent <= 100:
        raise ValueError("percent must be between 0 and 100")
    train, held_out = [], []
    for pair in pairs:
        identity = str(pair.get("evidence", {}).get("activity_id", ""))
        bucket = int(hashlib.sha256(identity.encode("utf-8")).hexdigest()[:8], 16) % 100
        (held_out if bucket < percent else train).append(pair)
    return train, held_out


def score_completion(pair: dict, proposed: str) -> dict:
    """Deterministic structural score only; no tool execution or semantic credit."""
    try:
        expected = json.loads(pair["completion"])
        actual = json.loads(proposed)
    except (KeyError, TypeError, ValueError):
        return {"exact": False, "tool_match": False, "arguments_match": False, "score": 0.0}
    if not isinstance(expected, dict) or not isinstance(actual, dict):
        return {"exact": False, "tool_match": False, "arguments_match": False, "score": 0.0}
    tool_match = actual.get("tool") == expected.get("tool")
    args_match = actual.get("arguments") == expected.get("arguments")
    exact = tool_match and args_match and set(actual) == {"tool", "arguments"}
    return {"exact": exact, "tool_match": tool_match,
            "arguments_match": args_match, "score": 1.0 if exact else 0.0}
