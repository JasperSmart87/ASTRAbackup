"""Actual RECORD admission on disposable output artifacts; no living runtime."""
import ast
import json
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from experiment_receipts import (build_execution_receipt, bind_execution_receipt,
                                validate_execution_receipt, match_claim_measurements,
                                split_record_payload, ReceiptError)
import hashlib


SOURCE = Path(__file__).resolve().parent.parent / "dream_exec.py"


@pytest.fixture
def executor(tmp_path, monkeypatch):
    tree = ast.parse(SOURCE.read_text(encoding="utf-8-sig"))
    native = next(node for node in tree.body
                  if isinstance(node, ast.ClassDef) and node.name == "ChainExecutorMixin")
    methods = {"_has_successful_experiment_artifact", "_printed_experiment_numbers",
               "_experiment_numeric_values", "_record_experiment_numeric_error",
               "_experiment_record_provenance"}
    selected = [node for node in native.body
                if isinstance(node, ast.FunctionDef) and node.name in methods]
    branch = next(node for node in ast.walk(native) if isinstance(node, ast.If)
                  and isinstance(node.test, ast.Compare)
                  and isinstance(node.test.left, ast.Name) and node.test.left.id == "verb"
                  and any(isinstance(value, ast.Constant) and value.value == "RECORD"
                          for value in node.test.comparators))
    dispatch = ast.FunctionDef(name="record", args=ast.arguments(
        posonlyargs=[], args=[ast.arg(arg="self"), ast.arg(arg="payload")],
        kwonlyargs=[], kw_defaults=[], defaults=[]), body=branch.body, decorator_list=[])
    capsule = ast.ClassDef(name="ActualRecord", bases=[], keywords=[],
                           body=selected + [dispatch], decorator_list=[])
    scope = {"os": os, "json": json, "re": re, "log": Mock(),
             "validate_execution_receipt": validate_execution_receipt,
             "match_claim_measurements": match_claim_measurements,
             "split_record_payload": split_record_payload, "ReceiptError": ReceiptError}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[capsule], type_ignores=[])),
                 str(SOURCE), "exec"), scope)
    # This unrelated status classifier gets no import-time runtime dependencies.
    monkeypatch.setitem(sys.modules, "dream_prompts", SimpleNamespace(
        is_system_status_evidence=lambda text: "conf now" in text.lower()))
    paper = SimpleNamespace(dir=str(tmp_path), figures_dir=str(tmp_path),
                            resolve_record_target=Mock(return_value={"id": "C1", "text": "Fixture claim"}),
                            get_claim=lambda cid: {"id": cid, "text": "Fixture claim", "confidence": .5},
                            attach_evidence=Mock(), save=Mock())
    owner = scope["ActualRecord"]()
    owner._open_paper = lambda: paper
    owner._source_weight = lambda kind: .7
    owner._experiment_source_literal = Mock(return_value=None)
    owner.brain = SimpleNamespace(state=SimpleNamespace(load_project=lambda: {}),
                                 artificer=SimpleNamespace(workspace=str(tmp_path)))
    owner._ran_experiments = set()
    owner.paper = paper
    (tmp_path / "artifacts").mkdir()

    def artifact(output, status="success", name="fixture", structured=True):
        payload = {"status": status, "run_output": output}
        if structured and isinstance(output, str):
            source = b"print(compute_measurement())\n"
            receipt = build_execution_receipt(source_path="fixture.py", source_bytes=source,
                source_after_sha256=hashlib.sha256(source).hexdigest(), argv=["python", "fixture.py"],
                cwd=str(tmp_path), returncode=0, stdout=output.removeprefix("STDOUT:\n"), stderr="",
                started_at=1, completed_at=2)
            payload["execution_receipt"] = bind_execution_receipt(receipt, "C1", "Fixture claim")
        (tmp_path / "artifacts" / f"{name}.json").write_text(json.dumps(
            payload), encoding="utf-8")

    owner.artifact = artifact
    return owner


def assert_refused_without_writing(owner, result):
    reply = owner.record(f"C1 | {result} | experiment")
    assert reply.startswith("ERROR:"), reply
    owner.paper.attach_evidence.assert_not_called()
    owner.paper.save.assert_not_called()


@pytest.mark.parametrize("claim", [
    "mean=0.42; deviation=999.99", "count=777", "mean=0.7", "delta=7e-12",
    "delta=0", "delta=-0.42", "metric=.7", "metric=NaN", "metric=+Infinity",
    "metric=1e309", "metric=0.7.", "delta=−0.42", "delta-0.42",
])
def test_unsupported_numeric_claim_never_enters_the_paper(executor, claim):
    executor.artifact("STDOUT:\nmean=0.42\n")
    assert_refused_without_writing(executor, claim)


@pytest.mark.parametrize("output", ["", "STDOUT:\ncompleted cleanly\n"])
def test_success_without_numeric_output_cannot_corroborate_a_number(executor, output):
    executor.artifact(output)
    assert_refused_without_writing(executor, "metric=0.42")


@pytest.mark.parametrize("output", [{"mean": .42}, ["mean=0.42"], None])
def test_malformed_output_is_not_coerced_into_a_measurement(executor, output):
    executor.artifact(output)
    assert_refused_without_writing(executor, "metric=0.42")


def test_nonfinite_stdout_cannot_supply_a_finite_measurement(executor):
    executor.artifact("STDOUT:\nmetric=1e309 NaN +Infinity")
    assert_refused_without_writing(executor, "metric=0.42")


@pytest.mark.parametrize(("claim", "output"), [
    ("count=17", "count=17"), ("delta=0", "delta=0"),
    ("delta=-0.42", "delta=-0.42"), ("delta=7e-12", "delta=7e-12"),
    ("metric=.42", "metric=0.42"), ("mean=0.6155", "mean=0.6154674602089661"),
    ("mean=0.42; n=17; deviation=0.11", "mean=0.42 n=17 deviation=0.11"),
    ("betti0=2 betti1=1", "betti0=2 betti1=1"),
    ("count=1,000", "count=1,000"), ("count=1000", "count=1,000"),
    ("delta=−0.42", "delta=-0.42"),
])
def test_all_printed_values_and_reasonable_rounding_remain_accepted(executor, claim, output):
    executor.artifact(f"STDOUT:\n{output}\n")
    reply = executor.record(f"C1 | {claim} | experiment")
    assert reply.startswith("SUCCESS:"), reply
    executor.paper.attach_evidence.assert_called_once()
    executor.paper.save.assert_called_once()


@pytest.mark.parametrize(("claim", "output"), [
    ("metric=11.45", "=== RUN exp42.py -> SUCCESS (rc=0, 11.45s) ===\nSTDOUT:\nmetric=0.42"),
    ("metric=99", "STDERR:\nwarning: 99 observations unavailable\nSTDOUT:\nmetric=0.42"),
    ("metric=99", "STDOUT:\nmetric=0.42\nSTDERR:\nwarning: 99 observations unavailable"),
    ("metric=37", "STDOUT:\nmetric=0.42\n... [37 more lines omitted] ..."),
    ("metric=1234", "STDOUT:\nmetric=0.42\n... [1234 middle bytes omitted; showing head and tail] ..."),
    ("metric=777", "STDOUT:\nexperiment777 completed\nmetric=0.42"),
    ("metric=777", "STDERR:\nwarning\nSTDOUT:\nmetric=777\nSTDOUT:\nmean=0.42"),
    ("metric=0", "STDOUT:\ncount=1,000"),
])
def test_status_stderr_and_excerpt_metadata_are_not_measurements(executor, claim, output):
    executor.artifact(output, structured=False)
    assert_refused_without_writing(executor, claim)


def test_failed_artifact_cannot_supply_an_additional_claimed_value(executor):
    executor.artifact("STDOUT:\nmean=0.42", name="good")
    executor.artifact("STDOUT:\ncount=777", status="failed", name="bad")
    assert_refused_without_writing(executor, "mean=0.42; count=777")


def test_tiny_nonzero_measurement_cannot_be_corroborated_by_zero(executor):
    executor.artifact("STDOUT:\ndelta=0")
    assert_refused_without_writing(executor, "delta=7e-12")


def test_underflowed_claim_cannot_be_corroborated_by_zero(executor):
    executor.artifact("STDOUT:\ndelta=0")
    assert_refused_without_writing(executor, "delta=7e-999")


def test_underflowed_output_cannot_corroborate_zero(executor):
    executor.artifact("STDOUT:\ndelta=7e-999")
    assert_refused_without_writing(executor, "delta=0")


def test_sentence_punctuation_keeps_printed_numbers_visible(executor):
    executor.artifact("STDOUT:\nmean=0.42.")
    assert executor._printed_experiment_numbers() == [.42]


def test_qualitative_experiment_note_keeps_successful_run_requirement(executor):
    assert_refused_without_writing(executor, "The saved trace contains a discontinuity")
    executor.artifact("STDOUT:\nThe saved trace contains a discontinuity")
    assert executor.record("C1 | The saved trace contains a discontinuity | experiment").startswith("SUCCESS:")


@pytest.mark.parametrize("kind", ["literature", "reasoning"])
def test_nonexperimental_values_do_not_require_project_measurements(executor, kind):
    executor._experiment_source_literal.return_value = "0.6154674602089661"
    reply = executor.record(f"C1 | stated constant=0.6154674602089661 | {kind}")
    assert reply.startswith("SUCCESS:"), reply
    executor._experiment_source_literal.assert_not_called()
    executor.paper.attach_evidence.assert_called_once()


def test_system_status_rejection_is_preserved(executor):
    executor.artifact("STDOUT:\nmean=0.96")
    assert_refused_without_writing(executor, "recorded experiment evidence; conf now 0.96")
