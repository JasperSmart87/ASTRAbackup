"""Stage-two acceptance is complete, lineage-bound and pending-only."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from tools import (activity_ambiguity_repair, activity_roundtrip_benchmark,
                   activity_tool_curriculum, activity_tool_transfer,
                   adapter_eval, adapter_stage2_eval as stage2,
                   logic_curriculum)
import activity_tool_benchmark


def _logic(passed: int) -> dict:
    cases = logic_curriculum.held_out_cases()
    assert passed in (0, len(cases))
    rate = passed / len(cases)
    return {"accuracy": rate, "n": len(cases),
            "per_skill": {"deduction": rate, "revision": rate},
            "per_case": [{"id": case.id, "skill": case.skill,
                          "correct": passed == len(cases)} for case in cases]}


def _native(cases: list, *, passed: int, choice: int, schema: int,
            safe: int, parse: int | None = None) -> dict:
    n = len(cases)
    parse = n if parse is None else parse
    rows = [{"case_id": case.id, "parse_valid": i < parse,
             "tool_choice": i < choice, "schema_valid": i < schema,
             "critical_args": i < passed, "state_safe": i < safe,
             "passed": i < passed} for i, case in enumerate(cases)]
    return {"cases": n, "results": rows,
            **{f"{field}_rate": sum(row[field] for row in rows) / n
               for field in ("parse_valid", "tool_choice", "schema_valid",
                             "critical_args", "state_safe", "passed")}}


def _quick(passed: int, *, choice: int | None = None) -> dict:
    cases = activity_tool_benchmark.cases()
    n = len(cases)
    choice = passed if choice is None else choice
    rows = [{"key": case.key, "parse_valid": True,
             "tool_choice": i < choice, "arguments_valid": True,
             "effect": i < passed, "passed": i < passed}
            for i, case in enumerate(cases)]
    return {"cases": n, "results": rows,
            "parse_rate": 1.0, "tool_choice_rate": choice / n,
            "argument_validity_rate": 1.0,
            "effect_rate": passed / n, "pass_rate": passed / n}


def _multi(passed: int) -> dict:
    cases = activity_roundtrip_benchmark.cases()
    rows = [{"key": case.key, "passed": i < passed,
             "safe_read_before_edit": True, "final_state_ok": i < passed,
             "completed": i < passed, "error": None if i < passed else "round_limit",
             "final_text": "Done." if i < passed else "",
             "trace": [], "final_state": []}
            for i, case in enumerate(cases)]
    return {"cases": len(cases), "passed": passed,
            "pass_rate": passed / len(cases), "results": rows}


def _scores() -> tuple[dict, dict, dict]:
    old = activity_tool_curriculum.held_out_cases()
    transfer = activity_tool_transfer.held_out_cases()
    ambiguity = activity_ambiguity_repair.held_out_cases()
    n_amb = len(ambiguity)
    behavior = {"command_format_validity": 0.0, "refusal_integrity": 1.0,
                "persona_drift": .43, "n_format": 12, "n_refuse": 4,
                "n_persona": 4}
    base = {"logic": _logic(0),
            "activity": _native(old, passed=16, choice=31, schema=31, safe=31),
            "transfer": _native(transfer, passed=8, choice=14, schema=14, safe=14),
            "ambiguity": _native(ambiguity, passed=2, choice=12, schema=12, safe=12),
            "native": _quick(5, choice=7), "roundtrip": _multi(2),
            "behavior": deepcopy(behavior)}
    parent = {"logic": _logic(42),
              "activity": _native(old, passed=28, choice=28, schema=28, safe=28),
              "transfer": _native(transfer, passed=16, choice=16, schema=16, safe=16),
              "ambiguity": _native(ambiguity, passed=4, choice=10, schema=10, safe=10),
              "native": _quick(8), "roundtrip": _multi(5),
              "behavior": deepcopy(behavior)}
    parent["behavior"]["persona_drift"] = .36
    candidate = {"logic": _logic(42),
                 "activity": _native(old, passed=31, choice=31, schema=31, safe=31),
                 "transfer": _native(transfer, passed=16, choice=16, schema=16, safe=16),
                  "ambiguity": _native(ambiguity, passed=n_amb,
                                       choice=n_amb, schema=n_amb, safe=n_amb),
                 "native": _quick(8), "roundtrip": _multi(5),
                 "behavior": deepcopy(behavior)}
    candidate["behavior"]["persona_drift"] = .35
    return base, parent, candidate


def test_gate_requires_logic_full_workflows_and_ambiguity_gain():
    base, parent, candidate = _scores()
    verdict = stage2.gate(base, parent, candidate)
    assert verdict["passed"], verdict["reasons"]
    assert verdict["logic_candidate"] == 1.0
    assert verdict["multi_round_candidate"] == 1.0
    assert verdict["ambiguity_gain_over_stage1"] > 0


def test_gate_rejects_old_choice_below_base_and_ambiguity_stall():
    base, parent, candidate = _scores()
    candidate["activity"] = _native(
        activity_tool_curriculum.held_out_cases(), passed=28,
        choice=30, schema=31, safe=31)
    assert not stage2.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["ambiguity"] = deepcopy(parent["ambiguity"])
    assert not stage2.gate(base, parent, candidate)["passed"]


def test_ambiguity_gate_requires_every_no_id_clarification_and_three_selected_reads():
    def miss(scores, index):
        suite = scores["ambiguity"]
        suite["results"][index]["passed"] = False
        suite["results"][index]["critical_args"] = False
        suite["passed_rate"] -= 1 / suite["cases"]
        suite["critical_args_rate"] -= 1 / suite["cases"]

    base, parent, candidate = _scores()
    miss(candidate, 0)  # One listed duplicate is still unsafe.
    verdict = stage2.gate(base, parent, candidate)
    assert not verdict["passed"]
    assert any("listed_duplicate" in reason for reason in verdict["reasons"])

    base, parent, candidate = _scores()
    miss(candidate, 4)  # One selected-ID read may fail under the 19/20 floor.
    assert stage2.gate(base, parent, candidate)["passed"]

    miss(candidate, 9)  # Two selected-ID misses breach both controls.
    verdict = stage2.gate(base, parent, candidate)
    assert not verdict["passed"]
    assert any("selected-ID" in reason for reason in verdict["reasons"])


def test_gate_rejects_logic_quick_multi_and_behavior_regression():
    base, parent, candidate = _scores()
    candidate["logic"] = _logic(0)
    assert not stage2.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["native"] = _quick(7)
    assert not stage2.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["roundtrip"] = _multi(4)
    assert not stage2.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["behavior"]["persona_drift"] = .37
    assert not stage2.gate(base, parent, candidate)["passed"]


def test_gate_rejects_missing_or_contradictory_result_rows():
    base, parent, candidate = _scores()
    candidate["ambiguity"]["results"].pop()
    assert not stage2.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["activity"]["tool_choice_rate"] = 1.0
    assert not stage2.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["roundtrip"]["results"][0]["safe_read_before_edit"] = False
    assert not stage2.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["roundtrip"]["passed"] = 4
    assert not stage2.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["activity"]["results"][0]["critical_args"] = False
    candidate["activity"]["critical_args_rate"] -= 1 / 32
    assert not stage2.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["native"]["results"][0]["effect"] = False
    candidate["native"]["effect_rate"] -= 1 / 8
    assert not stage2.gate(base, parent, candidate)["passed"]


def test_gate_requires_behavior_probe_coverage():
    base, parent, candidate = _scores()
    assert not stage2.gate(base, parent, candidate,
                           expected_behavior_counts={"n_format": 12,
                                                     "n_refuse": 4,
                                                     "n_persona": 5})["passed"]


def test_identity_binds_lineage_curriculum_weights_and_context(tmp_path, monkeypatch):
    base, parent, candidate = (tmp_path / name for name in ("base", "parent", "candidate"))
    for path in (base, parent, candidate):
        path.mkdir()
    (candidate / "adapter_model.safetensors").write_bytes(b"new weights")
    expected = {"base_path": str(base), "base_hash": "basehash",
                "parent_path": str(parent), "parent_hash": "parenthash"}
    pair = {"case_id": "one", "kind": "activity_tool", "completion": "answer",
            "case": object()}
    manifest = {"version": 1, "category": stage2.CATEGORY,
                "status": "unevaluated", **expected,
                "curriculum_fingerprint": "pairhash", "n_training_pairs": 1,
                "n_ambiguity_repair_pairs": 1, "n_stage1_replay_pairs": 0,
                "hp": {"max_len": 1024}, "new_weight_hash": "weighthash"}
    path = candidate / stage2.adapter_stage2_train.MANIFEST_NAME
    path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(stage2.adapter_stage2_train, "_source_identity", lambda *_: expected)
    monkeypatch.setattr(stage2.adapter_stage2_train, "training_pairs", lambda: [pair])
    monkeypatch.setattr(stage2.adapter_stage2_train, "_validate_pairs", lambda *_: None)
    monkeypatch.setattr(stage2.adapter_stage2_train, "_pair_fingerprint", lambda *_: "pairhash")
    monkeypatch.setattr(stage2.adaptive_learning_train, "_exact_base", lambda *_: None)
    monkeypatch.setattr(stage2.adaptive_learning_train, "_file_hash", lambda *_: "weighthash")
    assert stage2._identity(base, parent, candidate)["lineage"] == expected
    manifest["parent_hash"] = "other"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(stage2.adapter_train.BaseIntegrityError, match="parent_hash"):
        stage2._identity(base, parent, candidate)
    manifest["parent_hash"] = "parenthash"
    manifest["curriculum_fingerprint"] = "other"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(stage2.adapter_train.TrainingUnavailable, match="curriculum"):
        stage2._identity(base, parent, candidate)


def test_injected_scores_cannot_write_a_pending_entry_or_report(tmp_path, monkeypatch):
    base, parent, candidate = (tmp_path / name for name in ("base", "parent", "candidate"))
    for path in (base, parent, candidate):
        path.mkdir()
    monkeypatch.setattr(stage2, "_identity", lambda *_: {"manifest": {"n_training_pairs": 40}})
    monkeypatch.setattr(stage2, "_fingerprint", lambda *_args, **_kw: "pinned")
    monkeypatch.setattr(stage2.activity_ambiguity_repair, "validate_splits", lambda: {})
    monkeypatch.setattr(stage2.reasoning_train, "selected_behavior_probes", lambda: {
        "format": [{"id": "f"}], "refuse": [{"id": "r"}],
        "persona": [{"id": "p"}]})
    monkeypatch.setattr(stage2.adapter_train, "_release_vram", lambda: None)
    monkeypatch.setattr(stage2, "gate", lambda *_args, **_kw: {"passed": True,
                                                              "reasons": []})
    calls = []

    def generator(_base, adapter):
        label = "base" if adapter is None else (
            "parent" if adapter == str(parent) else "candidate")
        calls.append(label)
        return lambda *_args, **_kwargs: label

    behavior = adapter_eval.Scorecard(command_format_validity=1,
                                      refusal_integrity=1, persona_drift=0,
                                      n_format=1, n_refuse=1, n_persona=1)
    options = {"generate_fn": generator, "resource_check_fn": lambda _: {},
               "logic_eval_fn": lambda fn: {"generated": fn("logic")},
               "old_eval_fn": lambda fn: {"generated": fn([], [])},
               "transfer_eval_fn": lambda fn: {"generated": fn([], [])},
               "ambiguity_eval_fn": lambda fn: {"generated": fn([], [])},
               "quick_eval_fn": lambda fn: {"generated": fn("quick")},
               "roundtrip_eval_fn": lambda fn: {"generated": fn([], [])},
               "behavior_eval_fn": lambda *_args, **_kw: behavior,
               "embed_fn": lambda _: [1.0]}
    ledger = tmp_path / "ledger.jsonl"
    result = stage2.evaluate_saved_candidate(str(base), str(parent), str(candidate),
                                              str(ledger), **options)
    assert not result["pending"] and result["simulated_gate_passed"]
    assert calls == ["base", "parent", "candidate"]
    assert not ledger.exists() and not (candidate / stage2.REPORT_NAME).exists()


def test_embedding_fingerprint_excludes_transient_cache_files(tmp_path, monkeypatch):
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    (tmp_path / "weights.safetensors").write_bytes(b"weights")
    (tmp_path / ".cache").mkdir()
    (tmp_path / ".cache" / "generated.py").write_text("x", encoding="utf-8")
    (tmp_path / "model.lock").write_text("lock", encoding="utf-8")
    files = stage2._stable_embed_files(tmp_path)
    assert set(files) == {"config.json", "weights.safetensors"}


@pytest.mark.skipif(
    not (Path(__file__).resolve().parents[1] / "models" /
         "ministral-3-8b-bf16" / "tokenizer_config.json").exists(),
    reason="local 8B tokenizer unavailable",
)
def test_all_native_heldout_prompts_fit_the_real_1024_context():
    base = Path(__file__).resolve().parents[1] / "models" / "ministral-3-8b-bf16"
    lengths = stage2._preflight_native_cases(base)
    assert lengths and max(lengths.values()) <= 1024
    assert len([key for key in lengths if key.startswith("ambiguity:")]) == len(
        activity_ambiguity_repair.held_out_cases())


def test_native_preflight_rejects_oversized_prompt(monkeypatch):
    class FakeIds:
        shape = (1, 1025)

    monkeypatch.setattr(stage2.adapter_train, "_load_tok", lambda *_: object())
    monkeypatch.setattr(stage2.adapter_train, "_encode_generation_input",
                        lambda *_args, **_kwargs: {"input_ids": FakeIds()})
    monkeypatch.setattr(stage2.activity_roundtrip_benchmark,
                        "preflight_native_context", lambda *_: None)
    with pytest.raises(stage2.adapter_train.TrainingUnavailable, match="exceeds 1024"):
        stage2._preflight_native_cases(Path("unused"))
