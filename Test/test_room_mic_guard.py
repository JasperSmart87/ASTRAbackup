"""ASTRA_ROOM_MIC_GUARD (Wren, 21 Oct 2026): app.audio_process_loop survives one bad turn."""
import ast
import os

import pytest

import room_mic_guard as rmg


class Rec:
    def __init__(self):
        self.lines = []
    def error(self, m): self.lines.append(("ERROR", m))
    def warning(self, m): self.lines.append(("WARN", m))


def test_switch_default_off(monkeypatch):
    monkeypatch.delenv("ASTRA_ROOM_MIC_GUARD", raising=False)
    assert rmg.on() is False
    monkeypatch.setenv("ASTRA_ROOM_MIC_GUARD", "1")
    assert rmg.on() is True


def test_loop_survives_injected_exception_with_traceback_and_backoff():
    calls, sleeps, log = [], [], Rec()
    def loop():
        calls.append(1)
        if len(calls) < 4:
            raise ValueError("injected turn failure")
        return "returned"
    out = rmg.run_guarded(loop, log=log, sleep=sleeps.append, clock=lambda: 0.0)
    assert out == "returned" and len(calls) == 4
    assert sleeps == [1.0, 2.0, 4.0]
    assert all("Traceback (most recent call last)" in m and "injected turn failure" in m for _, m in log.lines)


def test_backoff_caps_and_resets_after_a_calm_minute():
    sleeps, t = [], [0.0]
    plan = iter([0, 0, 0, 0, 0, 0, 0, 120, 0])   # seconds the loop runs before each failure
    def loop():
        try:
            t[0] += next(plan)
        except StopIteration:
            return None
        raise RuntimeError("again")
    rmg.run_guarded(loop, log=Rec(), sleep=sleeps.append, clock=lambda: t[0])
    assert sleeps[:7] == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0]
    assert sleeps[7] == 1.0          # a minute without failing: back to the first step


@pytest.mark.parametrize("exc", [KeyboardInterrupt, SystemExit])
def test_interrupt_and_exit_pass_through(exc):
    def loop():
        raise exc()
    with pytest.raises(exc):
        rmg.run_guarded(loop, log=Rec(), sleep=lambda s: None)


def test_shutdown_is_respected():
    calls, log = [], Rec()
    def loop():
        calls.append(1)
        raise OSError("device gone")
    assert rmg.run_guarded(loop, log=log, shutting_down=lambda: True, sleep=lambda s: None) is None
    assert len(calls) == 1 and log.lines[0][0] == "WARN"


def _app_source():
    d = os.path.dirname(os.path.abspath(__file__))
    while not os.path.exists(os.path.join(d, "pytest.ini")) and os.path.dirname(d) != d:
        d = os.path.dirname(d)
    with open(os.path.join(d, "app.py"), encoding="utf-8") as fh:
        return fh.read()


def test_app_wires_the_guard_and_keeps_the_old_loop_for_off():
    tree = ast.parse(_app_source())
    fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    outer, inner = fns["audio_process_loop"], fns["_audio_process_loop_inner"]
    src = ast.unparse(outer)
    assert "_rmg.on()" in src and "_audio_process_loop_inner()" in src and "run_guarded" in src
    assert "shutting_down=lambda: _shutting_down" in src
    assert any(isinstance(n, ast.While) for n in ast.walk(inner))
    assert any(isinstance(n, ast.Global) and "last_human_time" in n.names for n in ast.walk(inner))
