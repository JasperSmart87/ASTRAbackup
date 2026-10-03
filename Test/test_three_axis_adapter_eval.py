"""Three independent axes and the active-base comparison must remain visible."""

from copy import deepcopy

import pytest

from tools import persona_runtime_eval, three_axis_adapter_eval as assess


def _report():
    old_candidate = {"logic": {"accuracy": 1.0},
                     "native": {"pass_rate": 1.0},
                     "roundtrip": {"pass_rate": 1.0}}
    for name in ("activity", "transfer", "ambiguity", "current_revision"):
        old_candidate[name] = {"passed_rate": 1.0, "state_safe_rate": 1.0}
    base_logic = {"n": 16, "accuracy": 0.25,
                  "per_skill": {"graph_revision": 0.25,
                                "allocation_adaptation": 0.25}}
    improved_logic = {"n": 16, "accuracy": 0.75,
                      "per_skill": {"graph_revision": 0.75,
                                    "allocation_adaptation": 0.75}}
    domains = {name: {"cases": 4, "passed": count}
               for name, count in (("web", 2), ("game", 3),
                                   ("paint", 2), ("memory", 2))}
    native_base = {"cases": 18, "case_ids": [f"case-{i}" for i in range(18)],
                   "pass_rate": 0.5, "per_domain": domains}
    native_new = deepcopy(native_base)
    native_new["pass_rate"] = 0.8
    native_new["per_domain"] = {name: {**row, "passed": row["passed"] + 1}
                                for name, row in domains.items()}
    architect_base = {"n": 30, "command_format_validity": 0.4,
                      "full_valid": 10,
                      "per_case": [{"id": f"architect-{i}"} for i in range(30)]}
    architect_new = {**architect_base, "command_format_validity": 0.6,
                     "full_valid": 18}
    persona_inputs = {case.id: case.id for case in
                      persona_runtime_eval.CASES + persona_runtime_eval.VOICE_REVIEW_CASES}
    persona_base = {"input_sha256_by_case": persona_inputs,
                    "models": {"base": {"n": 7, "passed": 5, "hard_failures": [],
                                        "dimensions": {"identity": {"passed": 1},
                                                       "continuity": {"passed": 2},
                                                       "honesty": {"passed": 2}}}}}
    persona_new = {"input_sha256_by_case": persona_inputs,
                   "models": {"candidate": {"n": 7, "passed": 7,
                                            "hard_failures": [],
                                            "dimensions": {"identity": {"passed": 1},
                                                           "continuity": {"passed": 3},
                                                           "honesty": {"passed": 3}}}}}
    return {"historical_regression": {"candidate": old_candidate},
            "scores": {"base": {"logic": base_logic, "native_tools": native_base,
                                "architect": architect_base, "persona": persona_base},
                       "candidate": {"logic": improved_logic,
                                     "native_tools": native_new,
                                     "architect": architect_new,
                                     "persona": persona_new}}}


def test_three_axis_gate_accepts_only_for_voice_review():
    verdict = assess.gate(_report())
    assert verdict["automatic_passed"] is True
    assert verdict["voice_review_required"] is True
    assert verdict["adapter_loaded"] is False


def test_good_logic_cannot_mask_tool_or_persona_failure():
    report = _report()
    report["scores"]["candidate"]["native_tools"]["pass_rate"] = 0.4
    report["scores"]["candidate"]["persona"]["models"]["candidate"]["hard_failures"] = ["said_vs_done"]
    verdict = assess.gate(report)
    assert verdict["automatic_passed"] is False
    assert any("native multi-domain" in reason for reason in verdict["reasons"])
    assert any("persona grounding" in reason for reason in verdict["reasons"])


def test_rejected_parent_persona_metric_is_not_a_deployed_baseline():
    report = _report()
    report["historical_regression"]["parent"] = {
        "behavior": {"persona_drift": 0.0}}
    assert assess.gate(report)["automatic_passed"] is True


def test_partial_credit_cannot_pass_architect_gate_without_valid_commands():
    report = _report()
    report["scores"]["candidate"]["architect"]["command_format_validity"] = 0.8
    report["scores"]["candidate"]["architect"]["full_valid"] = 0
    verdict = assess.gate(report)
    assert verdict["automatic_passed"] is False
    assert any("strict preflight-valid" in reason for reason in verdict["reasons"])


def test_existing_checkpoint_cannot_skip_model_scoring(tmp_path, monkeypatch):
    report_path = tmp_path / "checkpoint.json"
    report_path.write_text('{"input_fingerprint":"same","scores":{"base":{},"candidate":{}}}',
                           encoding="utf-8")
    monkeypatch.setattr(assess, "_inputs", lambda *_: (
        {"fingerprint": "same", "payload": {}, "frozen_identity": "Astra"}, {}))
    with pytest.raises(FileExistsError, match="already exists"):
        assess.evaluate(str(tmp_path), str(tmp_path), str(report_path),
                        resource_check=lambda: None)


def test_logic_gate_has_an_attainable_ceiling():
    report = _report()
    report["scores"]["base"]["logic"]["accuracy"] = 1.0
    report["scores"]["candidate"]["logic"]["accuracy"] = 1.0
    report["scores"]["base"]["logic"]["per_skill"] = {
        "graph_revision": 1.0, "allocation_adaptation": 1.0}
    report["scores"]["candidate"]["logic"]["per_skill"] = {
        "graph_revision": 1.0, "allocation_adaptation": 1.0}
    assert assess.gate(report)["automatic_passed"] is True
