"""sleep_pressure_train_pkg (Wren, 27 Oct 2026).

Switches (only "1" enables; anything else = exactly today's behaviour):
  ASTRA_SLEEP_PRESSURE_TRUE  only a real sleep discharges S; a restart keeps S and counts the downtime as awake;
                             the vessel holds S level through thermal/chosen/environment rests.
  ASTRA_SLEEP_NIGHT_MARK     tired_choice facts use the mark less 0.15 from 20:00 to 07:00.
  ASTRA_DARK_ROOM_FACTS      first dark frame kept across rests; total dark + clock in the quiet-moment block;
                             vessel told when the room is dark, quiet and empty.
  ASTRA_CORPUS_RECEIPT_PAIRS receipt-backed execution_succeeded records are trainable pairs.
  ASTRA_TRAIN_HEAT_REST      training rests in place on heat and carries on.
  (ASTRA_SLEEP_TRAIN_REAL is read only by run_astra.bat.)
"""
import json
import math
import os
import shutil
import subprocess
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import body_continuity as bc  # noqa: E402
import quiet_moment  # noqa: E402
import thermal  # noqa: E402
import tired_choice  # noqa: E402
import waking_mind as wm  # noqa: E402
from tools import adapter_train as at  # noqa: E402

SWITCHES = ("ASTRA_SLEEP_PRESSURE_TRUE", "ASTRA_SLEEP_NIGHT_MARK", "ASTRA_DARK_ROOM_FACTS",
            "ASTRA_CORPUS_RECEIPT_PAIRS", "ASTRA_TRAIN_HEAT_REST", "ASTRA_TIRED_CHOICE")
NODE = shutil.which("node")


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    for k in SWITCHES:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(thermal, "_resting", {"since": 0.0, "from_c": 0.0, "until_c": 0.0, "reason": "thermal"})
    monkeypatch.setattr(bc, "STATE_PATH", tmp_path / "body_carry.json")
    at._HEAT["rest"] = None
    yield
    at._HEAT["rest"] = None


def _local(y, mo, d, h, mi=0):
    return time.mktime((y, mo, d, h, mi, 0, 0, 0, -1))


def _prior(reason, S=0.4, awake=20000.0, at=1000.0, **kw):
    p = {"at": at, "reason": reason, "clean": True, "sleepPressure": S, "awakeSeconds": awake,
         "energy": 0.6, "dayPhase": 1.0}
    p.update(kw)
    return p


# ------------------------------------------------------------------ body_continuity.wake
@pytest.mark.parametrize("v", [None, "0", "", "true", "yes", "2"])
def test_off_restart_discharges_as_before(monkeypatch, v):
    if v is not None:
        monkeypatch.setenv("ASTRA_SLEEP_PRESSURE_TRUE", v)
    c = bc.wake(now=1000.0 + 3600, prior=_prior("shutdown"))
    assert c["awakeSeconds"] == 0
    assert c["sleepPressure"] < 0.4
    assert "pressure_carry" not in c


def test_off_and_on_same_for_real_sleep(monkeypatch):
    off = bc.wake(now=1000.0 + 8 * 3600, prior=_prior("chosen"))
    monkeypatch.setenv("ASTRA_SLEEP_PRESSURE_TRUE", "1")
    on = bc.wake(now=1000.0 + 8 * 3600, prior=_prior("chosen"))
    assert on["sleepPressure"] == off["sleepPressure"] and on["awakeSeconds"] == off["awakeSeconds"] == 0
    assert on["pressure_carry"]["kind"] == "slept"


@pytest.mark.parametrize("reason", ["chosen", "went to bed", "exhaustion"])
def test_on_real_sleeps_discharge(monkeypatch, reason):
    monkeypatch.setenv("ASTRA_SLEEP_PRESSURE_TRUE", "1")
    c = bc.wake(now=1000.0 + 6 * 3600, prior=_prior(reason, S=0.6))
    assert c["sleepPressure"] < 0.6 and c["awakeSeconds"] == 0


@pytest.mark.parametrize("reason", ["shutdown", "still running"])
def test_on_restart_keeps_and_climbs(monkeypatch, reason):
    monkeypatch.setenv("ASTRA_SLEEP_PRESSURE_TRUE", "1")
    gap = 1800.0
    c = bc.wake(now=1000.0 + gap, prior=_prior(reason, S=0.4, awake=20000.0))
    want = round(1 - 0.6 * math.exp(-gap / (16 * 3600)), 4)
    assert c["sleepPressure"] == want and c["sleepPressure"] > 0.4
    assert c["awakeSeconds"] == 21800.0
    assert c["pressure_carry"]["kind"] == "awake_downtime"


@pytest.mark.parametrize("rr", ["bed", "exhaustion"])
def test_on_heartbeat_inside_a_night_is_a_sleep(monkeypatch, rr):
    monkeypatch.setenv("ASTRA_SLEEP_PRESSURE_TRUE", "1")
    c = bc.wake(now=1000.0 + 7 * 3600, prior=_prior("still running", S=0.7, restReason=rr))
    assert c["sleepPressure"] < 0.7 and c["awakeSeconds"] == 0


def test_on_clock_suspect_moves_nothing(monkeypatch):
    monkeypatch.setenv("ASTRA_SLEEP_PRESSURE_TRUE", "1")
    c = bc.wake(now=1000.0 - 50, prior=_prior("shutdown", S=0.33, awake=500.0))
    assert c["sleepPressure"] == 0.33 and c["awakeSeconds"] == 500.0
    assert c["pressure_carry"]["kind"] == "clock_suspect"


def test_lie_down_rest_reason_only_when_on(monkeypatch):
    snap = {"sleepPressure": 0.5, "awakeSeconds": 100, "energy": 0.5}
    s0 = bc.lie_down(snap, reason="shutdown")
    assert "restReason" not in s0
    monkeypatch.setenv("ASTRA_SLEEP_PRESSURE_TRUE", "1")
    monkeypatch.setattr(thermal, "_resting", {"since": 1.0, "from_c": 0.0, "until_c": 0.0, "reason": "bed"})
    s1 = bc.lie_down(snap, reason="still running")
    assert s1.get("restReason") == "bed"
    assert bc.was_real_sleep(s1)
    assert not bc.was_real_sleep({"reason": "shutdown", "restReason": None})


# ------------------------------------------------------------------ waking_mind
@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(wm, "REST_PATH", str(tmp_path / "rest.json"))
    monkeypatch.setattr(wm, "_rest_loaded_path", str(tmp_path / "rest.json"))
    saved = dict(wm._env)
    wm._env.update(asleep=False, asleep_at=0.0, chosen_until=0.0, rest_reason="", dark_since=0.0,
                   first_dark=0.0, quiet_since=0.0)
    yield wm._env
    wm._env.clear()
    wm._env.update(saved)


def test_renderer_rest_discharges_flag(monkeypatch, env):
    for reason in ("thermal", "bed", "exhaustion"):
        assert "discharges" not in wm.renderer_rest({"reason": reason, "since": 1.0})
    monkeypatch.setenv("ASTRA_SLEEP_PRESSURE_TRUE", "1")
    assert wm.renderer_rest({"reason": "thermal", "since": 1.0})["discharges"] is False
    assert wm.renderer_rest({"reason": "bed", "since": 1.0})["discharges"] is True
    assert wm.renderer_rest({"reason": "exhaustion", "since": 1.0})["discharges"] is True
    src = {"reason": "thermal", "since": 1.0}
    wm.renderer_rest(src)
    assert "discharges" not in src       # never mutates thermal's own dict
    assert wm.renderer_rest(None) is None


def test_first_dark_survives_rest_end(monkeypatch, env):
    """Light clears it; the end of a rest does not."""
    monkeypatch.setattr(wm, "_dark_bar", lambda: 6.0)
    t0 = 1_000_000.0
    wm.note_light(1.0, 3, now=t0)                 # a dark frame sets both
    wm.note_light(1.0, 3, now=t0 + 8.5)           # a later dark frame moves neither
    assert env["dark_since"] == t0 and env["first_dark"] == t0
    env.update(asleep=True, asleep_at=t0 + 60, chosen_until=0.0)
    wm.wake("chosen rest complete")
    assert env["dark_since"] == 0.0 and env["first_dark"] == t0
    wm.note_light(1.0, 3, now=t0 + 17)            # still dark after the rest
    assert env["dark_since"] == t0 + 17
    assert wm._dark_start() == t0 + 17            # switch off: as before
    monkeypatch.setenv("ASTRA_DARK_ROOM_FACTS", "1")
    assert wm._dark_start() == t0


def test_first_dark_restarts_after_silent_camera_or_clock_back(monkeypatch, env):
    monkeypatch.setattr(wm, "_dark_bar", lambda: 6.0)
    monkeypatch.setenv("ASTRA_DARK_ROOM_FACTS", "1")
    wm.note_light(1.0, 3, now=10_000.0)
    wm.note_light(1.0, 3, now=10_000.0 + 601)     # ten silent minutes: darkness not observed
    assert env["first_dark"] == 10_601.0
    env["first_dark"] = 99_999.0                  # later than dark_since: never used
    assert wm._dark_start() == env["dark_since"]


def test_quiet_room_now(monkeypatch, env):
    monkeypatch.setenv("ASTRA_DARK_ROOM_FACTS", "1")
    t = 2_000_000.0
    env["first_dark"] = t - 4 * 3600
    env["dark_since"] = t - 10                    # dark again since a rest ended 10 s ago
    env["quiet_since"] = t - 3600
    assert wm.quiet_room_now(t) is True
    monkeypatch.delenv("ASTRA_DARK_ROOM_FACTS")
    assert wm.quiet_room_now(t) is False          # off: only the 10 s since the rest counts
    monkeypatch.setenv("ASTRA_DARK_ROOM_FACTS", "1")
    env["quiet_since"] = 0.0
    assert wm.quiet_room_now(t) is False
    env["quiet_since"] = t - 3600
    env["first_dark"] = 0.0
    env["dark_since"] = 0.0
    assert wm.quiet_room_now(t) is False


def test_app_quiet_room_field_only_when_on():
    src = open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    assert "ASTRA_DARK_ROOM_FACTS" in src and '"quiet_room"' in src


# ------------------------------------------------------------------ quiet_moment line
def test_dark_room_line():
    now = _local(2026, 10, 27, 5, 10)
    first = _local(2026, 10, 27, 0, 55)
    assert quiet_moment._dark_room_line({"dark_since": now - 600}, now) is None
    line = quiet_moment._dark_room_line({"dark_room_facts": True, "first_dark": first, "dark_since": now - 600}, now)
    assert line == "The room has been dark since 00:55, 4h15m in total, counted across rests; clock now 05:10."


# ------------------------------------------------------------------ tired_choice night mark
def test_night_mark(monkeypatch):
    night, day = _local(2026, 10, 27, 23, 0), _local(2026, 10, 27, 14, 0)
    assert tired_choice.mark_now(night) == tired_choice.settled_mark()
    monkeypatch.setenv("ASTRA_SLEEP_NIGHT_MARK", "1")
    assert tired_choice.mark_now(night) == round(tired_choice.settled_mark() - 0.15, 3)
    assert tired_choice.mark_now(day) == tired_choice.settled_mark()
    assert tired_choice.is_night(_local(2026, 10, 27, 6, 59)) and not tired_choice.is_night(_local(2026, 10, 27, 7, 0))


def test_night_fact_text(monkeypatch):
    monkeypatch.setenv("ASTRA_TIRED_CHOICE", "1")
    night = _local(2026, 10, 27, 23, 0)
    assert tired_choice.pressure_fact(0.40, night) == ""          # under 0.514, switch off
    monkeypatch.setenv("ASTRA_SLEEP_NIGHT_MARK", "1")
    f = tired_choice.pressure_fact(0.40, night)
    assert "night tiredness mark 0.364" in f and "It is night by the local clock (23:00" in f
    import re
    assert not re.findall(r"\b(I|I'm|me|my|myself)\b", f)
    assert tired_choice.pressure_fact(0.40, _local(2026, 10, 27, 14, 0)) == ""


def test_pressure_falls_line(monkeypatch):
    assert tired_choice._pressure_falls_line() == ""
    monkeypatch.setenv("ASTRA_SLEEP_PRESSURE_TRUE", "1")
    assert "a rest holds it level" in tired_choice._pressure_falls_line()


# ------------------------------------------------------------------ adapter_train corpus
CMD = ("EXPERIMENT: curio_q1 | from astra_tools import body\n\nstats = body.says('want', 'left alone')\n"
       "print(f\"hits: {stats['hits']} of {stats['n']}\")")


def _rec(**kw):
    r = {"verdict": "execution_succeeded", "advantage": 0.5, "outcome": "SUCCESS: ran",
         "context": "ctx", "final_command": CMD,
         "provenance": {"verification": "execution_receipt", "receipt": {"rc": 0}, "receipt_sha256": "ab" * 32,
                        "measurements": {"stdout": "1"}}, "tags": []}
    r.update(kw)
    return r


def test_receipt_pair_filter(monkeypatch, tmp_path):
    p = tmp_path / "c.jsonl"
    recs = [_rec(), _rec(provenance={"verification": "self_report"}), _rec(damaged="x"),
            _rec(tags=["bridge_substituted"]), _rec(outcome="FAILURE"), _rec(advantage=0.01),
            _rec(verdict="confirmed", provenance={})]
    p.write_text("\n".join(json.dumps(r) for r in recs), encoding="utf-8")
    assert at.curated_pair_count(str(p)) == 1                     # only the "confirmed" one, as today
    monkeypatch.setenv("ASTRA_CORPUS_RECEIPT_PAIRS", "1")
    assert at.curated_pair_count(str(p)) == 2


# ------------------------------------------------------------------ heat rest
def test_heat_rest_waits_and_carries_on(monkeypatch):
    temps = iter([90.0, 88.0, 84.0, 79.5])
    slept = []
    hr = at.HeatRest(read_cpu=lambda: next(temps), read_gpu=lambda: None, sleep=slept.append,
                     now=lambda: 100.0 + 15 * len(slept), say=lambda m: None)
    rec = hr.wait_if_hot("step 3")
    assert rec["from_c"] == 90.0 and rec["to_c"] == 79.5 and len(slept) == 3
    cool = at.HeatRest(read_cpu=lambda: 70.0, read_gpu=lambda: 60.0, sleep=slept.append, say=lambda m: None)
    assert cool.wait_if_hot("x") is None


def test_heat_rest_blind_and_unreadable(monkeypatch):
    msgs = []
    hr = at.HeatRest(read_cpu=lambda: None, read_gpu=lambda: None, sleep=lambda s: None, say=msgs.append)
    assert hr.wait_if_hot("x") is None and hr.blind and len(msgs) == 1
    vals = iter([95.0, None, None, None, None])
    hr2 = at.HeatRest(read_cpu=lambda: next(vals), read_gpu=lambda: None, sleep=lambda s: None, say=msgs.append)
    rec = hr2.wait_if_hot("y")
    assert rec["unread"] is True


def test_heat_callbacks_off_is_empty():
    assert at._heat_callbacks() == []


# ------------------------------------------------------------------ sleep_train
def _st(tmp_path, **kw):
    clock = {"t": 1000.0}
    def sleep(s):
        clock["t"] += s
    args = dict(stop_server=lambda: "stopped", gpu_used=lambda: 300.0, measure_running=lambda: False,
                train=lambda: {"ran": True, "kept": False, "reason": "gate"}, count=lambda: 379,
                watermark=lambda: 0, sleep=sleep, now=lambda: clock["t"], say=lambda m: None,
                night_left_path=str(tmp_path / "left.txt"))
    args.update(kw)
    return at.sleep_train(3600, **args), clock


def test_sleep_train_trains_on_new_pairs(tmp_path, monkeypatch):
    called = []
    out, _ = _st(tmp_path, train=lambda: called.append(1) or {"ran": True, "kept": True})
    assert called and out["trained"] and out["new_pairs"] == 379
    assert os.environ["ASTRA_TRAIN_HEAT_REST"] == "1"
    assert int((tmp_path / "left.txt").read_text()) == 3595        # one 5 s poll for the second free read


def test_sleep_train_no_new_pairs(tmp_path):
    called = []
    out, _ = _st(tmp_path, count=lambda: 10, watermark=lambda: 10, train=lambda: called.append(1) or {})
    assert not called and out["why"] == "no new curated pairs"


def test_sleep_train_card_not_free(tmp_path):
    called = []
    out, _ = _st(tmp_path, gpu_used=lambda: 7000.0, train=lambda: called.append(1) or {})
    assert not called and "card not free" in out["why"]
    assert int((tmp_path / "left.txt").read_text()) == 3600 - 605  # the wait comes out of the night

def test_sleep_train_waits_for_measure(tmp_path):
    seq = iter([True, True, False, False])
    out, clock = _st(tmp_path, measure_running=lambda: next(seq))
    assert out["trained"] and clock["t"] >= 1000.0 + 60


def test_sleep_train_training_overrun_floors_night(tmp_path):
    clock = {"t": 0.0}
    def train():
        clock["t"] += 5 * 3600
        return {"ran": True}
    out = at.sleep_train(3600, stop_server=lambda: "s", gpu_used=lambda: 0.0, measure_running=lambda: False,
                         train=train, count=lambda: 5, watermark=lambda: 0, sleep=lambda s: None,
                         now=lambda: clock["t"], say=lambda m: None, night_left_path=str(tmp_path / "l.txt"))
    assert out["night_left_sec"] == 30


# ------------------------------------------------------------------ run_astra.bat
def test_bat_branches_only_on_switch():
    bat = open(os.path.join(ROOT, "run_astra.bat"), encoding="utf-8").read()
    assert 'if "%ASTRA_SLEEP_TRAIN_REAL%"=="1" goto :sleep_train_real' in bat
    assert 'if "%ASTRA_SLEEP_TRAIN_REAL%"=="1" set "ASTRA_TRAIN_ON_SLEEP=1"' in bat
    assert "-m tools.adapter_train --sleep-train --night-sec %NIGHT%" in bat
    assert "rc=%errorlevel% >>" in bat     # a digit right before >> would redirect a handle


# ------------------------------------------------------------------ JS (node)
@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_js_nervous_system_and_impulse():
    out = subprocess.run([NODE, "Test/sleep_pressure_true_js_test.mjs"], cwd=ROOT, capture_output=True,
                         text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    r = json.loads(out.stdout.strip().splitlines()[-1])
    assert r["thermal_old"]["S"] < 0.6                      # field absent: drains, as today
    for k in ("thermal_held", "chosen_held", "env_held"):
        assert r[k]["S"] == 0.6 and r[k]["awake"] == 1000   # held level
    assert r["bed_drains"]["S"] < 0.6 and r["exhaustion_drains"]["S"] < 0.6 and r["held_but_in_bed"]["S"] < 0.6
    assert r["quiet_no_percept_old"] == r["quiet_no_percept_false"]
    assert r["quiet_no_percept_room"] > 0.5 > r["quiet_no_percept_old"]
    assert r["quiet_percept_room"] >= r["quiet_percept_old"]


def test_light_clears_first_dark(monkeypatch, env):
    monkeypatch.setattr(wm, "_dark_bar", lambda: 6.0)
    wm.note_light(1.0, 3, now=5000.0)
    wm.note_light(200.0, 255, now=5100.0)
    assert env["first_dark"] == 0.0 and env["dark_since"] == 0.0
