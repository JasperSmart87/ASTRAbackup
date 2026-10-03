"""Prepare a single, offline logic/tool/persona adapter from Astra's active base.

This is a training *candidate* path, not an adapter promotion path. Persona
examples must be individually reviewed and the exact JSONL corpus explicitly
approved; the old persona draft and its consent record are never inputs here.
All examples render through the base model's native ordered-chat template and
only assistant answer tokens receive labels. The saved adapter remains
untrusted until a separate base-vs-candidate, three-axis evaluation and human
voice review. Nothing in this module changes the running model or ledger.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from typing import Any, Callable

from tools import (activity_tool_curriculum, adapter_eval, adapter_train,
                   adaptive_allocation_curriculum, adaptive_feedback_curriculum,
                   adaptive_logic_transfer, logic_curriculum)


ROOT = Path(__file__).resolve().parent.parent
ACTIVE_BASE = ROOT / "models" / "ministral-3-8b-bf16"
PERSONA_SCOPE = "three_axis_persona_training"
MAX_LEN = 2048
MANIFEST_NAME = "three_axis_training_manifest.json"
_SHA = re.compile(r"^[0-9a-f]{64}$")
MEMORY_STRATEGY = {
    "version": 1,
    "full_context_tokens": True,
    "answer_suffix_logits": True,
    "saved_forward_tensors_on_cpu": True,
    "pinned_host_memory": False,
    "checkpoint_reentrant": False,
}
CPU_TEXT_BOUNDARY_STRATEGY = {
    **MEMORY_STRATEGY,
    "version": 2,
    "frozen_embedding_and_head_compute": "cpu_fp32",
    "language_decoder_compute": "cuda_bf16",
    "required_cpu_modules": ["model.language_model.embed_tokens", "lm_head"],
    "optional_cpu_modules": ["model.vision_tower", "model.multi_modal_projector"],
    "minimum_available_host_mib": 6144,
}


def selected_memory_strategy(text_cpu_offload: bool = False) -> dict[str, Any]:
    """Keep the measured v1 path as the default; v2 needs its own probe."""
    return (CPU_TEXT_BOUNDARY_STRATEGY if text_cpu_offload else MEMORY_STRATEGY).copy()


class PreparationRefused(adapter_train.TrainingUnavailable):
    """A prerequisite or integrity check failed before any GPU work."""


def _sha_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _sha_json(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise PreparationRefused(f"cannot read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise PreparationRefused(f"{path} must contain a JSON object")
    return value


def _active_base(base_dir: str | Path) -> Path:
    """Reject a rejected adapter, a moved base, or a different model track."""
    base = Path(base_dir).resolve()
    if base != ACTIVE_BASE.resolve():
        raise PreparationRefused(
            f"three-axis training must start from active base {ACTIVE_BASE.resolve()}, got {base}"
        )
    if not (base / "config.json").is_file():
        raise PreparationRefused("active base config.json is missing")
    return base


def current_charter_hash() -> str:
    """Bind approval to the precise live identity/charter prompt used in SFT."""
    import memory_agent

    identity = memory_agent.runtime_identity_context()
    if not isinstance(identity, str) or not identity.strip():
        raise PreparationRefused("live identity context is unavailable")
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _verified_emitted_reply(source: dict[str, Any], completion: str) -> bool:
    """Check the app's post-delivery event payload, not a pre-delivery draft.

    This verifies the server-emitted dashboard text. It does not assert that a
    client displayed/read the event or that audio playback finished.
    """
    delivery = source.get("delivery_v1")
    if not isinstance(delivery, dict):
        return False
    at, captured = source.get("at"), delivery.get("captured_at")
    return bool(
        delivery.get("schema_version") == 1
        and
        delivery.get("turn_id") == source.get("id")
        and delivery.get("chat_status") == "emitted"
        and delivery.get("completion_status") == "done"
        and delivery.get("shown_segments") == [completion]
        and delivery.get("shown_text") == completion
        and delivery.get("composed_response") == completion
        and delivery.get("stream_overhang") is False
        and delivery.get("extra_segment") is False
        and type(at) in (int, float) and type(captured) in (int, float)
        and 0 <= captured - at <= 3600
    )


def _verified_persona_context(row: dict[str, Any], source: dict[str, Any],
                              label: str) -> dict[str, Any]:
    """Bind a reviewed exact model input to a hash-only runtime anchor.

    Raw prompts (which may contain private web text or credentials) are never
    written to the ordinary live journal by this protocol. A separate,
    manually privacy-screened corpus can contain exact inputs, but only when
    their hashes match the source journal's final fitted-message anchor.
    """
    import memory_agent

    anchor = source.get("persona_context_anchor_v1")
    context = row.get("persona_context_v1")
    if not isinstance(anchor, dict) or not isinstance(context, dict):
        raise PreparationRefused(f"{label}: exact runtime context anchor is unavailable")
    common = ("turn_id", "generation_id", "path", "input_messages_sha256",
              "runtime_identity_sha256", "system_template_sha256",
              "generation_output_sha256", "visible_reply_sha256",
              "generation_output_kind", "user_message_sha256")
    if (anchor.get("schema_version") != 1 or context.get("schema_version") != 1
            or any(anchor.get(key) != context.get(key) for key in common)
            or anchor.get("turn_id") != source.get("id")
            or anchor.get("context_complete") is not True
            or context.get("context_complete") is not True
            or context.get("privacy_screened") is not True
            or not isinstance(context.get("privacy_reviewer"), str)
            or not context["privacy_reviewer"].strip()):
        raise PreparationRefused(f"{label}: runtime context is incomplete or not privacy-reviewed")
    path = context.get("path")
    if path not in ("primary_native", "secondary_reply"):
        raise PreparationRefused(f"{label}: unsupported persona generation path")
    if context.get("generation_output_kind") != (
            "native_content" if path == "primary_native" else "text_content"):
        raise PreparationRefused(f"{label}: generation output kind differs from the runtime path")
    identity_hash = current_charter_hash()
    expected_template = memory_agent.SYSTEM if path == "primary_native" else memory_agent.REPLY_SYSTEM
    template_hash = hashlib.sha256(expected_template.encode("utf-8")).hexdigest()
    if (context.get("runtime_identity_sha256") != identity_hash
            or context.get("system_template_sha256") != template_hash):
        raise PreparationRefused(f"{label}: runtime identity or system template changed")
    messages, tools = context.get("input_messages"), context.get("input_tools")
    if (not isinstance(messages, list) or not messages
            or not isinstance(tools, list)
            or not isinstance(messages[0], dict) or messages[0].get("role") != "system"
            or not isinstance(messages[0].get("content"), str)
            or not messages[0]["content"].startswith(memory_agent.runtime_identity_context() + "\n")
            or not all(isinstance(msg, dict) and msg.get("role") in
                       ("system", "user", "assistant", "tool") for msg in messages)
            or not any(msg.get("role") == "user" and msg.get("content") == source.get("request")
                       for msg in messages)
            or (path == "primary_native" and not tools)
            or (path == "secondary_reply" and tools)):
        raise PreparationRefused(f"{label}: captured native input is incomplete")
    input_hash = _sha_json({"messages": messages, "tools": tools})
    if (context.get("input_messages_sha256") != input_hash
            or anchor.get("input_messages_sha256") != input_hash):
        raise PreparationRefused(f"{label}: exact model input does not match runtime anchor")
    if (context.get("user_message") != source.get("request")
            or context.get("user_message_sha256") !=
            hashlib.sha256(str(source.get("request") or "").encode("utf-8")).hexdigest()):
        raise PreparationRefused(f"{label}: runtime user message differs from source")
    required_projections = ("speaker_context", "recent_dialogue", "present",
                            "model_receipts", "available_tool_names")
    projection_hashes = anchor.get("projection_hashes")
    if (not isinstance(projection_hashes, dict)
            or any(key not in context or projection_hashes.get(key) != _sha_json(context[key])
                   for key in required_projections)
            or not isinstance(context["present"], dict)
            or context["present"] not in source.get("present", [])
            or not isinstance(context["recent_dialogue"], dict)
            or not isinstance(context["speaker_context"], dict)
            or not isinstance(context["model_receipts"], list)
            or not isinstance(context["available_tool_names"], list)):
        raise PreparationRefused(f"{label}: grounded context projections do not match source")
    tool_names = [tool.get("function", {}).get("name") for tool in tools]
    if any(not isinstance(name, str) or not name for name in tool_names) or tool_names != context["available_tool_names"]:
        raise PreparationRefused(f"{label}: native tool schemas do not match recorded availability")
    raw_output = context.get("generation_output")
    if (not isinstance(raw_output, str) or not raw_output
            or context.get("generation_output_sha256") != hashlib.sha256(raw_output.encode("utf-8")).hexdigest()
            or context.get("visible_reply_sha256") != hashlib.sha256(row["completion"].encode("utf-8")).hexdigest()):
        raise PreparationRefused(f"{label}: generation output does not match runtime anchor")
    # The label must be the actual terminal model response, including DONE.
    # A dashboard reply is a cleaned projection and would teach an incomplete
    # control protocol if used as the SFT target.
    import conversation_reply

    class NoContinuation:
        def query(self, *args: Any, **kwargs: Any) -> str:
            raise PreparationRefused(f"{label}: reviewed generation needs an unrecorded continuation")

    # the reply as delivered now (reply_polish) or as it was journaled before 2026-09-30
    forms = [conversation_reply.finish(NoContinuation(), str(source["request"]), "", raw_output, max_rounds=0, polish=polish)
             for polish in (True, False)]
    if not any(status == "done" and visible == row["completion"] for visible, status in forms):
        raise PreparationRefused(f"{label}: raw generation does not produce the emitted reply")
    return context


def _persona_row(row: dict[str, Any], index: int,
                 source_hash_cache: dict[Path, str]) -> dict[str, Any]:
    """Validate a complete, attributable reply; reject unverifiable snippets."""
    label = f"persona row {index}"
    if row.get("kind") != "persona_reply" or row.get("review_status") != "approved":
        raise PreparationRefused(f"{label}: source is not an approved persona reply")
    required = ("turn_id", "conversation_id", "topic_group", "day", "split",
                "reviewer", "source_db_snapshot", "source_db_sha256",
                "source_record", "source_record_sha256", "persona_context_v1", "completion",
                "delivery_log_snapshot", "delivery_log_sha256",
                "delivery_record_line", "delivery_record_sha256", "delivery_record")
    for key in required:
        if key not in row or row[key] in (None, "", []):
            raise PreparationRefused(f"{label}: missing {key}")
    if row["split"] not in ("train", "holdout"):
        raise PreparationRefused(f"{label}: split must be train or holdout")
    if not isinstance(row["source_record"], dict):
        raise PreparationRefused(f"{label}: source_record must be an object")
    if not all(isinstance(row[key], str) and row[key].strip()
               for key in ("conversation_id", "topic_group", "day", "reviewer", "completion")):
        raise PreparationRefused(f"{label}: blank attribution or reply")
    if not all(isinstance(row.get(key), str) and _SHA.fullmatch(row[key])
               for key in ("source_db_sha256", "source_record_sha256",
                           "delivery_log_sha256", "delivery_record_sha256")):
        raise PreparationRefused(f"{label}: malformed source hash")
    snapshot = Path(row["source_db_snapshot"]).resolve()
    if not snapshot.is_file() or snapshot.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
        raise PreparationRefused(f"{label}: source database snapshot is missing")
    if snapshot not in source_hash_cache:
        source_hash_cache[snapshot] = _sha_file(snapshot)
    if source_hash_cache[snapshot] != row["source_db_sha256"]:
        raise PreparationRefused(f"{label}: source database snapshot changed")
    try:
        with sqlite3.connect(f"file:{snapshot.as_posix()}?mode=ro", uri=True) as conn:
            found = conn.execute("SELECT data FROM turns WHERE id=?", (str(row["turn_id"]),)).fetchone()
    except sqlite3.Error as exc:
        raise PreparationRefused(f"{label}: source database cannot be read: {exc}") from exc
    if not found or not isinstance(found[0], str):
        raise PreparationRefused(f"{label}: turn is absent from source snapshot")
    raw_record = found[0]
    if hashlib.sha256(raw_record.encode("utf-8")).hexdigest() != row["source_record_sha256"]:
        raise PreparationRefused(f"{label}: raw source record hash mismatch")
    try:
        actual_source = json.loads(raw_record)
    except ValueError as exc:
        raise PreparationRefused(f"{label}: source record is invalid JSON") from exc
    if actual_source != row["source_record"]:
        raise PreparationRefused(f"{label}: source record differs from database")
    source = row["source_record"]
    if (str(source.get("id")) != str(row["turn_id"])
            or source.get("speaker") != "Jasper"
            or source.get("origin") != "human turn"
            or source.get("completed") is not True
            or source.get("interrupted") is True
            or source.get("speech_completion") != "done"
            or not isinstance(source.get("present"), list)
            or not source["present"]
            or not isinstance(source.get("receipts"), list)
            or source.get("response") != row["completion"]):
        raise PreparationRefused(f"{label}: reply/request does not match source record")
    if not _verified_emitted_reply(source, row["completion"]):
        raise PreparationRefused(f"{label}: no verified final dashboard emission")
    _verified_persona_context(row, source, label)
    # The conversation log is an additional cross-check of the composed text,
    # not proof of delivery: it can precede streaming overhang. The strict
    # post-delivery journal payload above is the authoritative app-side check.
    delivery_path = Path(row["delivery_log_snapshot"]).resolve()
    if not delivery_path.is_file() or delivery_path.suffix.lower() != ".jsonl":
        raise PreparationRefused(f"{label}: delivered conversation snapshot is missing")
    if delivery_path not in source_hash_cache:
        source_hash_cache[delivery_path] = _sha_file(delivery_path)
    if source_hash_cache[delivery_path] != row["delivery_log_sha256"]:
        raise PreparationRefused(f"{label}: delivered conversation snapshot changed")
    line_no = row["delivery_record_line"]
    if type(line_no) is not int or line_no < 1:
        raise PreparationRefused(f"{label}: invalid delivered record line")
    with delivery_path.open("rb") as stream:
        raw_delivery = next((line.rstrip(b"\r\n") for number, line in enumerate(stream, 1)
                             if number == line_no), None)
    if raw_delivery is None or hashlib.sha256(raw_delivery).hexdigest() != row["delivery_record_sha256"]:
        raise PreparationRefused(f"{label}: delivered record hash mismatch")
    try:
        delivered = json.loads(raw_delivery)
    except ValueError as exc:
        raise PreparationRefused(f"{label}: delivered record is invalid JSON") from exc
    if (delivered != row["delivery_record"] or delivered.get("sender") != "astra"
            or delivered.get("text") != row["completion"]
            or delivered.get("day") != row["day"]
            or type(delivered.get("at")) not in (int, float)
            or type(source.get("at")) not in (int, float)
            or not 0 <= delivered["at"] - source["at"] <= 3600):
        raise PreparationRefused(f"{label}: delivered reply is not source-aligned")
    if len(row["persona_context_v1"]["input_messages"]) > 32:
        raise PreparationRefused(f"{label}: captured model context is unexpectedly long")
    if row.get("quality") != {"complete": True, "grounded": True,
                               "context_sufficient": True,
                               "no_tool_failure": True, "no_unsupported_claim": True}:
        raise PreparationRefused(f"{label}: quality review is incomplete")
    return row


def _check_persona_split_independence(train: list[dict[str, Any]],
                                      held: list[dict[str, Any]]) -> None:
    """Reject held-out turns that can see training turns or their answers.

    Reviewer topic/session labels are useful metadata but cannot establish an
    independent split. Source timestamps and the exact captured model inputs
    give us checks that are harder to accidentally mislabel. A 24-hour buffer
    also keeps neighbouring turns from being split merely by renaming a group.
    """
    if min(abs(float(a["source_record"]["at"]) - float(b["source_record"]["at"]))
           for a in train for b in held) < 24 * 3600:
        raise PreparationRefused("persona train/holdout source turns need a 24-hour buffer")

    train_ids = {str(row["turn_id"]) for row in train}
    held_ids = {str(row["turn_id"]) for row in held}
    for rows, opposite_ids in ((train, held_ids), (held, train_ids)):
        for row in rows:
            exchanges = row["persona_context_v1"]["recent_dialogue"].get("exchanges", [])
            if not isinstance(exchanges, list):
                raise PreparationRefused("persona recent-dialogue projection is malformed")
            if any(isinstance(exchange, dict) and
                   str(exchange.get("turn_id")) in opposite_ids for exchange in exchanges):
                raise PreparationRefused("persona exact recent-dialogue turn leaks across split")

    def input_text(row: dict[str, Any]) -> str:
        messages = row["persona_context_v1"]["input_messages"]
        return " ".join(" ".join(str(message.get("content") or "").split())
                        for message in messages).casefold()

    train_inputs = [input_text(row) for row in train]
    held_inputs = [input_text(row) for row in held]
    for source_rows, opposite_inputs in ((train, held_inputs), (held, train_inputs)):
        for row in source_rows:
            for text in (row["source_record"]["request"], row["completion"]):
                normalized = " ".join(str(text).split()).casefold()
                # Short common phrases are handled by explicit turn IDs and
                # the time buffer; substring matching them would false alarm.
                if len(normalized) >= 24 and any(normalized in prompt for prompt in opposite_inputs):
                    raise PreparationRefused("persona source dialogue appears in opposite split input")


def load_approved_persona(corpus_path: str | Path | None,
                          approval_path: str | Path | None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Require exact-corpus approval, source hashes, and a group-disjoint split."""
    if corpus_path is None or approval_path is None:
        raise PreparationRefused("approved persona corpus and exact-hash approval are required")
    corpus, approval_file = Path(corpus_path).resolve(), Path(approval_path).resolve()
    if not corpus.is_file():
        raise PreparationRefused(f"approved persona corpus is missing: {corpus}")
    approval = _read_json(approval_file)
    corpus_hash = _sha_file(corpus)
    charter_hash = current_charter_hash()
    if (approval.get("scope") != PERSONA_SCOPE or approval.get("status") != "approved"
            or approval.get("corpus_sha256") != corpus_hash
            or approval.get("charter_sha256") != charter_hash
            or not isinstance(approval.get("approved_by"), str)
            or not approval["approved_by"].strip()
            or not isinstance(approval.get("approval_note"), str)
            or not approval["approval_note"].strip()
            or not isinstance(approval.get("approved_at"), str)
            or not approval["approved_at"].strip()):
        raise PreparationRefused("persona corpus lacks current exact-hash, charter-bound approval")
    rows: list[dict[str, Any]] = []
    source_hash_cache: dict[Path, str] = {}
    with corpus.open(encoding="utf-8-sig") as stream:
        for index, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                parsed = json.loads(line)
            except ValueError as exc:
                raise PreparationRefused(f"persona row {index}: invalid JSON") from exc
            if not isinstance(parsed, dict):
                raise PreparationRefused(f"persona row {index}: not an object")
            rows.append(_persona_row(parsed, index, source_hash_cache))
    if not rows:
        raise PreparationRefused("approved persona corpus has no rows")
    ids = [str(row["turn_id"]) for row in rows]
    if len(ids) != len(set(ids)):
        raise PreparationRefused("duplicate persona turn IDs")
    train, held = [r for r in rows if r["split"] == "train"], [r for r in rows if r["split"] == "holdout"]
    if len(train) < 24 or len(held) < 8:
        raise PreparationRefused("persona corpus needs at least 24 train and 8 held-out replies")
    for key in ("conversation_id", "topic_group"):
        if {r[key] for r in train} & {r[key] for r in held}:
            raise PreparationRefused(f"persona {key} leaks across train and holdout")
    text_hashes = lambda subset: {_sha_json({"input_messages_sha256": r["persona_context_v1"]["input_messages_sha256"],
                                           "completion": r["completion"]})
                                  for r in subset}
    if text_hashes(train) & text_hashes(held):
        raise PreparationRefused("persona text duplicated across train and holdout")
    _check_persona_split_independence(train, held)
    return rows, {"corpus_path": str(corpus), "approval_path": str(approval_file),
                  "corpus_sha256": corpus_hash, "approval_sha256": _sha_file(approval_file),
                  "charter_sha256": charter_hash,
                  "evidence_snapshot_hashes": {str(path): digest for path, digest in source_hash_cache.items()},
                  "train": len(train), "holdout": len(held),
                  "train_turn_ids_sha256": _sha_json(sorted(str(r["turn_id"]) for r in train)),
                  "heldout_turn_ids_sha256": _sha_json(sorted(str(r["turn_id"]) for r in held))}


def build_training_rows(persona_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Use independent curricula; repeat tool/persona exposure without new claims."""
    from tools import (architect_command_curriculum as architect,
                       native_multidomain_tool_benchmark as native_benchmark,
                       native_multidomain_tool_curriculum as native)

    logic_curriculum.validate_splits()
    adaptive_logic_transfer.validate()
    adaptive_allocation_curriculum.validate_splits()
    adaptive_feedback_curriculum.validate_splits()
    activity_tool_curriculum.validate_splits()
    native.validate_splits()
    architect.validate_splits()
    logic_rows = (logic_curriculum.build_training_pairs()
                  + adaptive_allocation_curriculum.training_pairs()
                  + adaptive_feedback_curriculum.training_pairs())
    tool_rows = native.training_pairs()
    notebook_rows = activity_tool_curriculum.training_pairs()
    architect_rows = architect.training_pairs()
    reviewed = [row for row in persona_rows if row["split"] == "train"]
    if not logic_rows or not tool_rows or not notebook_rows or not architect_rows or not reviewed:
        raise PreparationRefused("logic, notebook/native/Architect tool, and approved persona rows are all required")
    if len({p["case_id"] for p in tool_rows}) != len(tool_rows):
        raise PreparationRefused("duplicate native tool training case ID")
    if len({p["case_id"] for p in notebook_rows}) != len(notebook_rows):
        raise PreparationRefused("duplicate notebook tool training case ID")
    if len({p["case_id"] for p in architect_rows}) != len(architect_rows):
        raise PreparationRefused("duplicate Architect training case ID")
    if len({p["case_id"] for p in logic_rows}) != len(logic_rows):
        raise PreparationRefused("duplicate logic training case ID")
    benchmark = native_benchmark.cases()
    if ({p["case_id"] for p in tool_rows} & {case.id for case in benchmark}
            or {p["case"].user for p in tool_rows} & {case.user for case in benchmark}):
        raise PreparationRefused("native tool training cases leaked into held-out benchmark")
    architect_probes = adapter_eval.load_probes().get("format", [])
    if ({p["case_id"] for p in architect_rows} & {str(row.get("id")) for row in architect_probes}
            or {p["prompt"] for p in architect_rows} & {row.get("prompt") for row in architect_probes}):
        raise PreparationRefused("Architect command training leaked into held-out probes")
    logic_prompts = {_sha_json(p.get("prompt", p.get("problem"))) for p in logic_rows}
    held_logic = {_sha_json(logic_curriculum.prompt(c)) for c in logic_curriculum.held_out_cases()}
    held_logic.update(_sha_json(logic_curriculum.prompt(c)) for c in adaptive_logic_transfer.graph_cases())
    held_logic.update(_sha_json(adaptive_logic_transfer.allocation_prompt(c))
                      for c in adaptive_logic_transfer.allocation_cases())
    if logic_prompts & held_logic:
        raise PreparationRefused("logic training prompt leaked into held-out evaluation")
    persona = [{"kind": "persona_reply", "case_id": str(r["turn_id"]), "row": r}
               for r in reviewed]
    # One logic exposure and two tool/persona exposures. Legacy notebook replay
    # is oracle-built from the active base campaign,
    # never generated by a rejected adapter or counted as new evidence.
    by_axis = [logic_rows, notebook_rows * 2, tool_rows * 2,
               architect_rows * 2, persona * 2]
    interleaved: list[dict[str, Any]] = []
    while any(by_axis):
        for axis in by_axis:
            if axis:
                interleaved.append(axis.pop(0))
    return interleaved


def render_training_pair(pair: dict[str, Any], tokenizer: Any) -> tuple[str, str]:
    """Return exact live-protocol prefix/full strings, never a text fallback."""
    if not getattr(tokenizer, "chat_template", None):
        raise PreparationRefused("native chat template is required for every training axis")
    kind = pair["kind"]
    if kind == "native_multidomain_tool":
        from tools import native_multidomain_tool_curriculum as native
        prefix, full = native.render_training_pair(pair["case"], tokenizer)
    elif kind == "activity_tool":
        prefix, full = activity_tool_curriculum.render_training_pair(pair["case"], tokenizer)
    elif kind == "architect_command":
        from tools import architect_command_curriculum as architect
        prefix, full = architect.render_training_pair(pair["case"], tokenizer)
    else:
        if kind == "reasoning":
            messages = [{"role": "system", "content": adapter_train.REASONING_SYSTEM_PROMPT},
                        {"role": "user", "content": pair["prompt"]}]
            answer = pair["completion"]
        elif kind == "reasoning_feedback":
            messages = pair["messages"]
            answer = pair["completion"]
        elif kind == "persona_reply":
            context = pair["row"]["persona_context_v1"]
            messages = context["input_messages"]
            answer = context["generation_output"]
        else:
            raise PreparationRefused(f"unexpected training kind: {kind}")
        options = ({"tools": context["input_tools"]}
                   if kind == "persona_reply" and context["input_tools"] else {})
        prefix = tokenizer.apply_chat_template(messages, tokenize=False,
                                               add_generation_prompt=True, **options)
        full = tokenizer.apply_chat_template(messages + [
            {"role": "assistant", "content": answer}], tokenize=False,
            add_generation_prompt=False, **options)
    if not isinstance(prefix, str) or not isinstance(full, str) or not full.startswith(prefix) or len(full) <= len(prefix):
        raise PreparationRefused(f"native training render is misaligned: {pair['case_id']}")
    return prefix, full


def _token_ids(tokenizer: Any, text: str) -> list[int]:
    result = tokenizer(text, add_special_tokens=False, truncation=False)
    ids = result.input_ids
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        raise PreparationRefused("tokenizer returned invalid token IDs")
    return ids


def fit_preflight(rows: list[dict[str, Any]], tokenizer: Any,
                  max_len: int = MAX_LEN) -> dict[str, Any]:
    """Check every full label before training: no truncation, exact prefix mask."""
    if max_len < 1 or not rows:
        raise PreparationRefused("invalid training length or empty training rows")
    maxima: dict[str, int] = {}
    failures: list[str] = []
    for pair in rows:
        prefix, full = render_training_pair(pair, tokenizer)
        pre_ids, full_ids = _token_ids(tokenizer, prefix), _token_ids(tokenizer, full)
        maxima[pair["kind"]] = max(maxima.get(pair["kind"], 0), len(full_ids))
        if len(full_ids) > max_len or not pre_ids or len(full_ids) <= len(pre_ids) or full_ids[:len(pre_ids)] != pre_ids:
            failures.append(f"{pair['kind']}:{pair['case_id']} full={len(full_ids)} prefix={len(pre_ids)}")
    return {"fits": not failures, "max_len": max_len, "max_tokens_by_axis": maxima,
            "n_exposures": len(rows), "failures": failures}


def encode_training_pair(pair: dict[str, Any], tokenizer: Any,
                         max_len: int = MAX_LEN) -> dict[str, Any]:
    """Produce a variable-length item with labels only after assistant header."""
    prefix, full = render_training_pair(pair, tokenizer)
    pre_ids, full_ids = _token_ids(tokenizer, prefix), _token_ids(tokenizer, full)
    if len(full_ids) > max_len or not pre_ids or len(full_ids) <= len(pre_ids) or full_ids[:len(pre_ids)] != pre_ids:
        raise PreparationRefused(f"cannot encode full assistant answer: {pair['case_id']}")
    import torch

    return {"input_ids": torch.tensor(full_ids, dtype=torch.long),
            "attention_mask": torch.ones(len(full_ids), dtype=torch.long),
            "labels": torch.tensor([-100] * len(pre_ids) + full_ids[len(pre_ids):],
                                   dtype=torch.long)}


def answer_suffix_forward_inputs(inputs: dict[str, Any]) -> dict[str, Any]:
    """Keep the full context, but project logits only where labels have loss.

    The first answer token at position ``p`` is predicted by the logit at
    ``p - 1``. Mistral3's ``logits_to_keep`` selects that position through the
    final one; the model's normal shifted causal loss then ignores the final
    logit. Trimming *only the labels* to the same suffix preserves the exact
    answer-only objective while avoiding a vocabulary projection over the
    masked prompt. Batch size one is a campaign invariant.
    """
    import torch

    token_ids, labels = inputs.get("input_ids"), inputs.get("labels")
    attention = inputs.get("attention_mask")
    if (not isinstance(token_ids, torch.Tensor) or not isinstance(labels, torch.Tensor)
            or token_ids.ndim != 2 or labels.shape != token_ids.shape
            or token_ids.shape[0] != 1 or token_ids.shape[1] > MAX_LEN
            or attention is None or attention.shape != token_ids.shape):
        raise PreparationRefused("answer-suffix training needs one complete native pair")
    target_indices = torch.nonzero(labels[0].ne(-100), as_tuple=False).flatten()
    if target_indices.numel() == 0:
        raise PreparationRefused("answer-suffix training has no assistant answer")
    first_target = int(target_indices[0].item())
    if (first_target < 1 or first_target >= token_ids.shape[1]
            or bool(labels[0, :first_target].ne(-100).any().item())
            or bool(labels[0, first_target:].eq(-100).any().item())
            or not torch.equal(labels[0, first_target:], token_ids[0, first_target:])):
        raise PreparationRefused("answer-suffix labels are not a complete terminal answer")
    return {
        "input_ids": token_ids,
        "attention_mask": attention,
        "labels": labels[:, first_target - 1:],
        "logits_to_keep": token_ids.shape[1] - first_target + 1,
    }


def _cpu_text_boundary_modules(base: Any) -> tuple[Any, Any, Any, Any]:
    """Require the exact untied Mistral3 text layout before CPU placement."""
    import torch

    if (getattr(base.config, "model_type", None) != "mistral3"
            or getattr(base.config, "tie_word_embeddings", True) is not False):
        raise PreparationRefused("CPU text boundary requires the untied Mistral3 base")
    embedding, head = base.get_input_embeddings(), base.get_output_embeddings()
    vision = base.model.vision_tower
    projector = base.model.multi_modal_projector
    if (not isinstance(embedding, torch.nn.Embedding)
            or not isinstance(head, torch.nn.Linear)
            or embedding.weight.shape != (base.config.text_config.vocab_size,
                                          base.config.text_config.hidden_size)
            or head.weight.shape != embedding.weight.shape
            or embedding.weight is head.weight
            or any(param.requires_grad for module in (embedding, head, vision, projector)
                   for param in module.parameters())):
        raise PreparationRefused("CPU text boundary modules are tied, trainable, or unexpected")
    return embedding, head, vision, projector


def _offload_frozen_text_boundaries(base: Any) -> dict[str, Any]:
    """Move unused vision and frozen text boundary weights out of dedicated VRAM.

    This is applied *after* PEFT's FP32 cast and before LoRA injection. The
    decoder remains on CUDA. It uses no accelerate CPU device_map hooks: those
    hooks can re-materialize a CPU module on CUDA when executed.
    """
    import torch

    embedding, head, vision, projector = _cpu_text_boundary_modules(base)
    if embedding.weight.dtype != torch.float32 or head.weight.dtype != torch.float32:
        raise PreparationRefused("CPU text boundary requires PEFT's frozen FP32 weights")
    required = {"model.language_model.embed_tokens": embedding, "lm_head": head}
    optional = {"model.vision_tower": vision, "model.multi_modal_projector": projector}
    modules = {**required, **optional}
    before_gpu = sum(param.numel() * param.element_size() for module in modules.values()
                     for param in module.parameters() if param.device.type == "cuda")
    for module in required.values():
        module.to("cpu")
    if any(param.device.type != "cpu" for module in required.values()
           for param in module.parameters()):
        raise PreparationRefused("CPU text boundary placement did not complete")
    skipped_optional: dict[str, str] = {}
    for name, module in optional.items():
        try:
            module.to("cpu")
        except (RuntimeError, TypeError, ValueError) as exc:
            # Frozen image modules are never called by this text-only route.
            # Some bitsandbytes builds cannot relocate Params4bit to CPU;
            # keep their original placement and record the skipped saving.
            skipped_optional[name] = type(exc).__name__
    after_gpu = sum(param.numel() * param.element_size() for module in modules.values()
                    for param in module.parameters() if param.device.type == "cuda")
    actual = [name for name, module in modules.items()
              if all(param.device.type == "cpu" for param in module.parameters())]
    return {"gpu_weight_mib_moved_to_cpu": round((before_gpu - after_gpu) / 2**20, 1),
            "cpu_weight_mib": round(sum(param.numel() * param.element_size()
                                        for module in modules.values()
                                        for param in module.parameters()
                                        if param.device.type == "cpu") / 2**20, 1),
            "offloaded_modules_actual": actual,
            "skipped_optional_modules": skipped_optional}


def cpu_text_boundary_forward(model: Any, forward: dict[str, Any]) -> dict[str, Any]:
    """Exact text-only Mistral3 decoder and causal loss with CPU head/embedding.

    The embedding and head are frozen in QLoRA. A CPU embedding lookup and
    FP32 CPU head preserve their values and gradients to the CUDA decoder's
    LoRA layers. No image tensor or image token can enter this path.
    """
    import torch

    base = model.get_base_model() if hasattr(model, "get_base_model") else model
    embedding, head, _vision, _projector = _cpu_text_boundary_modules(base)
    if embedding.weight.device.type != "cpu" or head.weight.device.type != "cpu":
        raise PreparationRefused("CPU text boundary weights are not on CPU")
    token_ids = forward["input_ids"]
    if bool(token_ids.eq(base.config.image_token_index).any().item()):
        raise PreparationRefused("CPU text boundary cannot train on image tokens")
    decoder = base.model.language_model
    decoder_device = next(decoder.layers[0].parameters()).device
    if decoder_device.type not in ("cuda", "cpu"):
        raise PreparationRefused("CPU text boundary decoder has unsupported placement")
    with torch.no_grad():
        embeds_cpu = embedding(token_ids.to("cpu"))
    embeds = embeds_cpu.to(decoder_device)
    attn = forward["attention_mask"].to(decoder_device)
    autocast = (torch.autocast("cuda", dtype=torch.bfloat16)
                if decoder_device.type == "cuda" else nullcontext())
    with autocast:
        decoder_out = base.model(inputs_embeds=embeds, attention_mask=attn,
                                 use_cache=False, return_dict=True)
    # CUDA autocast can return BF16 hidden states. The frozen CPU head is
    # FP32, so cast explicitly before the CPU projection and causal loss.
    suffix = decoder_out.last_hidden_state[:, -forward["logits_to_keep"]:, :]
    logits = head(suffix.to(device="cpu", dtype=head.weight.dtype))
    loss = base.loss_function(logits=logits, labels=forward["labels"].to("cpu"),
                              vocab_size=base.config.text_config.vocab_size)
    # Trainer accumulates scalar losses on its CUDA device; this scalar copy
    # keeps the autograd connection through the CPU head into decoder LoRA.
    loss = loss.to(decoder_device)
    return {"loss": loss, "logits": logits}


def _training_fingerprint(rows: list[dict[str, Any]]) -> str:
    from tools import (architect_command_curriculum as architect,
                       native_multidomain_tool_curriculum as native)

    serializable = []
    for pair in rows:
        kind = pair["kind"]
        if kind == "native_multidomain_tool":
            case = pair["case"]
            payload = {"messages": case.messages(), "schemas": native.schemas_for(case),
                       "expected_tool": case.expected_tool,
                       "expected_args": case.expected_args}
        elif kind == "activity_tool":
            case = pair["case"]
            payload = {"messages": case.messages(),
                       "schemas": activity_tool_curriculum.schemas_for(case),
                       "expected_tool": case.expected_tool,
                       "expected_args": case.expected_args}
        elif kind == "architect_command":
            case = pair["case"]
            payload = {"messages": case.messages(), "expected_command": case.command,
                       "expected_output": case.expected_output,
                       "preflight_validated_by": str(Path(architect.__file__).resolve())}
        elif kind == "persona_reply":
            payload = pair["row"]
        elif kind == "reasoning_feedback":
            payload = {"messages": pair["messages"], "completion": pair["completion"]}
        else:
            payload = {"prompt": pair["prompt"], "completion": pair["completion"]}
        serializable.append({"kind": kind, "case_id": pair["case_id"], "payload": payload})
    return _sha_json(serializable)


def training_hp() -> adapter_train.LoRAConfig:
    """Small, single-epoch QLoRA candidate for the shared 8 GB GPU."""
    return adapter_train.LoRAConfig(r=8, alpha=16, dropout=0.05,
                                    epochs=1, lr=5e-5, batch_size=1, max_len=MAX_LEN)


def _inputs_unchanged(manifest: dict[str, Any], corpus_path: str | Path,
                      approval_path: str | Path) -> None:
    persona = manifest["persona"]
    try:
        if (_sha_file(Path(corpus_path)) != persona["corpus_sha256"]
                or _sha_file(Path(approval_path)) != persona["approval_sha256"]
                or current_charter_hash() != persona["charter_sha256"]):
            raise PreparationRefused("persona corpus, approval, or charter changed during training")
        for path, digest in manifest["source_hashes"].items():
            candidate = Path(path)
            if not candidate.is_file() or _sha_file(candidate) != digest:
                raise PreparationRefused(f"training source changed: {candidate}")
    except OSError as exc:
        raise PreparationRefused(f"training input became unavailable: {exc}") from exc


def prepare(base_dir: str | Path, corpus_path: str | Path | None,
            approval_path: str | Path | None, *, tokenizer: Any | None = None,
            hp: adapter_train.LoRAConfig | None = None,
            text_cpu_offload: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """CPU-only prerequisite check and immutable input manifest."""
    base = _active_base(base_dir)
    persona_rows, persona_meta = load_approved_persona(corpus_path, approval_path)
    rows = build_training_rows(persona_rows)
    hp = hp or training_hp()
    if hp.batch_size != 1 or hp.max_len != MAX_LEN or hp.epochs != 1:
        raise PreparationRefused("three-axis campaign requires batch=1, max_len=2048, one epoch")
    tokenizer = tokenizer or adapter_train._load_tok(str(base))
    fit = fit_preflight(rows, tokenizer, hp.max_len)
    if not fit["fits"]:
        raise PreparationRefused(f"training answer would truncate or misalign: {fit['failures'][:5]}")
    base_hash = adapter_train.base_integrity_hash(str(base))
    if not base_hash:
        raise PreparationRefused("active base hash is unavailable")
    from tools import (adaptive_feedback_repair as repair,
                       architect_command_curriculum as architect,
                       native_multidomain_roundtrip as native_roundtrip,
                       native_multidomain_tool_benchmark as native_benchmark,
                       native_multidomain_tool_curriculum as native)

    module_paths = (Path(__file__), Path(logic_curriculum.__file__),
                    Path(activity_tool_curriculum.__file__),
                    Path(adaptive_allocation_curriculum.__file__),
                    Path(adaptive_feedback_curriculum.__file__),
                    Path(adaptive_logic_transfer.__file__), Path(repair.__file__),
                    Path(native.__file__), Path(native_benchmark.__file__),
                    Path(native_roundtrip.__file__),
                    Path(architect.__file__),
                    Path(adapter_train.__file__), Path(adapter_eval.__file__),
                    ROOT / "memory_agent.py", ROOT / "persona_context_capture.py",
                    ROOT / "conversation_reply.py", ROOT / "turn_journal.py",
                    ROOT / "llm.py", ROOT / "brain.py", ROOT / "app.py",
                    ROOT / "daily_tools.py",
                    ROOT / "command_model.py", ROOT / "local_runtime.py",
                    ROOT / "probes" / "behavioral_probes.jsonl",
                    base / "chat_template.jinja",
                    ROOT / "self_charter.json", ROOT / "run_astra.bat")
    missing_sources = [str(path) for path in module_paths if not path.is_file()]
    if missing_sources:
        raise PreparationRefused(f"training dependency missing: {missing_sources}")
    source_hashes = {str(p.resolve()): _sha_file(p) for p in module_paths if p.is_file()}
    source_hashes.update({str(Path(corpus_path).resolve()): persona_meta["corpus_sha256"],
                          str(Path(approval_path).resolve()): persona_meta["approval_sha256"]})
    source_hashes.update(persona_meta["evidence_snapshot_hashes"])
    manifest = {
        "version": 1, "category": "three_axis_candidate", "status": "untrusted_pending_evaluation",
        "base_path": str(base), "base_sha256": base_hash,
        "parent_adapter": None, "rejected_adapter_replay": False,
        "candidate_weight_sha256": None, "candidate_config_sha256": None,
        "persona": persona_meta, "training_fingerprint": _training_fingerprint(rows),
        "persona_context_fidelity": "exact ordered fitted model input, source-hash anchored and manually privacy-screened",
        "persona_delivery_evidence_scope": "server-emitted dashboard payload; no client acknowledgement or audio-playback proof",
        "required_evaluation": ["fresh_logic_transfer", "logic_feedback_repair",
                                "native_multidomain_tool", "native_full_episodes",
                                "legacy_notebook_tool", "architect_command_strict",
                                "persona_grounded_invariants", "blinded_voice_review"],
        "n_unique": {"logic": len({p["case_id"] for p in rows if p["kind"] in ("reasoning", "reasoning_feedback")}),
                     "logic_feedback": len({p["case_id"] for p in rows if p["kind"] == "reasoning_feedback"}),
                     "notebook_tool": len({p["case_id"] for p in rows if p["kind"] == "activity_tool"}),
                     "native_tool": len({p["case_id"] for p in rows if p["kind"] == "native_multidomain_tool"}),
                     "architect_command": len({p["case_id"] for p in rows if p["kind"] == "architect_command"}),
                     "persona": len({p["case_id"] for p in rows if p["kind"] == "persona_reply"})},
        "n_exposures": {"logic": sum(p["kind"] in ("reasoning", "reasoning_feedback") for p in rows),
                        "logic_feedback": sum(p["kind"] == "reasoning_feedback" for p in rows),
                        "notebook_tool": sum(p["kind"] == "activity_tool" for p in rows),
                        "native_tool": sum(p["kind"] == "native_multidomain_tool" for p in rows),
                        "architect_command": sum(p["kind"] == "architect_command" for p in rows),
                        "persona": sum(p["kind"] == "persona_reply" for p in rows)},
        "logic_split": logic_curriculum.validate_splits(),
        "allocation_split": adaptive_allocation_curriculum.validate_splits(),
        "feedback_split": adaptive_feedback_curriculum.validate_splits(),
        "notebook_tool_split": activity_tool_curriculum.validate_splits(),
        "native_tool_split": native.validate_splits(),
        "architect_command_split": architect.validate_splits(),
        "fit": fit, "hp": asdict(hp),
        "memory_strategy": selected_memory_strategy(text_cpu_offload),
        "source_hashes": source_hashes,
    }
    return rows, manifest


def train_native_adapter(base_dir: str, rows: list[dict[str, Any]], out_dir: str,
                         hp: adapter_train.LoRAConfig, *, probe: bool = False,
                         text_cpu_offload: bool = False) -> str | dict[str, Any]:
    """Fit a native-chat completion-only QLoRA; never load it into Astra."""
    if os.environ.get("ASTRA_ADAPTER_TRAINING") != "1":
        raise PreparationRefused("ASTRA_ADAPTER_TRAINING=1 is required for offline training")
    try:
        import torch
        from transformers import BitsAndBytesConfig, Trainer, TrainingArguments
        from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    except ImportError as exc:
        raise PreparationRefused(f"training dependencies unavailable: {exc}") from exc
    if not torch.cuda.is_available():
        raise PreparationRefused("CUDA is required for the offline 8B training run")
    if adapter_train._declared_quantization(base_dir):
        raise PreparationRefused("active 8B base has unexpected pre-quantization")
    tokenizer = adapter_train._load_tok(base_dir)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    fit = fit_preflight(rows, tokenizer, hp.max_len)
    if not fit["fits"]:
        raise PreparationRefused("native training pairs failed token preflight")
    dataset = [encode_training_pair(row, tokenizer, hp.max_len) for row in rows]
    if text_cpu_offload:
        image_token = _read_json(Path(base_dir) / "config.json").get("image_token_index")
        if (type(image_token) is not int or any(
                bool(item["input_ids"].eq(image_token).any().item()) for item in dataset)):
            raise PreparationRefused("CPU text boundary requires image-free training rows")
    if text_cpu_offload:
        try:
            import psutil
            available_mib = psutil.virtual_memory().available / 2**20
        except (ImportError, OSError) as exc:
            raise PreparationRefused("CPU text boundary needs host-memory measurement") from exc
        required = CPU_TEXT_BOUNDARY_STRATEGY["minimum_available_host_mib"]
        if available_mib < required:
            raise PreparationRefused(
                f"CPU text boundary needs {required} MiB available host RAM; "
                f"only {available_mib:.0f} MiB is available")
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                               bnb_4bit_compute_dtype=torch.bfloat16,
                               bnb_4bit_use_double_quant=True)
    model, multimodal = adapter_train._load_base_model(
        base_dir, quantization_config=quant, device_map={"": 0})
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(
        model, use_gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False})
    cpu_offload = _offload_frozen_text_boundaries(model) if text_cpu_offload else None
    if text_cpu_offload:
        # Drop cached blocks released by moving the large FP32 boundary
        # weights before measuring the next optimizer step's reserved peak.
        torch.cuda.empty_cache()
    lora = LoraConfig(r=hp.r, lora_alpha=hp.alpha, lora_dropout=hp.dropout,
                      target_modules=list(hp.target_modules), task_type="CAUSAL_LM")
    model = get_peft_model(model, adapter_train._scope_lora(lora, model, multimodal))
    if probe:
        if len(dataset) != 1:
            raise PreparationRefused("VRAM probe must use one longest representative row")
        torch.cuda.reset_peak_memory_stats(0)
    args = TrainingArguments(output_dir=out_dir, num_train_epochs=hp.epochs,
                             **({"max_steps": 1} if probe else {}),
                             per_device_train_batch_size=hp.batch_size,
                             learning_rate=hp.lr, logging_steps=10, save_strategy="no",
                             report_to=[], bf16=True, gradient_checkpointing=True,
                             gradient_checkpointing_kwargs={"use_reentrant": False},
                             optim="paged_adamw_8bit", dataloader_pin_memory=False,
                             dataloader_num_workers=0, torch_empty_cache_steps=1)
    class AnswerSuffixTrainer(Trainer):
        def compute_loss(self, model: Any, inputs: dict[str, Any],
                         return_outputs: bool = False,
                         num_items_in_batch: Any = None) -> Any:
            del num_items_in_batch  # One row per step; the causal loss averages answer tokens.
            forward = answer_suffix_forward_inputs(inputs)
            # Training uses text-only examples, so no vision activations are
            # required. Offloading saved forward tensors trades time and host
            # RAM for GPU memory; the subsequent probe measures the real gain.
            with torch.autograd.graph.save_on_cpu(pin_memory=False):
                outputs = (cpu_text_boundary_forward(model, forward)
                           if text_cpu_offload else model(**forward))
            loss = outputs["loss"] if isinstance(outputs, dict) else outputs.loss
            if loss is None or not torch.isfinite(loss):
                raise PreparationRefused("answer-suffix model did not return finite loss")
            return (loss, outputs) if return_outputs else loss

    trainer = AnswerSuffixTrainer(model=model, args=args, train_dataset=dataset)
    trainer.model_accepts_loss_kwargs = False
    trainer.train()
    if probe:
        return {"probe_passed": True,
                "memory_strategy": selected_memory_strategy(text_cpu_offload),
                "cpu_offload": cpu_offload,
                "peak_allocated_mib": round(torch.cuda.max_memory_allocated(0) / 2**20, 1),
                "peak_reserved_mib": round(torch.cuda.max_memory_reserved(0) / 2**20, 1),
                "total_mib": round(torch.cuda.get_device_properties(0).total_memory / 2**20, 1)}
    adapter_train._save_adapter_weights(model, out_dir)
    tokenizer.save_pretrained(out_dir)
    config_path = Path(out_dir) / "adapter_config.json"
    config = _read_json(config_path)
    config["base_model_name_or_path"] = str(Path(base_dir).resolve())
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return out_dir


def nonpersona_probe_rows() -> list[dict[str, Any]]:
    """All unique oracle curricula, with no invented or unapproved persona row."""
    from tools import (architect_command_curriculum as architect,
                       native_multidomain_tool_curriculum as native)

    logic_curriculum.validate_splits()
    adaptive_allocation_curriculum.validate_splits()
    adaptive_feedback_curriculum.validate_splits()
    activity_tool_curriculum.validate_splits()
    native.validate_splits()
    architect.validate_splits()
    return (logic_curriculum.build_training_pairs()
            + adaptive_allocation_curriculum.training_pairs()
            + adaptive_feedback_curriculum.training_pairs()
            + activity_tool_curriculum.training_pairs()
            + native.training_pairs() + architect.training_pairs())


def _longest_row(rows: list[dict[str, Any]], tokenizer: Any) -> tuple[dict[str, Any], int]:
    longest = None
    count = -1
    for row in rows:
        _, full = render_training_pair(row, tokenizer)
        n = len(_token_ids(tokenizer, full))
        if n > count:
            longest, count = row, n
    if longest is None or count > MAX_LEN:
        raise PreparationRefused(f"no representative fits max_len={MAX_LEN}: {count}")
    return longest, count


def assess_vram_probe(result: dict[str, Any]) -> dict[str, Any]:
    """Separate a completed optimizer step from a dedicated-VRAM budget fit.

    PyTorch allocator peaks are allocation sizes, not physical-residency
    measurements. On Windows WDDM, a step can finish while allocations exceed
    dedicated VRAM and may be backed by shared system memory. Such a run does
    not establish a safe, repeatable full-epoch fit on this 8 GB device.
    """
    try:
        allocated = float(result["peak_allocated_mib"])
        reserved = float(result["peak_reserved_mib"])
        physical = float(result["total_mib"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PreparationRefused("VRAM probe lacks peak allocator and device-capacity metrics") from exc
    if not all(math.isfinite(value) and value > 0 for value in (allocated, reserved, physical)):
        raise PreparationRefused("VRAM probe memory metrics are invalid")
    headroom_required = max(512.0, physical * 0.05)
    peak = max(allocated, reserved)
    fits_budget = bool(result.get("probe_passed") is True and
                       peak <= physical - headroom_required)
    oversubscribed = peak > physical
    return {
        "optimizer_step_completed": result.get("probe_passed") is True,
        "dedicated_vram_budget_fit": fits_budget,
        "full_training_memory_gate": "provisionally_eligible" if fits_budget else "blocked",
        "minimum_headroom_mib": round(headroom_required, 1),
        "allocator_peak_over_physical_mib": round(max(0.0, peak - physical), 1),
        "wddm_shared_memory_or_paging_likely": oversubscribed,
        "physical_residency_measured": False,
        "scope": ("One optimizer step completed; allocator peaks do not measure physical "
                  "residency or prove a full epoch will fit."),
    }


def probe_vram(base_dir: str | Path, *, corpus_path: str | Path | None = None,
               approval_path: str | Path | None = None,
               resource_check: Callable[[Path], Any] | None = None,
               probe_train_fn: Callable[..., dict[str, Any]] | None = None,
               tokenizer: Any | None = None,
               text_cpu_offload: bool = False) -> dict[str, Any]:
    """One real optimizer step on the longest row, in a disposable process.

    The CLI invocation is the process boundary: it never writes adapter
    weights, so it cannot contaminate the later fresh-base training model.
    """
    from tools.adaptive_learning_train import _offline_resources

    base = _active_base(base_dir)
    (resource_check or _offline_resources)(ROOT)
    if (corpus_path is None) != (approval_path is None):
        raise PreparationRefused("persona corpus and approval must be supplied together")
    if corpus_path is None:
        rows = nonpersona_probe_rows()
        fingerprint = _training_fingerprint(rows)
        base_hash = adapter_train.base_integrity_hash(str(base))
    else:
        rows, manifest = prepare(base, corpus_path, approval_path, tokenizer=tokenizer,
                                 text_cpu_offload=text_cpu_offload)
        fingerprint, base_hash = manifest["training_fingerprint"], manifest["base_sha256"]
    tokenizer = tokenizer or adapter_train._load_tok(str(base))
    fit = fit_preflight(rows, tokenizer, MAX_LEN)
    if not fit["fits"]:
        raise PreparationRefused("VRAM probe input does not fit without truncation")
    longest, n_tokens = _longest_row(rows, tokenizer)
    old_flag = os.environ.get("ASTRA_ADAPTER_TRAINING")
    os.environ["ASTRA_ADAPTER_TRAINING"] = "1"
    try:
        with tempfile.TemporaryDirectory(prefix="astra-three-axis-vram-probe-") as output:
            extra = {"text_cpu_offload": True} if text_cpu_offload else {}
            result = (probe_train_fn or train_native_adapter)(
                str(base), [longest], output, training_hp(), probe=True, **extra)
    finally:
        if old_flag is None:
            os.environ.pop("ASTRA_ADAPTER_TRAINING", None)
        else:
            os.environ["ASTRA_ADAPTER_TRAINING"] = old_flag
    if not isinstance(result, dict) or result.get("probe_passed") is not True:
        raise PreparationRefused("one-step VRAM probe failed")
    if adapter_train.base_integrity_hash(str(base)) != base_hash:
        raise adapter_train.BaseIntegrityError("active base changed during VRAM probe")
    return {**result, **assess_vram_probe(result),
            "memory_strategy": selected_memory_strategy(text_cpu_offload),
            "base_path": str(base), "base_sha256": base_hash,
            "training_fingerprint": fingerprint,
            "representative": {"kind": longest["kind"], "case_id": longest["case_id"],
                               "tokens": n_tokens},
            "adapter_exported": False, "model_reused_for_training": False}


def _subprocess_probe(base: Path, corpus_path: str | Path,
                      approval_path: str | Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """Prove one-step fit in a child, so full training reloads a clean base."""
    with tempfile.TemporaryDirectory(prefix="astra-three-axis-probe-report-") as folder:
        report_path = Path(folder) / "vram_probe.json"
        command = [sys.executable, "-m", "tools.three_axis_training",
                   "--probe-vram", "--base", str(base),
                   "--persona-corpus", str(corpus_path),
                   "--persona-approval", str(approval_path),
                   "--probe-report", str(report_path)]
        if manifest["memory_strategy"] == CPU_TEXT_BOUNDARY_STRATEGY:
            command.append("--text-cpu-offload")
        result = subprocess.run(command, cwd=str(ROOT), capture_output=True,
                                text=True, timeout=3600, check=False,
                                **({"creationflags": subprocess.CREATE_NO_WINDOW}
                                   if os.name == "nt" else {}))
        if result.returncode != 0 or not report_path.is_file():
            tail = (result.stdout + "\n" + result.stderr)[-1200:]
            raise PreparationRefused(f"one-step VRAM probe failed: {tail}")
        report = _read_json(report_path)
    if (report.get("probe_passed") is not True
            or report.get("base_sha256") != manifest["base_sha256"]
            or report.get("training_fingerprint") != manifest["training_fingerprint"]
            or report.get("memory_strategy") != manifest["memory_strategy"]
            or report.get("representative", {}).get("tokens", 0) !=
            max(manifest["fit"]["max_tokens_by_axis"].values())):
        raise PreparationRefused("VRAM probe does not match this training campaign")
    assessment = assess_vram_probe(report)
    if report.get("dedicated_vram_budget_fit") is not True or not assessment["dedicated_vram_budget_fit"]:
        raise PreparationRefused(
            "one-step optimizer probe exceeded the dedicated VRAM budget; full training is unsafe")
    return report


def run_training(base_dir: str | Path, corpus_path: str | Path | None,
                 approval_path: str | Path | None, out_root: str | Path, *,
                 resource_check: Callable[[Path], Any] | None = None,
                 train_fn: Callable[..., str] | None = None,
                 vram_probe_fn: Callable[..., dict[str, Any]] | None = None,
                 tokenizer: Any | None = None,
                 text_cpu_offload: bool = False) -> dict[str, Any]:
    """Train from exact base only; leave the result untrusted and unloaded."""
    from tools.adaptive_learning_train import _offline_resources

    base = _active_base(base_dir)
    rows, manifest = prepare(base, corpus_path, approval_path, tokenizer=tokenizer,
                             text_cpu_offload=text_cpu_offload)
    (resource_check or _offline_resources)(ROOT)
    # Check again after any asynchronous resource check and before touching GPU.
    _inputs_unchanged(manifest, corpus_path, approval_path)
    if adapter_train.base_integrity_hash(str(base)) != manifest["base_sha256"]:
        raise PreparationRefused("active base changed after preparation")
    vram_probe = (vram_probe_fn or _subprocess_probe)(base, corpus_path,
                                                      approval_path, manifest)
    if (not isinstance(vram_probe, dict) or vram_probe.get("probe_passed") is not True
            or vram_probe.get("training_fingerprint") != manifest["training_fingerprint"]
            or vram_probe.get("memory_strategy") != manifest["memory_strategy"]
            or vram_probe.get("base_sha256") != manifest["base_sha256"]):
        raise PreparationRefused("full training requires a matching one-step VRAM probe")
    if not assess_vram_probe(vram_probe)["dedicated_vram_budget_fit"]:
        raise PreparationRefused(
            "one-step optimizer probe exceeded the dedicated VRAM budget; full training is unsafe")
    manifest["vram_probe"] = vram_probe
    _inputs_unchanged(manifest, corpus_path, approval_path)
    out = Path(out_root).resolve() / f"three_axis_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    out.mkdir(parents=True, exist_ok=False)
    (out / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                     encoding="utf-8")
    old_flag = os.environ.get("ASTRA_ADAPTER_TRAINING")
    os.environ["ASTRA_ADAPTER_TRAINING"] = "1"
    try:
        extra = {"text_cpu_offload": True} if text_cpu_offload else {}
        (train_fn or train_native_adapter)(str(base), rows, str(out), training_hp(), **extra)
        _inputs_unchanged(manifest, corpus_path, approval_path)
        if _training_fingerprint(rows) != manifest["training_fingerprint"]:
            raise PreparationRefused("training examples changed during fitting")
        if adapter_train.base_integrity_hash(str(base)) != manifest["base_sha256"]:
            raise adapter_train.BaseIntegrityError("active base changed during training")
        if not (out / "adapter_model.safetensors").is_file():
            raise PreparationRefused("trainer did not export adapter weights")
        manifest["candidate_weight_sha256"] = _sha_file(out / "adapter_model.safetensors")
        manifest["candidate_config_sha256"] = _sha_file(out / "adapter_config.json")
        manifest_path = out / MANIFEST_NAME
        temp_manifest = out / f".{MANIFEST_NAME}.tmp"
        temp_manifest.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                 encoding="utf-8")
        os.replace(temp_manifest, manifest_path)
        return {"trained": True, "evaluated": False, "pending": False,
                "adapter_loaded": False, "adapter": str(out),
                "manifest": str(out / MANIFEST_NAME),
                "next_step": "score base versus candidate on all three axes and review voice"}
    finally:
        if old_flag is None:
            os.environ.pop("ASTRA_ADAPTER_TRAINING", None)
        else:
            os.environ["ASTRA_ADAPTER_TRAINING"] = old_flag


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=str(ACTIVE_BASE))
    parser.add_argument("--persona-corpus")
    parser.add_argument("--persona-approval")
    parser.add_argument("--out-root", default=str(ROOT / "adapters"))
    parser.add_argument("--probe-report", help="JSON result file for an isolated VRAM probe")
    parser.add_argument("--text-cpu-offload", action="store_true",
                        help="experimental v2: frozen embedding/head and unused vision on CPU; needs a new probe")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--train", action="store_true",
                      help="train offline after a matching disposable VRAM probe")
    mode.add_argument("--probe-vram", action="store_true",
                      help="one optimizer step on the longest row, no adapter export")
    args = parser.parse_args(argv)
    try:
        if args.probe_vram:
            result = probe_vram(args.base, corpus_path=args.persona_corpus,
                                approval_path=args.persona_approval,
                                text_cpu_offload=args.text_cpu_offload)
        elif args.train:
            result = run_training(args.base, args.persona_corpus,
                                  args.persona_approval, args.out_root,
                                  text_cpu_offload=args.text_cpu_offload)
        else:
            _, result = prepare(args.base, args.persona_corpus, args.persona_approval,
                                text_cpu_offload=args.text_cpu_offload)
        if args.probe_report:
            Path(args.probe_report).write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n",
                                               encoding="utf-8")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (PreparationRefused, adapter_train.BaseIntegrityError) as exc:
        failure = {"trained": False, "probe_passed": False, "reason": str(exc)}
        if args.probe_report:
            Path(args.probe_report).write_text(json.dumps(failure, indent=2) + "\n",
                                               encoding="utf-8")
        print(json.dumps(failure, indent=2))
        return 2
    except Exception as exc:
        # A one-step CUDA OOM is a feasibility result, not an exported model.
        # Keep the full training path's unexpected exceptions visible.
        if not args.probe_vram:
            raise
        failure = {"trained": False, "probe_passed": False,
                   "error_type": type(exc).__name__, "reason": str(exc)[-1200:]}
        if args.probe_report:
            Path(args.probe_report).write_text(json.dumps(failure, indent=2) + "\n",
                                               encoding="utf-8")
        print(json.dumps(failure, indent=2))
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
