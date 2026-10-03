"""A private review draft is linked to a real completed turn, never approved."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid

import pytest

import persona_escrow
import memory_agent
from tools import persona_escrow_review as review, three_axis_training


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _evidence(tmp_path, monkeypatch, *, response="A grounded answer.",
              log_replies=1, write_source=True):
    monkeypatch.setenv("ASTRA_PERSONA_ESCROW", "1")
    escrow = tmp_path / "private" / "escrow"
    turn_id, generation_id = str(uuid.uuid4()), str(uuid.uuid4())
    secret = "FICTIONAL-PRIVATE-CONTEXT-TOKEN"
    request = "What happened in the story?"
    output = response + "\nDONE"
    present = {"generation": 1, "summary": "Observed sequence."}
    identity = memory_agent.runtime_identity_context()
    template = memory_agent.REPLY_SYSTEM
    messages = [{"role": "system", "content": identity + "\n" + template + "\n" + secret},
                {"role": "user", "content": request}]
    context = {"schema_version": 1, "turn_id": turn_id,
               "generation_id": generation_id, "path": "secondary_reply",
               "runtime_identity_sha256": hashlib.sha256(identity.encode()).hexdigest(),
               "system_template_sha256": hashlib.sha256(template.encode()).hexdigest(),
               "user_message": request,
               "user_message_sha256": hashlib.sha256(request.encode()).hexdigest(),
               "input_messages": messages, "input_tools": [],
               "input_messages_sha256": _sha({"messages": messages, "tools": []}),
               "generation_output": output,
               "generation_output_sha256": hashlib.sha256(output.encode()).hexdigest(),
               "visible_reply_sha256": hashlib.sha256(response.encode()).hexdigest(),
               "generation_output_kind": "text_content",
               "speaker_context": {"speaker": "Jasper"},
               "recent_dialogue": {"exchanges": []}, "present": present,
               "model_receipts": [], "available_tool_names": [],
               "context_complete": True}
    anchor = {key: context[key] for key in (
        "schema_version", "turn_id", "generation_id", "path",
        "runtime_identity_sha256", "system_template_sha256",
        "user_message_sha256", "input_messages_sha256",
        "generation_output_sha256", "visible_reply_sha256",
        "generation_output_kind", "context_complete")}
    anchor["projection_hashes"] = {key: _sha(context[key]) for key in (
        "speaker_context", "recent_dialogue", "present", "model_receipts",
        "available_tool_names")}
    path = persona_escrow.store_record(anchor, context, directory=escrow)
    assert path is not None
    source_at = time.time() - 10
    row = {"id": turn_id, "at": source_at, "updated_at": source_at + 2,
           "speaker": "Jasper", "origin": "human turn", "completed": True,
           "interrupted": False, "speech_completion": "done", "request": request,
           "response": response, "present": [present], "receipts": [],
           "persona_context_anchor_v1": anchor,
           "delivery_v1": {"schema_version": 1, "turn_id": turn_id,
                           "chat_status": "emitted", "completion_status": "done",
                           "shown_segments": [response], "shown_text": response,
                           "composed_response": response, "stream_overhang": False,
                           "extra_segment": False, "captured_at": source_at + 2}}
    repo = tmp_path / "repo"
    repo.mkdir()
    journal = repo / "turn_journal.sqlite3"
    with sqlite3.connect(journal) as db:
        db.execute("CREATE TABLE turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)")
        if write_source:
            db.execute("INSERT INTO turns VALUES (?,?,?)",
                       (turn_id, source_at, json.dumps(row, ensure_ascii=False)))
    conversations = repo / "conversations.jsonl"
    log_row = {"at": round(source_at + 1, 3), "day": "2026-09-28",
               "sender": "astra", "text": response}
    conversations.write_text("".join(json.dumps(log_row) + "\n"
                                     for _ in range(log_replies)), encoding="utf-8")
    return escrow, journal, conversations, path, row, secret


def test_snapshot_is_private_quarantined_and_source_is_untouched(tmp_path, monkeypatch):
    escrow, journal, conversations, encrypted, source, secret = _evidence(tmp_path, monkeypatch)
    before = (journal.read_bytes(), conversations.read_bytes())
    assert secret.encode() not in encrypted.read_bytes()

    result = review.build_review(escrow_dir=escrow, journal=journal,
                                 conversations=conversations)
    assert result["records_seen"] == result["quarantined"] == 1
    assert result["not_training_data"] is True
    assert (journal.read_bytes(), conversations.read_bytes()) == before
    draft = result["draft"]
    assert str(escrow / "review") in draft
    lines = [json.loads(line) for line in open(draft, encoding="utf-8")]
    assert len(lines) == 1
    candidate = lines[0]
    assert candidate["review_status"] == "quarantine"
    assert candidate["split"] == "unassigned"
    assert candidate["quality"]["grounded"] is False
    assert candidate["persona_context_v1"]["privacy_screened"] is False
    assert candidate["persona_context_v1"]["input_messages"][0]["content"].endswith(secret)
    assert candidate["source_record"] == source
    assert candidate["delivery_record"]["text"] == source["response"]
    assert candidate["source_db_sha256"] == review._sha_file(
        review.Path(candidate["source_db_snapshot"]))
    assert candidate["delivery_log_sha256"] == review._sha_file(
        review.Path(candidate["delivery_log_snapshot"]))
    with pytest.raises(three_axis_training.PreparationRefused, match="approved persona reply"):
        three_axis_training._persona_row(candidate, 1, {})
    manually_reviewed = dict(candidate)
    manually_reviewed.update(review_status="approved", reviewer="Jasper",
                             conversation_id="conversation-one", topic_group="topic-one",
                             split="train", quality={key: True for key in candidate["quality"]})
    manually_reviewed["persona_context_v1"] = dict(
        candidate["persona_context_v1"], privacy_screened=True,
        privacy_reviewer="Jasper")
    assert three_axis_training._persona_row(manually_reviewed, 1, {}) == manually_reviewed
    assert secret not in json.dumps(result)


def test_missing_or_ambiguous_log_never_yields_a_reviewable_row(tmp_path, monkeypatch):
    escrow, journal, conversations, _, _, _ = _evidence(
        tmp_path, monkeypatch, log_replies=2)
    ambiguous = review.build_review(escrow_dir=escrow, journal=journal,
                                    conversations=conversations)
    assert ambiguous["quarantined"] == 0
    assert ambiguous["excluded_reason_counts"] == {
        "missing_or_ambiguous_conversation_line": 1}
    conversations.write_text("", encoding="utf-8")
    missing = review.build_review(escrow_dir=escrow, journal=journal,
                                  conversations=conversations)
    assert missing["quarantined"] == 0
    assert missing["excluded_reason_counts"] == {
        "missing_or_ambiguous_conversation_line": 1}


def test_missing_source_turn_is_excluded_and_original_is_not_created(tmp_path, monkeypatch):
    escrow, journal, conversations, _, _, _ = _evidence(
        tmp_path, monkeypatch, write_source=False)
    result = review.build_review(escrow_dir=escrow, journal=journal,
                                 conversations=conversations)
    assert result["quarantined"] == 0
    assert result["excluded_reason_counts"] == {"missing_source_turn": 1}
    missing = tmp_path / "absent.sqlite3"
    with pytest.raises(FileNotFoundError):
        review.build_review(escrow_dir=escrow, journal=missing,
                            conversations=conversations)
    assert not missing.exists()


def test_changed_journal_anchor_cannot_pair_with_private_record(tmp_path, monkeypatch):
    escrow, journal, conversations, _, source, _ = _evidence(tmp_path, monkeypatch)
    source["response"] = "A polished replacement."
    with sqlite3.connect(journal) as db:
        db.execute("UPDATE turns SET data=? WHERE id=?", (json.dumps(source), source["id"]))
    result = review.build_review(escrow_dir=escrow, journal=journal,
                                 conversations=conversations)
    assert result["quarantined"] == 0
    assert result["excluded_reason_counts"] == {"source_or_delivery_mismatch": 1}


def test_empty_escrow_does_not_copy_sensitive_source_files(tmp_path, monkeypatch):
    escrow = persona_escrow.secure_directory(tmp_path / "private", create=True)
    result = review.build_review(escrow_dir=escrow,
                                 journal=tmp_path / "missing.sqlite3",
                                 conversations=tmp_path / "missing.jsonl")
    assert result["draft"] is None
    assert not (escrow / "review").exists()


def test_capacity_refuses_new_draft_without_deleting_existing_evidence(tmp_path, monkeypatch):
    escrow, journal, conversations, _, _, _ = _evidence(tmp_path, monkeypatch)
    first = review.build_review(escrow_dir=escrow, journal=journal,
                                conversations=conversations)
    evidence = [review.Path(first[key]) for key in (
        "draft", "summary", "source_db_snapshot", "delivery_log_snapshot")]
    original = [path.read_bytes() for path in evidence]
    monkeypatch.setattr(review, "_REVIEW_MAX_RUNS", 1)
    with pytest.raises(RuntimeError, match="capacity reached"):
        review.build_review(escrow_dir=escrow, journal=journal,
                            conversations=conversations)
    assert [path.read_bytes() for path in evidence] == original


def test_cli_error_omits_private_exception_text(monkeypatch, capsys):
    monkeypatch.setattr(review, "build_review", lambda **_kwargs: (_ for _ in ()).throw(
        ValueError("FICTIONAL-PRIVATE-CONTEXT-TOKEN")))
    monkeypatch.setattr(review, "argparse", review.argparse)
    monkeypatch.setattr("sys.argv", ["persona_escrow_review"])
    assert review.main() == 1
    captured = capsys.readouterr().out
    assert "FICTIONAL-PRIVATE-CONTEXT-TOKEN" not in captured
    assert "ValueError" in captured
