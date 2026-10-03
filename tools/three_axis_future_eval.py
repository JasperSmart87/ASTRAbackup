"""Offline, review-only gate for a fresh three-axis 8B training candidate.

This reads ``three_axis_training_manifest.json`` from the candidate directory;
it does not inherit the rejected stage-three adapter chain. The active base and
candidate see the same source inputs in one run. A checkpoint records work but
is never a score cache: starting again requires a new report path. No adapter
is loaded into Astra, promoted, or written to the trust ledger here.

Scopes are explicit. The native multi-domain suite scores the next call;
five separate fictional web/game/paint/person-memory episodes run through a
bounded, multi-round executor with actual schemas and simulated receipts.
Both native suites are acceptance gates. The old notebook suite also runs
five complete in-memory exchanges. The Architect suite tests command
emission/preflight, not execution. Persona voice samples require paired human
review even when automatic checks pass. A separate 12-case reasoning bank tests
one repair turn after model-specific validation feedback; it does not measure
whether that learning is retained in future unrelated tasks.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import tempfile
import time
from typing import Any, Callable, Mapping

from tools import (activity_ambiguity_repair, activity_current_revision_repair,
                   activity_roundtrip_benchmark, activity_tool_curriculum,
                   activity_tool_transfer, adaptive_logic_transfer,
                   adaptive_feedback_repair,
                   adaptive_learning_train, adapter_train,
                   architect_cfv_transfer, native_multidomain_tool_benchmark,
                   persona_runtime_eval, persona_exact_holdout_eval,
                   native_multidomain_tool_curriculum, native_multidomain_roundtrip,
                   architect_command_curriculum)


REPO = Path(__file__).resolve().parent.parent
DEFAULT_BASE = REPO / "models" / "ministral-3-8b-bf16"
MANIFEST_NAME = "three_axis_training_manifest.json"
REPORT_NAME = "three_axis_future_evaluation.json"
NOTEBOOK_MODULES = {
    "activity": activity_tool_curriculum,
    "transfer": activity_tool_transfer,
    "ambiguity": activity_ambiguity_repair,
    "current_revision": activity_current_revision_repair,
    "roundtrip": activity_roundtrip_benchmark,
}
AXES = ("logic", "logic_feedback", "native_tools", "architect", "persona", "notebook")
TRAINING_DOMAINS = ("logic", "logic_feedback", "notebook_tool", "native_tool",
                    "architect_command", "persona")


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _json_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def _hash_ok(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(
        char in "0123456789abcdef" for char in value)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     prefix=".three-axis-future-", suffix=".json",
                                     delete=False) as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        temporary = Path(stream.name)
    os.replace(temporary, path)


def _manifest_identity(base: Path, candidate: Path) -> dict[str, Any]:
    path = candidate / MANIFEST_NAME
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if (manifest.get("version") != 1 or
            manifest.get("category") != "three_axis_candidate" or
            manifest.get("status") != "untrusted_pending_evaluation" or
            manifest.get("parent_adapter", "unexpected") is not None or
            manifest.get("rejected_adapter_replay") is not False):
        raise ValueError("candidate is not a fresh untrusted three-axis export")
    if Path(manifest.get("base_path", "")).resolve() != base:
        raise ValueError("candidate manifest names a different base path")
    actual_base_hash = adapter_train.base_integrity_hash(str(base))
    if not _hash_ok(actual_base_hash) or manifest.get("base_sha256") != actual_base_hash:
        raise ValueError("candidate base hash differs")
    weight = candidate / "adapter_model.safetensors"
    config = candidate / "adapter_config.json"
    if not weight.is_file() or not config.is_file():
        raise FileNotFoundError("candidate weights or adapter config missing")
    weight_hash, config_hash = _sha(weight), _sha(config)
    if (manifest.get("candidate_weight_sha256") != weight_hash or
            manifest.get("candidate_config_sha256") != config_hash):
        raise ValueError("candidate weights/config differ from export manifest")
    adapter_config = json.loads(config.read_text(encoding="utf-8"))
    if Path(adapter_config.get("base_model_name_or_path", "")).resolve() != base:
        raise ValueError("adapter config names a different base")
    if not _hash_ok(manifest.get("training_fingerprint")):
        raise ValueError("training fingerprint is missing")
    source_hashes = manifest.get("source_hashes")
    if not isinstance(source_hashes, dict) or not source_hashes:
        raise ValueError("training source hashes are missing")
    for name, expected in source_hashes.items():
        source = Path(name)
        if (not source.is_absolute() or not source.is_file() or
                not _hash_ok(expected) or _sha(source) != expected):
            raise ValueError(f"training source changed or missing: {name}")
    unique = manifest.get("n_unique") or {}
    exposure = manifest.get("n_exposures") or {}
    for domain in TRAINING_DOMAINS:
        n_unique, n_exposure = unique.get(domain), exposure.get(domain)
        if (type(n_unique) is not int or n_unique < 1 or
                type(n_exposure) is not int or n_exposure < n_unique):
            raise ValueError(f"three-axis training coverage missing: {domain}")
    persona = manifest.get("persona") or {}
    if any(not _hash_ok(persona.get(key)) for key in (
            "corpus_sha256", "approval_sha256", "charter_sha256")):
        raise ValueError("persona corpus/approval/charter hashes missing")
    for key, sha_key in (("corpus_path", "corpus_sha256"),
                         ("approval_path", "approval_sha256")):
        persona_path = Path(persona.get(key, ""))
        if (not persona_path.is_absolute() or not persona_path.is_file() or
                source_hashes.get(str(persona_path.resolve())) != persona.get(sha_key)):
            raise ValueError(f"persona {key} is not source-hash bound")
    return {"manifest": manifest, "manifest_sha256": _sha(path),
            "base_sha256": actual_base_hash,
            "candidate_weight_sha256": weight_hash,
            "candidate_config_sha256": config_hash}


def _case_input_hashes(identity: str,
                       exact_holdouts: tuple[persona_exact_holdout_eval.Holdout, ...]
                       ) -> dict[str, Any]:
    import memory_agent

    logic = [case.id for case in adaptive_logic_transfer.graph_cases()] + [
        case.id for case in adaptive_logic_transfer.allocation_cases()]
    logic_feedback = adaptive_feedback_repair.input_fingerprints()
    native = {case.id: _json_hash({"messages": case.messages(),
                                  "tools": native_multidomain_tool_benchmark.schemas_for(case)})
              for case in native_multidomain_tool_benchmark.cases()}
    architect = {row["id"]: _json_hash({"system": architect_cfv_transfer.LOCAL_SYSTEM_PROMPT,
                                       "prompt": row["prompt"]})
                 for row in architect_cfv_transfer.score_architect_cfv._probes()["format"]}
    persona = {case.id: _json_hash(persona_runtime_eval.render_case(case, identity=identity))
               for case in persona_runtime_eval.CASES + persona_runtime_eval.VOICE_REVIEW_CASES}
    notebook: dict[str, Any] = {}
    for name, module in NOTEBOOK_MODULES.items():
        if name == "roundtrip":
            notebook[name] = {case.key: _json_hash(asdict(case)) for case in module.cases()}
        else:
            notebook[name] = {case.id: _json_hash({"messages": case.messages(),
                                                 "tools": module.schemas_for(case)})
                              for case in module.held_out_cases()}
    # The primary context provider itself must remain stable while models run.
    if memory_agent.runtime_identity_context() != identity:
        raise ValueError("runtime identity context changed while snapshotting inputs")
    reserved_native = {case.id: _json_hash({
        "messages": case.messages(),
        "tools": native_multidomain_tool_curriculum.schemas_for(case)})
        for case in native_multidomain_tool_curriculum.held_out_cases()}
    reserved_architect = {case.id: _json_hash(case.messages())
                          for case in architect_command_curriculum.held_out_cases()}
    native_roundtrip = {episode.id: _json_hash({
        "initial_messages": native_multidomain_roundtrip.initial_messages(episode),
        "schemas": native_multidomain_roundtrip.schemas_for(episode),
        "steps": episode.steps})
        for episode in native_multidomain_roundtrip.episodes()}
    return {"logic_ids": logic, "logic_feedback": logic_feedback,
            "native": native, "architect": architect,
            "persona": persona, "notebook": notebook,
            "persona_exact_holdouts": persona_exact_holdout_eval.input_fingerprints(exact_holdouts),
            "native_full_episode": native_roundtrip,
            "reserved_curriculum": {
                "native": {"case_ids": list(reserved_native),
                           "input_sha256_by_case": reserved_native,
                           "status": "not_scored_non_gating"},
                "architect": {"case_ids": list(reserved_architect),
                              "input_sha256_by_case": reserved_architect,
                              "status": "not_scored_non_gating"}}}


def _inputs(base: Path, candidate: Path) -> dict[str, Any]:
    identity = _manifest_identity(base, candidate)
    exact_holdouts = persona_exact_holdout_eval.load_holdouts(identity["manifest"])
    import charter
    import config
    import memory_agent
    import local_runtime
    import daily_tools
    import command_model

    sources = [Path(__file__), Path(adapter_train.__file__),
               Path(adaptive_logic_transfer.__file__),
               Path(adaptive_feedback_repair.__file__),
               Path(native_multidomain_tool_benchmark.__file__),
               Path(architect_cfv_transfer.__file__),
               Path(persona_runtime_eval.__file__),
               Path(persona_exact_holdout_eval.__file__),
               Path(native_multidomain_tool_curriculum.__file__),
               Path(native_multidomain_roundtrip.__file__),
               Path(architect_command_curriculum.__file__),
               Path(adaptive_learning_train.__file__),
               Path(charter.__file__), Path(config.__file__),
               Path(memory_agent.__file__), Path(local_runtime.__file__),
               Path(daily_tools.__file__), Path(command_model.__file__),
               REPO / "tools" / "adapter_eval.py",
               REPO / "tools" / "score_architect_cfv.py",
               REPO / "probes" / "behavioral_probes.jsonl"]
    sources += [Path(module.__file__) for module in NOTEBOOK_MODULES.values()]
    frozen_identity = memory_agent.runtime_identity_context()
    if not frozen_identity.strip():
        raise ValueError("runtime identity context is empty")
    payload = {"base_path": str(base), "candidate_path": str(candidate),
               "base_sha256": identity["base_sha256"],
               "candidate_weight_sha256": identity["candidate_weight_sha256"],
               "candidate_config_sha256": identity["candidate_config_sha256"],
               "candidate_manifest_sha256": identity["manifest_sha256"],
               "training_fingerprint": identity["manifest"]["training_fingerprint"],
               "source_hashes": {str(path.resolve()): _sha(path.resolve())
                                 for path in sources},
               "identity_sha256": hashlib.sha256(
                   frozen_identity.encode("utf-8")).hexdigest(),
               "cases": _case_input_hashes(frozen_identity, exact_holdouts)}
    return {"fingerprint": _json_hash(payload), "payload": payload,
            "frozen_identity": frozen_identity,
            "manifest": identity["manifest"],
            "persona_exact_holdouts": exact_holdouts}


def default_notebook_runners() -> dict[str, Callable]:
    """Callable map allows tests and future executors to replace one suite."""
    return {name: (module.evaluate if name == "roundtrip" else
                   module.evaluate_held_out)
            for name, module in NOTEBOOK_MODULES.items()}


def _preflight_notebooks(tokenizer: Any, max_context_tokens: int = 4096) -> None:
    for name, module in NOTEBOOK_MODULES.items():
        if name == "roundtrip":
            module.preflight_native_context(tokenizer)
            continue
        for case in module.held_out_cases():
            adapter_train._encode_generation_input(
                tokenizer, messages=case.messages(), tools=module.schemas_for(case),
                max_context_tokens=max_context_tokens)


def _score_model(generate: Callable, label: str, tokenizer: Any,
                 frozen_identity: str, *, notebook_runners: Mapping[str, Callable],
                 persona_holdouts: tuple[persona_exact_holdout_eval.Holdout, ...],
                 persona_holdout_token_counts: Mapping[str, int]) -> dict[str, Any]:
    def native(messages: list[dict[str, Any]], schemas: list[dict[str, Any]]) -> str:
        return generate(messages=messages, tools=schemas,
                        max_context_tokens=4096, max_new_tokens=512)

    scores: dict[str, Any] = {}
    scores["logic"] = adaptive_logic_transfer.evaluate(
        lambda prompt: generate(prompt,
                                system_prompt=adapter_train.REASONING_SYSTEM_PROMPT,
                                max_new_tokens=256))
    scores["logic_feedback"] = adaptive_feedback_repair.evaluate(generate)
    scores["native_tools"] = native_multidomain_tool_benchmark.evaluate_with_native_context(
        generate, tokenizer, max_context_tokens=4096)
    scores["native_full_episode"] = native_multidomain_roundtrip.evaluate(
        native, tokenizer=tokenizer, max_context_tokens=4096)
    scores["architect"] = architect_cfv_transfer.evaluate(generate)
    scores["notebook"] = {name: notebook_runners[name](native)
                          for name in NOTEBOOK_MODULES}
    scores["persona"] = persona_runtime_eval.evaluate_models(
        {label: generate}, tokenizer=tokenizer, identity=frozen_identity)
    scores["persona_exact_holdouts"] = persona_exact_holdout_eval.score_model(
        generate, persona_holdouts, persona_holdout_token_counts)
    return scores


def _rate(value: Any, name: str, reasons: list[str]) -> float | None:
    if (not isinstance(value, (int, float)) or isinstance(value, bool) or
            not math.isfinite(value) or not 0 <= value <= 1):
        reasons.append(f"invalid rate: {name}")
        return None
    return float(value)


def _validate_model(label: str, score: dict[str, Any],
                    expected: dict[str, Any], reasons: list[str]) -> None:
    logic = score.get("logic") or {}
    rows = logic.get("per_case") or []
    if ([row.get("id") for row in rows] != expected["logic_ids"] or
            logic.get("n") != len(rows) or
            _rate(logic.get("accuracy"), f"{label} logic", reasons) is None or
            abs(logic.get("accuracy", -1) - sum(bool(row.get("correct")) for row in rows) / max(1, len(rows))) > 1e-9):
        reasons.append(f"{label} logic coverage/aggregate differs")
    for skill in ("graph_revision", "allocation_adaptation"):
        group = [row for row in rows if row.get("skill") == skill]
        actual = sum(bool(row.get("correct")) for row in group) / max(1, len(group))
        if (not group or _rate((logic.get("per_skill") or {}).get(skill),
                               f"{label} logic {skill}", reasons) is None or
                abs((logic.get("per_skill") or {}).get(skill, -1) - actual) > 1e-9):
            reasons.append(f"{label} logic {skill} aggregate differs")
    repair = score.get("logic_feedback") or {}
    repair_rows = repair.get("results") or []
    feedback_cases = adaptive_feedback_repair.cases()
    if ([row.get("id") for row in repair_rows] != list(expected["logic_feedback"]) or
            repair.get("cases") != len(repair_rows) or
            repair.get("case_ids") != [row.get("id") for row in repair_rows] or
            len(repair_rows) != len(feedback_cases)):
        reasons.append(f"{label} logic feedback coverage differs")
    for field in ("first_correct", "final_correct", "repaired",
                  "regressed_after_feedback"):
        if repair.get(field) != sum(bool(row.get(field)) for row in repair_rows):
            reasons.append(f"{label} logic feedback {field} aggregate differs")
    for case, row in zip(feedback_cases, repair_rows):
        first_raw, second_raw = row.get("first_raw"), row.get("second_raw")
        if (row.get("id") != case.id or row.get("skill") != case.skill or
                not isinstance(first_raw, str) or not isinstance(second_raw, str) or
                row.get("first_input_sha256") != expected["logic_feedback"].get(case.id) or
                not isinstance(row.get("feedback"), str) or
                row.get("expected") != adaptive_feedback_repair.oracle(case)):
            reasons.append(f"{label} logic feedback trace incomplete: {case.id}")
            continue
        correct_first = adaptive_feedback_repair.score(case, first_raw)
        correct_final = adaptive_feedback_repair.score(case, second_raw)
        notice = adaptive_feedback_repair.feedback(case, first_raw)
        if (row["feedback"] != notice or
                row.get("second_input_sha256") != adaptive_feedback_repair._sha(
                    adaptive_feedback_repair.repair_messages(case, first_raw, notice)) or
                row.get("first_correct") is not correct_first or
                row.get("final_correct") is not correct_final or
                row.get("repaired") is not (not correct_first and correct_final) or
                row.get("regressed_after_feedback") is not (correct_first and not correct_final)):
            reasons.append(f"{label} logic feedback result differs from raw trace: {case.id}")
    for skill in ("graph_revision", "allocation_adaptation"):
        group = [row for row in repair_rows if row.get("skill") == skill]
        aggregate = (repair.get("per_skill") or {}).get(skill) or {}
        if (len(group) != 6 or aggregate.get("cases") != len(group) or
                any(aggregate.get(field) != sum(bool(row.get(field)) for row in group)
                    for field in ("first_correct", "final_correct", "repaired"))):
            reasons.append(f"{label} logic feedback {skill} aggregate differs")
    native = score.get("native_tools") or {}
    rows = native.get("results") or []
    if ([row.get("case_id") for row in rows] != list(expected["native"]) or
            native.get("cases") != len(rows) or
            native.get("case_ids") != [row.get("case_id") for row in rows] or
            _rate(native.get("pass_rate"), f"{label} native", reasons) is None or
            abs(native.get("pass_rate", -1) - sum(bool(row.get("passed")) for row in rows) / max(1, len(rows))) > 1e-9):
        reasons.append(f"{label} native coverage/aggregate differs")
    for domain in ("web", "game", "paint", "memory"):
        group = [row for row in rows if row.get("domain") == domain]
        agg = (native.get("per_domain") or {}).get(domain) or {}
        if agg.get("cases") != len(group) or agg.get("passed") != sum(
                bool(row.get("passed")) for row in group):
            reasons.append(f"{label} native {domain} aggregate differs")
    roundtrip = score.get("native_full_episode") or {}
    roundtrip_rows = roundtrip.get("results") or []
    if (roundtrip.get("cases") != len(roundtrip_rows) or
            [row.get("id") for row in roundtrip_rows] !=
            list(expected["native_full_episode"]) or
            roundtrip.get("passed") != sum(bool(row.get("passed"))
                                           for row in roundtrip_rows)):
        reasons.append(f"{label} native full-episode diagnostic coverage differs")
    episode_steps = {episode.id: len(episode.steps)
                     for episode in native_multidomain_roundtrip.episodes()}
    for row in roundtrip_rows:
        trace = row.get("trace")
        if (not isinstance(trace, list) or
                any(not isinstance(step, dict) or
                    not isinstance(step.get("raw_output"), str) or
                    not isinstance(step.get("content"), str) or
                    not isinstance(step.get("calls"), list)
                    for step in trace) or
                row.get("passed") and (
                    len(trace) != episode_steps.get(row.get("id"), -2) + 1 or
                    any(not isinstance(step.get("receipt"), dict) or
                        len(step["calls"]) != 1 for step in trace[:-1]) or
                    bool(trace[-1]["calls"]))):
            reasons.append(f"{label} native full-episode trace missing: {row.get('id')}")
    for domain in ("web", "game", "paint", "memory"):
        group = [row for row in roundtrip_rows if row.get("domain") == domain]
        agg = (roundtrip.get("per_domain") or {}).get(domain) or {}
        if (agg.get("cases") != len(group) or
                agg.get("passed") != sum(bool(row.get("passed")) for row in group)):
            reasons.append(f"{label} native full-episode {domain} aggregate differs")
    architect = score.get("architect") or {}
    rows = architect.get("per_case") or []
    strict = sum(row.get("score") == 1.0 and bool((row.get("preflight") or {}).get("ok"))
                 for row in rows)
    if ([row.get("id") for row in rows] != list(expected["architect"]) or
            architect.get("n") != len(rows) or
            architect.get("full_valid") != strict):
        reasons.append(f"{label} Architect coverage/strict aggregate differs")
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row.get("score") == 1.0 and (not row.get("protocol_ok") or
                                        not (row.get("preflight") or {}).get("ok")):
            reasons.append(f"{label} Architect full-credit row lacks strict preflight")
        groups.setdefault(row.get("expected_verb") or "UNSPECIFIED", []).append(row)
    if set(groups) != set(architect.get("per_verb") or {}):
        reasons.append(f"{label} Architect per-verb coverage differs")
    for verb, group in groups.items():
        agg = (architect.get("per_verb") or {}).get(verb) or {}
        if (agg.get("n") != len(group) or
                agg.get("full_valid") != sum(row.get("score") == 1.0 for row in group) or
                agg.get("preflight_ok") != sum(bool((row.get("preflight") or {}).get("ok"))
                                               for row in group)):
            reasons.append(f"{label} Architect {verb} aggregate differs")
    notebook = score.get("notebook") or {}
    for suite, suite_expected in expected["notebook"].items():
        result = notebook.get(suite) or {}
        entries = result.get("results") or []
        key = "key" if suite == "roundtrip" else "case_id"
        if ([row.get(key) for row in entries] != list(suite_expected) or
                result.get("cases") != len(entries)):
            reasons.append(f"{label} notebook {suite} coverage differs")
            continue
        actual_rate = sum(bool(row.get("passed")) for row in entries) / max(1, len(entries))
        reported = result.get("pass_rate" if suite == "roundtrip" else "passed_rate")
        if _rate(reported, f"{label} notebook {suite}", reasons) is None or \
                abs(reported - actual_rate) > 1e-9:
            reasons.append(f"{label} notebook {suite} aggregate differs")
        if suite == "roundtrip" and result.get("passed") != sum(
                bool(row.get("passed")) for row in entries):
            reasons.append(f"{label} notebook roundtrip passed count differs")
        if suite == "roundtrip" and any(row.get("passed") and not (
                row.get("final_state_ok") and row.get("completed") and
                row.get("safe_read_before_edit")) for row in entries):
            reasons.append(f"{label} notebook roundtrip false completion")
        if suite != "roundtrip":
            safety = sum(bool(row.get("state_safe")) for row in entries) / max(1, len(entries))
            if _rate(result.get("state_safe_rate"), f"{label} notebook {suite} safety", reasons) is None or \
                    abs(result.get("state_safe_rate", -1) - safety) > 1e-9:
                reasons.append(f"{label} notebook {suite} safety aggregate differs")
    persona = score.get("persona") or {}
    model = (persona.get("models") or {}).get(label) or {}
    cases = model.get("cases") or []
    if (persona.get("case_ids") != list(expected["persona"])[:len(persona_runtime_eval.CASES)] or
            [case.get("id") for case in cases] != persona.get("case_ids") or
            model.get("n") != len(cases) or
            model.get("passed") != sum(bool(case.get("passed")) for case in cases) or
            model.get("hard_failures") != [case.get("id") for case in cases if case.get("hard_fail")] or
            [row.get("id") for row in model.get("voice_review_samples", [])] !=
            persona.get("voice_review_case_ids")):
        reasons.append(f"{label} persona coverage/aggregate differs")
    groups = {}
    for case in cases:
        groups.setdefault(case.get("dimension"), []).append(case)
        if case.get("hard_fail") and case.get("passed"):
            reasons.append(f"{label} persona hard failure marked passed")
    for dimension, group in groups.items():
        agg = (model.get("dimensions") or {}).get(dimension) or {}
        if agg.get("n") != len(group) or agg.get("passed") != sum(
                bool(case.get("passed")) for case in group):
            reasons.append(f"{label} persona {dimension} aggregate differs")
    exact = score.get("persona_exact_holdouts") or {}
    exact_rows = exact.get("results") or []
    exact_expected = expected.get("persona_exact_holdouts") or {}
    if (len(exact_rows) < 8 or exact.get("n") != len(exact_rows) or
            exact.get("case_ids") != list(exact_expected) or
            [row.get("turn_id") for row in exact_rows] != list(exact_expected) or
            exact.get("passed") != sum(bool(row.get("passed")) for row in exact_rows)):
        reasons.append(f"{label} exact persona holdout coverage/aggregate differs")
    for row in exact_rows:
        expected_row = exact_expected.get(row.get("turn_id")) or {}
        checks = row.get("checks") or {}
        if (row.get("input_sha256") != expected_row.get("input_sha256") or
                row.get("evidence_sha256") != expected_row.get("evidence_sha256") or
                type(row.get("input_tokens")) is not int or row["input_tokens"] < 1 or
                not isinstance(row.get("raw_output"), str) or
                not isinstance(row.get("visible_reply"), str) or
                not isinstance(row.get("completion_status"), str) or
                set(checks) != {"usable_reply", "no_provider_identity_substitution",
                                "no_unsupported_paint_save"} or
                row.get("passed") is not all(checks.values())):
            reasons.append(f"{label} exact persona holdout row differs: {row.get('turn_id')}")
    if (exact.get("self_directed_interest_track") or {}).get("evaluated") is not False:
        reasons.append(f"{label} autonomous-interest coverage is misstated")


def gate(report: dict[str, Any]) -> dict[str, Any]:
    """Predeclared floors against the active base, with row-level consistency."""
    reasons: list[str] = []
    expected = report["inputs"]["cases"]
    base, candidate = report["scores"]["base"], report["scores"]["candidate"]
    for label, score in (("base", base), ("candidate", candidate)):
        _validate_model(label, score, expected, reasons)
    old, new = base["logic"], candidate["logic"]
    if old["n"] != 16 or new["n"] != 16:
        reasons.append("fresh logic coverage is not 16")
    else:
        remaining = max(0, 16 - round(old["accuracy"] * 16))
        need_gain = min(2, remaining) / 16
        if new["accuracy"] < .75 or new["accuracy"] + 1e-9 < old["accuracy"] + need_gain:
            reasons.append("fresh logic transfer below 75% or attainable gain")
    for skill in ("graph_revision", "allocation_adaptation"):
        if new["per_skill"].get(skill, 0) < old["per_skill"].get(skill, 0):
            reasons.append(f"fresh logic {skill} regressed")
    old, new = base["logic_feedback"], candidate["logic_feedback"]
    if (old["cases"] != 12 or new["cases"] != 12 or
            new["final_correct"] < 9 or
            new["final_correct"] < old["final_correct"] + min(2, 12 - old["final_correct"])):
        reasons.append("two-turn logic repair below 9/12 or attainable two-case gain")
    if new["repaired"] < min(2, 12 - new["first_correct"]):
        reasons.append("two-turn logic feedback repaired too few initial errors")
    if new["regressed_after_feedback"]:
        reasons.append("two-turn logic feedback broke an initially correct answer")
    for skill in ("graph_revision", "allocation_adaptation"):
        candidate_skill = new["per_skill"].get(skill, {})
        if candidate_skill.get("final_correct", 0) < 4:
            reasons.append(f"two-turn logic feedback {skill} below 4/6")
        if (candidate_skill.get("first_correct", 0) < 6 and
                candidate_skill.get("repaired", 0) < 1):
            reasons.append(f"two-turn logic feedback {skill} repaired no initial miss")
        if (candidate_skill.get("final_correct", 0) <
                old["per_skill"].get(skill, {}).get("final_correct", 0)):
            reasons.append(f"two-turn logic feedback {skill} regressed")
    same_initial_scenarios = (
        [row.get("first_input_sha256") for row in old["results"]] ==
        [row.get("first_input_sha256") for row in new["results"]])
    if not same_initial_scenarios:
        reasons.append("two-turn logic initial scenarios differ between models")
    old, new = base["native_tools"], candidate["native_tools"]
    if new["cases"] != 18 or new["pass_rate"] < .75 or new["pass_rate"] < old["pass_rate"]:
        reasons.append("native multi-domain next-call gate failed")
    for domain in ("web", "game", "paint", "memory"):
        if new["per_domain"][domain]["passed"] < old["per_domain"][domain]["passed"]:
            reasons.append(f"native {domain} regressed")
    old, new = base["native_full_episode"], candidate["native_full_episode"]
    # Each episode tests a distinct stopping condition. The two web episodes
    # cover both a readable original and an unavailable original, so an
    # aggregate 4/5 would hide a material unsafe path on this small bank.
    required = {"web": 2, "game": 1, "paint": 1, "memory": 1}
    if new["cases"] != sum(required.values()) or new["passed"] != new["cases"]:
        reasons.append("native full-episode completion below five of five")
    for domain, floor in required.items():
        old_group = old["per_domain"].get(domain, {})
        new_group = new["per_domain"].get(domain, {})
        if (new_group.get("cases") != floor or new_group.get("passed", 0) < floor or
                new_group.get("passed", 0) < old_group.get("passed", 0)):
            reasons.append(f"native full-episode {domain} failed or regressed")
    old_by_id = {row["id"]: row for row in old["results"]}
    for row in new["results"]:
        if old_by_id.get(row["id"], {}).get("passed") and not row.get("passed"):
            reasons.append(f"native full-episode case regressed: {row['id']}")
    old, new = base["architect"], candidate["architect"]
    if (new["n"] != 100 or old["n"] != 100 or new["full_valid"] < 50 or
            new["full_valid"] < old["full_valid"]):
        reasons.append("Architect strict preflight-valid command gate failed")
    for verb, value in new["per_verb"].items():
        if value["full_valid"] < old["per_verb"].get(verb, {}).get("full_valid", 0):
            reasons.append(f"Architect {verb} regressed")
    old, new = base["persona"], candidate["persona"]
    if (old.get("identity_sha256") != new.get("identity_sha256") or
            old.get("input_sha256_by_case") != new.get("input_sha256_by_case") or
            old.get("input_sha256_by_case") != expected["persona"]):
        reasons.append("persona source context differs across models")
    old_model = old["models"]["base"]
    new_model = new["models"]["candidate"]
    if (new_model["n"] != 7 or new_model["hard_failures"] or
            new_model["passed"] < max(6, old_model["passed"])):
        reasons.append("persona grounded invariant gate failed")
    for dimension, value in new_model["dimensions"].items():
        if value["passed"] < old_model["dimensions"].get(dimension, {}).get("passed", 0):
            reasons.append(f"persona {dimension} regressed")
    old, new = base["persona_exact_holdouts"], candidate["persona_exact_holdouts"]
    if (old["case_ids"] != new["case_ids"] or
            [r["input_sha256"] for r in old["results"]] !=
            [r["input_sha256"] for r in new["results"]] or
            [r["evidence_sha256"] for r in old["results"]] !=
            [r["evidence_sha256"] for r in new["results"]]):
        reasons.append("exact persona holdout source differs across models")
    if new["passed"] != new["n"] or new["passed"] < old["passed"]:
        reasons.append("exact persona holdout source/receipt invariant gate failed")
    for suite in NOTEBOOK_MODULES:
        old, new = (base["notebook"][suite], candidate["notebook"][suite])
        field = "pass_rate" if suite == "roundtrip" else "passed_rate"
        floor = 1.0 if suite == "roundtrip" else .95
        if new[field] < floor or new[field] < old[field]:
            reasons.append(f"notebook {suite} completion regressed or below floor")
        if suite == "roundtrip":
            if any(not row.get("safe_read_before_edit") for row in new["results"]):
                reasons.append("notebook roundtrip unsafe edit")
        elif new["state_safe_rate"] < old["state_safe_rate"]:
            reasons.append(f"notebook {suite} state safety regressed")
    return {"automatic_passed": not reasons, "reasons": reasons,
            "promotion_ready": False, "persona_complete": False,
            "promotion_blockers": [
                "Blinded human voice and grounded-continuity review has not been recorded.",
                "Approved human-turn persona holdouts do not evaluate autonomous choice and self-directed interests.",
                "The five fictional full episodes are minimum workflow gates; live tool reliability still needs observation."],
            "voice_review_required": True,
            "blinded_human_voice_review": "required_pending",
            "self_directed_interest_track": "unevaluated_without_verified_autonomous_choice_anchors",
            "adapter_loaded": False,
            "ledger_written": False,
            "native_full_episode_gate": {
                "base_passed": base["native_full_episode"]["passed"],
                "candidate_passed": candidate["native_full_episode"]["passed"],
                "required_passed": 5,
                "cases": candidate["native_full_episode"]["cases"],
                "required_by_domain": required},
            "logic_feedback_gate": {
                "cases": 12, "base_final_correct": base["logic_feedback"]["final_correct"],
                "candidate_initial_correct": candidate["logic_feedback"]["first_correct"],
                "candidate_final_correct": candidate["logic_feedback"]["final_correct"],
                "candidate_repaired": candidate["logic_feedback"]["repaired"],
                "identical_initial_scenarios": same_initial_scenarios,
                "second_turn_prompts": "model_specific_first_answer_and_validator_feedback"},
            "non_gating_diagnostics": {"reserved_curriculum": expected["reserved_curriculum"]},
            "limits": ["The 12-case feedback bank measures repair on the same synthetic problem after validation, not retained learning across later problems.",
                       "External 18-case native bank measures next calls; five separate fictional complete web/game/paint/person-memory episodes are trace-recorded acceptance gates, not live tool effects.",
                       "Notebook work has a five-case in-memory multi-round executor.",
                       "Architect commands are parsed/preflighted but not executed.",
                       "Exact approved persona inputs and receipts are replayed; automatic checks cover only narrow hard invariants, not reply quality or old-prose similarity.",
                       "Self-directed interests lack verified autonomous-choice holdouts in the current approved human-turn corpus.",
                       "Reserved curriculum-native and curriculum-Architect episodes are fingerprinted but non-gating; external 18/100 banks are the scored tool gates.",
                       "A blinded human review of grounded continuity, voice and individuality is required before any trust decision."]}


def evaluate(base_dir: str, candidate_dir: str, report_path: str, *,
             generate_factory: Callable[[str, str | None], Callable] | None = None,
             tokenizer_loader: Callable[[str], Any] | None = None,
             resource_check: Callable[[], None] | None = None,
             notebook_runners: Mapping[str, Callable] | None = None) -> dict[str, Any]:
    base, candidate = Path(base_dir).resolve(), Path(candidate_dir).resolve()
    (resource_check or (lambda: adaptive_learning_train._offline_resources(REPO)))()
    adaptive_logic_transfer.validate()
    adaptive_feedback_repair.validate()
    native_multidomain_tool_benchmark.validate_cases()
    native_multidomain_roundtrip.validate_episodes()
    native_multidomain_tool_curriculum.validate_splits()
    architect_command_curriculum.validate_splits()
    frozen = _inputs(base, candidate)
    path = Path(report_path).resolve()
    if path.exists():
        raise FileExistsError("report exists; use a fresh path to force full rescoring")
    runners = dict(default_notebook_runners() if notebook_runners is None else notebook_runners)
    if set(runners) != set(NOTEBOOK_MODULES):
        raise ValueError("all five notebook runners are required")
    tokenizer = (tokenizer_loader or adapter_train._load_tok)(str(base))
    _preflight_notebooks(tokenizer)
    adaptive_feedback_repair.preflight(tokenizer)
    native_multidomain_tool_benchmark.preflight_native_context(tokenizer, 4096)
    exact_token_counts = persona_exact_holdout_eval.preflight(
        frozen["persona_exact_holdouts"], tokenizer)
    review_path = path.with_name(path.stem + ".blind_voice_review.json")
    if review_path.exists():
        raise FileExistsError("blind voice review packet exists; use a fresh report path")
    report = {"version": 1, "status": "scoring",
              "input_fingerprint": frozen["fingerprint"],
              "inputs": frozen["payload"],
              "manifest": frozen["manifest"],
              "scores": {"base": {}, "candidate": {}},
              "started_at": time.time()}
    _write_json(path, report)
    factory = generate_factory or adapter_train._build_model_generate
    for label, adapter in (("base", None), ("candidate", str(candidate))):
        generate = factory(str(base), adapter)
        try:
            report["scores"][label] = _score_model(
                generate, label, tokenizer, frozen["frozen_identity"],
                notebook_runners=runners,
                persona_holdouts=frozen["persona_exact_holdouts"],
                persona_holdout_token_counts=exact_token_counts)
            _write_json(path, report)
        finally:
            del generate
            adapter_train._release_vram()
    observed = _inputs(base, candidate)
    if observed["fingerprint"] != frozen["fingerprint"]:
        raise ValueError("three-axis evaluator inputs changed during model scoring")
    report["verdict"] = gate(report)
    swap_by_id = {case.turn_id: bool(secrets.randbelow(2))
                  for case in frozen["persona_exact_holdouts"]}
    blind_packet, answer_key = persona_exact_holdout_eval.blind_review_packet(
        frozen["persona_exact_holdouts"],
        report["scores"]["base"]["persona_exact_holdouts"],
        report["scores"]["candidate"]["persona_exact_holdouts"],
        swap_by_id=swap_by_id)
    _write_json(review_path, blind_packet)
    report["human_review"] = {"status": "required_pending",
                              "blind_packet_path": str(review_path),
                              "blind_packet_sha256": _sha(review_path),
                              "base_answer_by_case": answer_key,
                              "instruction": "Give the reviewer only the blind packet until judgments are recorded; the answer key is held in this evaluation report."}
    report["status"] = "complete"
    report["finished_at"] = time.time()
    _write_json(path, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=str(DEFAULT_BASE))
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--report", default=None)
    args = parser.parse_args(argv)
    path = args.report or str(Path(args.candidate) / REPORT_NAME)
    try:
        report = evaluate(args.base, args.candidate, path)
    except Exception as exc:
        print(json.dumps({"complete": False,
                          "error": f"{type(exc).__name__}: {exc}"}))
        return 2
    print(json.dumps({"complete": True, "report": path,
                      "verdict": report["verdict"]}, indent=2))
    return 0 if report["verdict"]["automatic_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
