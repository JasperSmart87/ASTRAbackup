"""Build a read-only, provenance-locked review queue of Astra's own replies.

This is a source review aid, not a training corpus. Every retained reply still
needs human review before it can become a persona target. In particular, a
record of Astra saying she did something is not evidence that it happened.
Output is deliberately shaped unlike adapter training pairs and is confined to
an explicitly supplied task ``work`` directory outside this repository.
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Any
from urllib.parse import quote


REPO = Path(__file__).resolve().parent.parent
DEFAULT_JOURNAL = REPO / "turn_journal.sqlite3"

_TRUNCATED = re.compile(r"(?i)\[truncated\]|\[\.\.\.\s*truncated\s*\]|<truncated>")
_PLACEHOLDER = re.compile(
    r"(?i)^(?:in progress\.|delegated to other tools\.|"
    r"the process stopped before this turn finished\.)$"
)
_SELF_CLAIM = re.compile(
    r"(?i)\b(?:i(?:'m| am)\s+(?:a\s+)?(?:large\s+language\s+model|"
    r"(?:just\s+)?(?:a\s+)?(?:system|program|machine)|conscious|sentient|alive)|"
    r"i\s+(?:do\s+not|don't|cannot|can't)\s+(?:have|see|hear|feel|remember)\b|"
    r"my\s+(?:model\s+)?weights?\s+(?:have|has|were|was)\s+(?:changed|updated|trained))\b"
)
_ACTION_CLAIM = re.compile(
    r"(?i)\b(?:i(?:'ve|\s+have)?\s+(?:already\s+|just\s+)?(?:saved|painted|drew|"
    r"watched|opened|changed|updated|played|sent|searched|looked\s+up|"
    r"remembered|stored|created|deleted|posted|rested|woke)|"
    r"your\s+(?:name|fact|preference)\s+(?:is|was)\s+(?:now\s+)?saved)\b"
)
_FAILURE = re.compile(
    r"(?i)(?:action attempt failed|local model returned no usable|"
    r"generation failed|no usable tool response|neural link is down|"
    r"process stopped before this turn finished)"
)


def _open_read_only(path: Path) -> sqlite3.Connection:
    """Read the live journal without creating a missing file or a side table."""
    if not path.is_file():
        raise FileNotFoundError(path)
    uri = "file:" + quote(str(path.resolve()).replace("\\", "/"), safe="/:") + "?mode=ro"
    db = sqlite3.connect(uri, uri=True, timeout=10)
    db.execute("PRAGMA query_only=ON")
    return db


def _tool_name(receipt: Any) -> str:
    if not isinstance(receipt, dict):
        return ""
    arguments = receipt.get("arguments")
    call = receipt.get("call")
    return str((arguments.get("action") if isinstance(arguments, dict) else None)
               or (call.get("name") if isinstance(call, dict) else None) or "")


def _eligibility(row: dict[str, Any], *, db_id: str, db_at: float) -> list[str]:
    reasons = []
    if row.get("id") != db_id or not db_id:
        reasons.append("journal_id_mismatch")
    at = row.get("at")
    if (type(at) not in (int, float) or not math.isfinite(at)
            or float(at) != float(db_at)):
        reasons.append("journal_timestamp_mismatch")
    if row.get("origin") != "human turn":
        reasons.append("not_human_turn_origin")
    if row.get("speaker") != "Jasper":
        reasons.append("speaker_not_identified_as_jasper")
    if row.get("completed") is not True:
        reasons.append("not_completed")
    if row.get("interrupted"):
        reasons.append("interrupted")
    if row.get("speech_completion") != "done":
        reasons.append("speech_not_native_completion")
    for key in ("request", "response"):
        value = row.get(key)
        if not isinstance(value, str) or not value.strip():
            reasons.append(f"missing_{key}")
        elif _TRUNCATED.search(value):
            reasons.append(f"truncated_{key}")
    return reasons


def _review_flags(row: dict[str, Any]) -> list[str]:
    import turn_journal

    reply = row["response"]
    # Curly apostrophes are common in her delivered text. Treat them the same
    # way as ASCII contractions for screening, while preserving the raw reply.
    screened_reply = reply.replace("’", "'").replace("‘", "'")
    receipts = row.get("receipts")
    flags = []
    delivered = turn_journal.verified_displayed_response(row)
    if delivered is None:
        flags.append("missing_verified_delivery")
    elif delivered != reply:
        flags.append("delivered_reply_differs_from_journal")
    if not isinstance(row.get("present"), list) or not row["present"]:
        flags.append("missing_frozen_context")
    if not isinstance(receipts, list):
        flags.append("missing_receipt_list")
        receipts = []
    if _PLACEHOLDER.fullmatch(screened_reply.strip()) or _FAILURE.search(screened_reply):
        flags.append("failure_or_placeholder_reply")
    if _SELF_CLAIM.search(screened_reply):
        flags.append("self_claim_requires_grounding")
    if _ACTION_CLAIM.search(screened_reply):
        flags.append("action_claim_requires_receipt_review")
        if not receipts:
            flags.append("action_claim_without_receipts")
    if any(isinstance(receipt, dict) and receipt.get("success") is False
           for receipt in receipts):
        flags.append("failed_tool_receipt")
    return flags


def build_queue(journal: Path = DEFAULT_JOURNAL) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Keep complete rows for review, without endorsing any response as truth."""
    journal = Path(journal)
    retained: list[dict[str, Any]] = []
    excluded: Counter[str] = Counter()
    total = 0
    with closing(_open_read_only(journal)) as db:
        for db_id, db_at, raw in db.execute("SELECT id, at, data FROM turns ORDER BY at, id"):
            total += 1
            try:
                row = json.loads(raw)
            except (TypeError, ValueError):
                excluded["invalid_journal_json"] += 1
                continue
            if not isinstance(row, dict):
                excluded["invalid_journal_shape"] += 1
                continue
            reasons = _eligibility(row, db_id=db_id, db_at=db_at)
            if reasons:
                excluded.update(reasons)
                continue
            flags = _review_flags(row)
            receipts = row.get("receipts") if isinstance(row.get("receipts"), list) else []
            present = row.get("present") if isinstance(row.get("present"), list) else []
            retained.append({
                "not_training_data": True,
                "review_status": "quarantine" if flags else "candidate_for_manual_review",
                "review_flags": flags,
                "source": {
                    "store": "turn_journal.sqlite3", "turn_id": db_id,
                    "at": row["at"], "updated_at": row.get("updated_at"),
                    "row_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
                    "origin": row["origin"], "speaker": row["speaker"],
                    "speech_completion": row["speech_completion"],
                },
                "request": row["request"], "reply": row["response"],
                "evidence_available": {
                    "verified_chat_delivery": "missing_verified_delivery" not in flags,
                    "frozen_context": bool(present),
                    "context_snapshots": len(present),
                    "context_scope": "grounded_present_only",
                    "full_native_model_messages": False,
                    "receipt_list": isinstance(row.get("receipts"), list),
                    "receipt_count": len(receipts),
                    "receipt_tools": [_tool_name(receipt) for receipt in receipts],
                },
                "frozen_context": present,
                "receipts": receipts,
            })
    summary = {
        "not_training_data": True, "journal": str(journal.resolve()),
        "rows_seen": total, "eligible_for_review": len(retained),
        "candidate_for_manual_review": sum(r["review_status"] == "candidate_for_manual_review"
                                           for r in retained),
        "quarantined_for_manual_review": sum(r["review_status"] == "quarantine"
                                             for r in retained),
        "excluded_reason_counts": dict(sorted(excluded.items())),
        "warning": "No row is approved for persona training by this tool.",
    }
    return retained, summary


def _work_directory(path: Path, *, repo: Path = REPO) -> Path:
    resolved, root = Path(path).resolve(), Path(repo).resolve()
    if resolved.name.casefold() != "work":
        raise ValueError("output directory must be the task's work directory")
    if resolved == root or root in resolved.parents:
        raise ValueError("review output must be outside the Astra repository")
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def write_queue(journal: Path, work_dir: Path, *, repo: Path = REPO) -> dict[str, Any]:
    work = _work_directory(work_dir, repo=repo)
    rows, summary = build_queue(journal)
    body = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                   for row in rows)
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    summary["queue_sha256"] = digest
    queue_path = work / f"persona_review_{digest[:12]}.jsonl"
    summary_path = work / f"persona_review_{digest[:12]}_summary.json"
    summary_text = json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    for path, content in ((queue_path, body), (summary_path, summary_text)):
        if path.exists():
            if path.read_text(encoding="utf-8") != content:
                raise FileExistsError(f"existing review artifact differs: {path}")
            continue
        path.write_text(content, encoding="utf-8")
    return {"queue": str(queue_path), "summary": str(summary_path), **summary}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--journal", type=Path, default=DEFAULT_JOURNAL)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    result = write_queue(args.journal, args.work_dir)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
