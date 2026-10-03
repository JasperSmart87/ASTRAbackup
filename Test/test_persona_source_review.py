"""Read-only persona source queue checks with fictional turn journal rows."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from tools import persona_source_review as review


def _row(identity: str, at: float, **changes):
    value = {
        "id": identity, "at": at, "updated_at": at + 1,
        "origin": "human turn", "speaker": "Jasper",
        "completed": True, "interrupted": False,
        "speech_completion": "done",
        "request": "What should we call the blue drawing?",
        "response": "Let's call it Blue Lantern for now. I can revisit the name later.",
        "present": [{"path": "reply", "body": {"freshness": "unavailable"}}],
        "receipts": [],
    }
    value.update(changes)
    if "delivery_v1" not in changes:
        reply = value["response"]
        value["delivery_v1"] = {
            "schema_version": 1, "turn_id": identity, "chat_status": "emitted",
            "shown_segments": [reply], "shown_text": reply,
        }
    return value


def _journal(path: Path, rows: list[dict]) -> dict[str, str]:
    raw_by_id = {}
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)")
        for row in rows:
            raw = json.dumps(row, ensure_ascii=False)
            db.execute("INSERT INTO turns VALUES (?, ?, ?)",
                       (row["id"], row["at"], raw))
            raw_by_id[row["id"]] = raw
    return raw_by_id


def test_strict_eligibility_keeps_only_native_completed_jasper_turns(tmp_path):
    rows = [
        _row("good", 1.0),
        _row("wrong-speaker", 2.0, speaker="Codex"),
        _row("synthetic", 3.0, origin="solo activity continuation"),
        _row("incomplete", 4.0, completed=False),
        _row("interrupted", 5.0, interrupted=True),
        _row("uncertified", 6.0, speech_completion="complete_without_done"),
        _row("cutoff", 7.0, response="I would have said ... [truncated]"),
        _row("empty", 8.0, request=" "),
    ]
    journal = tmp_path / "turns.sqlite3"
    raw = _journal(journal, rows)
    queue, summary = review.build_queue(journal)
    assert [row["source"]["turn_id"] for row in queue] == ["good"]
    assert queue[0]["source"]["row_sha256"] == hashlib.sha256(
        raw["good"].encode("utf-8")).hexdigest()
    assert queue[0]["review_status"] == "candidate_for_manual_review"
    assert summary["rows_seen"] == 8
    assert summary["eligible_for_review"] == 1
    assert summary["excluded_reason_counts"]["speech_not_native_completion"] == 1
    assert summary["excluded_reason_counts"]["truncated_response"] == 1


def test_quarantine_claims_failures_and_missing_evidence(tmp_path):
    rows = [
        _row("self", 1.0, response="I'm a system designed to assist you."),
        _row("curly-self", 1.5, response="I don’t have a visual system."),
        _row("action", 2.0, response="I saved the painting for us."),
        _row("curly-action", 2.25, response="I’ve saved your preference."),
        _row("passive-action", 2.5, response="Your name is now saved."),
        _row("failed", 3.0, response="The save did not work; I can try again.",
             receipts=[{"call": {"name": "paint"}, "success": False,
                        "error": "canvas closed"}]),
        _row("no-context", 4.0, present=[]),
        _row("verified-action", 5.0, response="I painted a blue circle.",
             receipts=[{"call": {"name": "paint"}, "success": True,
                        "result": {"stroke": "circle"}}]),
    ]
    journal = tmp_path / "turns.sqlite3"
    _journal(journal, rows)
    queue, summary = review.build_queue(journal)
    by_id = {item["source"]["turn_id"]: item for item in queue}
    assert all(item["review_status"] == "quarantine" for item in queue)
    assert "self_claim_requires_grounding" in by_id["self"]["review_flags"]
    assert "self_claim_requires_grounding" in by_id["curly-self"]["review_flags"]
    assert "action_claim_without_receipts" in by_id["action"]["review_flags"]
    assert "action_claim_without_receipts" in by_id["curly-action"]["review_flags"]
    assert "action_claim_without_receipts" in by_id["passive-action"]["review_flags"]
    assert "failed_tool_receipt" in by_id["failed"]["review_flags"]
    assert "missing_frozen_context" in by_id["no-context"]["review_flags"]
    assert "action_claim_requires_receipt_review" in by_id["verified-action"]["review_flags"]
    assert by_id["verified-action"]["evidence_available"]["receipt_tools"] == ["paint"]
    assert summary["quarantined_for_manual_review"] == 8


def test_legacy_or_mismatched_delivery_is_quarantined(tmp_path):
    rows = [_row("legacy", 1.0, delivery_v1=None),
            _row("mismatch", 2.0, delivery_v1={
                "schema_version": 1, "turn_id": "mismatch", "chat_status": "emitted",
                "shown_segments": ["Different text"], "shown_text": "Different text"})]
    journal = tmp_path / "turns.sqlite3"
    _journal(journal, rows)
    queue, summary = review.build_queue(journal)
    by_id = {item["source"]["turn_id"]: item for item in queue}
    assert "missing_verified_delivery" in by_id["legacy"]["review_flags"]
    assert "delivered_reply_differs_from_journal" in by_id["mismatch"]["review_flags"]
    assert summary["candidate_for_manual_review"] == 0


def test_full_text_and_receipts_are_preserved_in_external_work_dir(tmp_path):
    long_text = "An entirely fictional paragraph. " * 250
    receipt = {"call": {"name": "read_memory"}, "success": True,
               "result": {"text": "Complete fictional evidence."}}
    journal = tmp_path / "turns.sqlite3"
    raw = _journal(journal, [_row("long", 1.0, request=long_text,
                                  response=long_text, receipts=[receipt])])
    repo = tmp_path / "repo"
    repo.mkdir()
    work = tmp_path / "work"
    before = journal.stat().st_size
    result = review.write_queue(journal, work, repo=repo)
    items = [json.loads(line) for line in Path(result["queue"]).read_text(
        encoding="utf-8").splitlines()]
    assert len(items) == 1
    assert items[0]["request"] == long_text
    assert items[0]["reply"] == long_text
    assert items[0]["receipts"] == [receipt]
    assert items[0]["source"]["row_sha256"] == hashlib.sha256(
        raw["long"].encode("utf-8")).hexdigest()
    assert "prompt" not in items[0] and "completion" not in items[0]
    assert items[0]["not_training_data"] is True
    assert journal.stat().st_size == before
    assert review.write_queue(journal, work, repo=repo)["queue"] == result["queue"]
    assert not list(repo.iterdir())


def test_review_output_must_be_outside_repo_work_directory(tmp_path):
    journal = tmp_path / "turns.sqlite3"
    _journal(journal, [_row("one", 1.0)])
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(ValueError, match="work directory"):
        review.write_queue(journal, tmp_path / "deliverables", repo=repo)
    with pytest.raises(ValueError, match="outside"):
        review.write_queue(journal, repo / "work", repo=repo)
    assert not (repo / "work").exists()


def test_missing_journal_is_not_created(tmp_path):
    missing = tmp_path / "missing.sqlite3"
    with pytest.raises(FileNotFoundError):
        review.build_queue(missing)
    assert not missing.exists()
