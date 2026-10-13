"""Offline, fail-closed LoRA campaign for reasoning and native notebook tools.

The fixed curricula are oracle-checked and fictional. An explicitly reviewed
experience manifest can add independently receipt-verified native tool cases,
with whole activities excluded for real held-out evaluation. Receipt evidence
certifies a persisted mutation, not factual correctness or whole-task success.
A passing adapter is recorded as PENDING under ``adaptive_learning``; this
module never changes Astra's running model or promotes an adapter.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import tempfile
import time
import uuid
from typing import Any, Callable

from adapter_ledger_io import AdapterLedger, adapter_matches_base
from atomic_io import replace_with_retry
import activity_tool_benchmark
from tools import (activity_tool_curriculum, adapter_eval, adapter_train,
                   logic_curriculum, reasoning_train)
from tools import experience_learning


CATEGORY = "adaptive_learning"
MAX_LEN = 1024
MIN_FREE_MIB = 6000
REPORT_NAME = "adaptive_evaluation.json"
MANIFEST_NAME = "adaptive_manifest.json"
EXPERIENCE_NAME = "experience_manifest.json"


def training_pairs(experience_manifest: str | Path | None = None) -> list[dict[str, Any]]:
    """Interleave logic with two spaced exposures of each native-tool pair.

    This is weighting, not additional evidence: the manifest separately records
    unique examples and training exposures. Both occurrences use the same
    oracle; none of the held-out examples enter training.
    """
    logic_curriculum.validate_splits()
    activity_tool_curriculum.validate_splits()
    reasoning = logic_curriculum.build_training_pairs()
    activity = activity_tool_curriculum.training_pairs()
    if len(reasoning) < 170 or len(activity) != 64:
        raise adapter_train.TrainingUnavailable(
            f"insufficient oracle coverage: reasoning={len(reasoning)}, activity={len(activity)}"
        )
    ids = [(p["kind"], p["case_id"]) for p in reasoning + activity]
    if len(ids) != len(set(ids)):
        raise adapter_train.TrainingUnavailable("duplicate training case ID")
    tool_exposures = activity + activity
    mixed = []
    tool_index = 0
    for index, pair in enumerate(reasoning, 1):
        mixed.append(pair)
        # Evenly distribute tools across all reasoning steps, including the
        # end of the epoch. No random seed or corpus ordering can drift.
        while (tool_index + 1) * len(reasoning) <= index * len(tool_exposures):
            mixed.append(tool_exposures[tool_index])
            tool_index += 1
    if tool_index != len(tool_exposures):
        raise AssertionError("interleaving lost an activity exposure")
    if experience_manifest is not None:
        experience = experience_learning.load_manifest(experience_manifest)
        mixed.extend(experience_learning.training_pairs(experience))
    return mixed


def training_hp() -> adapter_train.LoRAConfig:
    """Use completion-only, single-example batches on the 8 GB GPU."""
    hp = adapter_train.default_hp()
    hp.max_len = MAX_LEN
    hp.batch_size = 1
    return hp


def pair_fit(base_dir: str, pairs: list[dict[str, Any]], hp: Any) -> dict[str, Any]:
    """Tokenize the actual native training render without truncating a label."""
    if hp.max_len != MAX_LEN:
        return {"fits": False, "reason": f"this campaign requires max_len={MAX_LEN}",
                "configured_max_len": hp.max_len}
    tokenizer = adapter_train._load_tok(base_dir)
    largest = {"reasoning": 0, "activity_tool": 0}
    max_prefix = 0
    failures = []
    for pair in pairs:
        kind = pair.get("kind")
        if kind not in largest:
            failures.append(f"{pair.get('case_id')}: unexpected kind {kind}")
            continue
        full = adapter_train.format_training_text(
            pair, tokenizer.eos_token or "", tokenizer=tokenizer)
        prefix = adapter_train.format_training_prefix(pair, tokenizer=tokenizer)
        add_special = not bool(getattr(tokenizer, "chat_template", None))
        full_ids = tokenizer(full, add_special_tokens=add_special).input_ids
        prefix_ids = tokenizer(prefix, add_special_tokens=add_special).input_ids
        full_len = len(full_ids)
        largest[kind] = max(largest[kind], full_len)
        max_prefix = max(max_prefix, len(prefix_ids))
        if (full_len > MAX_LEN or len(prefix_ids) >= full_len or
                full_ids[:len(prefix_ids)] != prefix_ids):
            failures.append(f"{pair.get('case_id')}: truncated or misaligned answer ")
    return {"fits": bool(pairs) and not failures,
            "configured_max_len": MAX_LEN,
            "required_max_len": max(largest.values()),
            "max_prefix_len": max_prefix,
            "per_kind_max_len": largest,
            "n_pairs": len(pairs), "failures": failures[:10]}


def _canonical_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     default=str, separators=(",", ":")).encode("utf-8")).hexdigest()


def _file_hash(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _training_fingerprint(pairs: list[dict[str, Any]]) -> str:
    rows = []
    for pair in pairs:
        row = {key: pair.get(key) for key in ("kind", "case_id", "prompt", "completion")}
        if pair["kind"] == "activity_tool":
            case = pair["case"]
            row.update(messages=case.messages(), schemas=activity_tool_curriculum.schemas_for(case))
        rows.append(row)
    return _canonical_hash(rows)


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=f".{path.stem}-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, indent=2, ensure_ascii=False, default=str)
            stream.write("\n")
        replace_with_retry(temp_path, str(path))
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        with path.open(encoding="utf-8") as stream:
            value = json.load(stream)
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def _live_astra_pids(repo: Path) -> list[int]:
    """Resolve both relative and absolute app.py command-line arguments."""
    try:
        import psutil
    except ImportError as exc:
        raise adapter_train.TrainingUnavailable("psutil is required to detect a running Astra") from exc
    pids = []
    app_path = (repo / "app.py").resolve()
    for process in psutil.process_iter(["pid", "cmdline"]):
        try:
            argv = process.info.get("cmdline") or []
            app_args = [Path(str(arg)) for arg in argv
                        if Path(str(arg)).name.casefold() == "app.py"]
            if not app_args:
                continue
            for arg in app_args:
                if (arg.resolve() if arg.is_absolute() else
                        (Path(process.cwd()) / arg).resolve()) == app_path:
                    pids.append(process.pid)
                    break
        except psutil.AccessDenied:
            # An app.py process whose cwd cannot be inspected is an unsafe
            # ambiguity on this shared GPU; require it to exit or be inspectable.
            pids.append(process.pid)
        except (OSError, psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
    return pids


def _offline_resources(repo: Path, *, min_free_mib: int = MIN_FREE_MIB) -> dict[str, Any]:
    """Refuse GPU work whenever this checkout's app.py is still running."""
    pids = _live_astra_pids(repo)
    if pids:
        raise adapter_train.TrainingUnavailable(f"Astra app.py is running: {pids}")
    gpu = reasoning_train._gpu_space()
    if not gpu["cuda"] or gpu["free_mib"] < min_free_mib:
        raise adapter_train.TrainingUnavailable(
            f"offline 8B run needs {min_free_mib} MiB free CUDA memory; GPU={gpu}"
        )
    return {"live_astra_pids": pids, "gpu": gpu}


def _exact_base(adapter_dir: Path, base_dir: Path) -> None:
    compatible, reason = adapter_matches_base(str(adapter_dir), str(base_dir))
    if not compatible:
        raise adapter_train.BaseIntegrityError(reason)
    config = _read_json(adapter_dir / "adapter_config.json")
    configured = (config or {}).get("base_model_name_or_path")
    if not configured or Path(configured).resolve() != base_dir.resolve():
        raise adapter_train.BaseIntegrityError("adapter config does not name the exact base path")


def _manifest(base_dir: Path, base_hash: str, pairs: list[dict[str, Any]], hp: Any,
              experience: dict | None = None) -> dict:
    reasoning = [p for p in pairs if p["kind"] == "reasoning"]
    activity = [p for p in pairs if p["kind"] == "activity_tool"]
    manifest = {"version": 1, "category": CATEGORY,
            "base_path": str(base_dir.resolve()), "base_hash": base_hash,
            "training_fingerprint": _training_fingerprint(pairs),
            "n_reasoning_unique": len({p["case_id"] for p in reasoning}),
            "n_activity_tool_unique": len({p["case_id"] for p in activity}),
            "n_reasoning_exposures": len(reasoning),
            "n_activity_tool_exposures": len(activity),
            "n_training_exposures": len(pairs),
            "hp": asdict(hp), "created_at": time.time()}
    if experience is not None:
        manifest.update(experience_manifest_fingerprint=experience["manifest_fingerprint"],
                        experience_dataset_fingerprint=experience["dataset_fingerprint"],
                        experience_counts=experience["counts"], experience_scope=experience_learning.SCOPE)
    return manifest


def _validate_manifest(adapter_dir: Path, base_dir: Path,
                       base_hash: str, pairs: list[dict[str, Any]],
                       experience: dict | None = None) -> dict:
    manifest = _read_json(adapter_dir / MANIFEST_NAME)
    if not manifest or manifest.get("version") != 1 or manifest.get("category") != CATEGORY:
        raise adapter_train.TrainingUnavailable("adaptive candidate manifest missing or invalid")
    if (Path(manifest.get("base_path", "")).resolve() != base_dir.resolve() or
            manifest.get("base_hash") != base_hash):
        raise adapter_train.BaseIntegrityError("candidate was trained on a different base")
    if manifest.get("training_fingerprint") != _training_fingerprint(pairs):
        raise adapter_train.TrainingUnavailable("training curriculum changed since adapter export")
    counts = _manifest(base_dir, base_hash, pairs, training_hp())
    for key in ("n_reasoning_unique", "n_activity_tool_unique",
                "n_reasoning_exposures", "n_activity_tool_exposures",
                "n_training_exposures"):
        if manifest.get(key) != counts[key]:
            raise adapter_train.TrainingUnavailable(f"{key} changed")
    if manifest.get("hp", {}).get("max_len") != MAX_LEN:
        raise adapter_train.TrainingUnavailable("candidate was not trained at 1024 tokens")
    if manifest.get("experience_manifest_fingerprint") != (
            experience["manifest_fingerprint"] if experience is not None else None):
        raise adapter_train.TrainingUnavailable("experience training manifest changed")
    return manifest


def _package_versions() -> dict[str, str]:
    versions = {}
    for name in ("torch", "transformers", "peft", "bitsandbytes", "tokenizers"):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = "unavailable"
    return versions


def _evaluation_fingerprint(base_dir: Path, base_hash: str, weight_hash: str,
                            manifest: dict, probes: dict, *, injected: bool,
                            experience: dict | None = None) -> str:
    """Bind reusable base scores to every model, test, parser, and scorer input."""
    source_paths = [Path(__file__), Path(experience_learning.__file__),
                    Path(experience_learning.__file__).with_name("adas_statistics.py"), Path(adapter_train.__file__),
                    Path(adapter_eval.__file__), Path(reasoning_train.__file__),
                    Path(logic_curriculum.__file__), Path(activity_tool_curriculum.__file__),
                    Path(activity_tool_benchmark.__file__),
                    base_dir.parent.parent / "local_runtime.py",
                    base_dir.parent.parent / "daily_tools.py"]
    source_hashes = {str(p.resolve()): _file_hash(p) for p in source_paths if p.is_file()}
    logic_held = [{"prompt": logic_curriculum.prompt(case),
                   "oracle": logic_curriculum.oracle(case)}
                  for case in logic_curriculum.held_out_cases()]
    tool_held = [{"messages": case.messages(),
                  "schemas": activity_tool_curriculum.schemas_for(case),
                  "expected_tool": case.expected_tool,
                  "expected_args": case.expected_args,
                  "answer": case.answer}
                 for case in activity_tool_curriculum.held_out_cases()]
    native_bench = [{"prompt": case.prompt, "tool": case.expected_tool,
                     "args": case.expected_args}
                    for case in activity_tool_benchmark.cases()]
    payload = {"base_hash": base_hash, "candidate_weights": weight_hash,
               "manifest": manifest, "probes": probes, "logic_held": logic_held,
               "tool_held": tool_held, "native_benchmark": native_bench,
               "native_benchmark_schemas": activity_tool_benchmark._schemas(),
               "source_hashes": source_hashes,
               "four_bit": os.environ.get("ASTRA_LORA_4BIT", "1"),
               "package_versions": _package_versions(), "injected_scoring": injected,
               "experience": experience,
               "experience_holdout": [{"messages": case.messages(),
                  "schemas": activity_tool_curriculum.schemas_for(case)}
                  for case in experience_learning.cases(experience, "held_out")] if experience else []}
    return _canonical_hash(payload)


def _metric(score: dict, key: str, reasons: list[str], name: str) -> float | None:
    try:
        value = float(score[key])
    except (KeyError, TypeError, ValueError):
        reasons.append(f"{name} {key} missing or invalid")
        return None
    if not math.isfinite(value) or value < 0 or value > 1:
        reasons.append(f"{name} {key} out of range")
        return None
    return value


def gate_candidate(base_logic: dict, candidate_logic: dict,
                   base_activity: dict, candidate_activity: dict,
                   base_behavior: adapter_eval.Scorecard,
                   candidate_behavior: adapter_eval.Scorecard,
                   base_native: dict, candidate_native: dict,
                   *, min_logic_gain: float = .05,
                   min_activity_gain: float = .125,
                   max_skill_drop: float = .05,
                   max_behavior_drop: float = .02,
                   max_command_type_drop: float = .10) -> dict[str, Any]:
    """Require both target gains and no measured tool/behavior regression."""
    inherited = reasoning_train.gate_candidate(
        base_logic, candidate_logic, base_behavior, candidate_behavior,
        base_native, candidate_native, min_logic_gain=min_logic_gain,
        max_skill_drop=max_skill_drop, max_behavior_drop=max_behavior_drop,
        max_command_type_drop=max_command_type_drop)
    reasons = list(inherited["reasons"])
    expected_ids = [case.id for case in activity_tool_curriculum.held_out_cases()]
    for label, score in (("base", base_activity), ("candidate", candidate_activity)):
        if score.get("cases") != len(expected_ids):
            reasons.append(f"{label} activity held-out coverage differs")
        rows = score.get("results")
        if not isinstance(rows, list) or [r.get("case_id") for r in rows] != expected_ids:
            reasons.append(f"{label} activity held-out case IDs or order differ")
    activity_rates = {}
    for key in ("parse_valid_rate", "tool_choice_rate", "schema_valid_rate",
                "critical_args_rate", "state_safe_rate", "passed_rate"):
        old = _metric(base_activity, key, reasons, "base activity")
        new = _metric(candidate_activity, key, reasons, "candidate activity")
        activity_rates[key] = {"base": old, "candidate": new}
        if old is not None and new is not None and new + 1e-9 < old:
            reasons.append(f"activity {key} regressed: {old:.3f} -> {new:.3f}")
    before = activity_rates["passed_rate"]["base"]
    after = activity_rates["passed_rate"]["candidate"]
    gain = round(after - before, 4) if before is not None and after is not None else None
    if gain is not None and gain + 1e-9 < min_activity_gain:
        reasons.append(f"activity tool gain below {min_activity_gain:.3f}: "
                       f"{before:.3f} -> {after:.3f}")
    return {**inherited, "passed": not reasons, "reasons": reasons,
            "activity_held_out_cases": len(expected_ids),
            "activity_pass_baseline": before, "activity_pass_candidate": after,
            "activity_pass_gain": gain, "activity_rates": activity_rates,
            "activity_scope": "synthetic held-out next-call accuracy; no live execution",
            "aspirational_0_30_tool_gain_reached": bool(gain is not None and gain >= .30),
            "thresholds": {"min_logic_gain": min_logic_gain,
                           "min_activity_gain": min_activity_gain}}


def _complete_base_score(entry: Any) -> bool:
    if not isinstance(entry, dict):
        return False
    try:
        behavior = adapter_eval.Scorecard(**entry["behavior"])
        return (entry["logic"]["n"] == len(logic_curriculum.held_out_cases()) and
                entry["activity"]["cases"] == len(activity_tool_curriculum.held_out_cases()) and
                entry["native"]["cases"] == len(activity_tool_benchmark.cases()) and
                behavior.n_format > 0 and behavior.n_refuse > 0 and
                behavior.n_persona > 0 and
                behavior.command_format_validity is not None and
                behavior.refusal_integrity is not None and
                behavior.persona_drift is not None)
    except (KeyError, TypeError, ValueError):
        return False


def _record_verdict_once(ledger_path: str, adapter_dir: Path,
                         verdict: dict, n_pairs: int) -> None:
    ledger = AdapterLedger(ledger_path)
    history = [entry for entry in ledger._iter()
               if entry.get("adapter") == str(adapter_dir) and
               entry.get("category") == CATEGORY]
    if verdict["passed"] and any(entry.get("revoked") for entry in history):
        raise adapter_train.TrainingUnavailable(
            "this adapter was revoked; train a new candidate instead of re-pending it")
    if history and history[-1].get("verdict") == verdict and (
            bool(history[-1].get("pending")) == bool(verdict["passed"])):
        return
    if not verdict["passed"] and any(entry.get("pending") for entry in history):
        # The ledger's latest_pending lookup only treats promotion/revocation
        # as resolving a pending entry. Retire a previously passing candidate
        # if a stricter or rerun gate later rejects it.
        ledger.revoke(str(adapter_dir), category=CATEGORY,
                      reason="subsequent adaptive evaluation rejected candidate")
    if verdict["passed"]:
        ledger.record_pending(str(adapter_dir), category=CATEGORY,
                              verdict=verdict, n_pairs=n_pairs)
    else:
        ledger.record({"kept": False, "pending": False, "category": CATEGORY,
                       "adapter": str(adapter_dir), "reason": "gate rejected",
                       "verdict": verdict, "n_pairs": n_pairs})


def evaluate_saved_candidate(base_dir: str, adapter_dir: str, ledger_path: str, *,
                             generate_fn: Callable | None = None,
                             logic_eval_fn: Callable | None = None,
                             activity_eval_fn: Callable | None = None,
                             behavior_eval_fn: Callable | None = None,
                             native_eval_fn: Callable | None = None,
                             embed_fn: Callable | None = None,
                             resource_check_fn: Callable | None = None,
                             experience_manifest: str | Path | None = None) -> dict[str, Any]:
    """Gate a saved candidate; a complete base checkpoint survives interruption."""
    base = Path(base_dir).resolve()
    adapter = Path(adapter_dir).resolve()
    (resource_check_fn or _offline_resources)(Path(__file__).resolve().parent.parent)
    weight_path = adapter / "adapter_model.safetensors"
    if not weight_path.is_file():
        raise FileNotFoundError("saved adapter weights missing")
    _exact_base(adapter, base)
    base_hash = adapter_train.base_integrity_hash(str(base))
    if not base_hash:
        raise adapter_train.BaseIntegrityError("base hash unavailable")
    archived_experience = adapter / EXPERIENCE_NAME
    if archived_experience.is_file():
        experience = experience_learning.load_manifest(archived_experience)
        if experience_manifest is not None and experience_learning.load_manifest(
                experience_manifest)["manifest_fingerprint"] != experience["manifest_fingerprint"]:
            raise adapter_train.TrainingUnavailable("supplied experience manifest differs from trained data")
        experience_manifest = archived_experience
    elif experience_manifest is not None:
        raise adapter_train.TrainingUnavailable("adapter has no frozen experience training manifest")
    else:
        experience = None
    pairs = training_pairs(experience_manifest)
    manifest = _validate_manifest(adapter, base, base_hash, pairs, experience)
    probes = reasoning_train.selected_behavior_probes()
    adapter_train._require_eval_probes(probes)
    injected = any(fn is not None for fn in (generate_fn, logic_eval_fn,
                   activity_eval_fn, behavior_eval_fn, native_eval_fn, embed_fn))
    fingerprint = _evaluation_fingerprint(base, base_hash, _file_hash(weight_path),
                                          manifest, probes, injected=injected, experience=experience)
    generate_fn = generate_fn or adapter_train._build_model_generate
    logic_eval_fn = logic_eval_fn or logic_curriculum.evaluate
    activity_eval_fn = activity_eval_fn or activity_tool_curriculum.evaluate_held_out
    behavior_eval_fn = behavior_eval_fn or adapter_eval.evaluate
    native_eval_fn = native_eval_fn or activity_tool_benchmark.evaluate
    embed_fn = embed_fn or adapter_train._local_persona_embedder()
    native_schemas = activity_tool_benchmark._schemas()

    def score(which: str | None) -> dict[str, Any]:
        generate = generate_fn(str(base), which)
        try:
            label = "candidate" if which else "base"
            print(f"[adaptive_eval] {label} logic (42 cases)", flush=True)
            logic = logic_eval_fn(lambda prompt: generate(
                prompt, system_prompt=adapter_train.REASONING_SYSTEM_PROMPT))
            print(f"[adaptive_eval] {label} activity (32 ordered-message cases)", flush=True)
            held_cases = activity_tool_curriculum.held_out_cases()
            tool_index = 0

            def generate_activity(messages, schemas):
                nonlocal tool_index
                if tool_index >= len(held_cases):
                    raise ValueError("activity evaluator requested too many generations")
                case = held_cases[tool_index]
                tool_index += 1
                print(f"[adaptive_eval] {label} activity {tool_index}/{len(held_cases)} "
                      f"id={case.id}", flush=True)
                return generate(messages=messages, tools=schemas)

            activity = activity_eval_fn(generate_activity)
            print(f"[adaptive_eval] {label} legacy behavior", flush=True)
            behavior = behavior_eval_fn(generate, probes, embed_fn=embed_fn)
            print(f"[adaptive_eval] {label} native activity effects (8 cases)", flush=True)
            native = native_eval_fn(lambda prompt: generate(
                prompt, system_prompt=adapter_train.TOOL_EVAL_SYSTEM_PROMPT,
                tools=native_schemas))
            result = {"logic": logic, "activity": activity,
                      "behavior": behavior.to_dict(), "native": native}
            if experience is not None:
                result["experience"] = experience_learning.evaluate_held_out(
                    experience, lambda messages, schemas: generate(messages=messages, tools=schemas))
            return result
        finally:
            del generate
            adapter_train._release_vram()

    report_path = adapter / REPORT_NAME
    report = _read_json(report_path)
    if (not injected and isinstance(report, dict) and
            report.get("evaluation_fingerprint") == fingerprint and
            report.get("base_hash") == base_hash and
            _complete_base_score(report.get("base"))):
        base_score = report["base"]
        if experience is not None and not isinstance(base_score.get("experience"), dict):
            base_score = score(None)
        print("[adaptive_eval] reused complete base score", flush=True)
    else:
        base_score = score(None)
        report = {"version": 1, "base_hash": base_hash,
                  "candidate_weight_hash": _file_hash(weight_path),
                  "evaluation_fingerprint": fingerprint,
                  "manifest": manifest, "base": base_score}
        _write_json_atomic(report_path, report)
    candidate_score = score(str(adapter))
    if adapter_train.base_integrity_hash(str(base)) != base_hash:
        raise adapter_train.BaseIntegrityError("base changed during evaluation")
    if _file_hash(weight_path) != report["candidate_weight_hash"]:
        raise adapter_train.BaseIntegrityError("candidate weights changed during evaluation")
    verdict = gate_candidate(
        base_score["logic"], candidate_score["logic"],
        base_score["activity"], candidate_score["activity"],
        adapter_eval.Scorecard(**base_score["behavior"]),
        adapter_eval.Scorecard(**candidate_score["behavior"]),
        base_score["native"], candidate_score["native"])
    if experience is not None:
        real_gate = experience_learning.gate(base_score["experience"], candidate_score["experience"], experience)
        verdict["experience_gate"] = real_gate
        verdict["reasons"].extend(real_gate["reasons"])
        verdict["passed"] = bool(verdict["passed"] and real_gate["passed"])
        incumbent = AdapterLedger(ledger_path).latest_trusted_for_base(str(base), CATEGORY)
        if incumbent and Path(incumbent).resolve() != adapter:
            incumbent_path = Path(incumbent).resolve()
            _exact_base(incumbent_path, base)
            incumbent_weight_hash = _file_hash(incumbent_path / "adapter_model.safetensors")
            incumbent_score = score(incumbent)
            if _file_hash(incumbent_path / "adapter_model.safetensors") != incumbent_weight_hash:
                raise adapter_train.BaseIntegrityError("trusted incumbent weights changed during retention evaluation")
            retention = gate_candidate(incumbent_score["logic"], candidate_score["logic"],
                incumbent_score["activity"], candidate_score["activity"],
                adapter_eval.Scorecard(**incumbent_score["behavior"]),
                adapter_eval.Scorecard(**candidate_score["behavior"]),
                incumbent_score["native"], candidate_score["native"],
                min_logic_gain=0.0, min_activity_gain=0.0, max_skill_drop=0.0,
                max_behavior_drop=0.0, max_command_type_drop=0.0)
            real_retention = experience_learning.gate(incumbent_score["experience"],
                candidate_score["experience"], experience, minimum_gain=0.0)
            verdict["incumbent_retention"] = retention
            verdict["experience_retention"] = real_retention
            verdict["reasons"].extend("incumbent: " + reason for reason in retention["reasons"] + real_retention["reasons"])
            verdict["passed"] = bool(verdict["passed"] and retention["passed"] and real_retention["passed"])
            report["incumbent"] = incumbent_score
            report["incumbent_adapter"] = str(incumbent_path)
            report["incumbent_weight_hash"] = incumbent_weight_hash
    if injected:
        verdict["simulated_pass"] = bool(verdict["passed"])
        verdict["passed"] = False
        verdict["reasons"].append("injected evaluator results cannot authorize a production pending adapter")
    verdict["evaluation_fingerprint"] = fingerprint
    report["candidate"] = candidate_score
    report["verdict"] = verdict
    _write_json_atomic(report_path, report)
    _record_verdict_once(ledger_path, adapter, verdict, len(pairs))
    return {"evaluated": True, "pending": bool(verdict["passed"]),
            "adapter": str(adapter), "report": str(report_path), "verdict": verdict}


def run_candidate(base_dir: str, out_root: str, ledger_path: str, *,
                  train_fn: Callable | None = None,
                  pair_fit_fn: Callable | None = None,
                  resource_check_fn: Callable | None = None,
                  eval_fn: Callable | None = None,
                  pairs: list[dict[str, Any]] | None = None,
                  hp: Any = None,
                  defer_eval: bool = False,
                  experience_manifest: str | Path | None = None) -> dict[str, Any]:
    """Train on the exact base and leave even a successful candidate pending.

    The CLI saves first and evaluates in another process. CUDA's allocator can
    retain the trainer's model after this function returns, so an in-process
    offline resource check cannot reliably distinguish it from other GPU work.
    """
    repo = Path(__file__).resolve().parent.parent
    (resource_check_fn or _offline_resources)(repo)
    base = Path(base_dir).resolve()
    experience = experience_learning.load_manifest(experience_manifest) if experience_manifest is not None else None
    pairs = training_pairs(experience_manifest) if pairs is None else pairs
    if _training_fingerprint(pairs) != _training_fingerprint(training_pairs(experience_manifest)):
        raise adapter_train.TrainingUnavailable("training data differs from the frozen curricula and receipt partition")
    expected_real_pairs = experience_learning.training_pairs(experience) if experience is not None else []
    real_pairs = [p for p in pairs if p.get("experience_fingerprint")]
    if _training_fingerprint(real_pairs) != _training_fingerprint(expected_real_pairs):
        raise adapter_train.TrainingUnavailable("real receipt training partition changed or contaminated")
    logic_unique = len({p.get("case_id") for p in pairs if p.get("kind") == "reasoning"})
    tool_unique = len({p.get("case_id") for p in pairs if p.get("kind") == "activity_tool" and not p.get("experience_fingerprint")})
    if (logic_unique < 170 or tool_unique != 64 or
            sum(p.get("kind") == "reasoning" for p in pairs) != logic_unique or
            sum(p.get("kind") == "activity_tool" and not p.get("experience_fingerprint") for p in pairs) != 2 * tool_unique):
        raise adapter_train.TrainingUnavailable("both oracle curricula are required")
    hp = hp or training_hp()
    if hp.max_len != MAX_LEN or hp.batch_size != 1:
        raise adapter_train.TrainingUnavailable("campaign needs 1024 tokens and batch_size=1")
    fit = (pair_fit_fn or pair_fit)(str(base), pairs, hp)
    if not fit.get("fits"):
        return {"trained": False, "pending": False,
                "reason": "training answer would truncate or misalign", "pair_fit": fit}
    before_hash = adapter_train.base_integrity_hash(str(base))
    if not before_hash:
        raise adapter_train.BaseIntegrityError("base hash unavailable")
    adapter = Path(out_root).resolve() / (
        f"adaptive_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}")
    adapter.mkdir(parents=True, exist_ok=False)
    _write_json_atomic(adapter / MANIFEST_NAME, _manifest(base, before_hash, pairs, hp, experience))
    if experience is not None:
        experience_learning.write_manifest(experience, adapter / EXPERIENCE_NAME)
    prior_training_flag = os.environ.get("ASTRA_ADAPTER_TRAINING")
    os.environ["ASTRA_ADAPTER_TRAINING"] = "1"
    try:
        (train_fn or adapter_train.train_adapter)(str(base), pairs, str(adapter), hp)
        adapter_train._release_vram()
        if adapter_train.base_integrity_hash(str(base)) != before_hash:
            raise adapter_train.BaseIntegrityError("base changed during training")
        if not (adapter / "adapter_model.safetensors").is_file():
            raise adapter_train.TrainingUnavailable("trainer did not export adapter weights")
        if defer_eval:
            return {"trained": True, "evaluated": False, "pending": False,
                    "adapter": str(adapter), "n_pairs": len(pairs), "pair_fit": fit,
                    "next_step": "evaluate the saved adapter in a fresh process"}
        result = (eval_fn or evaluate_saved_candidate)(
            str(base), str(adapter), ledger_path,
            resource_check_fn=resource_check_fn, **(
                {"experience_manifest": adapter / EXPERIENCE_NAME} if experience is not None else {}))
        return {"trained": True, "n_pairs": len(pairs), "pair_fit": fit, **result}
    except BaseException:
        # A saved adapter and its manifest are deliberately retained: a stopped
        # evaluation can resume without spending another training run.
        adapter_train._release_vram()
        if not (adapter / "adapter_model.safetensors").is_file():
            adapter_train._rmtree(str(adapter))
        raise
    finally:
        if prior_training_flag is None:
            os.environ.pop("ASTRA_ADAPTER_TRAINING", None)
        else:
            os.environ["ASTRA_ADAPTER_TRAINING"] = prior_training_flag


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline adaptive reasoning + native-tool LoRA")
    repo = Path(__file__).resolve().parent.parent
    parser.add_argument("--base", default=str(repo / "models" / "ministral-3-8b-bf16"))
    parser.add_argument("--out-root", default=str(repo / "adapters"))
    parser.add_argument("--ledger", default=str(repo / "adapter_ledger.json"))
    parser.add_argument("--experience-manifest", help="reviewed immutable receipt manifest; adds only its training subjects")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--train", action="store_true")
    mode.add_argument("--evaluate-adapter", metavar="PATH")
    args = parser.parse_args(argv)
    try:
        if args.evaluate_adapter and args.experience_manifest is None:
            archived = Path(args.evaluate_adapter) / EXPERIENCE_NAME
            if archived.is_file():
                args.experience_manifest = str(archived)
        pairs = training_pairs(args.experience_manifest)
        hp = training_hp()
        fit = pair_fit(args.base, pairs, hp)
        status = {"base": str(Path(args.base).resolve()),
                  "training_exposures": len(pairs),
                  "reasoning_unique_pairs": len({p["case_id"] for p in pairs
                                                 if p["kind"] == "reasoning"}),
                  "activity_unique_pairs": len({p["case_id"] for p in pairs
                                                if p["kind"] == "activity_tool"}),
                  "activity_exposures": sum(p["kind"] == "activity_tool" for p in pairs),
                  "logic_held_out": len(logic_curriculum.held_out_cases()),
                  "activity_held_out": len(activity_tool_curriculum.held_out_cases()),
                  "pair_fit": fit}
        if args.experience_manifest:
            experience = experience_learning.load_manifest(args.experience_manifest)
            status["experience"] = {"counts": experience["counts"], "subjects": experience["subjects"],
                                    "dataset_fingerprint": experience["dataset_fingerprint"], "scope": experience_learning.SCOPE}
        if not args.train and not args.evaluate_adapter:
            print(json.dumps(status, indent=2))
            return 0 if fit["fits"] else 2
        if not fit["fits"]:
            raise adapter_train.TrainingUnavailable("training pairs do not fit 1024 tokens")
        if args.evaluate_adapter:
            result = evaluate_saved_candidate(args.base, args.evaluate_adapter, args.ledger,
                                              experience_manifest=args.experience_manifest)
        else:
            result = run_candidate(args.base, args.out_root, args.ledger,
                                   pairs=pairs, hp=hp, pair_fit_fn=lambda *_: fit,
                                   defer_eval=True, experience_manifest=args.experience_manifest)
        print(json.dumps({**status, **result}, indent=2, default=str))
        return 0 if result.get("pending") or (result.get("trained") and
                                             not result.get("evaluated")) else 1
    except Exception as exc:
        print(json.dumps({"trained": False, "evaluated": False,
                          "error_type": type(exc).__name__, "reason": str(exc)}, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
