"""Capacity and scheduling contracts without backends, models or runtime stores."""
import ast
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parent.parent


def source_module(relative, *, omit_logger=False):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8-sig"))
    if omit_logger:
        tree.body = [node for node in tree.body if not (
            isinstance(node, ast.ImportFrom) and node.module == "log"
            or isinstance(node, ast.Assign) and any(isinstance(target, ast.Name)
                                                   and target.id == "log" for target in node.targets))]
    scope = {"__name__": "isolated_runtime_snag", "__file__": str(ROOT / relative), "log": Mock()}
    exec(compile(tree, str(ROOT / relative), "exec"), scope)
    return SimpleNamespace(**scope), scope


@pytest.mark.parametrize("value", [True, False, float("inf"), float("nan"), 3.5, -1, 0, [], {}])
def test_capacity_invalid_declarations_stay_unknown(value):
    module, _ = source_module("capacity.py")
    assert module._int(value) is None


@pytest.mark.parametrize("value", [17, "17", 17.0])
def test_capacity_integer_declarations_remain_usable(value):
    module, _ = source_module("capacity.py")
    assert module._int(value) == 17


@pytest.mark.parametrize("payload", [[], True, None, "unsupported shape"])
def test_nonobject_model_config_reports_unknown(tmp_path, payload):
    module, _ = source_module("capacity.py")
    (tmp_path / "config.json").write_text(json.dumps(payload), encoding="utf-8")
    report = module.model_supported(tmp_path)
    assert report["tokens"] is None and report["status"].startswith("unknown:")


@pytest.mark.parametrize("context", [True, -1, float("inf"), 3.5])
def test_bad_backend_context_is_not_reported_as_loaded_capacity(monkeypatch, context):
    module, _ = source_module("capacity.py")
    monkeypatch.setenv("ASTRA_LLM_MODE", "api")
    monkeypatch.setitem(sys.modules, "llm", SimpleNamespace(_loaded_context=lambda base: (context, 8192)))
    monkeypatch.setitem(sys.modules, "config", SimpleNamespace(CONFIG=SimpleNamespace(llm=SimpleNamespace(base_url=""))))
    result = module.active_context()
    assert result["tokens"] is None and result["status"].startswith("unknown")
    assert result.get("loaded") is not True


@pytest.mark.parametrize("value", [True, float("inf"), float("nan"), 3.5, [], {}])
def test_bad_context_settings_cannot_create_an_unbounded_budget(value):
    module, _ = source_module("odysseus_vendor/context_budget.py")
    assert not module.budget_is_explicit(value)
    assert module.compute_input_token_budget(value, value, False) == 6000


@pytest.mark.parametrize("headroom", [float("inf"), float("nan"), -1, 2, True])
def test_invalid_auto_headroom_falls_back_to_declared_policy(headroom):
    module, _ = source_module("odysseus_vendor/context_budget.py")
    assert module.compute_input_token_budget(6000, 10000, False, headroom=headroom) == 8500


def test_explicit_context_cap_and_auto_sentinel_are_preserved():
    module, _ = source_module("odysseus_vendor/context_budget.py")
    assert module.budget_is_explicit(3000)
    assert not module.budget_is_explicit(6000)
    assert module.compute_input_token_budget(3000, 8192, True) == 3000
    assert module.compute_input_token_budget(20000, 8192, True) == 8192


@pytest.fixture
def gpu(monkeypatch):
    module, scope = source_module("gpu_slot.py", omit_logger=True)
    monkeypatch.setitem(sys.modules, "response_timing", SimpleNamespace(record=Mock()))
    return module, scope


@pytest.mark.parametrize("timeout", [True, float("inf"), float("nan"), -1])
def test_invalid_slot_deadline_refuses_before_acquisition(gpu, timeout):
    module, scope = gpu
    with pytest.raises(ValueError):
        with module.hold("fixture", timeout_s=timeout):
            pytest.fail("invalid deadline was acquired")
    assert module.holder() is None and not scope["_waiters"]


def test_zero_timeout_is_a_nonblocking_acquisition(gpu):
    module, _ = gpu
    with module.hold("fixture", timeout_s=0) as acquired:
        assert acquired
    assert module.holder() is None


def test_optional_queue_telemetry_cannot_leak_the_acquired_slot(gpu, monkeypatch):
    module, _ = gpu
    monkeypatch.setitem(sys.modules, "response_timing", SimpleNamespace(record=Mock(side_effect=OSError("fixture telemetry"))))
    with module.hold("first", timeout_s=.1) as acquired:
        assert acquired
    result = []
    def other_thread():
        with module.hold("second", timeout_s=.1) as acquired:
            result.append(acquired)
    thread = threading.Thread(target=other_thread)
    thread.start()
    thread.join(1)
    assert not thread.is_alive() and result == [True]
    assert module.holder() is None


def test_nested_slot_restores_holder_and_releases_after_body_exception(gpu):
    module, _ = gpu
    with pytest.raises(RuntimeError, match="fixture body"):
        with module.hold("outer", timeout_s=.1) as outer:
            with module.hold("inner", timeout_s=.1) as inner:
                assert outer and inner and module.holder() == "inner"
            assert module.holder() == "outer"
            raise RuntimeError("fixture body")
    assert module.holder() is None


def test_vram_wait_uses_elapsed_time_when_wall_clock_stops(gpu):
    module, scope = gpu
    elapsed = [0.0]
    def sleep(seconds):
        elapsed[0] += seconds
        assert elapsed[0] <= 2, "wait ignored its elapsed-time deadline"
    scope["time"] = SimpleNamespace(time=lambda: 1.0, monotonic=lambda: elapsed[0], sleep=sleep)
    scope["free_vram_gb"] = lambda: 0.0
    assert module.wait_free_gb(1, timeout_s=.5) is False


@pytest.mark.parametrize("minimum", [0, -1, True, float("inf"), float("nan")])
def test_invalid_vram_requirement_never_means_ready(gpu, minimum):
    module, _ = gpu
    with pytest.raises(ValueError):
        module.wait_free_gb(minimum, timeout_s=0)
