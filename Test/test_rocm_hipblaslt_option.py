"""ASTRA_ROCM_NO_HIPBLASLT: TORCH_BLAS_PREFER_HIPBLASLT=0 only in the training child's env; default on; "0" restores old."""
import os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools import sleep_train_rocm as R

VAR = "TORCH_BLAS_PREFER_HIPBLASLT=0"


def _argv(monkeypatch, tmp_path, val):
    if val is None:
        monkeypatch.delenv("ASTRA_ROCM_NO_HIPBLASLT", raising=False)
    else:
        monkeypatch.setenv("ASTRA_ROCM_NO_HIPBLASLT", val)
    return R.RocmDeps(tmp_path).child_argv(tmp_path / "run", 0.0)


def test_default_sets_var_in_child_env_only(monkeypatch, tmp_path):
    a = _argv(monkeypatch, tmp_path, None)
    i = a.index("env")
    assert VAR in a[i + 1:a.index(R.WSL_PY)]
    assert os.environ.get("TORCH_BLAS_PREFER_HIPBLASLT") is None   # this process (and Astra's app) untouched


def test_zero_restores_old_env(monkeypatch, tmp_path):
    a = _argv(monkeypatch, tmp_path, "0")
    assert not any("HIPBLASLT" in x for x in a)
    assert "HSA_ENABLE_DXG_DETECTION=1" in a


def test_other_env_entries_unchanged(monkeypatch, tmp_path):
    on = _argv(monkeypatch, tmp_path, None)
    off = _argv(monkeypatch, tmp_path, "0")
    assert [x for x in on if x != VAR] == off
