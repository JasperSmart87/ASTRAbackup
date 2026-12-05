"""ASTRA_ROCM_SEQ: unset = 1024 as before; set = clamped 512..4096."""
import os, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools import sleep_train_rocm as R, sleep_train_8b as s8


def _opts(monkeypatch, tmp_path, val):
    for k in ("ASTRA_LLAMA_SERVER", "GGML_VK_VISIBLE_DEVICES"):
        monkeypatch.setenv(k, os.environ.get(k, ""))
    real = s8.user_env
    monkeypatch.setattr(s8, "user_env", lambda name, *a, **kw: val if name == "ASTRA_ROCM_SEQ" else None)
    return R.RocmDeps(tmp_path).options()


def test_unset_is_1024(monkeypatch, tmp_path):
    assert _opts(monkeypatch, tmp_path, None)["seq"] == 1024


def test_set_3072(monkeypatch, tmp_path):
    assert _opts(monkeypatch, tmp_path, "3072")["seq"] == 3072


def test_clamped(monkeypatch, tmp_path):
    assert _opts(monkeypatch, tmp_path, "99999")["seq"] == 4096
    assert _opts(monkeypatch, tmp_path, "10")["seq"] == 512


def test_garbage_keeps_1024(monkeypatch, tmp_path):
    assert _opts(monkeypatch, tmp_path, "abc")["seq"] == 1024
