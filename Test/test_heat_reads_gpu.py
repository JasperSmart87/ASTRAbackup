"""ASTRA_HEAT_READS_GPU (Wren, 26 Oct 2026): her heat check also reads the GPU, on the same bars.

The snapshot is LibreHardwareMonitor's real data.json from Jasper's PC, 26 Oct 09:12 GMT
(Test/heat_reads_gpu_lhm_20261026.json): CPU Core (Tctl/Tdie) 83.0, GPU Core 81.0, GPU Hot Spot 90.4,
GPU Memory Junction 94.0 C. Switch 0 must read exactly as live (CPU only). Switch 1 takes the hotter of the
CPU and GPU Core; the hot spot and memory junction are logged, not compared. No GPU Core, or data in another
shape, falls back to the CPU reading, and says so at most once per _GPU_FALLBACK_SAY_S.
"""
from __future__ import annotations

import copy
import io
import json
import logging
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import thermal  # noqa: E402

SNAP = json.load(open(os.path.join(HERE, "heat_reads_gpu_lhm_20261026.json"), encoding="utf-8-sig"))


def _set(tree, text, value):
    """Set every temperature sensor called `text` to `value` C (returns how many)."""
    n = 0
    def _w(node):
        nonlocal n
        if node.get("Text") == text and "°C" in str(node.get("Value") or ""):
            node["Value"] = f"{value:.1f} °C"
            n += 1
        for c in node.get("Children") or []:
            _w(c)
    _w(tree)
    return n


def _drop_gpu(tree):
    def _w(node):
        node["Children"] = [c for c in (node.get("Children") or []) if "NVIDIA" not in str(c.get("Text"))]
        for c in node["Children"]:
            _w(c)
    _w(tree)
    return tree


@pytest.fixture
def lhm(monkeypatch):
    """Serve a tree as LHM's web server would, and reset the module's remembered state."""
    box = {"tree": copy.deepcopy(SNAP)}

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def _open(req, timeout=None):
        return _Resp(json.dumps(box["tree"]).encode("utf-8"))

    monkeypatch.setattr(thermal.urllib.request, "urlopen", _open)
    thermal._source[0], thermal._source[1] = None, 0.0
    thermal._gpu_said.update({"fallback_at": 0.0, "driver": None})
    thermal._web_sensor.by = None
    said = []
    monkeypatch.setattr(thermal, "_say", lambda level, text: said.append((level, text)))
    box["said"] = said
    return box


def test_snapshot_is_the_real_one():
    assert thermal._gpu_temps(SNAP) == {"gpu_core": 81.0, "gpu_hotspot": 90.4, "gpu_memj": 94.0}


def test_switch_0_reads_the_cpu_exactly_as_live(lhm, monkeypatch):
    monkeypatch.delenv("ASTRA_HEAT_READS_GPU", raising=False)
    monkeypatch.setattr(thermal, "_with_gpu", lambda *a: pytest.fail("GPU read with the switch at 0"))
    assert thermal.read_core_temp() == (83.0, "lhm-web")
    _set(lhm["tree"], "GPU Core", 99.0)          # a hot GPU changes nothing at 0
    assert thermal.read_core_temp() == (83.0, "lhm-web")
    monkeypatch.setenv("ASTRA_HEAT_READS_GPU", "0")
    assert thermal.read_core_temp() == (83.0, "lhm-web")
    assert lhm["said"] == []


def test_switch_1_cpu_hotter_than_gpu_core(lhm, monkeypatch):
    monkeypatch.setenv("ASTRA_HEAT_READS_GPU", "1")
    # real snapshot: cpu 83.0 > gpu core 81.0; the 90.4 hot spot and 94.0 junction are shown, not compared
    assert thermal.read_core_temp() == (83.0, "lhm-web cpu")
    assert len(lhm["said"]) == 1 and lhm["said"][0][0] == "info"
    line = lhm["said"][0][1]
    assert "via lhm-web cpu" in line and "gpu_core 81.0C" in line and "gpu_hotspot 90.4C" in line \
        and "gpu_memj 94.0C" in line
    thermal.read_core_temp()
    assert len(lhm["said"]) == 1                 # said again only when the driving sensor changes


def test_switch_1_gpu_core_hotter_drives(lhm, monkeypatch):
    monkeypatch.setenv("ASTRA_HEAT_READS_GPU", "1")
    _set(lhm["tree"], "GPU Core", 88.0)          # 26 Oct 09:14:13: GPU core 88 under load, cpu still 85
    assert thermal.read_core_temp() == (88.0, "lhm-web gpu_core")
    assert "88.0C via lhm-web gpu_core" in lhm["said"][-1][1]
    _set(lhm["tree"], "GPU Core", 76.0)          # 09:16: GPU idle, cpu 80.5 is the hotter again
    _set(lhm["tree"], "Core (Tctl/Tdie)", 80.5)
    assert thermal.read_core_temp() == (80.5, "lhm-web cpu")
    assert [l for l, _ in lhm["said"]] == ["info", "info"]


def test_switch_1_hot_spot_and_junction_never_drive(lhm, monkeypatch):
    monkeypatch.setenv("ASTRA_HEAT_READS_GPU", "1")
    _set(lhm["tree"], "GPU Hot Spot", 103.0)
    _set(lhm["tree"], "GPU Memory Junction", 106.0)
    c, src = thermal.read_core_temp()
    assert (c, src) == (83.0, "lhm-web cpu")


def test_same_bars_decide(lhm, monkeypatch):
    """The reading goes to the callers' unchanged bars: 87 stop is crossed by gpu core 88, not by 83 cpu."""
    monkeypatch.setenv("ASTRA_HEAT_READS_GPU", "1")
    _set(lhm["tree"], "GPU Core", 88.0)
    c, _ = thermal.read_core_temp()
    assert c > 87.0
    monkeypatch.setenv("ASTRA_HEAT_READS_GPU", "0")
    c0, _ = thermal.read_core_temp()
    assert c0 == 83.0 and not c0 > 87.0


def test_missing_gpu_nodes_fall_back_and_say_so_once(lhm, monkeypatch):
    monkeypatch.setenv("ASTRA_HEAT_READS_GPU", "1")
    _drop_gpu(lhm["tree"])
    assert thermal.read_core_temp() == (83.0, "lhm-web")
    assert len(lhm["said"]) == 1 and lhm["said"][0][0] == "warning"
    assert "no GPU Core temperature" in lhm["said"][0][1] and "CPU only" in lhm["said"][0][1]
    for _ in range(3):
        assert thermal.read_core_temp() == (83.0, "lhm-web")
    assert len(lhm["said"]) == 1                 # rate-limited
    thermal._gpu_said["fallback_at"] -= thermal._GPU_FALLBACK_SAY_S
    thermal.read_core_temp()
    assert len(lhm["said"]) == 2


def test_other_shape_falls_back(lhm, monkeypatch):
    monkeypatch.setenv("ASTRA_HEAT_READS_GPU", "1")
    gpu = lhm["tree"]["Children"][0]["Children"]
    for hw in gpu:
        if "NVIDIA" in str(hw.get("Text")):
            hw["Children"] = "not a list"          # a shape the GPU walk cannot read
    monkeypatch.delenv("ASTRA_HEAT_READS_GPU")
    expect = thermal.read_core_temp()             # what the live CPU read makes of this tree
    monkeypatch.setenv("ASTRA_HEAT_READS_GPU", "1")
    thermal._source[0] = None
    assert thermal.read_core_temp() == expect == (83.0, "lhm-web")
    assert lhm["said"] and lhm["said"][0][0] == "warning" and "another shape" in lhm["said"][0][1]


def test_lhm_down_is_still_blind(lhm, monkeypatch):
    monkeypatch.setenv("ASTRA_HEAT_READS_GPU", "1")
    def _down(req, timeout=None):
        raise OSError("connection refused")
    monkeypatch.setattr(thermal.urllib.request, "urlopen", _down)
    assert thermal._celsius_from_web() is None


def test_say_reaches_a_logger(monkeypatch, caplog):
    """_say writes through log_bridge (to logs/astra.log in the app); here it must at least reach std logging."""
    monkeypatch.setenv("ASTRA_LOG_BRIDGE", "0")    # std logger only: a test must not write to her astra.log
    monkeypatch.setattr(thermal, "_said_to", [None])
    with caplog.at_level(logging.INFO, logger="THERMAL"):
        thermal._say("info", "[THERMAL] test line")
    assert any("[THERMAL] test line" in r.getMessage() for r in caplog.records)
