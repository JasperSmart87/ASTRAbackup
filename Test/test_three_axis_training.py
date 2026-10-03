"""CPU-only contract tests for the new logic/tool/persona training path."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from tools import three_axis_training as training
import memory_agent


def _approved_persona_files(tmp_path: Path, *, changed=None):
    snapshot = tmp_path / "source.sqlite3"
    delivery_log = tmp_path / "conversations.jsonl"
    with sqlite3.connect(snapshot) as conn:
        conn.execute("CREATE TABLE turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)")
    rows = []
    delivered_lines = []
    for index in range(32):
        split = "train" if index < 24 else "holdout"
        request = f"Question {index} about the reviewed conversation?"
        reply = f"Astra's complete, grounded reply number {index}."
        source = {"id": str(index),
                  "at": 123456.0 + index + (2 * 24 * 3600 if split == "holdout" else 0),
                  "speaker": "Jasper",
                  "request": request, "response": reply, "receipts": [],
                  "source": "Astra live tool turn", "origin": "human turn",
                  "completed": True, "interrupted": False, "speech_completion": "done",
                  "present": [{"body": "unknown"}]}
        source["delivery_v1"] = {
            "schema_version": 1, "turn_id": source["id"], "chat_status": "emitted",
            "completion_status": "done", "shown_segments": [reply],
            "shown_text": reply, "composed_response": reply,
            "plan_note": "single native reply", "stream_overhang": False,
            "extra_segment": False, "captured_at": source["at"] + 2.0,
        }
        present = source["present"][0]
        context = {
            "schema_version": 1, "turn_id": source["id"],
            "generation_id": f"generation-{index}", "path": "secondary_reply",
            "runtime_identity_sha256": "f" * 64,
            "system_template_sha256": hashlib.sha256(
                memory_agent.REPLY_SYSTEM.encode()).hexdigest(),
            "user_message": request,
            "user_message_sha256": hashlib.sha256(request.encode()).hexdigest(),
            "generation_output": reply + " DONE",
            "generation_output_kind": "text_content",
            "visible_reply_sha256": hashlib.sha256(reply.encode()).hexdigest(),
            "speaker_context": {"name": "Jasper"},
            "recent_dialogue": {"exchanges": []},
            "present": present, "model_receipts": [],
            "available_tool_names": [],
            "input_messages": [
                {"role": "system", "content":
                 memory_agent.runtime_identity_context() + "\n" + memory_agent.REPLY_SYSTEM},
                {"role": "user", "content": request}],
            "input_tools": [], "context_complete": True,
            "privacy_screened": True, "privacy_reviewer": "Jasper",
        }
        context["input_messages_sha256"] = training._sha_json(
            {"messages": context["input_messages"], "tools": context["input_tools"]})
        context["generation_output_sha256"] = hashlib.sha256(
            context["generation_output"].encode()).hexdigest()
        source["persona_context_anchor_v1"] = {
            "schema_version": 1,
            **{key: context[key] for key in (
                "turn_id", "generation_id", "path", "input_messages_sha256",
                "runtime_identity_sha256", "system_template_sha256", "context_complete",
                "user_message_sha256", "generation_output_sha256",
                "visible_reply_sha256", "generation_output_kind")},
            "projection_hashes": {
                key: training._sha_json(context[key]) for key in (
                    "speaker_context", "recent_dialogue", "present",
                    "model_receipts", "available_tool_names")},
        }
        raw_source = json.dumps(source, separators=(",", ":"))
        with sqlite3.connect(snapshot) as conn:
            conn.execute("INSERT INTO turns (id,at,data) VALUES (?,?,?)",
                         (str(index), source["at"], raw_source))
        delivered = {"sender": "astra", "at": source["at"] + 1.0,
                     "text": reply, "day": "2026-09-20", "how": "chat"}
        raw_delivery = json.dumps(delivered, separators=(",", ":"))
        delivered_lines.append(raw_delivery)
        rows.append({"kind": "persona_reply", "turn_id": str(index),
                     "conversation_id": f"conversation-{split}-{index // 4}",
                     "topic_group": f"topic-{split}-{index // 4}",
                     "day": "2026-09-20", "split": split,
                     "review_status": "approved", "reviewer": "Jasper",
                     "source_db_snapshot": str(snapshot),
                     "source_db_sha256": "<set after snapshot closes>",
                     "source_record": source,
                     "source_record_sha256": hashlib.sha256(raw_source.encode()).hexdigest(),
                     "delivery_log_snapshot": str(delivery_log),
                     "delivery_log_sha256": "<set after snapshot closes>",
                     "delivery_record_line": index + 1,
                     "delivery_record_sha256": hashlib.sha256(raw_delivery.encode()).hexdigest(),
                     "delivery_record": delivered,
                     "persona_context_v1": context,
                     "completion": reply,
                     "quality": {"complete": True, "grounded": True,
                                 "context_sufficient": True,
                                 "no_tool_failure": True, "no_unsupported_claim": True}})
    delivery_log.write_text("\n".join(delivered_lines) + "\n", encoding="utf-8")
    snapshot_hash = hashlib.sha256(snapshot.read_bytes()).hexdigest()
    delivery_hash = hashlib.sha256(delivery_log.read_bytes()).hexdigest()
    for row in rows:
        row["source_db_sha256"] = snapshot_hash
        row["delivery_log_sha256"] = delivery_hash
    if changed:
        changed(rows)
    corpus = tmp_path / "reviewed_persona.jsonl"
    corpus.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    approval = tmp_path / "approval.json"
    approval.write_text(json.dumps({
        "scope": training.PERSONA_SCOPE, "status": "approved",
        "corpus_sha256": training._sha_file(corpus),
        "charter_sha256": "f" * 64, "approved_by": "Jasper",
        "approval_note": "Reviewed exact provenance and replies",
        "approved_at": "2026-09-28T13:00:00+01:00",
    }), encoding="utf-8")
    return corpus, approval, snapshot, rows


def _split_row(turn_id: str, at: float, request: str, completion: str,
               *, prior_ids=(), extra_context: str = ""):
    return {"turn_id": turn_id, "source_record": {"at": at, "request": request},
            "completion": completion,
            "persona_context_v1": {
                "recent_dialogue": {"exchanges": [{"turn_id": prior} for prior in prior_ids]},
                "input_messages": [{"role": "user", "content": request + extra_context}]}}


def test_persona_split_rejects_adjacent_turns_despite_distinct_review_labels():
    train = [_split_row("train", 1000.0, "How was painting?", "I made one mark.")]
    held = [_split_row("held", 1200.0, "What next?", "I will look at it.")]
    with pytest.raises(training.PreparationRefused, match="24-hour buffer"):
        training._check_persona_split_independence(train, held)


def test_persona_split_rejects_exact_context_and_answer_leakage():
    train = [_split_row("train", 1000.0, "What did the brush do?",
                        "The brush made a blue arc across the canvas.")]
    held = [_split_row("held", 200000.0, "What will you paint next?",
                       "I will decide after looking.", prior_ids=("train",))]
    with pytest.raises(training.PreparationRefused, match="recent-dialogue turn"):
        training._check_persona_split_independence(train, held)

    held[0]["persona_context_v1"]["recent_dialogue"]["exchanges"] = []
    held[0]["persona_context_v1"]["input_messages"][0]["content"] += (
        " Earlier Astra said: The brush made a blue arc across the canvas.")
    with pytest.raises(training.PreparationRefused, match="source dialogue"):
        training._check_persona_split_independence(train, held)


def test_approval_is_exact_and_missing_corpus_fails_before_training(tmp_path, monkeypatch):
    monkeypatch.setattr(training, "current_charter_hash", lambda: "f" * 64)
    with pytest.raises(training.PreparationRefused, match="required"):
        training.load_approved_persona(None, None)
    corpus, approval, _, _ = _approved_persona_files(tmp_path)
    rows, meta = training.load_approved_persona(corpus, approval)
    assert len(rows) == 32 and meta["train"] == 24 and meta["holdout"] == 8
    corpus.write_text(corpus.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(training.PreparationRefused, match="exact-hash"):
        training.load_approved_persona(corpus, approval)


def test_persona_rejects_changed_source_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(training, "current_charter_hash", lambda: "f" * 64)
    corpus, approval, snapshot, _ = _approved_persona_files(tmp_path)
    snapshot.write_bytes(snapshot.read_bytes() + b" edited")
    with pytest.raises(training.PreparationRefused, match="snapshot changed"):
        training.load_approved_persona(corpus, approval)


def test_persona_rejects_source_reply_disagreement_and_split_leak(tmp_path, monkeypatch):
    monkeypatch.setattr(training, "current_charter_hash", lambda: "f" * 64)
    corpus, approval, _, _ = _approved_persona_files(
        tmp_path,
        changed=lambda rows: rows[0].update(completion="a polished replacement"))
    with pytest.raises(training.PreparationRefused, match="reply/request"):
        training.load_approved_persona(corpus, approval)
    other = tmp_path / "other"
    other.mkdir()
    corpus, approval, _, _ = _approved_persona_files(
        other, changed=lambda rows: rows[-1].update(
            conversation_id=rows[0]["conversation_id"]))
    with pytest.raises(training.PreparationRefused, match="conversation_id leaks"):
        training.load_approved_persona(corpus, approval)


def test_persona_rejects_missing_user_context_and_undelivered_reply(tmp_path, monkeypatch):
    monkeypatch.setattr(training, "current_charter_hash", lambda: "f" * 64)
    corpus, approval, _, _ = _approved_persona_files(
        tmp_path, changed=lambda rows: rows[0]["persona_context_v1"].update(input_messages=[]))
    with pytest.raises(training.PreparationRefused, match="captured native input"):
        training.load_approved_persona(corpus, approval)
    other = tmp_path / "other"
    other.mkdir()
    corpus, approval, _, _ = _approved_persona_files(
        other, changed=lambda rows: rows[0].update(
            delivery_record={**rows[0]["delivery_record"], "text": "different spoken text"}))
    with pytest.raises(training.PreparationRefused, match="delivered reply"):
        training.load_approved_persona(corpus, approval)


def test_post_delivery_payload_requires_exact_single_emission():
    source = {"id": "t", "at": 10.0,
              "delivery_v1": {"schema_version": 1, "turn_id": "t", "chat_status": "emitted",
                           "completion_status": "done", "shown_segments": ["Astra spoke."],
                           "shown_text": "Astra spoke.",
                           "composed_response": "Astra spoke.",
                           "stream_overhang": False, "extra_segment": False,
                           "captured_at": 11.0}}
    assert training._verified_emitted_reply(source, "Astra spoke.")
    source["delivery_v1"]["shown_segments"].append("Extra words.")
    assert not training._verified_emitted_reply(source, "Astra spoke.")
    source["delivery_v1"]["shown_segments"] = ["Astra spoke."]
    source["delivery_v1"]["stream_overhang"] = True
    assert not training._verified_emitted_reply(source, "Astra spoke.")


def test_persona_requires_privacy_reviewed_exact_runtime_input(tmp_path, monkeypatch):
    monkeypatch.setattr(training, "current_charter_hash", lambda: "f" * 64)
    corpus, approval, _, _ = _approved_persona_files(
        tmp_path, changed=lambda rows: rows[0]["persona_context_v1"].update(
            privacy_screened=False))
    with pytest.raises(training.PreparationRefused, match="privacy-reviewed"):
        training.load_approved_persona(corpus, approval)
    other = tmp_path / "other"
    other.mkdir()
    corpus, approval, _, _ = _approved_persona_files(
        other, changed=lambda rows: rows[0]["persona_context_v1"]["input_messages"][0].update(
            content=memory_agent.runtime_identity_context() + "\n" + memory_agent.REPLY_SYSTEM + "\nadded"))
    with pytest.raises(training.PreparationRefused, match="exact model input"):
        training.load_approved_persona(corpus, approval)


def test_persona_rejects_changed_or_unfinished_generation_output(tmp_path, monkeypatch):
    monkeypatch.setattr(training, "current_charter_hash", lambda: "f" * 64)
    corpus, approval, _, _ = _approved_persona_files(
        tmp_path, changed=lambda rows: rows[0]["persona_context_v1"].update(
            generation_output="A polished reply. DONE"))
    with pytest.raises(training.PreparationRefused, match="generation output"):
        training.load_approved_persona(corpus, approval)
    other = tmp_path / "other"
    other.mkdir()
    corpus, approval, _, _ = _approved_persona_files(
        other, changed=lambda rows: rows[0]["persona_context_v1"].update(
            generation_output=rows[0]["completion"]))
    with pytest.raises(training.PreparationRefused, match="generation output"):
        training.load_approved_persona(corpus, approval)


def test_native_render_and_label_mask_cover_only_assistant_answer(monkeypatch):
    class FakeTokenizer:
        chat_template = "native"

        def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
            text = "".join(f"<{m['role']}>{m['content']}" for m in messages)
            return text + ("<assistant>" if add_generation_prompt else "")

        def __call__(self, text, **kwargs):
            return SimpleNamespace(input_ids=list(text.encode("utf-8")))

    tokenizer = FakeTokenizer()
    pair = {"kind": "persona_reply", "case_id": "t1",
            "row": {"persona_context_v1": {
                        "input_messages": [{"role": "system", "content": "SYSTEM"},
                                           {"role": "user", "content": "hello"}],
                        "input_tools": [], "generation_output": "Astra answered. DONE"},
                    "completion": "Astra answered."}}
    prefix, full = training.render_training_pair(pair, tokenizer)
    assert full.startswith(prefix) and full[len(prefix):] == "Astra answered. DONE"
    fit = training.fit_preflight([pair], tokenizer, max_len=200)
    assert fit["fits"] and fit["max_tokens_by_axis"]["persona_reply"] == len(full)
    item = training.encode_training_pair(pair, tokenizer, max_len=200)
    pre_count = len(prefix.encode())
    assert all(value == -100 for value in item["labels"][:pre_count].tolist())
    assert item["labels"][pre_count:].tolist() == list("Astra answered. DONE".encode())
    with pytest.raises(training.PreparationRefused, match="cannot encode full"):
        training.encode_training_pair(pair, tokenizer, max_len=pre_count + 2)


def test_active_base_rejects_rejected_adapter_path(tmp_path):
    adapter = tmp_path / "rejected_stage3"
    adapter.mkdir()
    (adapter / "config.json").write_text("{}", encoding="utf-8")
    with pytest.raises(training.PreparationRefused, match="must start from active base"):
        training._active_base(adapter)


def test_mixed_campaign_contains_all_training_axes_and_no_reserved_cases():
    persona = [{"split": "train", "turn_id": f"reviewed-{i}",
                "persona_context_v1": {"input_messages": [
                    {"role": "user", "content": "source request"}], "input_tools": []},
                "completion": "source reply"}
               for i in range(24)]
    rows = training.build_training_rows(persona)
    counts = {kind: sum(row["kind"] == kind for row in rows)
              for kind in ("reasoning", "reasoning_feedback", "activity_tool", "native_multidomain_tool",
                           "architect_command", "persona_reply")}
    assert counts == {"reasoning": 242, "reasoning_feedback": 95,
                      "activity_tool": 128,
                      "native_multidomain_tool": 184,
                      "architect_command": 144, "persona_reply": 48}
    assert len(rows) == 841
    assert all(not row["case_id"].startswith("eval-") for row in rows)


def test_run_training_never_calls_trainer_without_approved_persona(monkeypatch, tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    (base / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(training, "ACTIVE_BASE", base)
    called = []
    with pytest.raises(training.PreparationRefused, match="required"):
        training.run_training(base, None, None, tmp_path / "adapters",
                              resource_check=lambda *_: called.append("gpu"),
                              train_fn=lambda *_: called.append("train"))
    assert not called
    assert not (tmp_path / "adapters").exists()


def test_vram_probe_selects_longest_nonpersona_row_without_adapter_export(monkeypatch, tmp_path):
    class FakeTokenizer:
        chat_template = "native"

        def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
            text = "".join(f"<{m['role']}>{m['content']}" for m in messages)
            return text + ("<assistant>" if add_generation_prompt else "")

        def __call__(self, text, **kwargs):
            return SimpleNamespace(input_ids=list(text.encode()))

    base = tmp_path / "base"
    base.mkdir()
    (base / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(training, "ACTIVE_BASE", base)
    monkeypatch.setattr(training, "nonpersona_probe_rows", lambda: [
        {"kind": "reasoning", "case_id": "short", "prompt": "x", "completion": "1"},
        {"kind": "reasoning", "case_id": "long", "prompt": "x" * 80, "completion": "1"},
    ])
    observed = []

    def fake_probe(base_dir, rows, output, hp, *, probe):
        observed.append((rows[0]["case_id"], probe, hp.max_len))
        return {"probe_passed": True, "peak_allocated_mib": 123.0,
                "peak_reserved_mib": 130.0, "total_mib": 8192.0}

    result = training.probe_vram(
        base, resource_check=lambda *_: observed.append("offline_checked"),
        probe_train_fn=fake_probe, tokenizer=FakeTokenizer())
    assert observed == ["offline_checked", ("long", True, training.MAX_LEN)]
    assert result["representative"]["case_id"] == "long"
    assert result["adapter_exported"] is False
    assert result["model_reused_for_training"] is False
    assert result["optimizer_step_completed"] is True
    assert result["dedicated_vram_budget_fit"] is True


def test_completed_oversubscribed_probe_cannot_admit_full_training(monkeypatch, tmp_path):
    peak = {"probe_passed": True, "peak_allocated_mib": 12953.0,
            "peak_reserved_mib": 13318.0, "total_mib": 8187.5}
    assessment = training.assess_vram_probe(peak)
    assert assessment["optimizer_step_completed"] is True
    assert assessment["dedicated_vram_budget_fit"] is False
    assert assessment["full_training_memory_gate"] == "blocked"
    assert assessment["wddm_shared_memory_or_paging_likely"] is True
    assert assessment["physical_residency_measured"] is False
    assert assessment["allocator_peak_over_physical_mib"] == 5130.5

    base = tmp_path / "base"
    base.mkdir()
    (base / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(training, "ACTIVE_BASE", base)
    monkeypatch.setattr(training, "prepare", lambda *a, **k: (
        [], {"training_fingerprint": "fingerprint", "base_sha256": "base",
             "memory_strategy": training.MEMORY_STRATEGY.copy()}))
    monkeypatch.setattr(training, "_inputs_unchanged", lambda *a: None)
    monkeypatch.setattr(training.adapter_train, "base_integrity_hash", lambda *a: "base")
    out = tmp_path / "adapters"
    with pytest.raises(training.PreparationRefused, match="dedicated VRAM budget"):
        training.run_training(base, "corpus", "approval", out,
                              resource_check=lambda *_: None,
                                  vram_probe_fn=lambda *args: {
                                      **peak, "training_fingerprint": "fingerprint",
                                      "memory_strategy": training.MEMORY_STRATEGY.copy(),
                                      "base_sha256": "base"},
                              train_fn=lambda *args: pytest.fail("trainer must not run"))
    assert not out.exists()
