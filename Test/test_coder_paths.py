from __future__ import annotations

from types import SimpleNamespace

from coder import Coder


def make_coder(tmp_path):
    workspace = tmp_path / "astra_workspace"
    workspace.mkdir()
    coder = Coder(SimpleNamespace(workspace=str(workspace)))
    coder.base = str(tmp_path)
    return coder, workspace


def test_read_prefers_paper_experiment_over_legacy_root_duplicate(tmp_path):
    coder, workspace = make_coder(tmp_path)
    (workspace / "exp_probe.py").write_text("print('legacy')", encoding="utf-8")
    nested = workspace / "paper" / "experiments"
    nested.mkdir(parents=True)
    (nested / "exp_probe.py").write_text("print('paper')", encoding="utf-8")

    resolved = coder._resolve("exp_probe.py")

    assert resolved is not None
    assert resolved.replace("\\", "/").endswith("astra_workspace/paper/experiments/exp_probe.py")


def test_run_prefers_paper_experiment_over_legacy_root_duplicate(tmp_path):
    coder, workspace = make_coder(tmp_path)
    (workspace / "exp_probe.py").write_text("print('legacy')", encoding="utf-8")
    nested = workspace / "paper" / "experiments"
    nested.mkdir(parents=True)
    (nested / "exp_probe.py").write_text("print('paper')", encoding="utf-8")

    resolved = coder._resolve("exp_probe.py", search_executable=True)

    assert resolved is not None
    assert resolved.replace("\\", "/").endswith("astra_workspace/paper/experiments/exp_probe.py")


def test_read_prefers_paper_figures_for_result_data(tmp_path):
    coder, workspace = make_coder(tmp_path)
    (workspace / "result.json").write_text('{"legacy": true}', encoding="utf-8")
    figures = workspace / "paper" / "figures"
    figures.mkdir(parents=True)
    (figures / "result.json").write_text('{"paper": true}', encoding="utf-8")

    resolved = coder._resolve("result.json")

    assert resolved is not None
    assert resolved.replace("\\", "/").endswith("astra_workspace/paper/figures/result.json")


def test_read_accepts_accidental_workspace_prefix(tmp_path):
    coder, workspace = make_coder(tmp_path)
    (workspace / "paper" / "figures").mkdir(parents=True)
    (workspace / "paper" / "figures" / "result.json").write_text("{}", encoding="utf-8")

    resolved = coder._resolve("astra_workspace\\paper\\figures\\result.json")

    assert resolved is not None
    assert resolved.replace("\\", "/").endswith("astra_workspace/paper/figures/result.json")


def test_read_extensionless_target_resolves_to_py(tmp_path):
    # Live 2026-06-28: the Architect issued `READ: paper/experiments/exp_foo`
    # (no .py); the resolver failed, poisoned missing_files, and the V4 layer then
    # refused every later attempt on the real .py. Extensionless targets must
    # fall back to the .py source.
    coder, workspace = make_coder(tmp_path)
    nested = workspace / "paper" / "experiments"
    nested.mkdir(parents=True)
    (nested / "exp_joint.py").write_text("x = 1\n", encoding="utf-8")

    r_path = coder._resolve("paper/experiments/exp_joint")   # path, no extension
    assert r_path and r_path.replace("\\", "/").endswith(
        "astra_workspace/paper/experiments/exp_joint.py")

    r_base = coder._resolve("exp_joint")                      # bare basename, no extension
    assert r_base and r_base.replace("\\", "/").endswith(
        "astra_workspace/paper/experiments/exp_joint.py")


def test_code_surface_excludes_venv_site_packages(tmp_path):
    """A failing experiment must never 'repair' against pip's vendored library
    files. myenv / site-packages / _vendor are pruned from her code surface, so
    the resolver can't fuzzy-match exp_fractal_structure.py -> pip's
    _structures.py the way it did live 2026-07-22."""
    coder, workspace = make_coder(tmp_path)
    exp = workspace / "paper" / "experiments"
    exp.mkdir(parents=True)
    (exp / "exp_fractal_structure.py").write_text("print(1)", encoding="utf-8")
    vendor = (workspace / "myenv" / "Lib" / "site-packages" / "pip"
              / "_vendor" / "packaging")
    vendor.mkdir(parents=True)
    (vendor / "_structures.py").write_text("x = 1", encoding="utf-8")

    surface = [p.replace("\\", "/") for p in coder._iter_files("*")]
    assert not any(("site-packages" in p) or ("/myenv/" in p) or ("_vendor" in p)
                   for p in surface), surface
    assert any(p.endswith("paper/experiments/exp_fractal_structure.py")
               for p in surface)
