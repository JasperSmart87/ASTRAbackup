"""ASTRA_SOLO_HEAT_REST: a heat rest inside her solo turn (staged 26 Oct 2026).

The real dream._thermal_night and dream._cool_gate are exec'd from dream.py against a fake dreamer, a fake
thermal module and a fake app, so no model, sensor, ledger or vessel of hers is touched."""
import ast
import importlib
import logging
import sys
import threading
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _func(name):
    tree = ast.parse((ROOT / "dream.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
    ns = {"time": time, "sys": sys, "os": __import__("os"), "log": logging.getLogger("test.dream")}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "dream.py:" + name, "exec"), ns)
    return ns[name]


class Thermal(types.ModuleType):
    def __init__(self, temps):
        super().__init__("thermal")
        self.temps = list(temps)
        self.resting = []

    def read_core_temp(self):
        c = self.temps.pop(0) if len(self.temps) > 1 else self.temps[0]
        return (c, "test-sensor")

    def set_resting(self, on, *a, **k):
        self.resting.append((bool(on), threading.current_thread().name))

    def note_rest(self, *a, **k):
        pass


@pytest.fixture
def env(monkeypatch):
    import chat_priority as cp
    import solo_heat_rest as shr
    for k in ("ASTRA_REFLECT_LOOP", "ASTRA_HEAT_TOLD", "ASTRA_REST_RESTS"):
        monkeypatch.setenv(k, "0")
    monkeypatch.setenv("ASTRA_CHAT_PRIORITY", "1")
    monkeypatch.setenv("ASTRA_SOLO_YIELD", "1")
    monkeypatch.setattr(cp, "_waiting", 0)
    monkeypatch.setattr(cp, "_active", 0)
    shr._owner.update(thread=None, depth=0)
    sl = types.ModuleType("sleep_ledger")
    sl.append_event = lambda *a, **k: None          # never her live sleep ledger
    monkeypatch.setitem(sys.modules, "sleep_ledger", sl)
    memories = []
    vessel = types.SimpleNamespace(add_memory=lambda text, **k: memories.append(text))
    me = types.SimpleNamespace(brain=types.SimpleNamespace(vessel=vessel), _cool_read_at=0.0)
    me._night_knobs = lambda: {"wake_c": 80.0, "plateau_c": 0.4, "plateau_s": 300.0, "max_s": 7200.0,
                               "tick_s": me.tick_s}
    me.tick_s = 0.02
    me._cool_num = lambda name, d: 0.0          # no rate limit in tests (the live 15 s is unchanged)
    me._cool_sleep_c = lambda: 87.0
    night, gate = _func("_thermal_night"), _func("_cool_gate")
    me._thermal_night = lambda c, s: night(me, c, s)
    me._cool_gate = lambda what: gate(me, what)
    app = types.SimpleNamespace(last_human_time=0.0, _shutting_down=False, dreamer=me)
    monkeypatch.setitem(sys.modules, "app", app)

    def set_temps(temps):
        th = Thermal(temps)
        monkeypatch.setitem(sys.modules, "thermal", th)
        return th
    yield types.SimpleNamespace(cp=cp, shr=shr, me=me, app=app, set_temps=set_temps, memories=memories,
                                monkeypatch=monkeypatch)
    cp.set_cool_gate(None)
    shr._owner.update(thread=None, depth=0)


def _start(calls, result="the model's answer"):
    def start():
        calls.append(time.monotonic())
        done = threading.Event()
        done.set()
        return {"result": result}, done, lambda: None
    return start


def _solo_call(env, what="solo tools call"):
    calls = []
    with env.cp.solo_turn("solo") as state, env.shr.gate():
        out = env.cp.run_solo(what, _start(calls))
    return out, calls, state


def test_switch_0_is_identical(env, caplog):
    env.monkeypatch.setenv("ASTRA_SOLO_HEAT_REST", "0")
    th = env.set_temps([95.0])
    sentinel = []
    env.cp.set_cool_gate(lambda what: sentinel.append(what))
    out, calls, state = _solo_call(env)
    assert out == "the model's answer" and len(calls) == 1
    assert sentinel == [] and th.resting == []          # run_solo still never runs a gate
    assert env.cp._bg.cool_gate is not None and not state["yielded"]
    assert env.shr.nap(20) is None                       # every other rest keeps its 20 s tick
    with env.shr.gate():                                 # off: gate() registers nothing
        assert env.cp._bg.cool_gate.__name__ == "<lambda>"


def test_switch_1_hot_rests_then_the_same_call_runs(env, caplog):
    env.monkeypatch.setenv("ASTRA_SOLO_HEAT_REST", "1")
    th = env.set_temps([90.0, 88.5, 85.0, 79.5])
    caplog.set_level(logging.INFO)
    out, calls, state = _solo_call(env)
    assert out == "the model's answer" and len(calls) == 1      # the same call, once, after the rest
    assert [r[0] for r in th.resting] == [True, False]
    text = caplog.text
    assert "[REST] solo turn resting at 90.0°C via test-sensor" in text
    assert "[REST] solo turn resumes after" in text and "at 79.5°C (cool)" in text
    assert "in the middle of my solo turn" in text
    assert not state["yielded"] and state["what"] is None        # no withdrawal, no relabel
    assert env.shr._owner["thread"] is None


def test_switch_1_cool_no_rest(env, caplog):
    env.monkeypatch.setenv("ASTRA_SOLO_HEAT_REST", "1")
    th = env.set_temps([86.9])
    caplog.set_level(logging.INFO)
    out, calls, state = _solo_call(env)
    assert out == "the model's answer" and len(calls) == 1 and th.resting == []
    assert "[REST]" not in caplog.text and not state["yielded"]


@pytest.mark.parametrize("how", ["typed", "waiting_for_lock"])
def test_a_person_ends_the_rest(env, how):
    env.monkeypatch.setenv("ASTRA_SOLO_HEAT_REST", "1")
    env.me.tick_s = 20.0                       # the live tick: a person must not wait for it
    th = env.set_temps([92.0])                 # never cools on its own

    def person():
        time.sleep(0.3)
        if how == "typed":
            env.app.last_human_time = time.time()
        else:
            env.cp.arrive()
    threading.Thread(target=person, daemon=True).start()
    t0 = time.monotonic()
    calls = []
    with env.cp.solo_turn("solo") as state, env.shr.gate():
        if how == "typed":
            assert env.cp.run_solo("solo tools call", _start(calls)) == "the model's answer"
        else:   # the existing yield-to-a-person path, after the rest has ended
            with pytest.raises(env.cp.SoloYielded):
                env.cp.run_solo("solo tools call", _start(calls))
    assert time.monotonic() - t0 < 3.0
    assert [r[0] for r in th.resting] == [True, False]
    assert state["yielded"] is (how != "typed")
    if how != "typed":
        env.cp.admitted(True)


def test_rest_never_withdraws_the_turn(env):
    env.monkeypatch.setenv("ASTRA_SOLO_HEAT_REST", "1")
    env.set_temps([95.0, 93.0, 90.0, 86.0, 82.0, 80.0])
    with env.cp.solo_turn("solo") as state, env.shr.gate():
        a = env.cp.run_solo("solo tools call", _start([], "round 1"))
        b = env.cp.run_solo("solo tools call", _start([], "round 2"))
    assert (a, b) == ("round 1", "round 2")
    assert state == {"label": "solo", "yielded": False, "what": None}


def test_the_previous_gate_is_restored_also_on_exception(env):
    env.monkeypatch.setenv("ASTRA_SOLO_HEAT_REST", "1")
    prev = lambda what: None   # noqa: E731
    env.cp.set_cool_gate(prev)
    with env.shr.gate():
        assert getattr(env.cp._bg.cool_gate, "solo_heat_rest", False)
    assert env.cp._bg.cool_gate is prev
    with pytest.raises(RuntimeError):
        with env.shr.gate():
            raise RuntimeError("her turn failed")
    assert env.cp._bg.cool_gate is prev


def test_no_dreamer_means_no_gate(env):
    env.monkeypatch.setenv("ASTRA_SOLO_HEAT_REST", "1")
    env.app.dreamer = None
    env.cp.set_cool_gate(None)
    with env.shr.gate():
        assert getattr(env.cp._bg, "cool_gate", None) is None


def test_one_rest_owner_across_threads(env, caplog):
    """The dream thread already resting: the solo turn waits with that rest; set_resting opens once and only
    its owner closes it."""
    env.monkeypatch.setenv("ASTRA_SOLO_HEAT_REST", "1")
    caplog.set_level(logging.INFO)
    env.me.tick_s = 0.1
    th = env.set_temps([91.0] * 10 + [79.0])
    dream_started = threading.Event()
    orig = th.set_resting

    def set_resting(on, *a, **k):
        orig(on, *a, **k)
        if on:
            dream_started.set()
    th.set_resting = set_resting
    d = threading.Thread(target=lambda: env.me._thermal_night(91.0, "test-sensor"), name="dream", daemon=True)
    d.start()
    assert dream_started.wait(2.0)
    env.me._cool_read_at = 0.0
    out, calls, state = _solo_call(env)
    d.join(5.0)
    assert out == "the model's answer" and len(calls) == 1 and not state["yielded"]
    assert th.resting == [(True, "dream"), (False, "dream")]
    assert "waits with that rest instead of opening a second one" in caplog.text
    assert env.shr._owner["thread"] is None


def test_wired_where_the_turn_and_the_call_are():
    da = (ROOT / "daily_agenda.py").read_text(encoding="utf-8")
    assert "with _cp.solo_turn('solo') as _solo_state, __import__('solo_heat_rest').gate():" in da
    cp = (ROOT / "chat_priority.py").read_text(encoding="utf-8")
    i = cp.index("def run_solo(")
    assert cp.index("cool_gate(what)", i) < cp.index("if waiting():", i)
