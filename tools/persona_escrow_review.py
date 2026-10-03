"""Build a private, quarantine-only review draft from exact persona escrow.

This reads live evidence, but never approves a reply or changes the journal.
The SQLite backup, conversation-log snapshot, and draft all stay under the
owner-only persona escrow directory. The draft deliberately fails the
three-axis trainer's approval gates until a person reviews it.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from urllib.parse import quote
import uuid

import persona_escrow
from tools import persona_source_review, three_axis_training


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_JOURNAL = ROOT / "turn_journal.sqlite3"
DEFAULT_CONVERSATIONS = ROOT / "conversations.jsonl"
_REVIEW_FILE = re.compile(r"^(?:source|delivery|draft|summary)_([0-9a-f]{32})\.(?:sqlite3|jsonl|json)$")
_REVIEW_MAX_RUNS = 16
_REVIEW_MAX_BYTES = 512 * 1024 * 1024
_MAX_CONVERSATIONS_BYTES = 128 * 1024 * 1024


def _sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_atomic(path: Path, body: bytes) -> None:
    """Write only within the already verified private review directory."""
    from atomic_io import replace_with_retry

    fd, temporary = tempfile.mkstemp(prefix=".persona-review-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        replace_with_retry(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _snapshot_database(source: Path, target: Path) -> None:
    """Use SQLite's backup API so a live WAL cannot yield a torn copy."""
    from atomic_io import replace_with_retry

    if not source.is_file():
        raise FileNotFoundError("Persona source journal is unavailable.")
    fd, temporary = tempfile.mkstemp(prefix=".persona-source-", suffix=".sqlite3", dir=target.parent)
    os.close(fd)
    try:
        uri = "file:" + quote(str(source.resolve()).replace("\\", "/"), safe="/:") + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=10)) as live, \
                closing(sqlite3.connect(temporary, timeout=10)) as frozen:
            live.backup(frozen)
        # Windows fsync requires a writable descriptor even though the
        # SQLite backup itself has already closed the database handle.
        with open(temporary, "r+b") as stream:
            os.fsync(stream.fileno())
        replace_with_retry(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _snapshot_conversations(source: Path, target: Path) -> None:
    """Copy only complete JSONL lines; a concurrent append may be unfinished."""
    if not source.is_file():
        raise FileNotFoundError("Persona conversation log is unavailable.")
    if source.stat().st_size > _MAX_CONVERSATIONS_BYTES:
        raise ValueError("Persona conversation log exceeds the private review size limit.")
    with source.open("rb") as stream:
        raw = stream.read(_MAX_CONVERSATIONS_BYTES + 1)
    if len(raw) > _MAX_CONVERSATIONS_BYTES:
        raise ValueError("Persona conversation log exceeds the private review size limit.")
    complete = raw.rfind(b"\n")
    _write_atomic(target, raw[:complete + 1] if complete >= 0 else b"")


def _source_rows(snapshot: Path) -> dict[str, tuple[dict, str]]:
    found = {}
    uri = "file:" + quote(str(snapshot.resolve()).replace("\\", "/"), safe="/:") + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db:
        for turn_id, raw in db.execute("SELECT id,data FROM turns"):
            try:
                row = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if isinstance(row, dict) and row.get("id") == turn_id:
                found[turn_id] = (row, raw)
    return found


def _conversation_rows(snapshot: Path) -> list[tuple[int, dict, str]]:
    rows = []
    with snapshot.open("rb") as stream:
        for number, raw in enumerate(stream, 1):
            line = raw.rstrip(b"\r\n")
            try:
                value = json.loads(line)
                raw_text = line.decode("utf-8")
            except (UnicodeError, ValueError):
                continue
            if isinstance(value, dict):
                rows.append((number, value, raw_text))
    return rows


def _matched_delivery(source: dict, deliveries: list[tuple[int, dict, str]]):
    at, reply = source.get("at"), source.get("response")
    if type(at) not in (int, float) or not math.isfinite(at):
        return None
    matches = [(line, row, raw) for line, row, raw in deliveries
               if row.get("sender") == "astra" and row.get("text") == reply
               and type(row.get("at")) in (int, float)
               and math.isfinite(row["at"]) and 0 <= row["at"] - at <= 3600]
    return matches[0] if len(matches) == 1 else None


def _basic_source_match(source: dict, anchor: dict, context: dict) -> bool:
    from persona_context_capture import visible_shas

    output = context.get("generation_output")
    shas = visible_shas(output, source.get("request"))
    return bool(
        source.get("id") == anchor.get("turn_id")
        and source.get("persona_context_anchor_v1") == anchor
        and source.get("origin") == "human turn"
        and source.get("speaker") == "Jasper"
        and source.get("completed") is True
        and source.get("interrupted") is not True
        and source.get("speech_completion") == "done"
        and isinstance(source.get("request"), str)
        and context.get("user_message") == source["request"]
        and isinstance(source.get("response"), str)
        and shas is not None
        and hashlib.sha256(source["response"].encode("utf-8")).hexdigest() in shas
        and isinstance(source.get("present"), list)
        and context.get("present") in source["present"]
        and isinstance(source.get("receipts"), list)
        and (anchor.get("path") != "primary_native" or source["receipts"] == [])
        and three_axis_training._verified_emitted_reply(source, source["response"])
    )


def _review_row(*, source: dict, source_raw: str, anchor: dict, context: dict,
                escrow_path: Path, source_snapshot: Path, source_hash: str,
                delivery_snapshot: Path, delivery_hash: str,
                delivery: tuple[int, dict, str]) -> dict:
    line_no, log_row, raw_log = delivery
    reply = source["response"]
    flags = sorted(set(persona_source_review._review_flags(source)) |
                   {"manual_privacy_review_required", "manual_quality_review_required",
                    "conversation_and_topic_grouping_required", "train_holdout_split_required"})
    # These remain intentionally unusable by load_approved_persona(). A human
    # must inspect exact context and source before assigning groups and labels.
    staged_context = dict(context, privacy_screened=False, privacy_reviewer="")
    return {
        "kind": "persona_reply", "review_status": "quarantine",
        "not_training_data": True, "review_flags": flags,
        "turn_id": str(source["id"]), "conversation_id": "", "topic_group": "",
        "day": str(log_row.get("day") or ""), "split": "unassigned", "reviewer": "",
        "source_db_snapshot": str(source_snapshot), "source_db_sha256": source_hash,
        "source_record": source,
        "source_record_sha256": hashlib.sha256(source_raw.encode("utf-8")).hexdigest(),
        "delivery_log_snapshot": str(delivery_snapshot),
        "delivery_log_sha256": delivery_hash,
        "delivery_record_line": line_no,
        "delivery_record_sha256": hashlib.sha256(raw_log.encode("utf-8")).hexdigest(),
        "delivery_record": log_row,
        "escrow_ciphertext_sha256": _sha_file(escrow_path),
        "persona_context_v1": staged_context,
        "completion": reply,
        "quality": {"complete": False, "grounded": False,
                    "context_sufficient": False, "no_tool_failure": False,
                    "no_unsupported_claim": False},
    }


def _review_usage(review_dir: Path) -> tuple[int, int]:
    """Bound new drafts without deleting snapshots an approval may reference."""
    runs: set[str] = set()
    size = 0
    for path in review_dir.iterdir():
        if not path.is_file() or path.is_symlink():
            raise ValueError("Unexpected entry in private persona review directory.")
        size += path.stat().st_size
        match = _REVIEW_FILE.fullmatch(path.name)
        if match:
            runs.add(match[1])
    return len(runs), size


def build_review(*, escrow_dir: Path | None = None, journal: Path = DEFAULT_JOURNAL,
                 conversations: Path = DEFAULT_CONVERSATIONS) -> dict:
    """Make a private evidence snapshot and unapproved exact-context draft."""
    escrow = persona_escrow.secure_directory(
        Path(escrow_dir) if escrow_dir is not None else persona_escrow.default_directory(),
        create=False)
    if escrow.resolve() == ROOT.resolve() or ROOT.resolve() in escrow.resolve().parents:
        raise ValueError("Persona escrow must be outside the Astra repository.")
    files = sorted(path for path in escrow.glob("*.escrow") if path.is_file() and not path.is_symlink())
    if not files:
        return {"draft": None, "records_seen": 0, "quarantined": 0,
                "excluded_reason_counts": {}, "not_training_data": True}
    review_dir = persona_escrow.secure_directory(escrow / "review", create=True)
    existing_runs, existing_bytes = _review_usage(review_dir)
    if existing_runs >= _REVIEW_MAX_RUNS or existing_bytes >= _REVIEW_MAX_BYTES:
        raise RuntimeError("Private persona review capacity reached; archive only after dependency review.")
    run = uuid.uuid4().hex
    source_snapshot = review_dir / f"source_{run}.sqlite3"
    delivery_snapshot = review_dir / f"delivery_{run}.jsonl"
    draft_path = review_dir / f"draft_{run}.jsonl"
    summary_path = review_dir / f"summary_{run}.json"
    written = []
    try:
        _snapshot_database(Path(journal), source_snapshot)
        written.append(source_snapshot)
        _snapshot_conversations(Path(conversations), delivery_snapshot)
        written.append(delivery_snapshot)
        source_hash, delivery_hash = _sha_file(source_snapshot), _sha_file(delivery_snapshot)
        sources = _source_rows(source_snapshot)
        deliveries = _conversation_rows(delivery_snapshot)
        rows, excluded = [], Counter()
        for path in files:
            try:
                record = persona_escrow.read_record(path)
            except (OSError, ValueError, KeyError, TypeError):
                excluded["invalid_or_unreadable_escrow"] += 1
                continue
            anchor, context = record["anchor"], record["context"]
            found = sources.get(str(anchor.get("turn_id")))
            if found is None:
                excluded["missing_source_turn"] += 1
                continue
            source, raw = found
            if not _basic_source_match(source, anchor, context):
                excluded["source_or_delivery_mismatch"] += 1
                continue
            delivery = _matched_delivery(source, deliveries)
            if delivery is None:
                excluded["missing_or_ambiguous_conversation_line"] += 1
                continue
            rows.append(_review_row(
                source=source, source_raw=raw, anchor=anchor, context=context,
                escrow_path=path, source_snapshot=source_snapshot, source_hash=source_hash,
                delivery_snapshot=delivery_snapshot, delivery_hash=delivery_hash,
                delivery=delivery))
        body = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows)
        _write_atomic(draft_path, body.encode("utf-8"))
        written.append(draft_path)
        summary = {"draft": str(draft_path), "summary": str(summary_path),
                   "source_db_snapshot": str(source_snapshot),
                   "delivery_log_snapshot": str(delivery_snapshot),
                   "draft_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
                   "source_db_sha256": source_hash, "delivery_log_sha256": delivery_hash,
                   "records_seen": len(files), "quarantined": len(rows),
                   "excluded_reason_counts": dict(sorted(excluded.items())),
                   "not_training_data": True,
                   "review_scope": "A private draft only; no privacy, quality, split, or training approval."}
        _write_atomic(summary_path, (json.dumps(summary, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        written.append(summary_path)
        if _review_usage(review_dir)[1] > _REVIEW_MAX_BYTES:
            raise RuntimeError("Private persona review would exceed capacity; current draft removed.")
        return summary
    except Exception:
        for path in written:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--escrow-dir", type=Path)
    parser.add_argument("--journal", type=Path, default=DEFAULT_JOURNAL)
    parser.add_argument("--conversations", type=Path, default=DEFAULT_CONVERSATIONS)
    args = parser.parse_args()
    try:
        result = build_review(escrow_dir=args.escrow_dir, journal=args.journal,
                              conversations=args.conversations)
    except Exception as error:  # noqa: BLE001 -- never echo private context
        print(json.dumps({"status": "refused", "reason_type": type(error).__name__}))
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
