"""Offline, unevaluated history-to-current repair continuation.

This stage continues the exact evaluated stage-two LoRA with fictional
fresh-revision examples and replay. It never changes the adapter ledger or
the running model.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
import uuid
from typing import Any, Callable

from adapter_ledger_io import adapter_matches_base
from tools import adapter_train, adapter_continue_train, adapter_stage2_train, adaptive_learning_train


REPO = Path(__file__).resolve().parent.parent
DEFAULT_BASE = adapter_continue_train.DEFAULT_BASE
DEFAULT_PARENT = REPO / "adapters" / "adaptive_stage2_20260928_020935_73353f"
MANIFEST_NAME = "stage3_manifest.json"
SOURCE_FILES = ("adapter_model.safetensors", "adapter_config.json",
                adapter_stage2_train.MANIFEST_NAME,
                "stage2_evaluation.json")
OPTIONAL_SOURCE_FILES = adapter_continue_train.OPTIONAL_SOURCE_FILES
MAX_LEN = 850
LR = 1e-5
MAX_NATIVE_TOKENS = 850
AMBIGUITY_REPLAY_IDS = (
    "ambiguity-train-1-generic", "ambiguity-train-2-spoken",
    "ambiguity-train-3-listed", "ambiguity-train-4-selected",
    "ambiguity-train-5-selected", "ambiguity-train-6-receipt",
)
STAGE1_REPLAY_IDS = (
    "transfer-train-0-receipt-append", "transfer-train-1-receipt-pause",
    "transfer-train-2-receipt-review", "transfer-train-0-restore-ready",
    "transfer-train-1-history-needs-current", "transfer-train-2-receipt-append",
)


def _hash_file(path: Path) -> str:
    return adapter_continue_train._hash_file(path)


def _json(path: Path) -> dict:
    return adapter_continue_train._json(path)


def _source_hashes(parent: Path) -> dict[str, str]:
    missing = [name for name in SOURCE_FILES if not (parent / name).is_file()]
    if missing:
        raise adapter_train.TrainingUnavailable(
            f"stage-two source files missing: {', '.join(missing)}")
    names = SOURCE_FILES + tuple(name for name in OPTIONAL_SOURCE_FILES
                                 if (parent / name).is_file())
    return {name: _hash_file(parent / name) for name in names}


def _source_identity(base: Path, parent: Path) -> dict[str, Any]:
    """Bind stage-two weights and finalized report to their exact lineage."""
    base, parent = base.resolve(), parent.resolve()
    if not base.is_dir() or not parent.is_dir():
        raise adapter_train.TrainingUnavailable("base or stage-two adapter directory missing")
    base_hash = adapter_train.base_integrity_hash(str(base))
    if not base_hash:
        raise adapter_train.BaseIntegrityError("base integrity hash unavailable")
    tokenizer_hashes = adapter_continue_train._base_tokenizer_hashes(base)
    hashes = _source_hashes(parent)
    config = _json(parent / "adapter_config.json")
    manifest = _json(parent / adapter_stage2_train.MANIFEST_NAME)
    report = _json(parent / "stage2_evaluation.json")
    compatible, reason = adapter_matches_base(str(parent), str(base))
    if not compatible:
        raise adapter_train.BaseIntegrityError(reason)
    if Path(str(config.get("base_model_name_or_path") or "")).resolve() != base:
        raise adapter_train.BaseIntegrityError("stage-two config names another base")
    if config.get("peft_type") != "LORA" or config.get("task_type") != "CAUSAL_LM":
        raise adapter_train.TrainingUnavailable("stage-two is not a causal LoRA")
    if (manifest.get("version") != 1 or
            manifest.get("category") != "adaptive_stage2" or
            manifest.get("status") != "unevaluated" or
            Path(str(manifest.get("base_path") or "")).resolve() != base or
            manifest.get("base_hash") != base_hash or
            manifest.get("base_tokenizer_files") != tokenizer_hashes or
            manifest.get("chat_template_hash") != tokenizer_hashes["chat_template.jinja"]):
        raise adapter_train.BaseIntegrityError(
            "stage-two manifest differs from exact base or tokenizer")
    if manifest.get("new_weight_hash") != hashes["adapter_model.safetensors"]:
        raise adapter_train.BaseIntegrityError("stage-two weights differ from manifest")
    grandparent = Path(str(manifest.get("parent_path") or "")).resolve()
    if not grandparent.is_dir():
        raise adapter_train.TrainingUnavailable("stage-two source parent directory missing")
    lineage = adapter_stage2_train._source_identity(base, grandparent)
    for key in lineage:
        if manifest.get(key) != lineage[key]:
            raise adapter_train.BaseIntegrityError(f"stage-two lineage {key} differs")
    verdict = report.get("verdict")
    score_fields = {"logic", "activity", "transfer", "ambiguity", "behavior",
                    "native", "roundtrip"}
    if (report.get("version") != 1 or
            report.get("identity") != {"manifest": manifest, "lineage": lineage} or
            not isinstance(verdict, dict) or verdict.get("passed") is not False or
            not isinstance(verdict.get("reasons"), list) or
            not isinstance(report.get("evaluation_fingerprint"), str) or
            report.get("evaluation_fingerprint") != verdict.get("evaluation_fingerprint") or
            not isinstance(report.get("finalized_from_complete_checkpoint_at"), (int, float)) or
            any(not isinstance(report.get(label), dict) or
                    not score_fields <= set(report[label])
                for label in ("base", "parent", "candidate"))):
        raise adapter_train.TrainingUnavailable(
            "stage-two evaluation report is incomplete or has different lineage")
    digest = hashlib.sha256()
    for name, value in sorted(hashes.items()):
        digest.update(name.encode("utf-8"))
        digest.update(bytes.fromhex(value))
    return {"base_path": str(base), "base_hash": base_hash,
            "chat_template_hash": tokenizer_hashes["chat_template.jinja"],
            "base_tokenizer_files": tokenizer_hashes,
            "parent_path": str(parent), "parent_hash": digest.hexdigest(),
            "parent_files": hashes, "stage2_verdict_passed": verdict["passed"],
            "stage2_evaluation_fingerprint": report["evaluation_fingerprint"],
            "grandparent_path": str(grandparent),
            "grandparent_hash": lineage["parent_hash"]}


def training_pairs() -> list[dict[str, Any]]:
    from tools import (activity_current_revision_repair,
                       activity_ambiguity_repair, activity_tool_transfer)
    activity_current_revision_repair.validate_splits()
    activity_ambiguity_repair.validate_splits()
    activity_tool_transfer.validate_splits()
    current = [{**pair, "source": "current_revision_repair"}
               for pair in activity_current_revision_repair.training_pairs()]
    ambiguity = {pair["case_id"]: pair
                 for pair in activity_ambiguity_repair.training_pairs()}
    if not set(AMBIGUITY_REPLAY_IDS) <= set(ambiguity):
        raise adapter_train.TrainingUnavailable("ambiguity replay cases missing")
    ambiguity_replay = [{**ambiguity[case_id], "source": "ambiguity_replay"}
                        for case_id in AMBIGUITY_REPLAY_IDS]
    available = {pair["case_id"]: pair for pair in activity_tool_transfer.training_pairs()}
    if not set(STAGE1_REPLAY_IDS) <= set(available):
        raise adapter_train.TrainingUnavailable("stage-one replay cases missing")
    replay = [{**available[case_id], "source": "stage1_replay"}
              for case_id in STAGE1_REPLAY_IDS]
    return current + ambiguity_replay + replay


def _validate_pairs(pairs: list[dict[str, Any]]) -> None:
    if not pairs:
        raise adapter_train.TrainingUnavailable("current-revision curriculum is empty")
    seen: set[str] = set()
    for pair in pairs:
        if not isinstance(pair, dict) or pair.get("kind") != "activity_tool":
            raise adapter_train.TrainingUnavailable("expected native activity-tool pair")
        case_id = pair.get("case_id")
        if (not isinstance(case_id, str) or not case_id or
                not pair.get("completion") or pair.get("case") is None):
            raise adapter_train.TrainingUnavailable("repair pair lacks case ID or answer")
        if pair.get("source", "current_revision_repair") not in (
                "current_revision_repair", "ambiguity_replay", "stage1_replay"):
            raise adapter_train.TrainingUnavailable("unknown stage-three pair source")
        if case_id in seen:
            raise adapter_train.TrainingUnavailable("duplicate ambiguity-repair case ID")
        seen.add(case_id)


def _pair_fingerprint(pairs: list[dict[str, Any]]) -> str:
    rows = []
    for pair in pairs:
        case = pair["case"]
        rows.append({"kind": pair["kind"], "case_id": pair["case_id"],
                     "source": pair.get("source", "current_revision_repair"),
                     "prompt": pair.get("prompt"), "completion": pair["completion"],
                     "messages": case.messages(),
                     "schemas": _schemas_for(pair)})
    return hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def pair_fit(base: Path, pairs: list[dict[str, Any]]) -> dict[str, Any]:
    tok = adapter_train._load_tok(str(base))
    largest = 0
    failures = []
    for pair in pairs:
        prefix, full = _render_pair(pair, tok)
        full_ids = tok(full, add_special_tokens=False).input_ids
        prefix_ids = tok(prefix, add_special_tokens=False).input_ids
        largest = max(largest, len(full_ids))
        if (len(full_ids) > MAX_NATIVE_TOKENS or len(prefix_ids) >= len(full_ids) or
                full_ids[:len(prefix_ids)] != prefix_ids):
            failures.append(pair["case_id"])
    return {"fits": bool(pairs) and not failures, "n_pairs": len(pairs),
            "max_tokens": largest, "max_len": MAX_LEN,
            "max_native_tokens": MAX_NATIVE_TOKENS, "failures": failures[:20]}


def _hp(parent: Path) -> adapter_train.LoRAConfig:
    hp = adapter_stage2_train._hp(parent)
    hp.lr = LR
    hp.max_len = MAX_LEN
    return hp


def _schemas_for(pair: dict[str, Any]) -> list[dict[str, Any]]:
    if pair.get("source") == "stage1_replay":
        from tools import activity_tool_transfer
        return activity_tool_transfer.schemas_for(pair["case"])
    if pair.get("source") == "ambiguity_replay":
        from tools import activity_ambiguity_repair
        return activity_ambiguity_repair.training_schemas_for(pair["case"])
    from tools import activity_current_revision_repair
    return activity_current_revision_repair.schemas_for(pair["case"])


def _render_pair(pair: dict[str, Any], tokenizer: Any) -> tuple[str, str]:
    if pair.get("source") == "stage1_replay":
        from tools import activity_tool_transfer
        return activity_tool_transfer.render_training_pair(pair["case"], tokenizer)
    if pair.get("source") == "ambiguity_replay":
        from tools import activity_ambiguity_repair
        return activity_ambiguity_repair.render_training_pair(pair["case"], tokenizer)
    from tools import activity_current_revision_repair
    return activity_current_revision_repair.render_training_pair(pair["case"], tokenizer)


def _encode_pair(pair: dict[str, Any], tokenizer: Any, max_len: int) -> dict[str, Any]:
    """Mask the entire native prompt and retain every answer token."""
    prefix, full = _render_pair(pair, tokenizer)
    kwargs = {"add_special_tokens": False, "truncation": False,
              "return_tensors": "pt"}
    encoded = tokenizer(full, **kwargs)
    prompt = tokenizer(prefix, **kwargs)
    item = {key: value.squeeze(0) for key, value in encoded.items()}
    prompt_ids = prompt["input_ids"].squeeze(0)
    full_count = int(item["input_ids"].numel())
    prompt_count = int(prompt_ids.numel())
    if full_count > max_len or prompt_count >= full_count:
        raise adapter_train.TrainingUnavailable(
            f"repair pair {pair['case_id']} truncated or has no answer")
    if item["input_ids"][:prompt_count].tolist() != prompt_ids.tolist():
        raise adapter_train.TrainingUnavailable(
            f"repair pair {pair['case_id']} tokenization misaligned")
    labels = item["input_ids"].clone()
    labels[:prompt_count] = -100
    labels[item["attention_mask"] == 0] = -100
    item["labels"] = labels
    return item


def _training_arguments(out: Path, hp: adapter_train.LoRAConfig):
    from transformers import TrainingArguments

    return TrainingArguments(
        output_dir=str(out), num_train_epochs=1,
        per_device_train_batch_size=1, learning_rate=hp.lr,
        logging_steps=1, save_strategy="no", report_to=[],
        bf16=True, gradient_checkpointing=True,
        optim="paged_adamw_8bit", dataloader_pin_memory=False,
        dataloader_num_workers=0, torch_empty_cache_steps=1)


def _train(base: Path, parent: Path, pairs: list[dict[str, Any]],
           out: Path, hp: adapter_train.LoRAConfig) -> None:
    try:
        from transformers import Trainer
    except Exception as exc:
        raise adapter_train.TrainingUnavailable(f"trainer unavailable: {exc}") from exc
    tok = adapter_train._load_tok(str(base))
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    ds = [_encode_pair(pair, tok, min(hp.max_len, MAX_NATIVE_TOKENS))
          for pair in pairs]
    if any(int((row["labels"] != -100).sum()) < 1 for row in ds):
        raise adapter_train.TrainingUnavailable("a repair answer is fully masked")
    # This loader freezes the quantized base, scopes LoRA to the language
    # tower, and checks every loaded tensor against the source checkpoint.
    model = adapter_continue_train._load_trainable_parent(base, parent)
    args = _training_arguments(out, hp)
    Trainer(model=model, args=args, train_dataset=ds).train()
    adapter_train._save_adapter_weights(model, str(out))
    adapter_continue_train._assert_language_weights(out)
    tok.save_pretrained(str(out))
    config_path = out / "adapter_config.json"
    config = _json(config_path)
    config["base_model_name_or_path"] = str(base.resolve())
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    del model
    adapter_train._release_vram()


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    fd, temporary = tempfile.mkstemp(prefix=".stage3-", suffix=".json",
                                      dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def run_continuation(base_dir: str, parent_dir: str, out_root: str,
                     *, pairs: list[dict[str, Any]] | None = None,
                     train_fn: Callable | None = None,
                     resource_check_fn: Callable | None = None,
                     pair_fit_fn: Callable | None = None) -> dict[str, Any]:
    """Train into a new unevaluated directory; never mark pending or trusted."""
    base, parent, root = (Path(base_dir).resolve(), Path(parent_dir).resolve(),
                          Path(out_root).resolve())
    if (root == parent or parent in root.parents or
            root == base or base in root.parents or parent == base):
        raise adapter_train.TrainingUnavailable("output root overlaps source or base")
    identity = _source_identity(base, parent)
    grandparent = Path(identity["grandparent_path"])
    if root == grandparent or grandparent in root.parents:
        raise adapter_train.TrainingUnavailable("output root overlaps source lineage")
    pairs = training_pairs() if pairs is None else list(pairs)
    _validate_pairs(pairs)
    hp = _hp(parent)
    fit = (pair_fit_fn or pair_fit)(base, pairs)
    if not fit.get("fits"):
        raise adapter_train.TrainingUnavailable(f"repair pairs do not fit: {fit}")
    (resource_check_fn or adaptive_learning_train._offline_resources)(REPO)
    root.mkdir(parents=True, exist_ok=True)
    candidate = root / f"adaptive_stage3_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    working = root / f".{candidate.name}.work"
    if candidate.exists() or working.exists():
        raise FileExistsError("candidate output already exists")
    working.mkdir()
    try:
        (train_fn or _train)(base, parent, pairs, working, hp)
        if not (working / "adapter_model.safetensors").is_file():
            raise adapter_train.TrainingUnavailable("stage-three trainer did not export weights")
        if adapter_train.base_integrity_hash(str(base)) != identity["base_hash"]:
            raise adapter_train.BaseIntegrityError("base changed during stage-three continuation")
        if adapter_continue_train._base_tokenizer_hashes(base) != identity["base_tokenizer_files"]:
            raise adapter_train.BaseIntegrityError("base tokenizer or template changed")
        if _source_identity(base, parent) != identity:
            raise adapter_train.TrainingUnavailable("stage-two source or lineage changed during training")
        new_config = _json(working / "adapter_config.json")
        if Path(str(new_config.get("base_model_name_or_path") or "")).resolve() != base:
            raise adapter_train.BaseIntegrityError("new adapter config names another base")
        old_config = _json(parent / "adapter_config.json")
        for name in ("peft_type", "task_type", "r", "lora_alpha", "lora_dropout"):
            if new_config.get(name) != old_config.get(name):
                raise adapter_train.TrainingUnavailable(f"new LoRA {name} differs from stage two")
        if set(new_config.get("target_modules") or ()) != set(old_config.get("target_modules") or ()):
            raise adapter_train.TrainingUnavailable("new LoRA target modules differ from stage two")
        manifest = {"version": 1, "category": "adaptive_stage3",
                    "status": "unevaluated", **identity,
                    "curriculum_fingerprint": _pair_fingerprint(pairs),
                    "n_training_pairs": len(pairs), "hp": asdict(hp),
                    "n_current_revision_repair_pairs": sum(
                        pair.get("source", "current_revision_repair") == "current_revision_repair"
                        for pair in pairs),
                    "n_ambiguity_replay_pairs": sum(
                        pair.get("source") == "ambiguity_replay"
                        for pair in pairs),
                    "n_stage1_replay_pairs": sum(
                        pair.get("source") == "stage1_replay" for pair in pairs),
                    "new_weight_hash": _hash_file(working / "adapter_model.safetensors"),
                    "created_at": time.time()}
        _write_json_atomic(working / MANIFEST_NAME, manifest)
        os.replace(working, candidate)
        return {"trained": True, "pending": False, "trusted": False,
                "adapter": str(candidate), "manifest": str(candidate / MANIFEST_NAME),
                "parent": str(parent), "n_pairs": len(pairs), "pair_fit": fit,
                "status": "unevaluated; requires held-out evaluation"}
    except BaseException:
        adapter_train._release_vram()
        shutil.rmtree(working, ignore_errors=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline stage-three LoRA repair; no live promotion")
    parser.add_argument("--base", default=str(DEFAULT_BASE))
    parser.add_argument("--parent", default=str(DEFAULT_PARENT))
    parser.add_argument("--out-root", default=str(REPO / "adapters"))
    parser.add_argument("--train", action="store_true", help="run offline GPU training")
    args = parser.parse_args(argv)
    try:
        identity = _source_identity(Path(args.base), Path(args.parent))
        pairs = training_pairs()
        _validate_pairs(pairs)
        fit = pair_fit(Path(args.base), pairs)
        status = {"source": identity, "n_training_pairs": len(pairs),
                  "curriculum_fingerprint": _pair_fingerprint(pairs), "pair_fit": fit}
        if not args.train:
            print(json.dumps(status, indent=2))
            return 0 if fit["fits"] else 2
        if not fit["fits"]:
            raise adapter_train.TrainingUnavailable("repair pairs do not fit 850 native tokens")
        result = run_continuation(args.base, args.parent, args.out_root,
                                  pairs=pairs, pair_fit_fn=lambda *_: fit)
        print(json.dumps({**status, **result}, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"trained": False, "error_type": type(exc).__name__,
                          "reason": str(exc)}, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
