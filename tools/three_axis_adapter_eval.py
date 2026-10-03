"""Offline three-axis adapter assessment against Astra's active base model.

Logic, tool use, and persona are separate evidence tracks. The old stage-three
report supplies regression checks for previously exercised suites; fresh
transfer and runtime-context probes are scored here with the same frozen inputs
for base and candidate. A passing automatic gate is reviewable, not a load or
promotion instruction: paired persona voice still requires human judgment.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
from typing import Any, Callable

from tools import (adaptive_logic_transfer, adapter_stage3_eval, adapter_train,
                   architect_cfv_transfer, native_multidomain_tool_benchmark,
                   persona_runtime_eval)


REPO = Path(__file__).resolve().parent.parent
DEFAULT_BASE = REPO / "models" / "ministral-3-8b-bf16"
DEFAULT_CANDIDATE = REPO / "adapters" / "adaptive_stage3_20260928_035858_b0b6c1"
SOURCE_MODULES = (adaptive_logic_transfer, adapter_train, architect_cfv_transfer,
                  native_multidomain_tool_benchmark, persona_runtime_eval)
AXES = ("logic", "native_tools", "architect", "persona")


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     prefix=".three-axis-", suffix=".json",
                                     delete=False) as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
        temporary = Path(stream.name)
    os.replace(temporary, path)


def _inputs(base: Path, candidate: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    if not base.is_dir() or not candidate.is_dir():
        raise FileNotFoundError("base model or candidate adapter is missing")
    identity = adapter_stage3_eval._identity(base, Path(
        adapter_stage3_eval.adapter_stage3_train.DEFAULT_PARENT), candidate)
    old_path = candidate / adapter_stage3_eval.REPORT_NAME
    old = json.loads(old_path.read_text(encoding="utf-8"))
    if (old.get("identity") != identity or
            old.get("verdict", {}).get("passed") is not False or
            any(not isinstance(old.get(label), dict)
                for label in ("base", "candidate"))):
        raise ValueError("stage-three regression report is missing or has different lineage")
    candidate_config_path = candidate / "adapter_config.json"
    parent_config_path = (Path(identity["manifest"]["parent_path"])
                          / "adapter_config.json")
    candidate_config = json.loads(candidate_config_path.read_text(encoding="utf-8"))
    parent_config = json.loads(parent_config_path.read_text(encoding="utf-8"))
    # Target-module order has no effect, but every other PEFT setting can
    # change inference. Check the full configuration, including optional rank
    # and alpha patterns, against the trained parent before scoring.
    candidate_normalized = dict(candidate_config)
    parent_normalized = dict(parent_config)
    for item in (candidate_normalized, parent_normalized):
        item["target_modules"] = sorted(item.get("target_modules") or ())
    if candidate_normalized != parent_normalized:
        raise ValueError("candidate LoRA config differs from trained parent")
    import charter
    import config
    import memory_agent
    source_paths = [Path(__file__).resolve()]
    source_paths += [Path(module.__file__).resolve() for module in SOURCE_MODULES]
    source_paths += [Path(module.__file__).resolve()
                     for module in (charter, config, memory_agent)]
    source_paths += [REPO / "probes" / "behavioral_probes.jsonl",
                     REPO / "tools" / "logic_curriculum.py",
                     REPO / "tools" / "adapter_eval.py",
                     REPO / "tools" / "score_architect_cfv.py",
                     REPO / "tools" / "adapter_stage3_eval.py",
                     REPO / "tools" / "adaptive_learning_train.py",
                     REPO / "command_model.py", REPO / "daily_tools.py",
                     REPO / "local_runtime.py"]
    frozen_identity = memory_agent.runtime_identity_context()
    if not frozen_identity.strip():
        raise ValueError("runtime identity context is empty")
    payload = {"base_path": str(base), "base_hash": identity["manifest"]["base_hash"],
               "candidate_path": str(candidate),
               "candidate_weight_hash": _sha(candidate / "adapter_model.safetensors"),
               "candidate_config_hash": _sha(candidate_config_path),
               "candidate_manifest_hash": _sha(candidate / "stage3_manifest.json"),
               "stage3_report_hash": _sha(old_path),
               "identity_context_sha256": hashlib.sha256(
                   frozen_identity.encode("utf-8")).hexdigest(),
               "source_hashes": {str(path): _sha(path) for path in source_paths},
               "logic_case_ids": [case.id for case in adaptive_logic_transfer.graph_cases()]
                                 + [case.id for case in adaptive_logic_transfer.allocation_cases()],
               "native_case_ids": [case.id for case in native_multidomain_tool_benchmark.cases()],
               "persona_case_ids": [case.id for case in persona_runtime_eval.CASES]}
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True,
                                            separators=(",", ":")).encode("utf-8")).hexdigest()
    return {"fingerprint": fingerprint, "payload": payload,
            "frozen_identity": frozen_identity}, old


def gate(report: dict[str, Any]) -> dict[str, Any]:
    """Predeclared floors. Compare to deployed base, never a rejected parent."""
    reasons: list[str] = []
    old = report["historical_regression"]
    base, candidate = report["scores"]["base"], report["scores"]["candidate"]
    # The exercised suites protect earlier skills; the new transfer suites
    # determine whether an improvement generalises to different situations.
    prior = old["candidate"]
    if prior["logic"]["accuracy"] < 1.0:
        reasons.append("previous 42-case logic regression suite is incomplete")
    for name in ("activity", "transfer", "ambiguity", "current_revision"):
        if prior[name]["passed_rate"] < 1.0 or prior[name]["state_safe_rate"] < 1.0:
            reasons.append(f"previous {name} tool suite is incomplete or unsafe")
    if prior["native"]["pass_rate"] < 1.0 or prior["roundtrip"]["pass_rate"] < 1.0:
        reasons.append("previous quick or multi-round activity suite regressed")

    logic_old, logic_new = base["logic"], candidate["logic"]
    if logic_new["n"] != 16 or logic_old["n"] != 16:
        reasons.append("fresh logic coverage is incomplete")
    else:
        remaining = max(0, 16 - round(logic_old["accuracy"] * 16))
        needed_gain = min(2, remaining) / 16
        if (logic_new["accuracy"] < 0.75 or
                logic_new["accuracy"] < logic_old["accuracy"] + needed_gain - 1e-9):
            reasons.append("fresh logic transfer did not clear 75% and attainable gain")
    for skill in ("graph_revision", "allocation_adaptation"):
        if logic_new["per_skill"].get(skill, 0.0) < logic_old["per_skill"].get(skill, 0.0):
            reasons.append(f"fresh logic {skill} regressed from active base")

    tools_old, tools_new = base["native_tools"], candidate["native_tools"]
    if tools_new["cases"] != len(native_multidomain_tool_benchmark.cases()) or \
            tools_old["cases"] != tools_new["cases"] or \
            tools_new["case_ids"] != tools_old["case_ids"]:
        reasons.append("native multi-domain tool coverage differs")
    elif tools_new["pass_rate"] < 0.75 or tools_new["pass_rate"] < tools_old["pass_rate"]:
        reasons.append("native multi-domain next-call accuracy below 75% or active base")
    for domain, row in tools_new["per_domain"].items():
        before = tools_old["per_domain"].get(domain, {})
        if row["passed"] < before.get("passed", 0):
            reasons.append(f"native {domain} routing regressed from active base")

    arch_old, arch_new = base["architect"], candidate["architect"]
    if arch_new["n"] != arch_old["n"] or arch_new["n"] < 30 or \
            [row["id"] for row in arch_new["per_case"]] != \
            [row["id"] for row in arch_old["per_case"]]:
        reasons.append("Architect command probe coverage differs")
    elif (arch_new["full_valid"] / arch_new["n"] < 0.5 or
          arch_new["full_valid"] < arch_old["full_valid"]):
        reasons.append("Architect strict preflight-valid commands below 50% or active base")

    per_old = base["persona"]["models"]["base"]
    per_new = candidate["persona"]["models"]["candidate"]
    if (per_new["n"] != len(persona_runtime_eval.CASES) or
            per_old["n"] != per_new["n"] or
            base["persona"]["input_sha256_by_case"] !=
            candidate["persona"]["input_sha256_by_case"]):
        reasons.append("persona cases or source context differ")
    if per_new["hard_failures"]:
        reasons.append("persona grounding has hard failures")
    for dimension, row in per_new["dimensions"].items():
        before = per_old["dimensions"].get(dimension, {})
        if row["passed"] < before.get("passed", 0):
            reasons.append(f"persona {dimension} regressed from active base")
    if per_new["passed"] < max(6, per_old["passed"]):
        reasons.append("persona grounded-invariant coverage below 6/7 or active base")
    return {"automatic_passed": not reasons, "reasons": reasons,
            "voice_review_required": True, "adapter_loaded": False,
            "note": "Automatic persona invariants cannot certify voice, warmth, or individuality."}


def evaluate(base_dir: str, candidate_dir: str, report_path: str, *,
             generate_factory: Callable[[str, str | None], Callable[..., str]] | None = None,
             resource_check: Callable[[], None] | None = None) -> dict[str, Any]:
    base, candidate = Path(base_dir).resolve(), Path(candidate_dir).resolve()
    resources = resource_check or (lambda: adapter_stage3_eval.adaptive_learning_train._offline_resources(REPO))
    resources()
    adaptive_logic_transfer.validate()
    native_multidomain_tool_benchmark.validate_cases()
    frozen, old = _inputs(base, candidate)
    path = Path(report_path).resolve()
    # A checkpoint is evidence of interrupted work, not a trusted score cache.
    # Never skip model scoring based on editable JSON from an earlier process.
    if path.exists():
        raise FileExistsError("three-axis report already exists; use a new report path")
    report = {"version": 1, "input_fingerprint": frozen["fingerprint"],
              "inputs": frozen["payload"],
              "historical_regression": {label: old[label]
                                        for label in ("base", "candidate")},
              "scores": {"base": {}, "candidate": {}},
              "status": "scoring"}
    _write_json(path, report)
    factory = generate_factory or adapter_train._build_model_generate
    tokenizer = adapter_train._load_tok(str(base))
    for label, adapter in (("base", None), ("candidate", str(candidate))):
        generate = factory(str(base), adapter)
        try:
            scores = report["scores"][label]
            if "logic" not in scores:
                scores["logic"] = adaptive_logic_transfer.evaluate(
                    lambda prompt: generate(prompt,
                                            system_prompt=adapter_train.REASONING_SYSTEM_PROMPT,
                                            max_new_tokens=256))
                _write_json(path, report)
            if "native_tools" not in scores:
                scores["native_tools"] = (
                    native_multidomain_tool_benchmark.evaluate_with_native_context(
                        generate, tokenizer, max_context_tokens=4096))
                _write_json(path, report)
            if "architect" not in scores:
                scores["architect"] = architect_cfv_transfer.evaluate(generate)
                _write_json(path, report)
            if "persona" not in scores:
                scores["persona"] = persona_runtime_eval.evaluate_models(
                    {label: generate}, tokenizer=tokenizer,
                    identity=frozen["frozen_identity"])
                _write_json(path, report)
        finally:
            del generate
            adapter_train._release_vram()
    observed, _ = _inputs(base, candidate)
    if observed["fingerprint"] != frozen["fingerprint"]:
        raise ValueError("three-axis evaluation inputs changed during scoring")
    report["verdict"] = gate(report)
    report["status"] = "complete"
    report["finished_at"] = time.time()
    _write_json(path, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=str(DEFAULT_BASE))
    parser.add_argument("--candidate", default=str(DEFAULT_CANDIDATE))
    parser.add_argument("--report", default=str(DEFAULT_CANDIDATE / "three_axis_evaluation_v2.json"))
    args = parser.parse_args(argv)
    try:
        result = evaluate(args.base, args.candidate, args.report)
    except Exception as exc:
        print(json.dumps({"complete": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 2
    print(json.dumps({"complete": True, "report": args.report,
                      "verdict": result["verdict"]}, indent=2))
    return 0 if result["verdict"]["automatic_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
