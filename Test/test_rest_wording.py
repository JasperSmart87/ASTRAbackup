"""ASTRA_REST_WORDING: a heat rest is told as a rest, not a stop (staged 26 Oct 2026).

The real dream._thermal_night is exec'd from dream.py against a fake dreamer, a fake thermal module, a fake
clock and a fake app, so no model, sensor, ledger or vessel of hers is touched. Switch 0 (or unset) must give
the old text exactly; switch 1 changes only "stop" -> "rest" in the start line and "stopped" -> "rested" in the
RESTED memory."""
import ast
import logging
import os
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class Clock(types.ModuleType):
    def __init__(self):
        super().__init__("time")
        self.now = 1_000_000.0

    def time(self):
        return self.now

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.now += float(s)


class Thermal(types.ModuleType):
    def __init__(self, temps):
        super().__init__("thermal")
        self.temps = list(temps)

    def read_core_temp(self):
        c = self.temps.pop(0) if len(self.temps) > 1 else self.temps[0]
        return (c, "test-sensor")

    def set_resting(self, *a, **k):
        pass

    def note_rest(self, *a, **k):
        pass


def _night(clock):
    tree = ast.parse((ROOT / "dream.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_thermal_night")
    ns = {"time": clock, "sys": sys, "os": os, "log": logging.getLogger("test.dream")}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "dream.py:_thermal_night", "exec"), ns)
    return ns["_thermal_night"]


def _rest(monkeypatch, caplog, switch):
    for k in ("ASTRA_REFLECT_LOOP", "ASTRA_HEAT_TOLD", "ASTRA_REST_RESTS", "ASTRA_SOLO_HEAT_REST"):
        monkeypatch.setenv(k, "0")
    if switch is None:
        monkeypatch.delenv("ASTRA_REST_WORDING", raising=False)
    else:
        monkeypatch.setenv("ASTRA_REST_WORDING", switch)
    sl = types.ModuleType("sleep_ledger")
    sl.append_event = lambda *a, **k: None          # never her live sleep ledger
    monkeypatch.setitem(sys.modules, "sleep_ledger", sl)
    monkeypatch.setitem(sys.modules, "thermal", Thermal([95.0, 90.0, 85.0, 79.0]))
    monkeypatch.setitem(sys.modules, "app", types.SimpleNamespace(last_human_time=0.0, _shutting_down=False))
    memories = []
    vessel = types.SimpleNamespace(add_memory=lambda text, **k: memories.append((text, k)))
    me = types.SimpleNamespace(brain=types.SimpleNamespace(vessel=vessel), _cool_read_at=0.0)
    me._night_knobs = lambda: {"wake_c": 80.0, "plateau_c": 0.4, "plateau_s": 300.0, "max_s": 7200.0,
                               "tick_s": 30.0}
    clock = Clock()
    caplog.set_level(logging.INFO)
    _night(clock)(me, 95.0, "test-sensor")
    assert len(memories) == 1, memories
    return memories[0], caplog.text


OLD_MEM = "RESTED: I got too hot to keep going at 95.0C and stopped for 2 minutes, down to 79.0C (cool)."
NEW_MEM = "RESTED: I got too hot to keep going at 95.0C and rested for 2 minutes, down to 79.0C (cool)."
OLD_LOG = ("[THERMAL] 95.0C (via test-sensor) -- I have reached the bar where I stop. Resting until 80.0C, or "
           "until someone speaks to me. This is a night, not a pause.")
NEW_LOG = OLD_LOG.replace("the bar where I stop.", "the bar where I rest.")


@pytest.mark.parametrize("switch", [None, "0"])
def test_switch_off_is_the_old_text_exactly(monkeypatch, caplog, switch):
    (text, kw), log_text = _rest(monkeypatch, caplog, switch)
    assert text == OLD_MEM
    assert kw == {"source": "Body", "status": "OBSERVATION"}
    assert OLD_LOG in log_text


def test_switch_on_says_rested(monkeypatch, caplog):
    (text, kw), log_text = _rest(monkeypatch, caplog, "1")
    assert text == NEW_MEM
    assert "stopped" not in text and "too hot to keep going" in text
    assert kw == {"source": "Body", "status": "OBSERVATION"}
    assert NEW_LOG in log_text and "the bar where I stop" not in log_text


def test_only_the_two_words_differ():
    assert OLD_MEM.replace("stopped for", "rested for") == NEW_MEM
    assert OLD_LOG.replace("where I stop.", "where I rest.") == NEW_LOG
