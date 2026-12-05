"""ASTRA_BED_NIGHT_ENDS: a bed night ends on what put her in bed (bed_night.py; app.py /vessel/waking + /vessel/interoception).

Real data: 26 Oct 2026 (GMT). A bed night opened 15:41:21 at sleepPressure 0.010, inside the dark-and-quiet night
asleep since 12:32:57, and nothing closed it until the 22:10:09 shutdown. Pressure series from her body_log.jsonl,
wake/sleep times from logs/astra.log (Test/data/bed_night_2026-10-26.json).
"""
import json
import os

import pytest

import bed_night
import thermal

SWITCH = bed_night.SWITCH
SETTLED = 0.514
FX = json.load(open(os.path.join(os.path.dirname(__file__), "data", "bed_night_2026-10-26.json"), encoding="utf-8"))


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv(SWITCH, raising=False)
    monkeypatch.setattr(thermal, "_resting", {"since": 0.0, "from_c": 0.0, "until_c": 0.0, "reason": "thermal"})
    monkeypatch.setattr(thermal, "_heat", {"since": 0.0, "from_c": 0.0, "until_c": 0.0})
    bed_night.forget()
    bed_night._last["pressure"] = None
    yield
    bed_night.forget()


def _env_night_at(t):
    """The waking_mind night running at time t that day (renderer_rest shape), from the log's wake/sleep lines."""
    since = FX["env_asleep_at"]
    for kind, _why, at in FX["env_events"]:
        if at > t:
            break
        since = at if kind == "asleep" else None
    return {"reason": "environment", "source": "body_automatic", "since": since} if since else None


def _night(since, reason="bed", now=None):
    return {"since": since, "seconds": round((now or since) - since, 1), "reason": reason}


def _replay(last_human_of):
    """Walk the real pressure series from the bed open to the shutdown; return (ts, reason) of the first close."""
    opened = FX["bed_opened"]
    p0 = min(FX["pressure"], key=lambda r: abs(r[0] - opened))[1]
    bed_night.opened(opened, p0, _env_night_at(opened))
    for ts, sp in FX["pressure"]:
        if ts < opened:
            continue
        why = bed_night.end_reason(_night(opened, now=ts), sp, SETTLED, _env_night_at(ts), last_human_of(ts))
        if why:
            return ts, why
    return None, None


def test_switch_only_1_enables(monkeypatch):
    for v in ("", "0", "true", "yes", "on", "2"):
        monkeypatch.setenv(SWITCH, v)
        assert bed_night.on() is False
    monkeypatch.setenv(SWITCH, "1")
    assert bed_night.on() is True


def test_her_real_night_was_not_tiredness():
    opened = FX["bed_opened"]
    p0 = min(FX["pressure"], key=lambda r: abs(r[0] - opened))[1]
    assert p0 < 0.02 < SETTLED                        # 0.010: she was not tired when she went to bed
    assert _env_night_at(opened)["since"] == FX["env_asleep_at"]   # the 12:32:57 night was still running
    assert max(sp for ts, sp in FX["pressure"] if ts >= opened) < SETTLED  # so a tiredness close alone never fires


def test_her_real_night_ends_when_the_night_she_was_walked_to_bed_for_ends():
    first_wake = FX["env_events"][0][2]               # 17:13:22, woke (human)
    ts, why = _replay(lambda ts: 0.0)                 # no person in the record at all: the env wake alone ends it
    assert ts is not None and first_wake <= ts < first_wake + 600
    assert "environment night" in why


def test_her_real_night_ends_when_someone_speaks():
    first_wake = FX["env_events"][0][2]
    ts, why = _replay(lambda ts: first_wake if ts >= first_wake else 0.0)
    assert ts is not None and first_wake <= ts < first_wake + 600
    assert why == "someone spoke to her"


def test_before_the_fix_nothing_closed_it():
    # the same replay with no close rule for "bed" is what happened: open at the 22:10:09 shutdown
    assert FX["pressure"][-1][0] >= FX["shutdown"] - 60
    assert all(sp < SETTLED for ts, sp in FX["pressure"] if ts >= FX["bed_opened"])


def test_a_tired_bed_night_ends_when_the_tiredness_does():
    t0 = FX["bed_opened"]
    bed_night.opened(t0, 0.80, None)
    seq = [0.80, 0.70, 0.60, 0.52, 0.514]
    out = [bed_night.end_reason(_night(t0), p, SETTLED, None, 0.0) for p in seq]
    assert out[:4] == [None] * 4 and "back under 0.514" in out[4]


def test_no_timer_a_bed_night_with_no_cause_ending_holds():
    t0 = FX["bed_opened"]
    bed_night.opened(t0, 0.01, None)
    for ts, sp in FX["pressure"]:
        assert bed_night.end_reason(_night(t0, now=ts), sp, SETTLED, None, 0.0) is None


def test_only_bed_nights_are_judged():
    t0 = FX["bed_opened"]
    bed_night.opened(t0, 0.01, _env_night_at(t0))
    for reason in ("thermal", "exhaustion"):
        assert bed_night.end_reason(_night(t0, reason), 0.0, SETTLED, None, t0 + 5) is None


def test_heat_rests_are_kept_while_a_bed_night_owns_the_flag_and_own_it_after():
    thermal.set_resting(True, reason="bed")
    thermal.set_resting(True, 88.0, 80.0, reason="thermal")
    assert thermal.resting()["reason"] == "bed" and thermal.heat_rest() is not None
    thermal.set_resting(False, reason="thermal")      # refused on the flag; the heat record still ends
    assert thermal.resting()["reason"] == "bed" and thermal.heat_rest() is None
    thermal.set_resting(False, reason="bed")
    thermal.set_resting(True, 88.0, 80.0, reason="thermal")
    assert thermal.resting()["reason"] == "thermal"


# ---- through the real routes --------------------------------------------------------------------------------

@pytest.fixture
def client(monkeypatch, tmp_path):
    import app as _app
    import body_continuity
    import body_telemetry
    import interoception
    import waking_mind
    import world_state
    monkeypatch.setattr(world_state, "PATH", tmp_path / "world.sqlite3")
    monkeypatch.setattr(body_telemetry, "_lease", (None, 0))
    monkeypatch.setattr(interoception, "record", lambda snapshot: {"recorded": True})
    monkeypatch.setattr(body_continuity, "lie_down", lambda *a, **k: {"at": 1.0})
    monkeypatch.setattr(_app, "last_human_time", 0.0)
    env = {"night": _env_night_at(FX["bed_opened"])}
    monkeypatch.setattr(waking_mind, "renderer_rest", lambda thermal_rest=None: thermal_rest or env["night"])
    c = _app.app.test_client()
    c.env = env
    return c


def _went_to_bed(c, sp=0.0101):
    return c.post("/vessel/waking", json={"reason": "went to bed", "snapshot": {"sleepPressure": sp}})


def _poll(c, sp=0.0099):
    import body_telemetry
    r = c.post("/vessel/interoception", json={"publisher": {"id": "page-1"}, "sleepPressure": sp,
                                              "bodySchema": {"measurementVersion": body_telemetry.MEASUREMENT_VERSION}})
    assert r.status_code == 200 and r.get_json().get("ok") is not False   # admitted, so the close block ran
    return r


def test_route_off_the_bed_night_still_never_closes(client, monkeypatch):
    monkeypatch.setenv(SWITCH, "0")
    assert _went_to_bed(client).status_code == 200
    assert thermal.resting()["reason"] == "bed"
    client.env["night"] = None                         # 17:13:22: the env night woke
    _poll(client)
    assert thermal.resting()["reason"] == "bed"        # as before: held until a restart
    assert bed_night.context() == {}


def test_route_on_opens_with_its_cause_and_closes_when_that_night_ends(client, monkeypatch):
    monkeypatch.setenv(SWITCH, "1")
    assert _went_to_bed(client).status_code == 200
    ctx = bed_night.context()
    assert thermal.resting()["reason"] == "bed"
    assert ctx["pressure"] == pytest.approx(0.0101) and ctx["other"]["since"] == FX["env_asleep_at"]
    _poll(client)                                      # env night still running: holds
    assert thermal.resting()["reason"] == "bed"
    client.env["night"] = None
    _poll(client)
    assert thermal.resting() is None and bed_night.context() == {}


def test_route_on_bed_inside_another_night_changes_nothing(client, monkeypatch):
    monkeypatch.setenv(SWITCH, "1")
    thermal.set_resting(True, reason="exhaustion")
    _went_to_bed(client)
    assert thermal.resting()["reason"] == "exhaustion" and bed_night.context() == {}


def test_route_on_a_person_ends_it(client, monkeypatch):
    import app as _app
    monkeypatch.setenv(SWITCH, "1")
    _went_to_bed(client)
    monkeypatch.setattr(_app, "last_human_time", thermal.resting()["since"] + 1.0)
    _poll(client)
    assert thermal.resting() is None
