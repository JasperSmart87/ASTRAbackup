"""Policy gates consume command-bound proof, with actual native PATCH/SLEEP paths."""
import copy
import hashlib
from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
import behavior_guards as bg
import experiment_receipts as receipts
import novelty_reward as nov
from test_structured_experiment_receipts import native, make_receipt
from test_activate_record_provenance import actual_executor


FAILURE = "Step 1 [REPAIR TARGET]: for 'instrument.py'. Exception: ImportError: missing fixture"
COMMAND = "EXPERIMENT: fixture | print(compute_measurement())"


def report(command=COMMAND, stdout="mean=17", stderr="", **kwargs):
    return receipts.ExecutionReport("SUCCESS: EXPERIMENT fixture\nSTDOUT:\n" + stdout,
                                    make_receipt(stdout, stderr, **kwargs), command)


def action(command=COMMAND, value=None, anchor=FAILURE):
    value = value if value is not None else report(command)
    return {"command": command, "execution_receipt": getattr(value, "execution_receipt", None),
            "execution_command_sha256": getattr(value, "execution_command_sha256", None),
            "action_receipt": getattr(value, "action_receipt", None),
            "history_anchor_sha256": hashlib.sha256(anchor.encode()).hexdigest(), "history_index": 1}


@pytest.fixture(autouse=True)
def no_runtime_imports(monkeypatch):
    monkeypatch.setitem(sys.modules, "continuity", NS(is_disposable_experiment_script=lambda _: False))
    monkeypatch.setitem(sys.modules, "command_model", NS(canonicalize_verb=lambda command: command.partition(":")[0].upper()))


@pytest.mark.parametrize("later", [
    "Step 2 [PATCH]: PATCH: instrument.py | old | new -> ERROR: unsuccessful",
    "Step 2 [PATCH]: PATCH: instrument.py | old | new -> UNSUCCESSFUL: quoted SUCCESS",
    "Step 2 [EXPERIMENT]: EXPERIMENT: instrument -> ERROR: quoted EXPERIMENT_RAN SUCCESS",
    "Step 2 [PATCH]: PATCH: instrument.py | old | new -> SUCCESS: legacy display only",
])
def test_text_mentions_do_not_clear_repairs_or_inventory(later):
    assert bg.active_repair_filename([FAILURE, later]) == "instrument.py"
    assert bg.repair_needs_inventory([FAILURE, later])


def test_downgrade_is_exact_policy_envelope_not_quoted_run_output():
    quoted = "Step 2 [EXPERIMENT]: EXPERIMENT: other -> SUCCESS: stdout EXPERIMENT DOWNGRADED: instrument"
    assert bg.active_repair_filename([FAILURE, quoted]) == "instrument.py"
    actual = "Step 2 [DOWNGRADE_EXPERIMENT]: DOWNGRADE_EXPERIMENT: instrument -> EXPERIMENT DOWNGRADED: 'instrument' failed"
    assert bg.active_repair_filename([FAILURE, actual]) == ""
    exhausted = "Step 2 [EXPERIMENT]: EXPERIMENT: instrument | print(measurement()) -> EXPERIMENT DOWNGRADED: 'instrument' failed"
    assert bg.active_repair_filename([FAILURE, exhausted]) == ""
    assert bg.active_repair_filename([FAILURE, actual.replace("instrument ->", "other ->")]) == "instrument.py"


def test_only_targeted_command_bound_patch_and_correct_history_anchor_clear_repair():
    command = "PATCH: instrument.py | old | new"
    value = receipts.ActionReport("SUCCESS: patched", receipts.build_patch_receipt(command, "instrument.py", b"old", b"new"))
    record = action(command, value)
    assert bg.active_repair_filename([FAILURE], action_history=[record]) == ""
    assert not bg.repair_needs_inventory([FAILURE], action_history=[record])
    assert bg.successful_repair_after(record, ["unrelated", FAILURE], 1, "instrument.py")
    for changed in ({**record, "command": command + " tampered"},
                    {**record, "history_anchor_sha256": "0" * 64}):
        assert bg.active_repair_filename([FAILURE], action_history=[changed]) == "instrument.py"
    later_failure = FAILURE.replace("Step 1", "Step 3")
    assert bg.active_repair_filename([FAILURE, later_failure], action_history=[record]) == "instrument.py"


@pytest.mark.parametrize("value", ["UNSUCCESSFUL: ripser betti=17", "ERROR: quoted SUCCESS: ripser betti=17",
                                   "SUCCESS: ripser betti=17", "SUCCESS: Installed ripser"])
def test_legacy_success_and_failed_quoted_numbers_do_not_become_facts(value):
    assert bg.harvest_tool_facts(["older unverified note"], value) == ["older unverified note"]


def test_tool_mentions_and_stderr_numbers_are_not_measurements():
    value = report(stdout="mean=17", stderr="ripser failed betti=999", source=b"import ripser\nprint(mean)\n")
    facts = bg.harvest_tool_facts([], value, command=COMMAND)
    assert len(facts) == 1 and "mean=17" in facts[0]
    assert "ripser" not in facts[0] and "999" not in facts[0]
    assert "interpretation unverified" in facts[0]
    assert bg.harvest_tool_facts([], value, command=COMMAND + " different") == []
    assert "remain unverified" in bg.format_tool_facts_block(["old ripser assertion"])


def test_novelty_uses_same_named_metrics_source_and_actual_successful_run():
    value = report()
    prior = action(value=value)
    assert nov.reward_clamp_for(COMMAND, value, [prior])[0] == "known_result"
    assert nov.reward_clamp_for(COMMAND, "UNSUCCESSFUL: mean=17 quoted SUCCESS", [prior]) is None
    assert nov.reward_clamp_for(COMMAND, "SUCCESS: mean=17", [prior]) is None
    assert nov.history_experiment_signatures(["EXPERIMENT: fixture -> UNSUCCESSFUL: SUCCESS"]) == set()
    other_command = "EXPERIMENT: other | print(other_measurement())"
    assert nov.reward_clamp_for(other_command, report(other_command, "count=17"), [prior]) is None
    assert nov.reward_clamp_for(COMMAND, value, [action(COMMAND + " tampered", value)]) is None


def test_bare_fingerprint_is_explicit_policy_not_measured_fact():
    fingerprint = nov.experiment_body_signature(COMMAND)
    answer = nov.should_block_experiment(COMMAND, [], [fingerprint])
    assert answer.startswith("[REPEAT POLICY]") and "does not verify" in answer
    assert nov.reward_clamp_for(COMMAND, answer)[0] == "repeat_policy"


def test_actual_native_patch_receipt_requires_real_target_byte_change(native):
    target = Path(native.brain.artificer.workspace) / "instrument.py"
    native._root = native.brain.artificer.workspace
    target.write_bytes(b"value = 1\n")
    native._try_promote_patch_to_write = lambda *args: None
    native._si_reconcile_inflight = lambda: (None, "")
    native._si_effective_whitelist = lambda: set()
    native.brain.artificer._secure_path = lambda name: (str(target), name)
    def patch(name, old, new):
        target.write_text(target.read_text().replace(old, new), encoding="utf-8")
        return "SUCCESS: Found and patched code in instrument.py."
    native.brain.artificer.patch_document = patch
    command = "PATCH: instrument.py | value = 1 | value = 2"
    value = native._execute_architect_command(command)
    proof = receipts.checked_patch_receipt(value, command)
    assert proof is not None and target.read_text() == "value = 2\n", value
    assert receipts.checked_patch_receipt(value, command + " changed") is None
    native.brain.artificer.patch_document = lambda *args: "SUCCESS: claimed change without bytes"
    assert getattr(native._execute_architect_command(command), "action_receipt", None) is None


@pytest.mark.parametrize("existing", [True, False])
@pytest.mark.parametrize("append_outcome", ["unsaved", "missing_saved", "exception"])
def test_actual_sleep_failure_preserves_note_history_and_process(native, monkeypatch, existing, append_outcome):
    root = Path(native.brain.artificer.workspace)
    native._root = str(root)
    native._si_reconcile_inflight = lambda: (None, "")
    note = root / "continuity_note.txt"
    prior = b"prior waking note\r\n"
    if existing:
        note.write_bytes(prior)
    history = [FAILURE]
    native.brain.state.load_project = lambda: {"history": history}
    append = Mock(side_effect=OSError("fixture disk full")) if append_outcome == "exception" else Mock(
        return_value=NS(saved=False, error="fixture disk full") if append_outcome == "unsaved" else {})
    ledger = NS(last_sleep_ts=lambda _: None, append_event=append, mark_exit_already_recorded=Mock())
    training = NS(note_sleep_training_request=Mock())
    monkeypatch.setitem(sys.modules, "sleep_ledger", ledger)
    monkeypatch.setitem(sys.modules, "tools", NS(adapter_train=training))
    monkeypatch.setenv("ASTRA_CONTINUITY_NOTE_PATH", str(note))
    answer = native._execute_architect_command("SLEEP: fixture reason")
    assert answer.startswith("ERROR:") and "process stays up" in answer
    assert not getattr(native, "_sleep_requested", False)
    assert ledger.mark_exit_already_recorded.call_count == training.note_sleep_training_request.call_count == 0
    assert history == [FAILURE]
    assert note.read_bytes() == prior if existing else not note.exists()


def test_actual_sleep_saved_receipt_arms_only_after_durability(native, monkeypatch):
    root = Path(native.brain.artificer.workspace)
    native._root = str(root)
    native._si_reconcile_inflight = lambda: (None, "")
    ledger = NS(last_sleep_ts=lambda _: None, append_event=Mock(return_value=NS(saved=True, error="")),
                mark_exit_already_recorded=Mock())
    training = NS(note_sleep_training_request=Mock(return_value={"requested": False}))
    monkeypatch.setitem(sys.modules, "sleep_ledger", ledger)
    monkeypatch.setitem(sys.modules, "tools", NS(adapter_train=training))
    monkeypatch.setenv("ASTRA_CONTINUITY_NOTE_PATH", str(root / "note.txt"))
    answer = native._execute_architect_command("SLEEP: fixture reason")
    assert answer.startswith("SUCCESS:") and native._sleep_requested
    assert ledger.mark_exit_already_recorded.call_count == training.note_sleep_training_request.call_count == 1


def test_receipt_escape_roundtrip_and_canonical_uuid():
    text = r"qualitative | pipeline C:\folder\source.py"
    encoded = receipts.escape_record_field(text)
    assert receipts.split_record_payload("C1 | " + encoded + " | reasoning")[1] == text
    checked = make_receipt(run_id="ABCDEFAB-CDEF-ABCD-EFAB-CDEFABCDEFAB")
    assert checked["run_id"] == "abcdefab-cdef-abcd-efab-cdefabcdefab"
    receipts.validate_execution_receipt(checked)


@pytest.mark.parametrize("output", ["SUCCESS: mean=17 ripser", "UNSUCCESSFUL: quoted SUCCESS mean=17"])
def test_actual_activate_legacy_output_never_marks_run_or_facts(tmp_path, output):
    core, commands, _ = actual_executor(tmp_path, "unusable", False, output=lambda _: output, behavior=bg, novelty=nov)
    value = core.dreamer._execute_architect_command(COMMAND)
    assert commands == [COMMAND]
    assert not core.ran_this_session and not core.ran_signatures and core.tool_facts == []
    assert not getattr(core, "_action_history", [])
    assert core.pending_reward_clamp in ("unverified_execution", "bad")


def test_actual_activate_preserves_report_binding_and_fresh_action_anchor(tmp_path):
    core, commands, _ = actual_executor(tmp_path, "unusable", False, output=report, history=[FAILURE], behavior=bg, novelty=nov)
    value = core.dreamer._execute_architect_command(COMMAND)
    assert receipts.checked_report_receipt(value, COMMAND)
    assert core.ran_this_session and core.ran_signatures and "mean=17" in core.tool_facts[0]
    entry = core._action_history[0]
    assert entry["history_anchor_sha256"] == hashlib.sha256(FAILURE.encode()).hexdigest()
    assert entry["execution_receipt"] == value.execution_receipt
    assert core.dreamer._action_history is core._action_history


def test_actual_activate_name_collision_keeps_explicit_claim_binding(tmp_path):
    core, commands, _ = actual_executor(tmp_path, "unusable", False, output=report)
    core.ran_this_session.add("fixture")
    core.ran_signatures.add("earlier-different-body")
    core.dreamer._execute_architect_command("EXPERIMENT: fixture@C7 | print(compute_measurement())")
    assert commands == ["EXPERIMENT: fixture_2@C7 | print(compute_measurement())"]


def test_actual_activate_record_assesses_selected_snapshot_not_latest_run(tmp_path):
    core, commands, claim = actual_executor(tmp_path, "unusable", False)
    captured = make_receipt(source=b"print(selected_computation())\n")
    core.dreamer._open_paper = lambda: NS(get_claim=lambda _: claim)
    core.dreamer._experiment_record_provenance = Mock(return_value={"verification": "execution_receipt", "execution_receipt": captured})
    core.last_experiment = ("unrelated_later.py", NS(flagged=True))
    command = "RECORD: C7 | mean=17 | experiment | paper/artifacts/runs/selected.json"
    core.dreamer._execute_architect_command(command)
    assert commands == [command]
    assert core.last_experiment == (captured["source"]["path"], None)
    core.dreamer._experiment_record_provenance.assert_called_once_with("mean=17", claim, "paper/artifacts/runs/selected.json")
