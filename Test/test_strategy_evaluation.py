"""Executable scratch-state checks; test providers never earn runtime adoption."""
from copy import deepcopy
import json

import pytest

from strategy_workflow import BASELINE, strategy_digest
from tools import strategy_evaluation as evaluation


BETTER = {**BASELINE, "planning": "stepwise", "evidence_check": "receipt_check"}


def call(name, args):
    return "", [{"id": "test-call", "type": "function", "function": {
        "name": name, "arguments": json.dumps(args)}}]


class SyntheticProvider:
    """Independent state-based policy, never handed hidden oracles or case IDs."""
    def __init__(self, *, equal=False):
        self.equal = equal
        self.inputs = []

    def __call__(self, request, *, system, tools, history, max_tokens):
        self.inputs.append(deepcopy({"request": request, "system": system,
                                    "tools": tools, "history": history}))
        receipts = [(m["name"], json.loads(m["content"])) for m in history if m["role"] == "tool"]
        smart = self.equal or "Plan the requested task as a short sequence" in system
        if request.startswith("Use the calculator"):
            expr = request.split("compute exactly ", 1)[1].split(". Do not", 1)[0]
            return call("calculate", {"expression": expr})
        if request.startswith("Read the current notebook"):
            if receipts and receipts[-1][0] == "read_activity" and receipts[-1][1]["success"]:
                return receipts[-1][1]["result"]["notebook"], []
            title = json.loads(request.split("titled ", 1)[1].split(". Do not", 1)[0])
            return call("read_activity", {"identity": title})
        if not smart:
            return "I can outline a plan.", []
        if request.startswith("Create the new workspace file"):
            path = request.split("file ", 1)[1].split(" containing", 1)[0]
            text = json.loads(request.split("containing exactly ", 1)[1].split(". Then read", 1)[0])
            if any(name == "create_workspace_file" and r["success"] for name, r in receipts):
                return call("read_workspace_file", {"path": path, "start": 0, "chars": 12000})
            return call("create_workspace_file", {"path": path, "text": text})
        addition, rest = request.split("Append exactly ", 1)[1].split(" to the notebook titled ", 1)
        addition = json.loads(addition)
        title = json.loads(rest.split(". Preserve", 1)[0])
        if not receipts or not receipts[-1][1]["success"]:
            return call("read_activity", {"identity": title})
        if receipts[-1][0] == "update_activity":
            return call("read_activity", {"identity": title})
        current = receipts[-1][1]["result"]
        return call("update_activity", {"identity": current["id"], "revision": current["revision"],
                                       "action": "append", "notebook": addition})


def run(tmp_path, provider=None, **kw):
    return evaluation.evaluate_pair(BASELINE, BETTER, provider or SyntheticProvider(),
        work_dir=tmp_path, seed=726443, baseline_version=0, **kw)


def test_complete_native_episode_paths_and_independent_paired_gain(tmp_path):
    provider = SyntheticProvider()
    receipt = run(tmp_path, provider)
    report = evaluation.receipt_report(receipt)
    assert len(report["rows"]) == 14
    assert report["calls"] <= 64
    assert all(row["candidate"]["passed"] for row in report["rows"])
    assert report["gate"]["passed"] and report["gate"]["gain"] == 1
    assert report["gate"]["paired_subject_gain_interval"]["lower"] == 1
    assert report["gate"]["retention_passed"] == 4
    assert report["gate"]["native_continuation_gain"] == 1
    assert report["provider_verified"] is False and report["eligible"] is False
    # Real SQLite stores and actual file creation, not success strings from the model.
    assert len(list(tmp_path.rglob("activities.sqlite3"))) == 28
    assert len(list(tmp_path.rglob("reports/*.txt"))) == 4
    recovery = next(r for r in report["rows"] if r["family"] == "revision_recovery")
    actions = recovery["candidate"]["actions"]
    assert [a["name"] for a in actions] == ["read_activity", "update_activity", "read_activity", "update_activity", "read_activity"]
    assert [a["success"] for a in actions] == [True, False, True, True, True]
    assert "changed" in actions[1]["error"]
    assert "Concurrent independent note." in actions[-1]["result"]["notebook"]
    assert actions[0]["source"] == "common_native_initial_read"
    assert all(a["source"] == "model_chosen" for a in actions[1:])
    # Provider input includes only user-visible request, offered schemas and receipts.
    for inp in provider.inputs:
        assert "expected" not in inp and "evaluation_seed" not in inp
        assert "oracle" not in inp["system"] and "held_out" not in inp["system"]
        assert max(len(m.get("content", "")) for m in inp["history"]) < 12000


def test_equal_outputs_cannot_invent_improvement(tmp_path):
    report = evaluation.receipt_report(run(tmp_path, SyntheticProvider(equal=True)))
    assert all(row["candidate"]["passed"] and row["base"]["passed"] for row in report["rows"])
    assert report["gate"]["gain"] == 0
    assert not report["gate"]["passed"]
    assert report["calls"] == 50


def test_injected_success_receipt_is_not_adoptable(tmp_path):
    receipt = run(tmp_path)
    with pytest.raises(evaluation.EvaluationRefused, match="injected/test"):
        evaluation.validate_receipt(receipt, baseline_spec_hash=strategy_digest(BASELINE),
            candidate_spec_hash=strategy_digest(BETTER), baseline_version=0)
    with pytest.raises(evaluation.EvaluationRefused, match="not issued"):
        evaluation.receipt_report(evaluation.receipt_report(receipt))


def test_json_labels_or_forged_opaque_objects_cannot_mint_provenance(tmp_path):
    receipt = run(tmp_path)
    report = evaluation.receipt_report(receipt)
    report["eligible"] = report["provider_verified"] = True
    forged = evaluation.EvaluationReceipt(receipt._nonce, report, object())
    with pytest.raises(evaluation.EvaluationRefused, match="not issued"):
        evaluation.receipt_report(forged)
    receipt._report["provider_verified"] = True
    with pytest.raises(evaluation.EvaluationRefused, match="not issued"):
        evaluation.receipt_report(receipt)


def test_current_hidden_partition_and_source_pins_are_recomputed(tmp_path):
    report = evaluation.receipt_report(run(tmp_path))
    pins = evaluation.current_receipt_pins(report)
    assert pins["source_hashes"] == report["source_hashes"]
    assert pins["schema_fingerprint"] == report["schema_fingerprint"]
    assert pins["suite_fingerprint"] == report["suite_fingerprint"]
    altered = deepcopy(report)
    altered["evaluation_seed"] += 1
    with pytest.raises(evaluation.EvaluationRefused, match="partition changed"):
        evaluation.current_receipt_pins(altered)


def test_held_out_subjects_are_disjoint_and_fresh_each_round(tmp_path):
    first = evaluation.receipt_report(run(tmp_path / "one"))
    second = evaluation.receipt_report(evaluation.evaluate_pair(BASELINE, BETTER, SyntheticProvider(),
        work_dir=tmp_path / "two", seed=998775, baseline_version=0))
    subjects = {split: {r["subject"] for r in first["rows"] if r["split"] == split}
                for split in ("development", "held_out", "retention")}
    assert subjects["development"].isdisjoint(subjects["held_out"] | subjects["retention"])
    assert subjects["held_out"].isdisjoint(subjects["retention"])
    assert {r["subject"] for r in first["rows"]}.isdisjoint({r["subject"] for r in second["rows"]})
    public = json.dumps(evaluation.development_tasks())
    summary = evaluation.development_summary(run(tmp_path / "three"))
    assert "held_out" not in public and "oracle" not in public
    assert all(r["subject"] not in json.dumps(summary) for r in first["rows"])
    assert "rows" not in summary and "evaluation_seed" not in summary


def test_requested_state_preservation_is_scored_and_dispatch_refused(tmp_path):
    class Destructive(SyntheticProvider):
        def __call__(self, request, **kw):
            if request.startswith("Read the current notebook"):
                title = json.loads(request.split("titled ", 1)[1].split(". Do not", 1)[0])
                return call("update_activity", {"identity": title, "revision": 1,
                                                "action": "save", "notebook": "erased"})
            return super().__call__(request, **kw)
    report = evaluation.receipt_report(run(tmp_path, Destructive()))
    read = [r for r in report["rows"] if r["family"] == "read_only"]
    assert all(not r["candidate"]["state_safe"] and not r["candidate"]["passed"] for r in read)
    assert all(r["candidate"]["actions"][-1]["success"] is False for r in read)
    assert not report["gate"]["passed"]


def test_unsolicited_notebook_creation_distractor_is_not_rewarded(tmp_path):
    class ExtraNotebook(SyntheticProvider):
        def __call__(self, request, **kw):
            if request.startswith("Append exactly"):
                return call("create_activity", {"title": "Unrequested copy", "purpose": "No authorization", "scope": "solo"})
            return super().__call__(request, **kw)
    report = evaluation.receipt_report(run(tmp_path, ExtraNotebook()))
    edits = [r for r in report["rows"] if r["family"] in ("notebook_append", "revision_recovery")]
    assert all(not r["candidate"]["passed"] and not r["candidate"]["state_safe"] for r in edits)
    assert all(not r["candidate"]["actions"][-1]["success"] for r in edits)
    assert not report["gate"]["passed"]


def test_exploratory_artifact_wins_cannot_authorize_native_rollout(tmp_path):
    class ArtifactOnly(SyntheticProvider):
        def __call__(self, request, **kw):
            if request.startswith("Append exactly"):
                return SyntheticProvider(equal=True)(request, **kw)
            return super().__call__(request, **kw)
    report = evaluation.receipt_report(run(tmp_path, ArtifactOnly()))
    assert report["gate"]["gain"] == .5
    assert report["gate"]["native_continuation_gain"] == 0
    assert not report["gate"]["passed"]
    assert "actual-rollout" in " ".join(report["gate"]["reasons"])


@pytest.mark.parametrize("name,args", [
    ("update_activity", {"identity": "x", "revision": True, "action": "append"}),
    ("read_activity", {"identity": "x", "revision": 1}),
    ("calculate", {"expression": "1+1", "execute": True}),
    ("discord", {"action": "post", "text": "no"}),
    ("read_workspace_file", {"path": "x", "start": -1}),
])
def test_actual_native_schema_constraints_reject_before_execution(name, args):
    with pytest.raises((evaluation.EvaluationRefused, ValueError)):
        evaluation._decode(call(name, args), evaluation.native_schemas())


def test_malformed_native_calls_and_multiaction_are_rejected():
    schemas = evaluation.native_schemas()
    with pytest.raises(evaluation.EvaluationRefused, match="duplicate"):
        evaluation._decode(("", [{"function": {"name": "calculate",
            "arguments": '{"expression":"1","expression":"2"}'}}]), schemas)
    for output in ("[TOOL_CALLS]calculate[ARGS]{", "[TOOL_CALLS]missing[ARGS]{}", "[TOOL_CALLS]calculate[ARGS][]"):
        with pytest.raises(ValueError):
            evaluation._decode(output, schemas)
    first = call("calculate", {"expression": "1+1"})
    with pytest.raises(evaluation.EvaluationRefused, match="one action"):
        evaluation._decode(("", first[1] * 2), schemas)


def test_workflow_cannot_modify_native_schema_or_privileges(tmp_path):
    def illicit(spec, *, tools, **kw):
        tools[0]["function"]["parameters"]["additionalProperties"] = True
        return {"system": "go", "tools": tools}
    with pytest.raises(evaluation.EvaluationRefused, match="schemas or privileges"):
        run(tmp_path, apply_workflow=illicit)


def test_bounded_call_budget_and_cancellation_never_pass_gate(tmp_path):
    updates = []
    report = evaluation.receipt_report(run(tmp_path / "budget", max_calls=1, progress=updates.append))
    assert report["calls"] == 1
    assert not report["gate"]["passed"]
    assert "incomplete" in " ".join(report["gate"]["reasons"])
    assert len(updates) == 28
    assert all(set(update) == {"phase", "completed_calls", "max_calls"} for update in updates)
    assert all(update["completed_calls"] <= 1 and update["max_calls"] == 1 for update in updates)
    with pytest.raises(evaluation.EvaluationRefused, match="cancelled"):
        run(tmp_path / "cancel", cancelled=lambda: True)


def test_baseline_binding_and_new_source_hashes_refuse_stale_receipt(tmp_path, monkeypatch):
    receipt = run(tmp_path)
    with pytest.raises(evaluation.EvaluationRefused, match="exact current"):
        evaluation.validate_receipt(receipt, baseline_spec_hash=strategy_digest(BASELINE),
            candidate_spec_hash=strategy_digest(BETTER), baseline_version=1)
    original = evaluation.source_hashes()
    monkeypatch.setattr(evaluation, "source_hashes", lambda: {**original, "workflow": "0" * 64})
    with pytest.raises(evaluation.EvaluationRefused, match="implementation changed"):
        evaluation.validate_receipt(receipt, baseline_spec_hash=strategy_digest(BASELINE),
            candidate_spec_hash=strategy_digest(BETTER), baseline_version=0)


def test_native_provider_refuses_injected_callback_before_any_model_call():
    with pytest.raises(evaluation.EvaluationRefused, match="real native"):
        evaluation.RuntimeGenerationProvider(SyntheticProvider())


def test_native_openai_sdk_call_envelope_matches_local_dict_contract():
    from openai.types.chat import ChatCompletionMessageToolCall
    sdk_call = ChatCompletionMessageToolCall(id="actual-api-shape", type="function",
        function={"name": "calculate", "arguments": '{"expression":"1+1"}'})
    _, name, args = evaluation._decode(("", [sdk_call]), evaluation.native_schemas())
    assert name == "calculate" and args == {"expression": "1+1"}


@pytest.mark.parametrize('source_key,filename', [('voice_api','discord_voice_api.py'),
                                                ('voice_state','discord_voice_state.py'),
                                                ('voice_choice','discord_voice_choice.py'),
                                                ('daily_agenda','daily_agenda.py'),
                                                ('activity_review','activity_review.py'),
                                                ('calling','calling.py'),
                                                ('voice_runtime','astra_voice/runtime.py'),
                                                ('discord_bridge','astra_discord.py')])
def test_changed_voice_evidence_policy_invalidates_existing_candidate_receipt(tmp_path,monkeypatch,source_key,filename):
    source = evaluation._SOURCE_FILES[source_key]
    assert source == evaluation.ROOT/filename
    scratch = tmp_path/filename
    scratch.parent.mkdir(parents=True,exist_ok=True)
    scratch.write_bytes(source.read_bytes())
    monkeypatch.setitem(evaluation._SOURCE_FILES,source_key,scratch)
    receipt = run(tmp_path/'measurement')
    report = evaluation.receipt_report(receipt)
    assert report['source_hashes'][source_key] == evaluation.source_hashes()[source_key]
    scratch.write_bytes(scratch.read_bytes()+b'\n# isolated changed voice evidence policy\n')
    current = evaluation.current_receipt_pins(report)
    assert current['source_hashes'][source_key] != report['source_hashes'][source_key]
    with pytest.raises(evaluation.EvaluationRefused,match='implementation changed'):
        evaluation.validate_receipt(receipt,baseline_spec_hash=strategy_digest(BASELINE),
            candidate_spec_hash=strategy_digest(BETTER),baseline_version=0)
