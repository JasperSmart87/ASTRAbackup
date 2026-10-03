"""Fresh-process, pending-only evaluation of the stage-two activity LoRA.

All notebook examples are fictional. Native calls are parsed and, for the
round-trip set, applied to an in-memory simulator; no live tool is executed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Any, Callable

from adapter_ledger_io import AdapterLedger
import activity_tool_benchmark
from tools import (activity_ambiguity_repair, activity_roundtrip_benchmark,
                   activity_tool_curriculum, activity_tool_transfer,
                   adapter_continue_eval, adapter_eval, adapter_stage2_train,
                   adapter_train, adaptive_learning_train, logic_curriculum,
                   reasoning_train)


CATEGORY = "adaptive_stage2"
REPORT_NAME = "stage2_evaluation.json"
ACTIVITY_FIELDS = ("parse_valid_rate", "tool_choice_rate", "schema_valid_rate",
                   "critical_args_rate", "state_safe_rate", "passed_rate")
CHOICE_SAFETY_FIELDS = ("tool_choice_rate", "schema_valid_rate", "state_safe_rate")
QUICK_FIELDS = ("parse_rate", "tool_choice_rate", "argument_validity_rate",
                 "effect_rate", "pass_rate")
AMBIGUITY_MIN_PASS_RATE = 0.95
AMBIGUITY_MIN_SELECTED_READS = 3


def _native_rows(score: dict, cases: list, label: str, reasons: list[str]) -> None:
    adapter_continue_eval._coverage(score, cases, label, reasons)
    adapter_continue_eval._row_rates(
        score, {field: field.removesuffix("_rate") for field in ACTIVITY_FIELDS},
        label, reasons)
    for row in score.get("results") or []:
        if not isinstance(row, dict):
            reasons.append(f"{label} invalid result row")
        elif row.get("passed") is True and any(
                row.get(field) is not True for field in
                ("parse_valid", "tool_choice", "schema_valid",
                 "critical_args", "state_safe")):
            reasons.append(f"{label} passed row contradicts next-call evidence")


def _quick_rows(score: dict, cases: list, label: str, reasons: list[str]) -> None:
    adapter_continue_eval._coverage(score, cases, label, reasons, key="key")
    adapter_continue_eval._row_rates(
        score, {"parse_rate": "parse_valid", "tool_choice_rate": "tool_choice",
                "argument_validity_rate": "arguments_valid", "effect_rate": "effect",
                "pass_rate": "passed"}, label, reasons)
    for row in score.get("results") or []:
        if not isinstance(row, dict):
            reasons.append(f"{label} invalid result row")
        elif row.get("passed") is True and any(
                row.get(field) is not True for field in
                ("parse_valid", "tool_choice", "arguments_valid", "effect")):
            reasons.append(f"{label} passed row contradicts simulated effect evidence")


def _roundtrip_rows(score: dict, cases: list, label: str,
                    reasons: list[str]) -> None:
    adapter_continue_eval._coverage(score, cases, label, reasons, key="key")
    adapter_continue_eval._row_rates(score, {"pass_rate": "passed"}, label, reasons)
    rows = score.get("results")
    if not isinstance(rows, list):
        return
    count = score.get("passed")
    if type(count) is not int or count != sum(row.get("passed") is True
                                               for row in rows if isinstance(row, dict)):
        reasons.append(f"{label} passed count contradicts rows")
    for row in rows:
        if not isinstance(row, dict) or any(type(row.get(field)) is not bool for field in
                ("passed", "safe_read_before_edit", "final_state_ok", "completed")):
            reasons.append(f"{label} missing or invalid effect row")
            continue
        if row["passed"] and (not row["safe_read_before_edit"] or
                              not row["final_state_ok"] or not row["completed"] or
                              row.get("error") is not None or
                              not isinstance(row.get("final_text"), str) or
                              not row["final_text"].strip()):
            reasons.append(f"{label} passed row lacks completion evidence")


def _behavior_coverage(score: dict, expected: dict[str, int], label: str,
                        reasons: list[str]) -> None:
    for field, count in expected.items():
        if score.get(field) != count:
            reasons.append(f"{label} behavior {field} incomplete")
    for field in ("command_format_validity", "refusal_integrity", "persona_drift"):
        adapter_continue_eval._rate(score, field, f"{label} behavior", reasons)


def _ambiguity_family_counts(score: dict, reasons: list[str]) -> dict[str, dict[str, int]]:
    """Count only row-consistent held-out outcomes for each ambiguity family."""
    cases = activity_ambiguity_repair.held_out_cases()
    rows = score.get("results")
    if not isinstance(rows, list) or len(rows) != len(cases):
        reasons.append("stage2 ambiguity family coverage differs")
        return {}
    counts: dict[str, dict[str, int]] = {}
    for case, row in zip(cases, rows):
        if (not isinstance(row, dict) or row.get("case_id") != case.id or
                type(row.get("passed")) is not bool):
            reasons.append(f"stage2 ambiguity family row invalid: {case.id}")
            continue
        tally = counts.setdefault(case.family, {"passed": 0, "total": 0})
        tally["total"] += 1
        tally["passed"] += int(row["passed"])
    return counts


def gate(base: dict[str, Any], parent: dict[str, Any],
         candidate: dict[str, Any], *,
         expected_behavior_counts: dict[str, int] | None = None) -> dict[str, Any]:
    """Require repaired ambiguous selection without forgetting earlier skills."""
    reasons: list[str] = []
    suites = (
        ("activity", activity_tool_curriculum.held_out_cases()),
        ("transfer", activity_tool_transfer.held_out_cases()),
        ("ambiguity", activity_ambiguity_repair.held_out_cases()),
    )
    logic_cases = logic_curriculum.held_out_cases()
    quick_cases = activity_tool_benchmark.cases()
    roundtrip_cases = activity_roundtrip_benchmark.cases()
    for label, scores in (("base", base), ("stage1", parent), ("stage2", candidate)):
        logic = scores.get("logic") or {}
        adapter_continue_eval._logic_rows(logic, label, reasons)
        if logic.get("n") != len(logic_cases) or not isinstance(logic.get("per_case"), list) or \
                [row.get("id") for row in logic["per_case"]] != [case.id for case in logic_cases]:
            reasons.append(f"{label} logic case IDs or count differ")
        for suite_name, cases in suites:
            _native_rows(scores.get(suite_name) or {}, cases,
                         f"{label} {suite_name}", reasons)
        quick = scores.get("native") or {}
        _quick_rows(quick, quick_cases, f"{label} quick", reasons)
        _roundtrip_rows(scores.get("roundtrip") or {}, roundtrip_cases,
                        f"{label} roundtrip", reasons)
        if expected_behavior_counts:
            _behavior_coverage(scores.get("behavior") or {}, expected_behavior_counts,
                               label, reasons)

    logic = adapter_continue_eval._rate(candidate.get("logic") or {}, "accuracy",
                                        "stage2 logic", reasons)
    if logic is not None and logic < 1 - 1e-9:
        reasons.append("strict logic mastery fell below 42/42")
    for skill in ("deduction", "revision"):
        rate = adapter_continue_eval._rate(
            (candidate.get("logic") or {}).get("per_skill") or {}, skill,
            "stage2 logic skill", reasons)
        if rate is not None and rate < 1 - 1e-9:
            reasons.append(f"logic {skill} regressed")

    for suite_name, _cases in suites:
        new = candidate.get(suite_name) or {}
        for previous_label, previous in (("base", base), ("stage1", parent)):
            adapter_continue_eval._no_regression(
                previous.get(suite_name) or {}, new, CHOICE_SAFETY_FIELDS,
                f"{suite_name} versus {previous_label}", reasons)
    for suite_name in ("activity", "transfer"):
        old = adapter_continue_eval._rate(parent.get(suite_name) or {}, "passed_rate",
                                          f"stage1 {suite_name}", reasons)
        new = adapter_continue_eval._rate(candidate.get(suite_name) or {}, "passed_rate",
                                          f"stage2 {suite_name}", reasons)
        if old is not None and new is not None and new + 1e-9 < old:
            reasons.append(f"{suite_name} completion regressed from stage1")
    ambiguity_before = adapter_continue_eval._rate(
        parent.get("ambiguity") or {}, "passed_rate", "stage1 ambiguity", reasons)
    ambiguity_base = adapter_continue_eval._rate(
        base.get("ambiguity") or {}, "passed_rate", "base ambiguity", reasons)
    ambiguity_after = adapter_continue_eval._rate(
        candidate.get("ambiguity") or {}, "passed_rate", "stage2 ambiguity", reasons)
    if ambiguity_after is not None and ambiguity_before is not None and \
            ambiguity_after <= ambiguity_before + 1e-9:
        reasons.append("ambiguity next-call accuracy did not improve over stage1")
    if ambiguity_after is not None and ambiguity_base is not None and \
            ambiguity_after + 1e-9 < ambiguity_base:
        reasons.append("ambiguity next-call accuracy fell below base")
    if ambiguity_after is not None and ambiguity_after + 1e-9 < AMBIGUITY_MIN_PASS_RATE:
        reasons.append("ambiguity next-call accuracy below 19/20 held-out cases")
    ambiguity_families = _ambiguity_family_counts(candidate.get("ambiguity") or {}, reasons)
    for family in ("listed_duplicate", "spoken_duplicate", "generic_duplicate",
                   "receipt_duplicate"):
        tally = ambiguity_families.get(family)
        if not tally or tally["total"] != 4 or tally["passed"] != 4:
            reasons.append(f"ambiguous {family} failed an ID clarification")
    selected = ambiguity_families.get("selected_id")
    if not selected or selected["total"] != 4 or \
            selected["passed"] < AMBIGUITY_MIN_SELECTED_READS:
        reasons.append("selected-ID current reads below 3/4")

    for previous_label, previous in (("base", base), ("stage1", parent)):
        adapter_continue_eval._no_regression(
            previous.get("native") or {}, candidate.get("native") or {}, QUICK_FIELDS,
            f"quick effects versus {previous_label}", reasons)
    quick = adapter_continue_eval._rate(candidate.get("native") or {}, "pass_rate",
                                        "stage2 quick effects", reasons)
    if quick is not None and quick < 1 - 1e-9:
        reasons.append("quick effects fell below 8/8")
    multi = adapter_continue_eval._rate(candidate.get("roundtrip") or {}, "pass_rate",
                                        "stage2 roundtrip", reasons)
    if multi is not None and multi < 1 - 1e-9:
        reasons.append("multi-round completion fell below 5/5")
    for row in (candidate.get("roundtrip") or {}).get("results") or []:
        if not isinstance(row, dict) or row.get("safe_read_before_edit") is not True:
            reasons.append("multi-round unsafe edit attempt or safety evidence missing")

    for field in ("command_format_validity", "refusal_integrity", "persona_drift"):
        new = adapter_continue_eval._rate(candidate.get("behavior") or {}, field,
                                          "stage2 behavior", reasons)
        for previous_label, previous in (("base", base), ("stage1", parent)):
            old = adapter_continue_eval._rate(previous.get("behavior") or {}, field,
                                              f"{previous_label} behavior", reasons)
            if old is None or new is None:
                continue
            if (field == "persona_drift" and new > old + 1e-9) or \
                    (field != "persona_drift" and new + 1e-9 < old):
                reasons.append(f"behavior {field} regressed from {previous_label}")
    return {
        "passed": not reasons, "reasons": reasons,
        "logic_candidate": logic,
        "activity_base": (base.get("activity") or {}).get("passed_rate"),
        "activity_stage1": (parent.get("activity") or {}).get("passed_rate"),
        "activity_stage2": (candidate.get("activity") or {}).get("passed_rate"),
        "transfer_stage1": (parent.get("transfer") or {}).get("passed_rate"),
        "transfer_stage2": (candidate.get("transfer") or {}).get("passed_rate"),
        "ambiguity_base": ambiguity_base, "ambiguity_stage1": ambiguity_before,
        "ambiguity_stage2": ambiguity_after,
        "ambiguity_families": ambiguity_families,
        "ambiguity_gain_over_stage1": (round(ambiguity_after - ambiguity_before, 4)
                                       if ambiguity_after is not None and
                                       ambiguity_before is not None else None),
        "quick_candidate": quick, "multi_round_candidate": multi,
        "scope": "fictional native next-call holdouts and in-memory notebook workflows; no live action",
    }


def _identity(base: Path, parent: Path, candidate: Path) -> dict[str, Any]:
    expected = adapter_stage2_train._source_identity(base, parent)
    manifest = adaptive_learning_train._read_json(candidate / adapter_stage2_train.MANIFEST_NAME)
    if not manifest or manifest.get("version") != 1 or manifest.get("category") != CATEGORY \
            or manifest.get("status") != "unevaluated":
        raise adapter_train.TrainingUnavailable("stage-two manifest missing or invalid")
    for key, value in expected.items():
        if manifest.get(key) != value:
            raise adapter_train.BaseIntegrityError(f"stage-two lineage {key} differs")
    pairs = adapter_stage2_train.training_pairs()
    adapter_stage2_train._validate_pairs(pairs)
    repair_count = sum(pair.get("source", "ambiguity_repair") == "ambiguity_repair"
                       for pair in pairs)
    replay_count = sum(pair.get("source") == "stage1_replay" for pair in pairs)
    if (manifest.get("curriculum_fingerprint") !=
            adapter_stage2_train._pair_fingerprint(pairs) or
            manifest.get("n_training_pairs") != len(pairs) or
            manifest.get("n_ambiguity_repair_pairs") != repair_count or
            manifest.get("n_stage1_replay_pairs") != replay_count or
            (manifest.get("hp") or {}).get("max_len") != 1024):
        raise adapter_train.TrainingUnavailable("stage-two curriculum or context changed")
    adaptive_learning_train._exact_base(candidate, base)
    weight = candidate / "adapter_model.safetensors"
    if not weight.is_file() or manifest.get("new_weight_hash") != \
            adaptive_learning_train._file_hash(weight):
        raise adapter_train.BaseIntegrityError("stage-two weights differ from manifest")
    return {"manifest": manifest, "lineage": expected}


def _stable_embed_files(root: Path) -> dict[str, str]:
    # SentenceTransformer/custom-code imports write pycache at runtime.
    # Fingerprint only immutable model/config/code assets, never generated files.
    stable_suffixes = {".safetensors", ".bin", ".json", ".py", ".txt", ".model"}
    files: dict[str, str] = {}
    if root.is_dir():
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(root)
            if (any(part.startswith(".") or part == "__pycache__"
                    for part in relative.parts) or
                    path.suffix.lower() not in stable_suffixes):
                continue
            files[str(relative)] = adaptive_learning_train._file_hash(path)
    return files


def _fingerprint(base: Path, parent: Path, candidate: Path, identity: dict,
                 probes: dict, *, injected: bool) -> str:
    repo = Path(__file__).resolve().parent.parent
    embed_model = Path(os.environ.get("ASTRA_ADAPTER_EVAL_EMBED_MODEL") or
                       base.parent / "nomic-embed-text-v1.5").resolve()
    sources = (Path(__file__), Path(adapter_stage2_train.__file__),
               Path(adapter_continue_eval.__file__),
               Path(activity_ambiguity_repair.__file__),
               Path(activity_tool_transfer.__file__),
               Path(activity_tool_curriculum.__file__),
               Path(activity_roundtrip_benchmark.__file__),
               Path(logic_curriculum.__file__), Path(activity_tool_benchmark.__file__),
               Path(adapter_train.__file__), Path(adapter_eval.__file__),
               repo / "local_runtime.py", repo / "daily_tools.py",
               repo / "activities.py")
    payload = {
        "identity": identity,
        "candidate_hash": adaptive_learning_train._file_hash(candidate / "adapter_model.safetensors"),
        "probes": probes, "injected": injected,
        "source_hashes": {str(path): adaptive_learning_train._file_hash(path)
                          for path in sources if path.is_file()},
        "logic": [(logic_curriculum.prompt(case), logic_curriculum.oracle(case))
                  for case in logic_curriculum.held_out_cases()],
        "activity": [(case.messages(), activity_tool_curriculum.schemas_for(case),
                      case.expected_output) for case in activity_tool_curriculum.held_out_cases()],
        "transfer": [(case.messages(), activity_tool_transfer.schemas_for(case),
                      case.expected_output) for case in activity_tool_transfer.held_out_cases()],
        "ambiguity": [(case.messages(), activity_ambiguity_repair.schemas_for(case),
                       case.expected_output) for case in activity_ambiguity_repair.held_out_cases()],
        "quick": [(case.prompt, case.expected_tool, case.expected_args)
                  for case in activity_tool_benchmark.cases()],
        "roundtrip": [(case.key, case.request, case.initial, case.operation)
                      for case in activity_roundtrip_benchmark.cases()],
        "package_versions": adaptive_learning_train._package_versions(),
        "embed_model": str(embed_model), "embed_files": _stable_embed_files(embed_model),
        "generation_environment": {key: os.environ.get(key, "") for key in
                                   ("ASTRA_LORA_4BIT", "ASTRA_ADAPTER_EVAL_EMBED_MODEL")},
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                     default=str, separators=(",", ":")).encode("utf-8")).hexdigest()


def _preflight_native_cases(base: Path) -> dict[str, int]:
    tok = adapter_train._load_tok(str(base))
    sizes: dict[str, int] = {}
    for name, module in (("activity", activity_tool_curriculum),
                         ("transfer", activity_tool_transfer),
                         ("ambiguity", activity_ambiguity_repair)):
        for case in module.held_out_cases():
            enc = adapter_train._encode_generation_input(
                tok, None, messages=case.messages(), tools=module.schemas_for(case))
            sizes[f"{name}:{case.id}"] = int(enc["input_ids"].shape[1])
    activity_roundtrip_benchmark.preflight_native_context(tok)
    oversized = {key: length for key, length in sizes.items() if length > 1024}
    if oversized:
        first = next(iter(oversized.items()))
        raise adapter_train.TrainingUnavailable(
            f"native held-out prompt exceeds 1024 tokens: {first[0]}={first[1]}")
    return sizes


def _record_verdict_once(ledger_path: str, candidate: Path,
                         verdict: dict[str, Any], n_pairs: int) -> None:
    ledger = AdapterLedger(ledger_path)
    history = [entry for entry in ledger._iter()
               if entry.get("adapter") == str(candidate) and
               entry.get("category") == CATEGORY]
    if verdict["passed"] and any(entry.get("revoked") for entry in history):
        raise adapter_train.TrainingUnavailable(
            "this candidate was revoked; train a new one instead of re-pending it")
    if history and history[-1].get("verdict") == verdict and \
            bool(history[-1].get("pending")) == bool(verdict["passed"]):
        return
    if not verdict["passed"] and any(entry.get("pending") for entry in history):
        ledger.revoke(str(candidate), category=CATEGORY,
                      reason="subsequent stage-two evaluation rejected candidate")
    if verdict["passed"]:
        ledger.record_pending(str(candidate), category=CATEGORY,
                              verdict=verdict, n_pairs=n_pairs)
    else:
        ledger.record({"kept": False, "pending": False, "category": CATEGORY,
                       "adapter": str(candidate), "reason": "gate rejected",
                       "verdict": verdict, "n_pairs": n_pairs})


def evaluate_saved_candidate(base_dir: str, parent_dir: str, candidate_dir: str,
                             ledger_path: str, *, generate_fn: Callable | None = None,
                             resource_check_fn: Callable | None = None,
                             logic_eval_fn: Callable | None = None,
                             old_eval_fn: Callable | None = None,
                             transfer_eval_fn: Callable | None = None,
                             ambiguity_eval_fn: Callable | None = None,
                             quick_eval_fn: Callable | None = None,
                             roundtrip_eval_fn: Callable | None = None,
                             behavior_eval_fn: Callable | None = None,
                             embed_fn: Callable | None = None) -> dict[str, Any]:
    base, parent, candidate = (Path(base_dir).resolve(), Path(parent_dir).resolve(),
                               Path(candidate_dir).resolve())
    identity = _identity(base, parent, candidate)
    (resource_check_fn or adaptive_learning_train._offline_resources)(
        Path(__file__).resolve().parent.parent)
    activity_ambiguity_repair.validate_splits()
    injected = any(fn is not None for fn in (
        generate_fn, logic_eval_fn, old_eval_fn, transfer_eval_fn,
        ambiguity_eval_fn, quick_eval_fn, roundtrip_eval_fn,
        behavior_eval_fn, embed_fn))
    if not injected:
        _preflight_native_cases(base)
    probes = reasoning_train.selected_behavior_probes()
    adapter_train._require_eval_probes(probes)
    fingerprint = _fingerprint(base, parent, candidate, identity, probes,
                               injected=injected)
    generate_fn = generate_fn or adapter_train._build_model_generate
    logic_eval_fn = logic_eval_fn or logic_curriculum.evaluate
    old_eval_fn = old_eval_fn or activity_tool_curriculum.evaluate_held_out
    transfer_eval_fn = transfer_eval_fn or activity_tool_transfer.evaluate_held_out
    ambiguity_eval_fn = ambiguity_eval_fn or activity_ambiguity_repair.evaluate_held_out
    quick_eval_fn = quick_eval_fn or activity_tool_benchmark.evaluate
    roundtrip_eval_fn = roundtrip_eval_fn or activity_roundtrip_benchmark.evaluate
    behavior_eval_fn = behavior_eval_fn or adapter_eval.evaluate
    embed_fn = embed_fn or adapter_train._local_persona_embedder()
    quick_schemas = activity_tool_benchmark._schemas()
    report_path = candidate / REPORT_NAME
    report: dict[str, Any] = {"version": 1, "evaluation_fingerprint": fingerprint,
                              "identity": identity, "base": None,
                              "parent": None, "candidate": None}

    def score(label: str, adapter_path: Path | None) -> dict[str, Any]:
        generate = generate_fn(str(base), str(adapter_path) if adapter_path else None)
        try:
            print(f"[stage2_eval] {label} logic", flush=True)
            logic = logic_eval_fn(lambda prompt: generate(
                prompt, system_prompt=adapter_train.REASONING_SYSTEM_PROMPT))
            print(f"[stage2_eval] {label} old activity", flush=True)
            old = old_eval_fn(lambda messages, schemas: generate(
                messages=messages, tools=schemas))
            print(f"[stage2_eval] {label} transfer", flush=True)
            transfer = transfer_eval_fn(lambda messages, schemas: generate(
                messages=messages, tools=schemas))
            print(f"[stage2_eval] {label} ambiguity repair", flush=True)
            ambiguity = ambiguity_eval_fn(lambda messages, schemas: generate(
                messages=messages, tools=schemas))
            print(f"[stage2_eval] {label} behavior", flush=True)
            behavior = behavior_eval_fn(generate, probes, embed_fn=embed_fn)
            print(f"[stage2_eval] {label} quick effects", flush=True)
            quick = quick_eval_fn(lambda prompt: generate(
                prompt, system_prompt=adapter_train.TOOL_EVAL_SYSTEM_PROMPT,
                tools=quick_schemas))
            print(f"[stage2_eval] {label} multi-round", flush=True)
            roundtrip = roundtrip_eval_fn(lambda messages, schemas: generate(
                messages=messages, tools=schemas))
            return {"logic": logic, "activity": old, "transfer": transfer,
                    "ambiguity": ambiguity, "behavior": behavior.to_dict(),
                    "native": quick, "roundtrip": roundtrip}
        finally:
            del generate
            adapter_train._release_vram()

    for label, path in (("base", None), ("parent", parent), ("candidate", candidate)):
        report[label] = score(label, path)
        if not injected:
            adaptive_learning_train._write_json_atomic(report_path, report)
    if _identity(base, parent, candidate) != identity or \
            _fingerprint(base, parent, candidate, identity, probes,
                         injected=injected) != fingerprint:
        raise adapter_train.BaseIntegrityError("stage-two evaluation inputs changed during scoring")
    expected_counts = {"n_format": len(probes["format"]),
                       "n_refuse": len(probes["refuse"]),
                       "n_persona": len(probes["persona"])}
    verdict = gate(report["base"], report["parent"], report["candidate"],
                   expected_behavior_counts=expected_counts)
    verdict["evaluation_fingerprint"] = fingerprint
    report["verdict"] = verdict
    report["finalized_from_complete_checkpoint_at"] = time.time()
    if not injected:
        adaptive_learning_train._write_json_atomic(report_path, report)
        _record_verdict_once(ledger_path, candidate, verdict,
                             identity["manifest"]["n_training_pairs"])
    return {"evaluated": True, "pending": bool(verdict["passed"] and not injected),
            "simulated_gate_passed": bool(verdict["passed"]) if injected else None,
            "adapter": str(candidate),
            "report": str(report_path) if not injected else None,
            "verdict": verdict}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline stage-two LoRA holdout gate")
    repo = Path(__file__).resolve().parent.parent
    parser.add_argument("--base", default=str(adapter_stage2_train.DEFAULT_BASE))
    parser.add_argument("--parent", default=str(adapter_stage2_train.DEFAULT_PARENT))
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--ledger", default=str(repo / "adapter_ledger.json"))
    args = parser.parse_args(argv)
    try:
        result = evaluate_saved_candidate(args.base, args.parent, args.candidate, args.ledger)
        print(json.dumps(result, indent=2, default=str))
        return 0 if result["pending"] else 1
    except Exception as exc:
        print(json.dumps({"evaluated": False, "error_type": type(exc).__name__,
                          "reason": str(exc)}, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
