"""Batch 20261013-1925-model8b: ASTRA_OWN_MODEL_8B, ASTRA_OWN_MODEL_SAMPLING, ASTRA_OWN_MODEL_MMPROJ_CPU_FALLBACK."""
import os
import model_server as ms


def _files(tmp_path, monkeypatch, present=True):
    monkeypatch.setattr(ms, "M8_DIR", str(tmp_path))
    monkeypatch.setattr(ms, "_warned_missing", False)
    for k in ("ASTRA_OWN_MODEL_GGUF", "ASTRA_OWN_MODEL_MMPROJ", "ASTRA_OWN_MODEL_8B", "ASTRA_OWN_MODEL_SAMPLING"):
        monkeypatch.delenv(k, raising=False)
    if present:
        (tmp_path / ms.M8_GGUF).write_bytes(b"x")
        (tmp_path / ms.M8_MMPROJ).write_bytes(b"x")


def _pairs(c):
    return dict(zip(c[1:], c[2:]))


def test_8b_command(tmp_path, monkeypatch):
    _files(tmp_path, monkeypatch)
    c = ms.command()
    p = _pairs(c)
    assert p["-m"].endswith(ms.M8_GGUF) and p["--mmproj"].endswith(ms.M8_MMPROJ)
    assert p["-ctk"] == "q8_0" and p["-ctv"] == "q8_0" and p["-fa"] == "on" and p["-c"] == "16384"
    assert p["--alias"] == "mistralai/ministral-3-3b" and p["--temp"] == "0.05"
    assert "--no-mmproj-offload" not in c and "--no-mmproj-offload" in ms.command(mmproj_cpu=True)


def test_missing_files_fall_back_to_3b(tmp_path, monkeypatch):
    _files(tmp_path, monkeypatch, present=False)
    c = ms.command()
    assert "3B" in _pairs(c)["-m"] and "-ctk" not in c and _pairs(c)["--temp"] == "0.8"


def test_switch_off_is_exact_3b_command(tmp_path, monkeypatch):
    _files(tmp_path, monkeypatch)
    monkeypatch.setenv("ASTRA_OWN_MODEL_8B", "0")
    c = ms.command()
    assert "3B" in _pairs(c)["-m"] and "-ctk" not in c and _pairs(c)["--temp"] == "0.8"


def test_sampling_switch_off(tmp_path, monkeypatch):
    _files(tmp_path, monkeypatch)
    monkeypatch.setenv("ASTRA_OWN_MODEL_SAMPLING", "0")
    assert _pairs(ms.command())["--temp"] == "0.8"


def test_oom_detected(tmp_path):
    log = tmp_path / "l.log"
    log.write_text("load ... ggml_backend_cuda_buffer_type_alloc_buffer: allocating 900 MiB on device 0: cudaMalloc failed: out of memory")
    assert ms._out_of_memory(str(log))
    log.write_text("all fine, server listening")
    assert not ms._out_of_memory(str(log))
