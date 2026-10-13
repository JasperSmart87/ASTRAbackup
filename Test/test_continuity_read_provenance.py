"""Actual continuity derivation and dashboard read against isolated disk fixtures."""
import json
import time

import pytest

import continuity
from glassmind import build_continuity_payload


@pytest.fixture(autouse=True)
def no_installed_pattern_books(monkeypatch):
    monkeypatch.setattr(continuity, "_si_from_patterns", lambda workspace="": None)


def claim():
    return {"id": "C7", "status": "hypothesis", "evidence": [],
            "text": "exp_c7_fixture is expected to yield box_dim=1.5852"}


def successful_experiment(stdout="", artifact=""):
    return ("Step 2 [EXPERIMENT]: EXPERIMENT: exp_c7_fixture | code -> "
            "SUCCESS: EXPERIMENT 'exp_c7_fixture' ran.\n"
            + (f"RESULT_REF: {artifact}\n" if artifact else "")
            + f"STDOUT:\n{stdout}\n[OUTCOME]: EXPERIMENT_RAN")


def tree(path):
    return {str(item.relative_to(path)): (item.stat().st_mtime_ns, item.read_bytes())
            if item.is_file() else "directory" for item in path.rglob("*")}


def test_hypothesis_number_cannot_fill_missing_measured_output():
    obligation = continuity._unrecorded_experiment([successful_experiment()], [claim()])
    assert obligation["result_hint"] == ""
    assert "box_dim=1.5852" not in obligation["required_next_move"]
    assert "actual result" in obligation["required_next_move"]
    assert continuity.take_committed_next_step("EXPERIMENT: measure_again | print(17)",
        ledger_data={"active_obligation": obligation}) is None


def test_actual_stdout_has_priority_over_hypothesized_value():
    obligation = continuity._unrecorded_experiment([successful_experiment("box_dim=1.43")], [claim()])
    assert obligation["result_hint"] == "box_dim=1.43"
    assert obligation["required_next_move"] == "RECORD: C7 | box_dim=1.43 | experiment"


def test_artifact_reference_is_retained_without_inventing_its_contents():
    obligation = continuity._unrecorded_experiment(
        [successful_experiment(artifact="paper/figures/fixture.json")], [claim()])
    assert obligation["result_ref"] == "paper/figures/fixture.json"
    assert obligation["result_hint"] == ""
    assert "1.5852" not in obligation["required_next_move"]


def test_fresh_dashboard_read_creates_no_paper_or_ledger(tmp_path):
    before = tree(tmp_path)
    payload = build_continuity_payload(str(tmp_path), {"title": "Fixture", "history": []})
    assert payload["available"]
    assert tree(tmp_path) == before


def test_read_does_not_decrement_or_rewrite_si_cooldown(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    cooldown = tools / ".si_abandon_cooldown.json"
    cooldown.write_text(json.dumps({"entries": [{"ts": time.time(), "target": "continuity.py",
        "error_type": "FixtureError", "cycles_left": 8}]}), encoding="utf-8")
    before = tree(tmp_path)
    ledger = continuity.ContinuityLedger(str(tmp_path))
    ledger.update_from_project({"title": "Fixture", "history": []}, persist=False)
    assert tree(tmp_path) == before
    ledger.update_from_project({"title": "Fixture", "history": []})
    assert json.loads(cooldown.read_text(encoding="utf-8"))["entries"][0]["cycles_left"] == 7
    assert (tmp_path / "continuity" / "ledger.json").is_file()


def unsatisfiable_repair():
    return ["Step 2 [RUN]: RUN: astra_tools/fixture_unsupported.py -> ERROR: failed\n"
            "Traceback (most recent call last):\nRuntimeError: fixture",
            *[f"Step 2 [DEBUG]: DEBUG: astra_tools/fixture_unsupported.py -> "
              f"[COMMAND FAILURE] not found in my code surface {n}" for n in range(3)]]


def test_read_derives_repair_abandonment_without_persisting_it(tmp_path):
    project = {"title": "Fixture", "history": unsatisfiable_repair()}
    before = tree(tmp_path)
    ledger = continuity.ContinuityLedger(str(tmp_path))
    assert ledger.update_from_project(project, persist=False) is None
    assert tree(tmp_path) == before
    ledger.update_from_project(project)
    cooldown = tmp_path / "tools" / ".repair_abandon_cooldown.json"
    assert cooldown.is_file()
    assert json.loads(cooldown.read_text(encoding="utf-8"))["entries"][0]["filename"] == "fixture_unsupported.py"


@pytest.mark.parametrize("project", [None, {"title": "Fixture", "history": []}])
def test_dashboard_read_of_corrupt_ledger_creates_no_backup(tmp_path, project):
    folder = tmp_path / "continuity"
    folder.mkdir()
    (folder / "ledger.json").write_text("{broken fixture", encoding="utf-8")
    before = tree(tmp_path)
    payload = build_continuity_payload(str(tmp_path), project)
    assert payload["available"]
    assert tree(tmp_path) == before


def test_dashboard_derives_open_claim_without_creating_paper_subdirectories(tmp_path):
    paper = tmp_path / "paper"
    paper.mkdir()
    (paper / "claims.json").write_text(json.dumps({"claims": [claim()]}), encoding="utf-8")
    before = tree(tmp_path)
    payload = build_continuity_payload(str(tmp_path), {"title": "Fixture", "history": []})
    assert payload["active_obligation"]["mode"] == "gather_evidence"
    assert payload["active_obligation"]["claim_id"] == "C7"
    assert tree(tmp_path) == before
