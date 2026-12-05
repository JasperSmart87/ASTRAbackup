"""Actual shared PATCH/script lookup helper, isolated source/data trees only."""
import builtins
import ast
import os
from pathlib import Path
import re
from types import SimpleNamespace

import pytest

from astra_v4 import deliberator


@pytest.mark.parametrize("target_request", ["../outside.py", "paper/../../outside.py"])
def test_traversal_rejected_without_outside_read(tmp_path, monkeypatch, target_request):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("private_fixture_value = 1\n", encoding="utf-8")
    reads = []
    original = builtins.open

    def observed(file, *args, **kwargs):
        reads.append(Path(file))
        return original(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", observed)
    message = deliberator.precheck_patch(str(workspace), f"PATCH: {target_request} | wrong | fixed")
    assert "permitted workspace" in message
    assert "private_fixture_value" not in message
    assert not reads
    assert deliberator._find_file(str(workspace), target_request) is None


def test_absolute_escape_cannot_fall_back_to_same_named_local_file(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "outside.py").write_text("local = 2\n")
    outside = tmp_path / "outside.py"
    outside.write_text("private_fixture_value = 1\n")
    monkeypatch.setattr(builtins, "open", lambda *args, **kwargs: pytest.fail("Lookup must not read rejected path"))
    assert deliberator._find_file(str(workspace), str(outside)) is None
    message = deliberator.precheck_patch(str(workspace), f"PATCH: {outside} | ALL | x = 1")
    assert "permitted workspace" in message


def test_resolved_symlink_escape_is_rejected_before_read(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("private_fixture_value = 1\n")
    link = workspace / "linked.py"
    # Windows may not grant symlink creation. Exercise the same resolved-path
    # contract via its OS resolver in that case, with a real lexical fixture file.
    try:
        link.symlink_to(outside)
    except OSError:
        link.write_text("local_fixture = 1\n")
        original_realpath = deliberator.os.path.realpath
        monkeypatch.setattr(deliberator.os.path, "realpath", lambda path: str(outside) if os.path.abspath(path) == str(link) else original_realpath(path))
    monkeypatch.setattr(builtins, "open", lambda *args, **kwargs: pytest.fail("Escaped link must not be opened"))
    assert deliberator._find_file(str(workspace), "linked.py") is None
    assert "permitted workspace" in deliberator.precheck_patch(str(workspace), "PATCH: linked.py | wrong | fixed")


@pytest.mark.parametrize("relative", [
    "continuity.py", "paper/experiments/exp_measure.py", "paper/figures/data.json",
    "paper/figures/data.csv", "astra_tools/instrument.py",
])
def test_intended_workspace_data_and_si_root_remain_readable(tmp_path, relative):
    target = tmp_path / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("actual = 1\n", encoding="utf-8")
    assert deliberator._find_file(str(tmp_path), relative) == str(target.resolve())
    assert deliberator._find_file(str(tmp_path), target.name) == str(target.resolve())
    assert deliberator.precheck_patch(str(tmp_path), f"PATCH: {relative} | actual = 1 | actual = 2") is None


@pytest.mark.parametrize("relative", [
    ".venv/hidden.py", "memory_backups/hidden.py", "logs/hidden.py",
    "nova_forge/hidden.py", ".env", ".env.txt", "secret.pem", "traits.json",
])
def test_excluded_or_credential_surface_is_not_teaching_data(tmp_path, monkeypatch, relative):
    target = tmp_path / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("private_fixture_value = 1\n")
    monkeypatch.setattr(builtins, "open", lambda *args, **kwargs: pytest.fail("Excluded file must not be opened"))
    assert deliberator._find_file(str(tmp_path), relative) is None
    assert deliberator._find_file(str(tmp_path), target.name) is None
    assert "private_fixture_value" not in deliberator.precheck_patch(str(tmp_path), f"PATCH: {relative} | wrong | fixed")


def test_allowed_mismatch_teaches_actual_lines_and_missing_target_stays_missing(tmp_path):
    (tmp_path / "instrument.py").write_text("actual_fixture = 1\n")
    message = deliberator.precheck_patch(str(tmp_path), "PATCH: instrument.py | invented = 1 | corrected = 1")
    assert "actual_fixture = 1" in message
    assert "does not exist" in deliberator.precheck_patch(str(tmp_path), "PATCH: new.py | ALL | actual = 1")


def native_auto_import_rescue():
    """Compile the full current native method without activate's boot imports."""
    source = Path(__file__).resolve().parents[1] / "activate.py"
    tree = ast.parse(source.read_text(encoding="utf-8-sig"))
    nodes = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_auto_import_rescue":
            nodes.append(node)
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in {"_AUTO_IMPORTS", "_NAME_ERROR_RE"} for t in node.targets):
            nodes.append(node)
    assert len(nodes) == 3
    namespace = {"re": re, "V4Core": SimpleNamespace, "deliberator": deliberator,
                 "_durable_replace": os.replace,
                 "log": SimpleNamespace(info=lambda *args: None, debug=lambda *args: None)}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"), namespace)
    return namespace["_auto_import_rescue"]


def test_actual_native_auto_import_cannot_modify_outside_workspace(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("plt.figure()\n")
    before = outside.read_bytes()
    failure = "ERROR: NameError: name 'plt' is not defined"
    result = native_auto_import_rescue()(SimpleNamespace(workspace=str(workspace)), str(outside), failure)
    assert result == failure
    assert outside.read_bytes() == before
    assert not list(tmp_path.rglob("*.tmp"))


def test_actual_native_auto_import_still_repairs_workspace_experiment(tmp_path):
    target = tmp_path / "paper" / "experiments" / "exp_measure.py"
    target.parent.mkdir(parents=True)
    target.write_text("plt.figure()\n")
    result = native_auto_import_rescue()(SimpleNamespace(workspace=str(tmp_path)), "measure", "ERROR: NameError: name 'plt' is not defined")
    assert "[AUTO-IMPORT]" in result
    assert target.read_text() == "import matplotlib.pyplot as plt\nplt.figure()\n"
