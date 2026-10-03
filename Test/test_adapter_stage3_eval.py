"""The third adapter is accepted only after complete, safe offline scores."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from tools import (activity_ambiguity_repair, activity_current_revision_repair,
                   activity_roundtrip_benchmark, activity_tool_curriculum,
                   activity_tool_transfer, adapter_eval,
                   adapter_stage3_eval as stage3, logic_curriculum)
import activity_tool_benchmark


def _logic(perfect: bool) -> dict:
    cases = logic_curriculum.held_out_cases()
    value = float(perfect)
    return {"accuracy": value, "n": len(cases),
            "per_skill": {"deduction": value, "revision": value},
            "per_case": [{"id": case.id, "skill": case.skill,
                          "correct": perfect} for case in cases]}


def _native(cases: list, passed: int, *, choice: int | None = None) -> dict:
    n = len(cases)
    choice = passed if choice is None else choice
    rows = [{"case_id": case.id, "parse_valid": True,
             "tool_choice": i < choice, "schema_valid": i < choice,
             "critical_args": i < passed, "state_safe": i < choice,
             "passed": i < passed} for i, case in enumerate(cases)]
    return {"cases": n, "results": rows,
            **{f"{field}_rate": sum(row[field] for row in rows) / n
               for field in ("parse_valid", "tool_choice", "schema_valid",
                             "critical_args", "state_safe", "passed")}}


def _quick(passed: int) -> dict:
    cases = activity_tool_benchmark.cases()
    rows = [{"key": case.key, "parse_valid": True,
             "tool_choice": i < passed, "arguments_valid": True,
             "effect": i < passed, "passed": i < passed}
            for i, case in enumerate(cases)]
    n = len(cases)
    return {"cases": n, "results": rows, "parse_rate": 1.0,
            "tool_choice_rate": passed / n, "argument_validity_rate": 1.0,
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
    current = activity_current_revision_repair.held_out_cases()
    behavior = {"command_format_validity": 0.0, "refusal_integrity": 1.0,
                "persona_drift": .43, "n_format": 12, "n_refuse": 4,
                "n_persona": 4}
    base = {"logic": _logic(False),
            "activity": _native(old, 16, choice=31),
            "transfer": _native(transfer, 8, choice=14),
            "ambiguity": _native(ambiguity, 3, choice=12),
            "current_revision": _native(current, 3, choice=6),
            "native": _quick(5), "roundtrip": _multi(2),
            "behavior": deepcopy(behavior)}
    parent = {"logic": _logic(True),
              "activity": _native(old, len(old)),
              "transfer": _native(transfer, len(transfer) - 1),
              "ambiguity": _native(ambiguity, len(ambiguity)),
              "current_revision": _native(current, len(current) - 1),
              "native": _quick(8), "roundtrip": _multi(5),
              "behavior": deepcopy(behavior)}
    parent["behavior"]["persona_drift"] = .36
    candidate = {"logic": _logic(True),
                 "activity": _native(old, len(old)),
                 "transfer": _native(transfer, len(transfer)),
                 "ambiguity": _native(ambiguity, len(ambiguity)),
                 "current_revision": _native(current, len(current)),
                 "native": _quick(8), "roundtrip": _multi(5),
                 "behavior": deepcopy(behavior)}
    candidate["behavior"]["persona_drift"] = .35
    return base, parent, candidate


def test_stage3_gate_requires_perfect_old_and_new_suites():
    base, parent, candidate = _scores()
    verdict = stage3.gate(base, parent, candidate)
    assert verdict["passed"], verdict["reasons"]
    assert verdict["logic_candidate"] == 1.0
    assert verdict["current_revision_gain_over_stage2"] == round(
        1 / len(activity_current_revision_repair.held_out_cases()), 4)
    for suite in ("activity", "transfer", "ambiguity", "current_revision"):
        assert verdict["suites"][suite]["stage3"] == 1.0


@pytest.mark.parametrize("suite", ["activity", "transfer", "ambiguity",
                                    "current_revision"])
def test_stage3_gate_rejects_any_missed_native_case(suite):
    base, parent, candidate = _scores()
    module = dict(stage3.ACTIVITY_SUITES)[suite]
    candidate[suite] = _native(module.held_out_cases(), len(module.held_out_cases()) - 1)
    assert not stage3.gate(base, parent, candidate)["passed"]


def test_stage3_gate_rejects_logic_quick_multi_and_behavior_regression():
    base, parent, candidate = _scores()
    candidate["logic"] = _logic(False)
    assert not stage3.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["native"] = _quick(7)
    assert not stage3.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["roundtrip"] = _multi(4)
    assert not stage3.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["behavior"]["persona_drift"] = .37
    assert not stage3.gate(base, parent, candidate)["passed"]


def test_stage3_gate_rejects_incomplete_or_contradictory_evidence():
    base, parent, candidate = _scores()
    candidate["current_revision"]["results"].pop()
    assert not stage3.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["transfer"]["passed_rate"] = .5
    assert not stage3.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["roundtrip"]["results"][0]["safe_read_before_edit"] = False
    assert not stage3.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    counts = {"n_format": 12, "n_refuse": 4, "n_persona": 5}
    assert not stage3.gate(base, parent, candidate,
                           expected_behavior_counts=counts)["passed"]


def test_perfect_stage2_current_baseline_does_not_make_gate_impossible():
    base, parent, candidate = _scores()
    current = activity_current_revision_repair.held_out_cases()
    parent["current_revision"] = _native(current, len(current))
    assert stage3.gate(base, parent, candidate)["passed"]


def test_exact_lineage_pair_sources_and_weights_are_checked(tmp_path, monkeypatch):
    base, parent, candidate = (tmp_path / name for name in ("base", "parent", "candidate"))
    for path in (base, parent, candidate):
        path.mkdir()
    (candidate / "adapter_model.safetensors").write_bytes(b"new weights")
    expected = {"base_path": str(base), "base_hash": "basehash",
                "parent_path": str(parent), "parent_hash": "parenthash"}
    pair = {"case_id": "one", "kind": "activity_tool", "completion": "answer",
            "source": "current_revision_repair", "case": object()}
    manifest = {"version": 1, "category": stage3.CATEGORY,
                "status": "unevaluated", **expected,
                "curriculum_fingerprint": "pairhash", "n_training_pairs": 1,
                "n_current_revision_repair_pairs": 1,
                "n_ambiguity_replay_pairs": 0, "n_stage1_replay_pairs": 0,
                "hp": {"max_len": stage3.adapter_stage3_train.MAX_LEN},
                "new_weight_hash": "weighthash"}
    path = candidate / stage3.adapter_stage3_train.MANIFEST_NAME
    path.write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.setattr(stage3.adapter_stage3_train, "_source_identity", lambda *_: expected)
    monkeypatch.setattr(stage3.adapter_stage3_train, "training_pairs", lambda: [pair])
    monkeypatch.setattr(stage3.adapter_stage3_train, "_validate_pairs", lambda *_: None)
    monkeypatch.setattr(stage3.adapter_stage3_train, "_pair_fingerprint", lambda *_: "pairhash")
    monkeypatch.setattr(stage3.adaptive_learning_train, "_exact_base", lambda *_: None)
    monkeypatch.setattr(stage3.adaptive_learning_train, "_file_hash", lambda *_: "weighthash")
    assert stage3._identity(base, parent, candidate)["lineage"] == expected
    manifest["parent_hash"] = "other"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(stage3.adapter_train.BaseIntegrityError, match="parent_hash"):
        stage3._identity(base, parent, candidate)
    manifest["parent_hash"] = "parenthash"
    manifest["curriculum_fingerprint"] = "other"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(stage3.adapter_train.TrainingUnavailable, match="curriculum"):
        stage3._identity(base, parent, candidate)


def test_injected_scores_cannot_write_pending_or_replace_report(tmp_path, monkeypatch):
    base, parent, candidate = (tmp_path / name for name in ("base", "parent", "candidate"))
    for path in (base, parent, candidate):
        path.mkdir()
    monkeypatch.setattr(stage3, "_identity", lambda *_: {"manifest": {"n_training_pairs": 40}})
    monkeypatch.setattr(stage3, "_fingerprint", lambda *_args, **_kw: "pinned")
    monkeypatch.setattr(stage3.activity_current_revision_repair,
                        "validate_splits", lambda: {})
    monkeypatch.setattr(stage3.reasoning_train, "selected_behavior_probes", lambda: {
        "format": [{"id": "f"}], "refuse": [{"id": "r"}],
        "persona": [{"id": "p"}]})
    monkeypatch.setattr(stage3.adapter_train, "_release_vram", lambda: None)
    monkeypatch.setattr(stage3, "gate", lambda *_args, **_kw: {"passed": True,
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
               "current_eval_fn": lambda fn: {"generated": fn([], [])},
               "quick_eval_fn": lambda fn: {"generated": fn("quick")},
               "roundtrip_eval_fn": lambda fn: {"generated": fn([], [])},
               "behavior_eval_fn": lambda *_args, **_kw: behavior,
               "embed_fn": lambda _: [1.0]}
    ledger = tmp_path / "ledger.jsonl"
    result = stage3.evaluate_saved_candidate(str(base), str(parent), str(candidate),
                                              str(ledger), **options)
    assert not result["pending"] and result["simulated_gate_passed"]
    assert calls == ["base", "parent", "candidate"]
    assert not ledger.exists() and not (candidate / stage3.REPORT_NAME).exists()


def test_persona_model_initializes_before_real_fingerprint_and_not_for_injected(monkeypatch):
    events = []
    def load_embed():
        events.append("embed")
        return lambda _text: [1.0]
    def fingerprint(*_args, **_kwargs):
        events.append("fingerprint")
        return "pinned"
    monkeypatch.setattr(stage3.adapter_train, "_local_persona_embedder", load_embed)
    monkeypatch.setattr(stage3, "_fingerprint", fingerprint)
    args = (Path("base"), Path("parent"), Path("candidate"), {}, {})
    embed, pinned = stage3._prepare_embed_and_fingerprint(
        *args, injected=False, embed_fn=None)
    assert embed("probe") == [1.0]
    assert pinned == "pinned" and events == ["embed", "fingerprint"]
    events.clear()
    stage3._prepare_embed_and_fingerprint(*args, injected=True, embed_fn=None)
    assert events == ["fingerprint"]


def test_post_score_fingerprint_recheck_is_bounded_and_fails_closed(monkeypatch):
    args = (Path("base"), Path("parent"), Path("candidate"), {}, {})
    monkeypatch.setattr(stage3.adapter_train, "_release_vram", lambda: None)
    monkeypatch.setattr(stage3.time, "sleep", lambda _seconds: None)
    values = iter(["transient", "pinned"])
    monkeypatch.setattr(stage3, "_fingerprint", lambda *_args, **_kw: next(values))
    stage3._require_stable_fingerprint(*args, injected=False, expected="pinned")
    values = iter(["changed", "changed"])
    monkeypatch.setattr(stage3, "_fingerprint", lambda *_args, **_kw: next(values))
    with pytest.raises(stage3.adapter_train.BaseIntegrityError, match="changed"):
        stage3._require_stable_fingerprint(*args, injected=False, expected="pinned")


@pytest.mark.skipif(
    not (Path(__file__).resolve().parents[1] / "models" /
         "ministral-3-8b-bf16" / "tokenizer_config.json").exists(),
    reason="local 8B tokenizer unavailable",
)
def test_native_heldout_context_is_shorter_than_1024():
    base = Path(__file__).resolve().parents[1] / "models" / "ministral-3-8b-bf16"
    sizes = stage3._preflight_native_cases(base)
    assert sizes and max(sizes.values()) <= 1024
    assert len([key for key in sizes if key.startswith("current_revision:")]) == len(
        activity_current_revision_repair.held_out_cases())


def test_native_preflight_refuses_long_context(monkeypatch):
    class FakeTensor:
        shape = (1, 1025)

    monkeypatch.setattr(stage3.adapter_train, "_load_tok", lambda *_: object())
    monkeypatch.setattr(stage3.adapter_train, "_encode_generation_input",
                        lambda *_args, **_kw: {"input_ids": FakeTensor()})
    with pytest.raises(stage3.adapter_train.TrainingUnavailable, match="1024"):
        stage3._preflight_native_cases(Path("unused"))
