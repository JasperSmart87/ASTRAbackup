"""Actual native evidence paths; isolated modules, temp books, mocked processes."""
import ast
import base64
import copy
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import types
from unittest.mock import Mock

import pytest
import experiment_receipts as receipts

ROOT = Path(__file__).resolve().parent.parent


def isolated_paper(monkeypatch):
    tree = ast.parse((ROOT / "paper.py").read_text(encoding="utf-8-sig"))
    tree.body = [node for node in tree.body if not
                 (isinstance(node, ast.ImportFrom) and node.module == "atomic_io")]
    module = types.ModuleType("isolated_receipt_paper")
    module._durable_replace = os.replace
    exec(compile(tree, str(ROOT / "paper.py"), "exec"), module.__dict__)
    monkeypatch.setitem(sys.modules, "paper", module)
    return module


def isolated_executor():
    tree = ast.parse((ROOT / "dream_exec.py").read_text(encoding="utf-8-sig"))
    selected = [node for node in tree.body if isinstance(node, (ast.ClassDef, ast.FunctionDef))]
    future = ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)
    scope = {"ast": ast, "os": os, "re": re, "json": json, "datetime": datetime,
             "sys": sys, "time": __import__("time"), "subprocess": Mock(), "_sp": Mock(),
             "_Path": Path, "log": Mock(), "_durable_replace": os.replace,
             **{name: getattr(receipts, name) for name in
                ("ExecutionReport", "ReceiptError", "bind_execution_receipt",
                 "validate_execution_receipt", "match_claim_measurements", "split_record_payload")}}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[future] + selected, type_ignores=[])),
                 str(ROOT / "dream_exec.py"), "exec"), scope)
    return scope["ChainExecutorMixin"]()


def make_receipt(stdout="mean=0.42", stderr="", source=b"print(compute_measurement())\n", **overrides):
    arguments = dict(source_path="paper/experiments/exp_fixture.py", source_bytes=source,
                     source_after_sha256=hashlib.sha256(source).hexdigest(), argv=["python", "fixture.py"],
                     cwd="fixture", returncode=0, stdout=stdout, stderr=stderr,
                     started_at=1.0, completed_at=2.0)
    arguments.update(overrides)
    return receipts.build_execution_receipt(**arguments)


@pytest.fixture
def native(tmp_path, monkeypatch):
    paper = isolated_paper(monkeypatch)
    monkeypatch.setitem(sys.modules, "dream_prompts", types.SimpleNamespace(
        is_system_status_evidence=lambda text: "conf now" in text.lower()))
    monkeypatch.setitem(sys.modules, "config", types.SimpleNamespace(CONFIG=types.SimpleNamespace(dream=None)))
    owner = isolated_executor()
    owner._maybe_autocomplete_apprentice = lambda command: None
    owner._source_weight = lambda kind: .8
    owner.brain = types.SimpleNamespace(
        artificer=types.SimpleNamespace(workspace=str(tmp_path)),
        state=types.SimpleNamespace(load_project=lambda: {}), coder=types.SimpleNamespace())
    book = owner._open_paper()
    cid = book.add_claim("Mean of the selected fixture samples")
    book.save()
    owner.fixture_claim = cid
    owner.fixture_paper = paper
    return owner


def run_fixture(owner, stdout, *, name="fixture", claim=None, stderr="", structured=True):
    source = b"print(compute_measurement())\n"
    path = Path(owner.brain.artificer.workspace) / "paper/experiments/exp_fixture.py"
    path.write_bytes(source)
    receipt = make_receipt(stdout, stderr, source)
    report = receipts.ExecutionReport("=== RUN fixture -> SUCCESS (rc=0) ===\nSTDOUT:\n" + stdout,
                                      receipt if structured else None)
    owner.brain.coder.run = Mock(return_value=report)
    selected = name + ("@" + claim if claim else "")
    answer = owner._execute_architect_command(f"EXPERIMENT: {selected} | paper/experiments/exp_fixture.py")
    assert answer.startswith("SUCCESS:"), answer
    return answer


def record(owner, result, cid=None, ref=None):
    payload = f"RECORD: {cid or owner.fixture_claim} | {result} | experiment"
    return owner._execute_architect_command(payload + (" | " + ref if ref else ""))


def test_actual_native_roundtrip_durable_restart_and_immutable_run(native):
    answer = run_fixture(native, "mean=0.6154674602089661; count=42")
    receipt = receipts.validate_execution_receipt(answer.execution_receipt)
    runs = Path(native.brain.artificer.workspace) / "paper/artifacts/runs"
    saved = runs / (receipt["run_id"] + ".json")
    before = saved.read_bytes()
    assert json.loads(before)["execution_receipt"] == receipt
    native._ran_experiments = set()  # Simulate executor restart.
    assert record(native, "mean=0.6155; count=42", ref=receipt["run_id"]).startswith("SUCCESS:")
    claim = native._open_paper().get_claim(native.fixture_claim)
    assert claim["evidence"][0]["provenance"]["receipt_sha256"] == receipt["receipt_sha256"]
    assert claim["confidence"] > .3333
    run_fixture(native, "mean=0.5; count=41")
    assert saved.read_bytes() == before


@pytest.mark.parametrize("field", ["run_id", "source_sha256", "receipt_sha256"])
def test_saved_provenance_metadata_cannot_outvote_its_receipt_on_verify(native, field):
    run_fixture(native, "mean=0.42")
    assert record(native, "mean=0.42").startswith("SUCCESS:")
    book = native._open_paper()
    claim = book.get_claim(native.fixture_claim)
    claim["evidence"][0]["provenance"][field] = "tampered"
    assert book.settle(native.fixture_claim) == "uncertain"
    assert claim["confidence"] == .3333


@pytest.mark.parametrize("claim", ["mean=0.42; count=777", "count=0.42", "mean=17", "mean=0",
                                  "mean=-.42", "mean=NaN", "mean=1e999", "mean=7e-999",
                                  "unlabelled 0.42", "mean=0.42, other=999"])
def test_named_quantities_are_checked_without_any_match_escape(native, claim):
    run_fixture(native, "mean=0.42; count=17")
    path = Path(native.brain.artificer.workspace) / "paper/claims.json"
    before = path.read_bytes()
    assert record(native, claim).startswith("ERROR:")
    assert path.read_bytes() == before


def test_metrics_from_different_runs_cannot_be_pooled(native):
    run_fixture(native, "mean=0.42", name="first")
    run_fixture(native, "count=17", name="second")
    assert record(native, "mean=0.42; count=17").startswith("ERROR:")


def test_multiple_matching_runs_require_explicit_selection(native):
    first = run_fixture(native, "mean=0.42", name="first")
    run_fixture(native, "mean=0.42", name="second")
    assert record(native, "mean=0.42").startswith("ERROR:")
    assert record(native, "mean=0.42", ref=first.execution_receipt["run_id"]).startswith("SUCCESS:")


def test_claim_identity_and_text_revision_are_bound(native):
    answer = run_fixture(native, "mean=0.42")
    book = native._open_paper()
    other = book.add_claim("A different fixture claim")
    book.save()
    assert record(native, "mean=0.42", cid=other).startswith("ERROR:")
    book = native._open_paper()
    book.get_claim(native.fixture_claim)["text"] = "Changed sample selection"
    book.save()
    assert record(native, "mean=0.42", ref=answer.execution_receipt["run_id"]).startswith("ERROR:")


def test_multiple_claims_need_explicit_binding_and_unknown_id_never_runs(native):
    book = native._open_paper()
    book.add_claim("Another open claim")
    book.save()
    run_fixture(native, "mean=0.42")
    assert record(native, "mean=0.42").startswith("ERROR:")
    answer = run_fixture(native, "mean=0.42", name="explicit", claim=native.fixture_claim)
    assert record(native, "mean=0.42", ref=answer.execution_receipt["run_id"]).startswith("SUCCESS:")
    native.brain.coder.run.reset_mock()
    assert native._execute_architect_command("EXPERIMENT: bad@C99 | existing.py").startswith("ERROR:")
    native.brain.coder.run.assert_not_called()


@pytest.mark.parametrize("value", ["0", "-.5", "7e-12", "1,000", "9007199254740993"])
def test_exact_zero_tiny_signed_and_integer_measurements(native, value):
    answer = run_fixture(native, f"delta={value}")
    assert record(native, f"delta={value}", ref=answer.execution_receipt["run_id"]).startswith("SUCCESS:")


def test_integer_counts_match_exactly_and_tiny_nonzero_never_matches_zero(native):
    answer = run_fixture(native, "count=1000; delta=0")
    assert record(native, "count=999", ref=answer.execution_receipt["run_id"]).startswith("ERROR:")
    assert record(native, "delta=7e-12", ref=answer.execution_receipt["run_id"]).startswith("ERROR:")


def test_stdout_stderr_markers_have_no_power_over_structured_streams(native):
    answer = run_fixture(native, "STDERR:\nmean=0.42\nSTDOUT:\ncount=17", stderr="STDOUT:\nmean=9.8765")
    assert record(native, "mean=0.42; count=17", ref=answer.execution_receipt["run_id"]).startswith("SUCCESS:")
    assert record(native, "mean=9.8765", ref=answer.execution_receipt["run_id"]).startswith("ERROR:")


def test_legacy_and_qualitative_observations_remain_unverified_without_confidence(native):
    answer = run_fixture(native, "mean=0.42", structured=False)
    assert answer.execution_receipt is None
    assert record(native, "mean=0.42").startswith("ERROR:")
    assert record(native, "The trace contains a discontinuity").startswith("SUCCESS:")
    book = native._open_paper()
    claim = book.get_claim(native.fixture_claim)
    assert claim["confidence"] == .3333
    assert claim["evidence"][0]["provenance"]["verification"] == "legacy_unverified"
    assert book.settle(native.fixture_claim) == "uncertain"
    assert "legacy_unverified" in book._fmt_claim(claim)
    for kind in ("reasoning", "literature"):
        assert native._execute_architect_command(
            f"RECORD: {native.fixture_claim} | approximation=9.87654321 | {kind}").startswith("SUCCESS:")


def test_existing_legacy_confidence_is_not_reused_as_measured_support(native):
    book = native._open_paper()
    claim = book.get_claim(native.fixture_claim)
    claim.update(confidence=.99, alpha=99, beta=1, status="supported", evidence=[
        {"kind": "experiment", "result": "old=1", "ref": "old"}])
    before = copy.deepcopy(claim["evidence"])
    assert book.settle(native.fixture_claim) == "uncertain"
    assert claim["confidence"] == .3333 and claim["evidence"] == before


def test_same_run_cannot_inflate_confidence_by_repeated_or_rounded_records(native):
    answer = run_fixture(native, "mean=0.6154674602089661; count=17")
    ref = answer.execution_receipt["run_id"]
    assert record(native, "mean=0.6155", ref=ref).startswith("SUCCESS:")
    first = native._open_paper().get_claim(native.fixture_claim)["confidence"]
    assert record(native, "mean=0.6154; count=17", ref=ref).startswith("SUCCESS:")
    assert native._open_paper().get_claim(native.fixture_claim)["confidence"] == first


@pytest.mark.parametrize("field", ["stdout", "stderr", "measurements", "source", "claim_binding"])
def test_tampered_receipt_is_not_evidence(field):
    value = make_receipt()
    value[field] = "tampered"
    with pytest.raises(receipts.ReceiptError):
        receipts.validate_execution_receipt(value)


@pytest.mark.parametrize("stdout", ['{"delta":7e-999}', '{"delta":NaN}',
                                     '{"mean":1,"mean":2}', 'mean=1\nmean=2'])
def test_invalid_or_ambiguous_json_and_repeated_metrics_never_corroborate(stdout):
    receipt = receipts.bind_execution_receipt(make_receipt(stdout), "C1", "fixture")
    with pytest.raises(receipts.ReceiptError):
        receipts.match_claim_measurements(receipt, "C1", "fixture", "delta=0; mean=2")


def test_pipe_payload_and_typed_json_contract():
    assert receipts.split_record_payload(r"C1 | a\|b\alpha | reasoning") == ("C1", r"a|b\alpha", "reasoning", "")
    assert receipts.split_record_payload("C1 | a|b | literature") == ("C1", "a|b", "literature", "")
    assert receipts.split_record_payload('C1 | {"mean":0.42} | experiment | paper/artifacts/x.json') == (
        "C1", '{"mean":0.42}', "experiment", "paper/artifacts/x.json")
    receipt = receipts.bind_execution_receipt(make_receipt('{"betti":[2,1],"mean":0.42}'), "C1", "fixture")
    assert receipts.match_claim_measurements(receipt, "C1", "fixture", '{"betti":[2,1],"mean":0.42}')


def test_actual_coder_retains_untruncated_streams_and_checks_source(tmp_path, monkeypatch):
    tree = ast.parse((ROOT / "coder.py").read_text(encoding="utf-8-sig"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "Coder")
    future = ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)
    proc = types.SimpleNamespace(returncode=0, stdout=("noise\n" * 1000) + "mean=0.42", stderr="STDOUT:\nmean=999")
    runner = Mock(return_value=proc)
    scope = {"os": os, "re": re, "sys": sys, "hashlib": hashlib, "shlex": __import__("shlex"),
             "time": __import__("time"), "CONFIG": types.SimpleNamespace(), "_BASE_DIR": str(tmp_path),
             "log": Mock(), "subprocess": types.SimpleNamespace(run=runner, TimeoutExpired=subprocess.TimeoutExpired)}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[future, cls], type_ignores=[])),
                 str(ROOT / "coder.py"), "exec"), scope)
    source = tmp_path / "fixture.py"
    source.write_bytes(b"print(compute())\n")
    coder = scope["Coder"].__new__(scope["Coder"])
    coder.base = str(tmp_path)
    coder._resolve = lambda *args, **kwargs: str(source)
    coder.artificer = types.SimpleNamespace(workspace=str(tmp_path))
    coder.cfg = types.SimpleNamespace(execution=types.SimpleNamespace(subprocess_timeout=1))
    report = coder.run("fixture.py")
    receipt = receipts.validate_execution_receipt(report.execution_receipt)
    assert isinstance(report, str) and receipt["stdout"] == proc.stdout and receipt["stderr"] == proc.stderr
    assert len(report) < len(receipt["stdout"])
    assert receipt["measurements"] == {"mean": .42}
    assert base64.b64decode(receipt["source"]["content_b64"]) == source.read_bytes()
    runner.assert_called_once()
    assert base64.b64decode(runner.call_args.kwargs['input']) == source.read_bytes()
    assert runner.call_args.args[0][1:3] == ['-c', receipts.SNAPSHOT_BOOTSTRAP]
    def source_changed(*args, **kwargs):
        source.write_bytes(b"changed during fake execution\n")
        return proc
    runner.side_effect = source_changed
    with pytest.raises(receipts.ReceiptError, match="source changed"):
        receipts.validate_execution_receipt(coder.run("fixture.py").execution_receipt)
