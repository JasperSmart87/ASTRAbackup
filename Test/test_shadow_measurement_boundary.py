"""Targeted evaluation failures are not measurements; temporary repos only."""
import importlib.util
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from Test.test_checkpoint_source_isolation import (
    campaign, open_and_patch, git, assert_preserved,
)

@pytest.fixture(autouse=True)
def _fix175_gate_off(monkeypatch):
    """fix175: this file tests the legacy write path itself; the self-edit gate (ASTRA_SELF_EDIT_GATE,
    default on) holds these writes for Jasper and is covered by tests/test_fix175.py."""
    monkeypatch.setenv("ASTRA_SELF_EDIT_GATE", "0")


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def shadow(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("shadow_boundary_fixture", ROOT / "tools/shadow_eval.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.PROJECT = tmp_path
    (tmp_path / "target.py").write_text("def operation():\n    return 1\n")
    (tmp_path / "test_target.py").write_text("# target operation\n")
    return module


@pytest.mark.parametrize("code,output,status", [
    (2, "2 errors in 0.01s", "UNKNOWN"),
    (1, "", "UNKNOWN"),
    (7, "4 passed in 0.01s", "UNKNOWN"),
    (0, "interrupted report", "UNKNOWN"),
])
def test_incomplete_child_never_reports_targeted_pass(shadow, monkeypatch, code, output, status):
    monkeypatch.setattr(shadow.subprocess, "run", lambda *a, **kw: SimpleNamespace(
        returncode=code, stdout=output, stderr="fixture diagnostic"))
    result = shadow.run_shadow_eval("target.py", "operation")
    assert result["ok"] is False
    assert result["status"] == status and result["incomplete"] is True


def test_timeout_is_bounded_unknown_and_marker_propagated(shadow, monkeypatch):
    observed = {}
    def launch(command, **kwargs):
        observed.update(kwargs)
        raise subprocess.TimeoutExpired(command, kwargs["timeout"], output="1 passed")
    monkeypatch.setattr(shadow.subprocess, "run", launch)
    result = shadow.run_shadow_eval("target.py")
    assert 0 < observed["timeout"] <= 120
    assert observed["env"]["ASTRA_IN_FAST_EVAL"] == "1"
    assert result["ok"] is False and result["timed_out"] is True
    assert result["status"] == "UNKNOWN"


@pytest.mark.parametrize("code,summary,status,passed,failed,measured", [
    (0, "3 passed, 2 skipped in 0.1s", "PASS", 3, 0, True),
    (1, "1 failed, 2 passed in 0.1s", "FAIL", 2, 1, True),
    (0, "2 skipped in 0.1s", "NOT_SELECTED", 0, 0, False),
    (5, "no tests ran in 0.1s", "NOT_SELECTED", 0, 0, False),
])
def test_complete_pass_fail_and_unselected_are_distinct(shadow, monkeypatch, code, summary, status, passed, failed, measured):
    monkeypatch.setattr(shadow.subprocess, "run", lambda *a, **kw: SimpleNamespace(
        returncode=code, stdout=summary, stderr=""))
    result = shadow.run_shadow_eval("target.py")
    assert result["status"] == status and result["measured"] is measured
    assert result["passed"] == passed and result["failed"] == failed
    assert result["ok"] is (status != "FAIL")


def test_absent_selection_is_not_a_measured_pass(shadow):
    (shadow.PROJECT / "test_target.py").unlink()
    result = shadow.run_shadow_eval("target.py")
    assert result["status"] == "NOT_SELECTED" and result["measured"] is False
    assert result["targeted_tests"] == 0


@pytest.mark.parametrize("status,ok,code", [("UNKNOWN", False, 3), ("FAIL", False, 1), ("PASS", True, 0)])
def test_cli_exit_status_matches_measurement(shadow, monkeypatch, capsys, status, ok, code):
    monkeypatch.setattr(shadow.sys, "argv", ["shadow_eval.py", "--file", "target.py"])
    monkeypatch.setattr(shadow, "run_shadow_eval", lambda *args: {
        "passed": int(ok), "targeted_tests": int(ok), "test_files": [],
        "status": status, "ok": ok,
    })
    assert shadow.main() == code
    assert status in capsys.readouterr().out


@pytest.mark.parametrize("kind", ["incomplete", "exception"])
def test_unknown_shadow_holds_source_snapshot_and_dirty_lived_state(campaign, kind):
    sc = campaign
    open_and_patch(sc)
    before_source = sc.fixture_target.read_bytes()
    before_snapshot = sc.SNAP_FILE.read_bytes()
    before_head = git(sc.fixture_root, "rev-parse", "HEAD")
    script = ("def run_shadow_eval(*args):\n    raise OSError('fixture unavailable')\n"
              if kind == "exception" else
              "def run_shadow_eval(*args):\n    return " + repr({
                  "passed": 0, "targeted_tests": 0, "test_files": [],
                  "ok": False, "status": "UNKNOWN", "incomplete": True,
              }) + "\n")
    (sc.fixture_root / "tools/shadow_eval.py").write_text(script)
    assert sc.cmd_post() == 3
    assert sc.fixture_target.read_bytes() == before_source
    assert sc.SNAP_FILE.read_bytes() == before_snapshot
    assert git(sc.fixture_root, "rev-parse", "HEAD") == before_head
    assert not sc.HISTORY_FILE.exists()
    assert_preserved(sc)


def test_complete_shadow_failure_keeps_actual_rollback(campaign):
    sc = campaign
    open_and_patch(sc)
    (sc.fixture_root / "tools/shadow_eval.py").write_text(
        "def run_shadow_eval(*args):\n    return " + repr({
            "passed": 1, "targeted_tests": 2, "test_files": ["test_target.py"],
            "ok": False, "status": "FAIL", "incomplete": False,
        }) + "\n")
    assert sc.cmd_post() == 1
    assert sc.fixture_target.read_bytes() == sc.fixture_before
    # Existing measured-failure rollback retains its recovery snapshot.
    assert sc.SNAP_FILE.exists()
    assert_preserved(sc)
