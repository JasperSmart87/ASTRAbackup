"""Offline continuation of a saved adaptive LoRA on a targeted curriculum.

This module never overwrites its parent adapter, records trust, or loads an
adapter into Astra. A newly exported checkpoint is an *unevaluated* candidate.
The app must be stopped before the 8 GB GPU is used.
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
from tools import adapter_train, adaptive_learning_train


REPO = Path(__file__).resolve().parent.parent
DEFAULT_BASE = REPO / "models" / "ministral-3-8b-bf16"
DEFAULT_PARENT = REPO / "adapters" / "adaptive_20260927_215055_ccf465"
SOURCE_FILES = ("adapter_model.safetensors", "adapter_config.json",
                adaptive_learning_train.MANIFEST_NAME,
                adaptive_learning_train.REPORT_NAME)
OPTIONAL_SOURCE_FILES = ("chat_template.jinja", "tokenizer_config.json",
                         "tokenizer.json")
BASE_TOKENIZER_FILES = ("chat_template.jinja", "tokenizer_config.json",
                        "tokenizer.json", "tekken.json",
                        "special_tokens_map.json", "processor_config.json")
MANIFEST_NAME = "continuation_manifest.json"
MAX_LEN = 1024
LR = 5e-5


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _json(path: Path) -> dict:
    with path.open(encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise adapter_train.TrainingUnavailable(f"invalid object in {path.name}")
    return value


def _source_hashes(parent: Path) -> dict[str, str]:
    missing = [name for name in SOURCE_FILES if not (parent / name).is_file()]
    if missing:
        raise adapter_train.TrainingUnavailable(
            f"source adapter files missing: {', '.join(missing)}")
    names = SOURCE_FILES + tuple(name for name in OPTIONAL_SOURCE_FILES
                                 if (parent / name).is_file())
    return {name: _hash_file(parent / name) for name in names}


def _base_tokenizer_hashes(base: Path) -> dict[str, str]:
    required = BASE_TOKENIZER_FILES[:3]
    missing = [name for name in required if not (base / name).is_file()]
    if missing:
        raise adapter_train.TrainingUnavailable(
            f"8B tokenizer/template files missing: {', '.join(missing)}")
    return {name: _hash_file(base / name) for name in BASE_TOKENIZER_FILES
            if (base / name).is_file()}


def _source_identity(base: Path, parent: Path) -> dict[str, Any]:
    """Bind the evaluated source weights and manifest to this exact base."""
    base, parent = base.resolve(), parent.resolve()
    if not base.is_dir() or not parent.is_dir():
        raise adapter_train.TrainingUnavailable("base or source adapter directory missing")
    base_hash = adapter_train.base_integrity_hash(str(base))
    if not base_hash:
        raise adapter_train.BaseIntegrityError("base integrity hash unavailable")
    hashes = _source_hashes(parent)
    tokenizer_hashes = _base_tokenizer_hashes(base)
    config = _json(parent / "adapter_config.json")
    manifest = _json(parent / adaptive_learning_train.MANIFEST_NAME)
    report = _json(parent / adaptive_learning_train.REPORT_NAME)
    compatible, reason = adapter_matches_base(str(parent), str(base))
    if not compatible:
        raise adapter_train.BaseIntegrityError(reason)
    if Path(str(config.get("base_model_name_or_path") or "")).resolve() != base:
        raise adapter_train.BaseIntegrityError("source adapter config names another base")
    if (manifest.get("category") != "adaptive_learning" or
            Path(str(manifest.get("base_path") or "")).resolve() != base or
            manifest.get("base_hash") != base_hash):
        raise adapter_train.BaseIntegrityError("source manifest does not match the exact base")
    if (report.get("base_hash") != base_hash or
            report.get("manifest") != manifest or
            report.get("candidate_weight_hash") != hashes["adapter_model.safetensors"]):
        raise adapter_train.TrainingUnavailable(
            "source weights or manifest differ from their evaluated checkpoint")
    if config.get("peft_type") != "LORA" or config.get("task_type") != "CAUSAL_LM":
        raise adapter_train.TrainingUnavailable("source is not the expected causal LoRA")
    # The source may have failed its gate. That is precisely why one might try
    # a targeted repair; its failed verdict is carried into the lineage record.
    digest = hashlib.sha256()
    for name, value in sorted(hashes.items()):
        digest.update(name.encode("utf-8"))
        digest.update(bytes.fromhex(value))
    return {"base_path": str(base), "base_hash": base_hash,
            "chat_template_hash": tokenizer_hashes["chat_template.jinja"],
            "base_tokenizer_files": tokenizer_hashes,
            "parent_path": str(parent), "parent_hash": digest.hexdigest(),
            "parent_files": hashes,
            "parent_passed_gate": bool((report.get("verdict") or {}).get("passed"))}


def training_pairs() -> list[dict[str, Any]]:
    """Use only the oracle-checked targeted curriculum, never its holdout."""
    from tools import activity_tool_transfer
    activity_tool_transfer.validate_splits()
    pairs = list(activity_tool_transfer.training_pairs())
    return pairs


def _validate_pairs(pairs: list[dict[str, Any]]) -> None:
    if not pairs:
        raise adapter_train.TrainingUnavailable("targeted continuation curriculum is empty")
    ids = []
    for pair in pairs:
        if not isinstance(pair, dict):
            raise adapter_train.TrainingUnavailable("training pair is not an object")
        kind = pair.get("kind")
        if kind != "activity_tool":
            raise adapter_train.TrainingUnavailable(f"unexpected training pair kind {kind!r}")
        if not pair.get("case_id") or not pair.get("completion"):
            raise adapter_train.TrainingUnavailable("training pair lacks case ID or answer")
        if pair.get("case") is None:
            raise adapter_train.TrainingUnavailable("native tool pair lacks case")
        ids.append(str(pair["case_id"]))
    if len(ids) != len(set(ids)):
        raise adapter_train.TrainingUnavailable("duplicate targeted training case IDs")


def _pair_fingerprint(pairs: list[dict[str, Any]]) -> str:
    from tools import activity_tool_transfer
    rows = []
    for pair in pairs:
        row = {key: pair.get(key) for key in ("kind", "case_id", "prompt", "completion")}
        case = pair["case"]
        row["messages"] = case.messages()
        row["schemas"] = activity_tool_transfer.schemas_for(case)
        rows.append(row)
    return hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def pair_fit(base: Path, pairs: list[dict[str, Any]]) -> dict[str, Any]:
    """Refuse truncation or a prefix/answer tokenization mismatch."""
    from tools import activity_tool_transfer
    tok = adapter_train._load_tok(str(base))
    largest = 0
    failures = []
    for pair in pairs:
        prefix, full = activity_tool_transfer.render_training_pair(pair["case"], tok)
        full_ids = tok(full, add_special_tokens=False).input_ids
        prefix_ids = tok(prefix, add_special_tokens=False).input_ids
        largest = max(largest, len(full_ids))
        if (len(full_ids) > MAX_LEN or len(prefix_ids) >= len(full_ids) or
                full_ids[:len(prefix_ids)] != prefix_ids):
            failures.append(pair["case_id"])
    return {"fits": bool(pairs) and not failures, "n_pairs": len(pairs),
            "max_tokens": largest, "max_len": MAX_LEN, "failures": failures[:20]}


def _hp(parent: Path) -> adapter_train.LoRAConfig:
    """Describe the existing LoRA shape exactly; only optimization can change."""
    config = _json(parent / "adapter_config.json")
    try:
        r = int(config["r"])
        alpha = int(config["lora_alpha"])
        dropout = float(config["lora_dropout"])
        target_modules = tuple(sorted(config["target_modules"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise adapter_train.TrainingUnavailable(
            "source LoRA shape is missing or invalid") from exc
    if r < 1 or alpha < 1 or not 0 <= dropout < 1 or not target_modules:
        raise adapter_train.TrainingUnavailable("source LoRA shape is invalid")
    hp = adapter_train.LoRAConfig(r=r, alpha=alpha, dropout=dropout,
                                  target_modules=target_modules)
    hp.batch_size = 1
    hp.max_len = MAX_LEN
    hp.epochs = 1
    hp.lr = LR
    return hp


def _assert_language_weights(parent: Path) -> None:
    """Inspect keys without loading the full 178 MB checkpoint into memory."""
    try:
        from safetensors import safe_open
        with safe_open(str(parent / "adapter_model.safetensors"),
                       framework="pt", device="cpu") as stream:
            keys = list(stream.keys())
    except Exception as exc:
        raise adapter_train.TrainingUnavailable(
            f"source adapter weights unreadable: {type(exc).__name__}: {exc}") from exc
    if not keys or any((".language_model." not in key and ".text_model." not in key)
                       or ".lora_" not in key for key in keys):
        raise adapter_train.TrainingUnavailable(
            "source LoRA contains non-language or unexpected tensors")


def _load_trainable_parent(base: Path, parent: Path):
    """Load the exact source LoRA over a 4-bit frozen base, scoped to text."""
    try:
        import torch
        from transformers import BitsAndBytesConfig
        from peft import (LoraConfig, PeftModel, get_peft_model_state_dict,
                          prepare_model_for_kbit_training)
        from safetensors import safe_open
    except Exception as exc:
        raise adapter_train.TrainingUnavailable(
            f"continuation needs torch, transformers, peft, safetensors: {exc}") from exc
    if not torch.cuda.is_available():
        raise adapter_train.TrainingUnavailable("continuation requires CUDA")
    if adapter_train._declared_quantization(str(base)):
        raise adapter_train.TrainingUnavailable("this continuation requires an unquantized base")
    _assert_language_weights(parent)
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                               bnb_4bit_compute_dtype=torch.bfloat16,
                               bnb_4bit_use_double_quant=True)
    model, is_multimodal = adapter_train._load_base_model(
        str(base), quantization_config=quant, device_map={"": 0})
    if not is_multimodal:
        raise adapter_train.TrainingUnavailable("expected the 8B multimodal base")
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    source_config = LoraConfig.from_pretrained(str(parent))
    config = adapter_train._scope_lora(source_config, model, is_multimodal)
    if config is source_config or not config.target_modules:
        raise adapter_train.TrainingUnavailable("no language-tower LoRA targets found")
    if any(".language_model." not in name and ".text_model." not in name
           for name in config.target_modules):
        raise adapter_train.TrainingUnavailable("LoRA target escaped the language tower")
    config.inference_mode = False
    model = PeftModel.from_pretrained(
        model, str(parent), is_trainable=True, config=config)
    trainable = [name for name, param in model.named_parameters() if param.requires_grad]
    if not trainable or any("lora_" not in name or
                            (".language_model." not in name and ".text_model." not in name)
                            for name in trainable):
        raise adapter_train.TrainingUnavailable(
            "trainable parameters include non-language or base weights")
    # PEFT can warn and continue when a LoRA key does not match. Fail closed by
    # comparing the actual loaded tensors to the source checkpoint exactly.
    loaded = get_peft_model_state_dict(model)
    with safe_open(str(parent / "adapter_model.safetensors"),
                   framework="pt", device="cpu") as stream:
        keys = set(stream.keys())
        if keys != set(loaded):
            raise adapter_train.TrainingUnavailable("loaded adapter keys differ from source")
        for key in keys:
            if not torch.equal(stream.get_tensor(key), loaded[key].detach().cpu()):
                raise adapter_train.TrainingUnavailable(
                    f"loaded adapter weight differs from source: {key}")
    return model


def _train(base: Path, parent: Path, pairs: list[dict[str, Any]],
           out: Path, hp: adapter_train.LoRAConfig) -> None:
    try:
        import torch
        from transformers import TrainingArguments, Trainer
    except Exception as exc:
        raise adapter_train.TrainingUnavailable(f"trainer unavailable: {exc}") from exc
    tok = adapter_train._load_tok(str(base))
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    # Batch 1 deliberately uses variable lengths rather than 1024 pad tokens.
    ds = [_encode_transfer_pair(pair, tok, hp.max_len) for pair in pairs]
    if any(int((row["labels"] != -100).sum()) < 1 for row in ds):
        raise adapter_train.TrainingUnavailable("a training answer is fully masked")
    model = _load_trainable_parent(base, parent)
    args = TrainingArguments(output_dir=str(out), num_train_epochs=1,
                             per_device_train_batch_size=1, learning_rate=hp.lr,
                             logging_steps=1, save_strategy="no", report_to=[],
                             bf16=True, gradient_checkpointing=True,
                             optim="paged_adamw_8bit", dataloader_pin_memory=False,
                             dataloader_num_workers=0)
    Trainer(model=model, args=args, train_dataset=ds).train()
    adapter_train._save_adapter_weights(model, str(out))
    _assert_language_weights(out)
    tok.save_pretrained(str(out))
    config_path = out / "adapter_config.json"
    config = _json(config_path)
    config["base_model_name_or_path"] = str(base.resolve())
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    del model
    adapter_train._release_vram()


def _encode_transfer_pair(pair: dict[str, Any], tokenizer: Any,
                          max_len: int) -> dict[str, Any]:
    """Mask prompt tokens; preserve all native tool delimiters and the answer."""
    from tools import activity_tool_transfer
    prefix, full = activity_tool_transfer.render_training_pair(pair["case"], tokenizer)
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
            f"transfer pair {pair['case_id']} truncated or has no answer")
    if item["input_ids"][:prompt_count].tolist() != prompt_ids.tolist():
        raise adapter_train.TrainingUnavailable(
            f"transfer pair {pair['case_id']} tokenization misaligned")
    labels = item["input_ids"].clone()
    labels[:prompt_count] = -100
    labels[item["attention_mask"] == 0] = -100
    item["labels"] = labels
    return item


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    fd, temporary = tempfile.mkstemp(prefix=".continuation-", suffix=".json",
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
    """Train new weights and leave them unevaluated and untrusted."""
    base, parent, root = (Path(base_dir).resolve(), Path(parent_dir).resolve(),
                          Path(out_root).resolve())
    if (root == parent or parent in root.parents or
            root == base or base in root.parents or parent == base):
        raise adapter_train.TrainingUnavailable("output root overlaps source or base")
    identity = _source_identity(base, parent)
    pairs = training_pairs() if pairs is None else list(pairs)
    _validate_pairs(pairs)
    hp = _hp(parent)
    fit = (pair_fit_fn or pair_fit)(base, pairs)
    if not fit.get("fits"):
        raise adapter_train.TrainingUnavailable(f"training pairs do not fit: {fit}")
    (resource_check_fn or adaptive_learning_train._offline_resources)(REPO)
    root.mkdir(parents=True, exist_ok=True)
    candidate = root / f"adaptive_continue_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    working = root / f".{candidate.name}.work"
    if candidate.exists() or working.exists():
        raise FileExistsError("candidate output already exists")
    working.mkdir()
    try:
        (train_fn or _train)(base, parent, pairs, working, hp)
        if not (working / "adapter_model.safetensors").is_file():
            raise adapter_train.TrainingUnavailable("continued trainer did not export weights")
        if adapter_train.base_integrity_hash(str(base)) != identity["base_hash"]:
            raise adapter_train.BaseIntegrityError("base changed during continuation")
        if _base_tokenizer_hashes(base) != identity["base_tokenizer_files"]:
            raise adapter_train.BaseIntegrityError(
                "base tokenizer or chat template changed during continuation")
        if _source_hashes(parent) != identity["parent_files"]:
            raise adapter_train.TrainingUnavailable("source adapter changed during continuation")
        new_config = _json(working / "adapter_config.json")
        if Path(str(new_config.get("base_model_name_or_path") or "")).resolve() != base:
            raise adapter_train.BaseIntegrityError("new adapter config names another base")
        manifest = {"version": 1, "category": "adaptive_continuation",
                    "status": "unevaluated", **identity,
                    "curriculum_fingerprint": _pair_fingerprint(pairs),
                    "n_training_pairs": len(pairs), "hp": asdict(hp),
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
    parser = argparse.ArgumentParser(description="Offline LoRA continuation; no live promotion")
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
            raise adapter_train.TrainingUnavailable("training pairs do not fit 1024 tokens")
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
