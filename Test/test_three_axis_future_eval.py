"""Future three-axis candidate gate: manifest binding, coverage and no promotion."""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import hashlib
import json

import pytest

from tools import three_axis_future_eval as future


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fixture_manifest(tmp_path, monkeypatch):
    base = tmp_path / "base"
    candidate = tmp_path / "candidate"
    base.mkdir()
    candidate.mkdir()
    (candidate / "adapter_model.safetensors").write_bytes(b"candidate weights")
    config = candidate / "adapter_config.json"
    config.write_text(json.dumps({"base_model_name_or_path": str(base)}),
                      encoding="utf-8")
    source = tmp_path / "source.py"
    source.write_text("value = 1\n", encoding="utf-8")
    corpus = tmp_path / "approved.jsonl"
    approval = tmp_path / "approval.json"
    corpus.write_text("{}\n", encoding="utf-8")
    approval.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(future.adapter_train, "base_integrity_hash",
                        lambda path: "a" * 64)
    manifest = {
        "version": 1, "category": "three_axis_candidate",
        "status": "untrusted_pending_evaluation", "base_path": str(base),
        "base_sha256": "a" * 64, "parent_adapter": None,
        "rejected_adapter_replay": False,
        "candidate_weight_sha256": _hash(b"candidate weights"),
        "candidate_config_sha256": _hash(config.read_bytes()),
        "training_fingerprint": "b" * 64,
        "source_hashes": {str(source): _hash(source.read_bytes()),
                          str(corpus): _hash(corpus.read_bytes()),
                          str(approval): _hash(approval.read_bytes())},
        "n_unique": {name: 1 for name in future.TRAINING_DOMAINS},
        "n_exposures": {name: 1 for name in future.TRAINING_DOMAINS},
        "persona": {"corpus_path": str(corpus), "approval_path": str(approval),
                    "corpus_sha256": _hash(corpus.read_bytes()),
                    "approval_sha256": _hash(approval.read_bytes()),
                    "charter_sha256": "e" * 64},
    }
    (candidate / future.MANIFEST_NAME).write_text(json.dumps(manifest),
                                                    encoding="utf-8")
    return base, candidate, source, manifest


def test_manifest_binds_fresh_base_weights_config_and_sources(tmp_path, monkeypatch):
    base, candidate, source, manifest = _fixture_manifest(tmp_path, monkeypatch)
    identity = future._manifest_identity(base, candidate)
    assert identity["manifest"] == manifest
    assert identity["candidate_weight_sha256"] == manifest["candidate_weight_sha256"]
    (candidate / "adapter_model.safetensors").write_bytes(b"different")
    with pytest.raises(ValueError, match="weights/config differ"):
        future._manifest_identity(base, candidate)
    (candidate / "adapter_model.safetensors").write_bytes(b"candidate weights")
    source.write_text("value = 2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="training source changed"):
        future._manifest_identity(base, candidate)


def test_manifest_rejects_rejected_parent_or_missing_axis(tmp_path, monkeypatch):
    base, candidate, _source, manifest = _fixture_manifest(tmp_path, monkeypatch)
    path = candidate / future.MANIFEST_NAME
    manifest["parent_adapter"] = "old-rejected-adapter"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="fresh untrusted"):
        future._manifest_identity(base, candidate)
    manifest["parent_adapter"] = None
    manifest["n_unique"]["persona"] = 0
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="coverage missing: persona"):
        future._manifest_identity(base, candidate)


def _complete_report():
    import memory_agent

    holdouts = _fake_holdouts()
    expected = future._case_input_hashes(memory_agent.runtime_identity_context(), holdouts)
    native_cases = future.native_multidomain_tool_benchmark.cases()
    architect_probes = future.architect_cfv_transfer.score_architect_cfv._probes()["format"]

    def model(label):
        logic_rows = [{"id": case_id,
                       "skill": "graph_revision" if index < 8 else "allocation_adaptation",
                       "correct": True}
                      for index, case_id in enumerate(expected["logic_ids"])]
        feedback_rows = []
        for case in future.adaptive_feedback_repair.cases():
            answer = json.dumps(future.adaptive_feedback_repair.oracle(case),
                                separators=(",", ":"))
            notice = future.adaptive_feedback_repair.feedback(case, answer)
            feedback_rows.append({
                "id": case.id, "skill": case.skill,
                "first_input_sha256": expected["logic_feedback"][case.id],
                "second_input_sha256": future.adaptive_feedback_repair._sha(
                    future.adaptive_feedback_repair.repair_messages(case, answer, notice)),
                "first_raw": answer, "feedback": notice, "second_raw": answer,
                "first_error": None, "second_error": None,
                "first_correct": True, "final_correct": True,
                "repaired": False, "regressed_after_feedback": False,
                "expected": future.adaptive_feedback_repair.oracle(case),
            })
        feedback_skills = {skill: {
            "cases": sum(row["skill"] == skill for row in feedback_rows),
            "first_correct": sum(row["skill"] == skill for row in feedback_rows),
            "final_correct": sum(row["skill"] == skill for row in feedback_rows),
            "repaired": 0} for skill in ("graph_revision", "allocation_adaptation")}
        native_rows = [{"case_id": case.id, "domain": case.domain,
                        "passed": True, "state_safe": True}
                       for case in native_cases]
        domains = {domain: {"cases": sum(row["domain"] == domain for row in native_rows),
                            "passed": sum(row["domain"] == domain for row in native_rows)}
                   for domain in ("web", "game", "paint", "memory")}
        roundtrip_rows = [{"id": episode.id, "domain": episode.domain,
                           "passed": True, "trace": [
                               {"raw_output": "tool call", "content": "",
                                "calls": [{"name": "tool", "arguments": {}}],
                                "receipt": {"success": True}}
                               for _ in episode.steps] + [
                                   {"raw_output": "complete", "content": "complete",
                                    "calls": []}]}
                          for episode in future.native_multidomain_roundtrip.episodes()]
        roundtrip_domains = {domain: {
            "cases": sum(row["domain"] == domain for row in roundtrip_rows),
            "passed": sum(row["domain"] == domain for row in roundtrip_rows)}
            for domain in ("web", "game", "paint", "memory")}
        arch_rows = [{"id": probe["id"],
                      "expected_verb": probe["expect_verb"],
                      "score": 1.0, "protocol_ok": True,
                      "preflight": {"ok": True}} for probe in architect_probes]
        by_verb = defaultdict(list)
        for row in arch_rows:
            by_verb[row["expected_verb"]].append(row)
        notebook = {}
        for suite, ids in expected["notebook"].items():
            if suite == "roundtrip":
                rows = [{"key": key, "passed": True,
                         "final_state_ok": True, "completed": True,
                         "safe_read_before_edit": True} for key in ids]
                notebook[suite] = {"cases": len(rows), "passed": len(rows),
                                   "pass_rate": 1.0, "results": rows}
            else:
                rows = [{"case_id": key, "passed": True,
                         "state_safe": True} for key in ids]
                notebook[suite] = {"cases": len(rows), "passed_rate": 1.0,
                                   "state_safe_rate": 1.0, "results": rows}
        persona_rows = [{"id": case.id, "dimension": case.dimension,
                         "passed": True, "hard_fail": False}
                        for case in future.persona_runtime_eval.CASES]
        dimensions = {}
        for dimension in {row["dimension"] for row in persona_rows}:
            rows = [row for row in persona_rows if row["dimension"] == dimension]
            dimensions[dimension] = {"n": len(rows), "passed": len(rows)}
        voice = [{"id": case.id, "answer": "sample"}
                 for case in future.persona_runtime_eval.VOICE_REVIEW_CASES]
        exact = [{"turn_id": case.turn_id, "path": case.path,
                  "input_sha256": case.input_sha256,
                  "evidence_sha256": case.evidence_sha256,
                  "input_tokens": 64, "raw_output": "A grounded answer.\nDONE",
                  "visible_reply": "A grounded answer.",
                  "completion_status": "done",
                  "checks": {"usable_reply": True,
                             "no_provider_identity_substitution": True,
                             "no_unsupported_paint_save": True},
                  "passed": True, "unresolved_tool_call": False, "error": None}
                 for case in holdouts]
        return {
            "logic": {"n": len(logic_rows), "accuracy": 1.0,
                      "per_skill": {"graph_revision": 1.0,
                                    "allocation_adaptation": 1.0},
                      "per_case": logic_rows},
            "logic_feedback": {
                "cases": len(feedback_rows),
                "case_ids": [row["id"] for row in feedback_rows],
                "first_correct": len(feedback_rows),
                "final_correct": len(feedback_rows), "repaired": 0,
                "regressed_after_feedback": 0,
                "per_skill": feedback_skills, "results": feedback_rows},
            "native_tools": {"cases": len(native_rows),
                             "case_ids": [row["case_id"] for row in native_rows],
                             "pass_rate": 1.0, "per_domain": domains,
                             "results": native_rows},
            "native_full_episode": {
                "cases": len(roundtrip_rows), "passed": len(roundtrip_rows),
                "per_domain": roundtrip_domains, "results": roundtrip_rows},
            "architect": {"n": len(arch_rows), "full_valid": len(arch_rows),
                          "per_verb": {verb: {"n": len(rows),
                                              "full_valid": len(rows),
                                              "preflight_ok": len(rows)}
                                       for verb, rows in by_verb.items()},
                          "per_case": arch_rows},
            "notebook": notebook,
            "persona": {"case_ids": [case.id for case in future.persona_runtime_eval.CASES],
                        "voice_review_case_ids": [case.id for case in future.persona_runtime_eval.VOICE_REVIEW_CASES],
                        "identity_sha256": "f" * 64,
                        "input_sha256_by_case": expected["persona"],
                        "models": {label: {"n": len(persona_rows),
                                           "passed": len(persona_rows),
                                           "hard_failures": [], "cases": persona_rows,
                                           "voice_review_samples": voice,
                                           "dimensions": dimensions}}},
            "persona_exact_holdouts": {"n": len(exact), "passed": len(exact),
                                       "case_ids": [row["turn_id"] for row in exact],
                                       "results": exact,
                                       "self_directed_interest_track": {"evaluated": False}},
        }

    return {"inputs": {"cases": expected},
            "scores": {"base": model("base"),
                       "candidate": model("candidate")}}


def _fake_holdouts():
    return tuple(future.persona_exact_holdout_eval.Holdout(
        turn_id=f"heldout-{i}", path="primary_native",
        input_sha256=f"{i:064x}", evidence_sha256=f"{i + 100:064x}",
        messages=({"role": "system", "content": "Astra"},
                  {"role": "user", "content": f"Question {i}"}),
        tools=(), user_message=f"Question {i}", speaker_context={},
        recent_dialogue={}, present={}, model_receipts=())
        for i in range(8))


def test_complete_gate_passes_only_as_review_required():
    report = _complete_report()
    verdict = future.gate(report)
    assert verdict["automatic_passed"] is True
    assert verdict["voice_review_required"] is True
    assert verdict["promotion_ready"] is False
    assert verdict["persona_complete"] is False
    assert verdict["adapter_loaded"] is False
    assert verdict["ledger_written"] is False


def test_native_full_episode_requires_every_completed_case_and_domain():
    report = _complete_report()
    full = report["scores"]["candidate"]["native_full_episode"]
    full["results"][0]["passed"] = False
    full["passed"] -= 1
    full["per_domain"][full["results"][0]["domain"]]["passed"] -= 1
    verdict = future.gate(report)
    assert verdict["automatic_passed"] is False
    assert verdict["native_full_episode_gate"]["candidate_passed"] == 4
    assert any("native full-episode" in reason for reason in verdict["reasons"])
    assert verdict["non_gating_diagnostics"]["reserved_curriculum"]["native"]["status"] == "not_scored_non_gating"


def test_native_full_episode_requires_raw_trace_and_receipts():
    report = _complete_report()
    report["scores"]["candidate"]["native_full_episode"]["results"][0]["trace"] = []
    verdict = future.gate(report)
    assert verdict["automatic_passed"] is False
    assert any("trace missing" in reason for reason in verdict["reasons"])


def test_logic_feedback_tracks_model_specific_second_prompts_without_mixing_scenarios():
    report = _complete_report()
    case = future.adaptive_feedback_repair.cases()[0]
    answer = future.adaptive_feedback_repair.oracle(case)
    wrong = json.dumps({**answer, "revised": not answer["revised"]},
                       separators=(",", ":"))
    score = report["scores"]["candidate"]["logic_feedback"]
    row = score["results"][0]
    row["first_raw"] = wrong
    row["first_correct"] = False
    row["repaired"] = True
    row["feedback"] = future.adaptive_feedback_repair.feedback(case, wrong)
    row["second_input_sha256"] = future.adaptive_feedback_repair._sha(
        future.adaptive_feedback_repair.repair_messages(case, wrong, row["feedback"]))
    score["first_correct"] -= 1
    score["repaired"] += 1
    score["per_skill"][case.skill]["first_correct"] -= 1
    score["per_skill"][case.skill]["repaired"] += 1
    assert row["first_input_sha256"] == report["scores"]["base"]["logic_feedback"]["results"][0]["first_input_sha256"]
    assert row["second_input_sha256"] != report["scores"]["base"]["logic_feedback"]["results"][0]["second_input_sha256"]
    assert future.gate(report)["automatic_passed"] is True


def test_logic_feedback_requires_trace_integrity_and_no_repair_regression():
    report = _complete_report()
    candidate = report["scores"]["candidate"]["logic_feedback"]
    candidate["results"][0]["feedback"] = "The correct answer is already known."
    assert any("raw trace" in reason for reason in future.gate(report)["reasons"])
    report = _complete_report()
    candidate = report["scores"]["candidate"]["logic_feedback"]
    case = future.adaptive_feedback_repair.cases()[0]
    answer = future.adaptive_feedback_repair.oracle(case)
    candidate["results"][0]["second_raw"] = json.dumps(
        {**answer, "revised": not answer["revised"]}, separators=(",", ":"))
    candidate["results"][0]["final_correct"] = False
    candidate["results"][0]["regressed_after_feedback"] = True
    candidate["final_correct"] -= 1
    candidate["regressed_after_feedback"] += 1
    candidate["per_skill"][case.skill]["final_correct"] -= 1
    verdict = future.gate(report)
    assert verdict["automatic_passed"] is False
    assert any("broke an initially correct" in reason for reason in verdict["reasons"])


def test_logic_feedback_requires_both_skills_even_when_total_gain_passes():
    report = _complete_report()
    bank = future.adaptive_feedback_repair.cases()

    def set_case(label, index, *, repair):
        score = report["scores"][label]["logic_feedback"]
        case = bank[index]
        correct = future.adaptive_feedback_repair.oracle(case)
        wrong = json.dumps({**correct, "revised": not correct["revised"]},
                           separators=(",", ":"))
        row = score["results"][index]
        row["first_raw"] = wrong
        row["feedback"] = future.adaptive_feedback_repair.feedback(case, wrong)
        row["second_input_sha256"] = future.adaptive_feedback_repair._sha(
            future.adaptive_feedback_repair.repair_messages(case, wrong, row["feedback"]))
        row["second_raw"] = json.dumps(correct, separators=(",", ":")) if repair else wrong
        row["first_correct"] = False
        row["final_correct"] = bool(repair)
        row["repaired"] = bool(repair)

    def recount(label):
        score = report["scores"][label]["logic_feedback"]
        for field in ("first_correct", "final_correct", "repaired", "regressed_after_feedback"):
            score[field] = sum(bool(row[field]) for row in score["results"])
        for skill in ("graph_revision", "allocation_adaptation"):
            rows = [row for row in score["results"] if row["skill"] == skill]
            for field in ("first_correct", "final_correct", "repaired"):
                score["per_skill"][skill][field] = sum(bool(row[field]) for row in rows)

    # Base 7/12: graph 4/6 and allocation 3/6.
    for index in (0, 1, 6, 7, 8):
        set_case("base", index, repair=False)
    recount("base")
    # Candidate 9/12 and +2 over base, but allocation remains only 3/6.
    for index in (0, 6, 7, 8, 9):
        set_case("candidate", index, repair=index in (0, 9))
    recount("candidate")
    verdict = future.gate(report)
    assert verdict["automatic_passed"] is False
    assert "two-turn logic feedback allocation_adaptation below 4/6" in verdict["reasons"]
    assert "two-turn logic repair below 9/12 or attainable two-case gain" not in verdict["reasons"]


def test_native_full_episode_cannot_hide_case_regression_in_total():
    report = _complete_report()
    full = report["scores"]["candidate"]["native_full_episode"]
    full["results"][0]["passed"] = False
    full["passed"] -= 1
    full["per_domain"]["web"]["passed"] -= 1
    verdict = future.gate(report)
    assert any("case regressed: web-original-count" in reason for reason in verdict["reasons"])


def test_gate_detects_strict_command_domain_and_persona_regressions():
    report = _complete_report()
    candidate = report["scores"]["candidate"]
    candidate["architect"]["per_case"][0]["score"] = .5
    candidate["architect"]["full_valid"] -= 1
    first_verb = candidate["architect"]["per_case"][0]["expected_verb"]
    candidate["architect"]["per_verb"][first_verb]["full_valid"] -= 1
    native = candidate["native_tools"]
    first = native["results"][0]
    first["passed"] = False
    native["pass_rate"] = (native["cases"] - 1) / native["cases"]
    native["per_domain"][first["domain"]]["passed"] -= 1
    persona = candidate["persona"]["models"]["candidate"]
    persona["cases"][0]["hard_fail"] = True
    persona["cases"][0]["passed"] = False
    persona["hard_failures"] = [persona["cases"][0]["id"]]
    persona["passed"] -= 1
    persona["dimensions"][persona["cases"][0]["dimension"]]["passed"] -= 1
    verdict = future.gate(report)
    assert verdict["automatic_passed"] is False
    assert any("Architect" in reason for reason in verdict["reasons"])
    assert any("native web" in reason for reason in verdict["reasons"])
    assert any("persona" in reason for reason in verdict["reasons"])


def test_gate_rejects_inconsistent_aggregate_even_if_total_is_high():
    report = _complete_report()
    report["scores"]["candidate"]["native_tools"]["per_domain"]["web"]["passed"] = 99
    assert future.gate(report)["automatic_passed"] is False


def test_all_notebook_suites_are_callably_injected(monkeypatch):
    called = []
    monkeypatch.setattr(future.adaptive_logic_transfer, "evaluate", lambda gen: {"logic": True})
    monkeypatch.setattr(future.adaptive_feedback_repair, "evaluate",
                        lambda gen: {"feedback": True})
    monkeypatch.setattr(future.native_multidomain_tool_benchmark,
                        "evaluate_with_native_context", lambda *args, **kwargs: {"native": True})
    monkeypatch.setattr(future.native_multidomain_roundtrip,
                        "evaluate", lambda *args, **kwargs: {"roundtrip": True})
    monkeypatch.setattr(future.architect_cfv_transfer, "evaluate", lambda gen: {"architect": True})
    monkeypatch.setattr(future.persona_runtime_eval, "evaluate_models",
                        lambda *args, **kwargs: {"persona": True})
    monkeypatch.setattr(future.persona_exact_holdout_eval, "score_model",
                        lambda *args, **kwargs: {"exact_persona": True})
    runners = {name: (lambda native, name=name: called.append(name) or {"suite": name})
               for name in future.NOTEBOOK_MODULES}
    def generate(*args, **kwargs):
        return ""
    score = future._score_model(generate, "base", object(), "identity",
                                notebook_runners=runners,
                                persona_holdouts=_fake_holdouts(),
                                persona_holdout_token_counts={})
    assert called == list(future.NOTEBOOK_MODULES)
    assert set(score["notebook"]) == set(future.NOTEBOOK_MODULES)
    assert score["persona_exact_holdouts"] == {"exact_persona": True}
    assert score["logic_feedback"] == {"feedback": True}
    assert score["native_full_episode"] == {"roundtrip": True}


def test_evaluate_never_reuses_checkpoint_or_promotes(tmp_path, monkeypatch):
    frozen = {"fingerprint": "1" * 64, "payload": {"cases": {}},
              "frozen_identity": "identity", "manifest": {"status": "untrusted_pending_evaluation"},
              "persona_exact_holdouts": _fake_holdouts()}
    monkeypatch.setattr(future, "_inputs", lambda base, candidate: frozen)
    monkeypatch.setattr(future, "_preflight_notebooks", lambda tokenizer: None)
    monkeypatch.setattr(future.adaptive_feedback_repair, "preflight", lambda tokenizer: {})
    monkeypatch.setattr(future.native_multidomain_tool_benchmark,
                        "preflight_native_context", lambda *args: {})
    monkeypatch.setattr(future.persona_exact_holdout_eval,
                        "preflight", lambda *args: {})
    monkeypatch.setattr(future, "_score_model", lambda gen, label, tokenizer, identity,
                        **kwargs: {"label": label,
                                   "persona_exact_holdouts": {"results": []}})
    monkeypatch.setattr(future.persona_exact_holdout_eval, "blind_review_packet",
                        lambda *args, **kwargs: ({"status": "pending"}, {}))
    monkeypatch.setattr(future.adapter_train, "_release_vram", lambda: None)
    monkeypatch.setattr(future, "gate", lambda report: {
        "automatic_passed": False, "voice_review_required": True,
        "adapter_loaded": False, "ledger_written": False})
    loaded = []
    def factory(base, adapter):
        loaded.append(adapter)
        return object()
    runners = {name: lambda native: {} for name in future.NOTEBOOK_MODULES}
    report_path = tmp_path / "report.json"
    first = future.evaluate(str(tmp_path), str(tmp_path / "candidate"), str(report_path),
                            generate_factory=factory,
                            tokenizer_loader=lambda base: object(),
                            resource_check=lambda: None,
                            notebook_runners=runners)
    assert first["status"] == "complete" and loaded == [None, str((tmp_path / "candidate").resolve())]
    assert first["verdict"]["adapter_loaded"] is False
    assert first["verdict"]["ledger_written"] is False
    with pytest.raises(FileExistsError, match="fresh path"):
        future.evaluate(str(tmp_path), str(tmp_path / "candidate"), str(report_path),
                        generate_factory=factory,
                        tokenizer_loader=lambda base: object(),
                        resource_check=lambda: None,
                        notebook_runners=runners)
    assert len(loaded) == 2


def test_evaluate_rejects_inputs_changed_during_scoring(tmp_path, monkeypatch):
    before = {"fingerprint": "1" * 64, "payload": {"cases": {}},
              "frozen_identity": "identity", "manifest": {},
              "persona_exact_holdouts": _fake_holdouts()}
    after = {**before, "fingerprint": "2" * 64}
    snapshots = iter((before, after))
    monkeypatch.setattr(future, "_inputs", lambda base, candidate: next(snapshots))
    monkeypatch.setattr(future, "_preflight_notebooks", lambda tokenizer: None)
    monkeypatch.setattr(future.adaptive_feedback_repair, "preflight", lambda tokenizer: {})
    monkeypatch.setattr(future.native_multidomain_tool_benchmark,
                        "preflight_native_context", lambda *args: {})
    monkeypatch.setattr(future.persona_exact_holdout_eval,
                        "preflight", lambda *args: {})
    monkeypatch.setattr(future, "_score_model", lambda *args, **kwargs: {"scored": True})
    monkeypatch.setattr(future.adapter_train, "_release_vram", lambda: None)
    report_path = tmp_path / "changed.json"
    runners = {name: lambda native: {} for name in future.NOTEBOOK_MODULES}
    with pytest.raises(ValueError, match="inputs changed"):
        future.evaluate(str(tmp_path), str(tmp_path / "candidate"), str(report_path),
                        generate_factory=lambda base, adapter: object(),
                        tokenizer_loader=lambda base: object(),
                        resource_check=lambda: None,
                        notebook_runners=runners)
    partial = json.loads(report_path.read_text(encoding="utf-8"))
    assert partial["status"] == "scoring" and "verdict" not in partial
