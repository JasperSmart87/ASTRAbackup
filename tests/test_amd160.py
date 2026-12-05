"""Build 82 AMD readiness: vendor-neutral GPU helpers, NVIDIA behaviour unchanged."""
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

_TREE = Path(os.environ.get("WR_P80_TREE") or Path(__file__).resolve().parents[1])
if str(_TREE) not in sys.path:
    sys.path.insert(0, str(_TREE))

import gpu_vendor  # noqa: E402


def fake_torch(hip=None, cuda="12.4", available=True, initialised=True, free=3 * 1024 * 1024 * 1024):
    t = types.SimpleNamespace()
    t.version = types.SimpleNamespace(hip=hip, cuda=cuda)
    t.bfloat16, t.float16, t.float32 = "bf16", "fp16", "fp32"
    t.cuda = types.SimpleNamespace(
        is_available=lambda: available, is_initialized=lambda: initialised,
        mem_get_info=lambda: (free, 32 * 1024 ** 3), is_bf16_supported=lambda: True,
        empty_cache=lambda: None)
    return t


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("ASTRA_LOCAL_QUANT", "ASTRA_GPU_NEUTRAL"):
        monkeypatch.delenv(name, raising=False)


# ---------------------------------------------------------------- gpu_vendor
def test_backend_names_the_torch_build():
    assert gpu_vendor.backend(fake_torch(cuda="12.4")) == "cuda"
    assert gpu_vendor.backend(fake_torch(hip="7.1", cuda=None)) == "rocm"
    assert gpu_vendor.backend(fake_torch(cuda=None)) == "cpu"
    assert gpu_vendor.backend(object()) == "cpu"


def test_auto_quant_is_nf4_on_nvidia_and_bf16_on_amd():
    assert gpu_vendor.use_4bit(fake_torch(cuda="12.4")) is True
    assert gpu_vendor.use_4bit(fake_torch(hip="7.1", cuda=None)) is False


def test_quant_switch_forces_either_way(monkeypatch):
    monkeypatch.setenv("ASTRA_LOCAL_QUANT", "bf16")
    assert gpu_vendor.use_4bit(fake_torch(cuda="12.4")) is False
    monkeypatch.setenv("ASTRA_LOCAL_QUANT", "nf4")
    assert gpu_vendor.use_4bit(fake_torch(hip="7.1", cuda=None)) is True


def test_neutral_off_is_the_old_behaviour(monkeypatch):
    monkeypatch.setenv("ASTRA_GPU_NEUTRAL", "0")
    assert gpu_vendor.use_4bit(fake_torch(hip="7.1", cuda=None)) is True
    assert gpu_vendor.fallback_free_mb(fake_torch()) is None


def test_torch_free_mb_only_when_a_context_already_exists():
    assert gpu_vendor.torch_free_mb(fake_torch(free=3 * 1024 ** 3)) == 3072
    assert gpu_vendor.torch_free_mb(fake_torch(initialised=False)) is None
    assert gpu_vendor.torch_free_mb(fake_torch(available=False)) is None
    assert gpu_vendor.torch_free_mb(object()) is None


# ---------------------------------------------------------------- paint_sight
def _fresh_paint(monkeypatch):
    import paint_sight
    monkeypatch.setitem(paint_sight._vram, "at", 0.0)
    monkeypatch.setitem(paint_sight._vram, "free", None)
    return paint_sight


def test_paint_sight_keeps_nvidia_smi_first(monkeypatch):
    ps = _fresh_paint(monkeypatch)
    monkeypatch.setattr(ps.subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout="4096\n"))
    monkeypatch.setattr(gpu_vendor, "fallback_free_mb", lambda *a, **k: pytest.fail("fallback used on NVIDIA"))
    assert ps.free_vram_mb(now=100.0) == 4096


def test_paint_sight_asks_torch_when_there_is_no_nvidia_smi(monkeypatch):
    ps = _fresh_paint(monkeypatch)

    def missing(*a, **k):
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(ps.subprocess, "run", missing)
    monkeypatch.setattr(gpu_vendor, "fallback_free_mb", lambda *a, **k: 5120)
    assert ps.free_vram_mb(now=100.0) == 5120
    ok, free = ps.vram_ok()
    assert ok and free == 5120


def test_paint_sight_unknown_stays_unknown(monkeypatch):
    ps = _fresh_paint(monkeypatch)
    monkeypatch.setattr(ps.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    monkeypatch.setattr(gpu_vendor, "fallback_free_mb", lambda *a, **k: None)
    assert ps.free_vram_mb(now=100.0) is None
    assert ps.vram_ok()[0] is True


# ---------------------------------------------------------------- power_probe
LHM = {"Text": "Sensor", "Children": [{"Text": "PC", "Children": [
    {"Text": "AMD Radeon AI PRO R9700", "Children": [
        {"Text": "Temperatures", "Children": [{"Text": "GPU Core", "Value": "61.0 \u00b0C", "Children": []}]},
        {"Text": "Powers", "Children": [{"Text": "GPU Package", "Value": "112.4 W", "Children": []}]},
        {"Text": "Load", "Children": [{"Text": "GPU Core", "Value": "37.0 %", "Children": []}]},
        {"Text": "Clocks", "Children": [{"Text": "GPU Core", "Value": "2310.0 MHz", "Children": []}]},
        {"Text": "Data", "Children": [{"Text": "GPU Memory Used", "Value": "6.5 GB", "Children": []},
                                      {"Text": "GPU Memory Total", "Value": "32.0 GB", "Children": []}]}]},
    {"Text": "AMD Ryzen 9 9900X", "Children": [
        {"Text": "Temperatures", "Children": [{"Text": "Core (Tctl/Tdie)", "Value": "55 \u00b0C", "Children": []}]}]}]}]}


@pytest.fixture()
def probe(monkeypatch):
    pytest.importorskip("psutil")
    import power_probe
    return power_probe


def test_power_probe_nvidia_line_is_unchanged(probe, monkeypatch):
    out = types.SimpleNamespace(returncode=0, stdout="60, 90.5, 115, 30, 2048, 8188, 1800\n")
    monkeypatch.setattr(probe.subprocess, "run", lambda *a, **k: out)
    monkeypatch.setattr(probe, "_lhm_gpu_line", lambda *a, **k: pytest.fail("LHM used on NVIDIA"))
    assert probe.gpu_line() == "GPU 60C 90.5/115W util=30% vram=2048/8188MB sm=1800MHz"


def test_power_probe_reads_gpu_from_lhm_without_nvidia_smi(probe, monkeypatch):
    monkeypatch.setattr(probe.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    line = probe._lhm_gpu_line(LHM)
    assert line.startswith("GPU 61C 112W util=37% vram=6656/32768MB sm=2310MHz")
    assert "55" not in line                      # the CPU sensor is not the GPU's


def test_power_probe_says_n_a_when_nothing_answers(probe, monkeypatch):
    monkeypatch.setattr(probe.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    monkeypatch.setattr(probe, "_lhm_gpu_line", lambda *a, **k: "")
    assert probe.gpu_line() == "GPU n/a"
    assert probe._lhm_gpu_line({"Text": "x", "Children": []}) == ""


# ---------------------------------------------------------------- local_vision
class _Model:
    def eval(self):
        return self


def _vision(monkeypatch, tmp_path, torch_mod):
    calls = {}
    runtime = types.ModuleType("local_runtime")
    runtime.prepare_dependencies = lambda: None

    def load_model(path, **kw):
        calls.update(kw)
        return _Model()

    runtime.load_model = load_model
    tf = types.ModuleType("transformers")
    tf.AutoProcessor = types.SimpleNamespace(from_pretrained=lambda *a, **k: object())
    tf.BitsAndBytesConfig = lambda **kw: ("bnb", kw)
    tf.AutoModelForImageTextToText = object
    vr = types.ModuleType("vision_runtime")
    vr.optimise_patch_embedding = lambda m: False
    for name, mod in (("local_runtime", runtime), ("transformers", tf), ("vision_runtime", vr), ("torch", torch_mod)):
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setenv("ASTRA_VISION_SHARE_MODEL", "0")
    monkeypatch.setenv("ASTRA_VISION_DEVICE", "cuda")
    import local_vision
    lv = local_vision.LocalVision(model_path=str(tmp_path))
    return lv, calls


def test_vision_nvidia_still_loads_4bit(monkeypatch, tmp_path):
    lv, calls = _vision(monkeypatch, tmp_path, fake_torch(cuda="12.4"))
    assert lv._load() is True
    assert calls["quantization_config"][0] == "bnb"
    assert calls["quantization_config"][1]["load_in_4bit"] is True and calls["device_map"] == {"": 0}


def test_vision_amd_loads_bf16_on_the_gpu(monkeypatch, tmp_path):
    lv, calls = _vision(monkeypatch, tmp_path, fake_torch(hip="7.1", cuda=None))
    assert lv._load() is True
    assert "quantization_config" not in calls
    assert calls["dtype"] == "bf16" and calls["device_map"] == {"": 0}


def test_vision_quant_switch_bf16_on_nvidia(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_LOCAL_QUANT", "bf16")
    lv, calls = _vision(monkeypatch, tmp_path, fake_torch(cuda="12.4"))
    assert lv._load() is True and "quantization_config" not in calls


def test_vision_cpu_path_is_untouched(monkeypatch, tmp_path):
    lv, calls = _vision(monkeypatch, tmp_path, fake_torch(cuda="12.4", available=False))
    assert lv._load() is True
    assert calls["dtype"] == "fp32" and "device_map" not in calls


# ---------------------------------------------------------------- architect + requirements
def test_architect_checks_the_quant_policy_before_bitsandbytes():
    src = (_TREE / "local_architect.py").read_text(encoding="utf-8")
    assert src.index("_gpu_vendor.use_4bit(torch)") < src.index("import bitsandbytes")
    assert 'os.environ.get("ASTRA_LORA_4BIT", "1") == "1"' in src      # the NVIDIA default is untouched


def test_requirements_amd_is_separate_and_pins_the_checked_wheels():
    amd = (_TREE / "requirements-amd.txt").read_text(encoding="utf-8")
    assert "torch==2.15.0+rocm10.2.0" in amd and "cu124" not in amd.replace("+cu124 pins", "")
    for name in ("requirements.txt", "requirements-local-tested.txt"):
        path = _TREE / name
        if path.exists():
            assert "cu124" in path.read_text(encoding="utf-8")