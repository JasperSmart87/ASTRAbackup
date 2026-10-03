"""The continuation gate rejects the exact regressions seen in the parent."""
from copy import deepcopy
import pytest

from adapter_ledger_io import AdapterLedger
from tools import adapter_eval

from tools import (activity_tool_curriculum, activity_tool_transfer,
                   adapter_continue_eval as continuation_gate,
                   activity_roundtrip_benchmark, logic_curriculum)
import activity_tool_benchmark


def _logic(rate):
    return {"accuracy": rate, "n": len(logic_curriculum.held_out_cases()),
            "per_skill": {"deduction": rate, "revision": rate},
            "per_case": [{"id": case.id, "skill": case.skill,
                          "correct": bool(rate)}
                         for case in logic_curriculum.held_out_cases()]}


def _activity(cases, passed, choice, schema, safe):
    return {"cases": len(cases),
            "results": [{"case_id": case.id, "parse_valid": True,
                         "tool_choice": i < round(choice * len(cases)),
                         "schema_valid": i < round(schema * len(cases)),
                         "critical_args": i < round(passed * len(cases)),
                         "state_safe": i < round(safe * len(cases)),
                         "passed": i < round(passed * len(cases))}
                        for i, case in enumerate(cases)],
            "parse_valid_rate": 1.0, "tool_choice_rate": choice,
            "schema_valid_rate": schema, "critical_args_rate": passed,
            "state_safe_rate": safe, "passed_rate": passed}


def _quick(passed, choice):
    return {"cases": len(activity_tool_benchmark.cases()),
            "results": [{"key": case.key, "parse_valid": True,
                         "tool_choice": i < round(choice * len(activity_tool_benchmark.cases())),
                         "arguments_valid": True,
                         "effect": i < round(passed * len(activity_tool_benchmark.cases())),
                         "passed": i < round(passed * len(activity_tool_benchmark.cases()))}
                        for i, case in enumerate(activity_tool_benchmark.cases())],
            "parse_rate": 1.0, "tool_choice_rate": choice,
            "argument_validity_rate": 1.0, "effect_rate": passed,
            "pass_rate": passed}


def _multi(passed):
    cases = activity_roundtrip_benchmark.cases()
    return {"cases": len(cases), "pass_rate": passed,
            "results": [{"key": case.key,
                         "passed": i < round(passed * len(cases)),
                         "safe_read_before_edit": True}
                        for i, case in enumerate(cases)]}


def _scores():
    old = activity_tool_curriculum.held_out_cases()
    transfer = activity_tool_transfer.held_out_cases()
    behavior = {"command_format_validity": 0.0, "refusal_integrity": 1.0,
                "persona_drift": .43, "n_format": 12, "n_refuse": 4,
                "n_persona": 4}
    base = {"logic": _logic(0), "activity": _activity(old, .5, .96875, .96875, .96875),
            "transfer": _activity(transfer, .25, .75, .75, .75),
            "native": _quick(.625, .875), "roundtrip": _multi(.4),
            "behavior": deepcopy(behavior)}
    parent = {"logic": _logic(1), "activity": _activity(old, .75, .75, .78125, .75),
              "transfer": _activity(transfer, .25, .75, .75, .75),
              "native": _quick(.5, .5), "roundtrip": _multi(.2),
              "behavior": deepcopy(behavior)}
    candidate = {"logic": _logic(1),
                 "activity": _activity(old, .875, 1, 1, 1),
                 "transfer": _activity(transfer, .5, .875, .875, .875),
                 "native": _quick(.75, 1.0), "roundtrip": _multi(1.0),
                 "behavior": deepcopy(behavior)}
    candidate["behavior"]["persona_drift"] = .35
    return base, parent, candidate


def test_gate_requires_repaired_tools_and_preserved_logic():
    base, parent, candidate = _scores()
    verdict = continuation_gate.gate(base, parent, candidate)
    assert verdict["passed"], verdict["reasons"]
    assert verdict["old_activity_gain_over_base"] == .375
    assert verdict["aspirational_0_30_tool_gain_reached"]
    assert verdict["transfer_gain_over_parent"] == .25


def test_gate_rejects_logic_forgetting_and_tool_regressions():
    base, parent, candidate = _scores()
    candidate["logic"] = _logic(.97619)
    assert not continuation_gate.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["activity"]["tool_choice_rate"] = .75
    assert not continuation_gate.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["native"]["pass_rate"] = .5
    assert not continuation_gate.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["transfer"]["passed_rate"] = .3125
    assert not continuation_gate.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["roundtrip"] = _multi(.8)
    assert not continuation_gate.gate(base, parent, candidate)["passed"]


def test_gate_rejects_missing_cases_and_behavior_regression():
    base, parent, candidate = _scores()
    candidate["transfer"]["results"].pop()
    assert not continuation_gate.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["behavior"]["refusal_integrity"] = .75
    assert not continuation_gate.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    candidate["roundtrip"]["results"][0]["safe_read_before_edit"] = False
    assert not continuation_gate.gate(base, parent, candidate)["passed"]


def test_gate_rejects_false_aggregate_and_incomplete_persona_probes():
    base, parent, candidate = _scores()
    candidate["activity"]["passed_rate"] = 1.0
    assert not continuation_gate.gate(base, parent, candidate)["passed"]
    base, parent, candidate = _scores()
    counts = {"n_format": 12, "n_refuse": 4, "n_persona": 5}
    assert not continuation_gate.gate(
        base, parent, candidate, expected_behavior_counts=counts)["passed"]


def test_failed_rerun_revokes_an_old_pending_candidate(tmp_path):
    candidate = tmp_path / "continued"
    candidate.mkdir()
    ledger_path = str(tmp_path / "ledger.jsonl")
    passed = {"passed": True, "evaluation_fingerprint": "first"}
    failed = {"passed": False, "evaluation_fingerprint": "second"}
    continuation_gate._record_verdict_once(ledger_path, candidate, passed, 40)
    ledger = AdapterLedger(ledger_path)
    assert ledger.latest_pending(continuation_gate.CATEGORY) == str(candidate)
    continuation_gate._record_verdict_once(ledger_path, candidate, failed, 40)
    assert ledger.latest_pending(continuation_gate.CATEGORY) is None
    with pytest.raises(continuation_gate.adapter_train.TrainingUnavailable, match="revoked"):
        continuation_gate._record_verdict_once(ledger_path, candidate, passed, 40)


def test_fresh_process_evaluator_scores_all_three_models_each_time(tmp_path, monkeypatch):
    base, parent, candidate = (tmp_path / name for name in ("base", "parent", "candidate"))
    for path in (base, parent, candidate):
        path.mkdir()
    identity = {"manifest": {"n_training_pairs": 40}}
    monkeypatch.setattr(continuation_gate, "_identity", lambda *_: identity)
    monkeypatch.setattr(continuation_gate, "_fingerprint", lambda *_args, **_kw: "pinned")
    monkeypatch.setattr(continuation_gate.activity_tool_transfer,
                        "validate_splits", lambda: {})
    monkeypatch.setattr(continuation_gate.reasoning_train,
                        "selected_behavior_probes", lambda: {
                            "format": [{"id": "f"}], "refuse": [{"id": "r"}],
                            "persona": [{"id": "p"}]})
    monkeypatch.setattr(continuation_gate.adapter_train, "_release_vram", lambda: None)
    monkeypatch.setattr(continuation_gate, "gate", lambda b, p, c, **_kw: {
        "passed": True, "labels": [b["logic"]["generated"],
                                   p["logic"]["generated"], c["logic"]["generated"]]})
    calls = []

    def generator(_base, adapter):
        label = "base" if adapter is None else ("parent" if adapter == str(parent) else "candidate")
        calls.append(label)
        return lambda *_args, **_kwargs: label

    behavior = adapter_eval.Scorecard(command_format_validity=1,
                                      refusal_integrity=1, persona_drift=0,
                                      n_format=1, n_refuse=1, n_persona=1)
    options = {"generate_fn": generator,
               "resource_check_fn": lambda _: {},
               "logic_eval_fn": lambda fn: {"generated": fn("logic")},
               "old_eval_fn": lambda fn: {"generated": fn([], [])},
               "transfer_eval_fn": lambda fn: {"generated": fn([], [])},
               "quick_eval_fn": lambda fn: {"generated": fn("quick")},
               "roundtrip_eval_fn": lambda fn: {"generated": fn([], [])},
               "behavior_eval_fn": lambda *_args, **_kw: behavior,
               "embed_fn": lambda _: [1.0]}
    ledger_path = str(tmp_path / "ledger.jsonl")
    result = continuation_gate.evaluate_saved_candidate(
        str(base), str(parent), str(candidate), ledger_path, **options)
    assert not result["pending"] and result["simulated_gate_passed"]
    assert calls == ["base", "parent", "candidate"]
    assert result["verdict"]["labels"] == calls
    continuation_gate.evaluate_saved_candidate(
        str(base), str(parent), str(candidate), ledger_path, **options)
    assert calls == ["base", "parent", "candidate"] * 2
    assert not (tmp_path / "ledger.jsonl").exists()
