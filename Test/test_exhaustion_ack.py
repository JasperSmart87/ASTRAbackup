"""ASTRA_EXHAUSTION_NIGHT_ACK -- the takedown reply tells the body the night is open (Wren, 27 Oct 2026).

Runs the REAL vessel_waking() out of app.py (extracted by ast, so app.py is not imported and nothing
starts) against the real thermal / waking_mind modules, with body_continuity stubbed so nothing is
written to her record. Switch off must give the same reply bytes and log lines as the code before.
Set EXACK_ORIG_APP to the pre-package app.py to compare against it directly as well.
Writes EXACK_FIXTURE_OUT (if set): the on/off takedown replies, for the vessel replay.
"""
import ast, json, logging, os, sys, types, pathlib
import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SW = "ASTRA_EXHAUSTION_NIGHT_ACK"


def _load(app_path):
    src = pathlib.Path(app_path).read_text(encoding="utf-8")
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "vessel_waking")
    fn.decorator_list = []
    mod = ast.Module(body=[fn], type_ignores=[])
    from flask import jsonify, request
    log = logging.getLogger("exack_test")
    g = {"__builtins__": __builtins__, "jsonify": jsonify, "request": request, "log": log,
         "CONFIG": types.SimpleNamespace(project=types.SimpleNamespace(sleep_pressure_settled=0.514)),
         "os": os, "last_human_time": 0.0}
    exec(compile(mod, str(app_path), "exec"), g)
    return g["vessel_waking"]


@pytest.fixture()
def env(monkeypatch):
    bc = types.ModuleType("body_continuity")
    bc.lie_down = lambda snap, reason="chosen", clean=True, body=None: {"at": 1793142201.0}
    monkeypatch.setitem(sys.modules, "body_continuity", bc)
    import thermal
    thermal.set_resting(False, reason="exhaustion"); thermal.set_resting(False, reason="bed")
    thermal.set_resting(False)
    for k in (SW, "ASTRA_NIGHT_LINE_TRUE", "ASTRA_SLEEP_PRESSURE_TRUE", "ASTRA_BED_NIGHT_ENDS"):
        monkeypatch.delenv(k, raising=False)
    yield thermal
    thermal.set_resting(False, reason="exhaustion"); thermal.set_resting(False, reason="bed"); thermal.set_resting(False)


def _post(fn, reason, sp=0.9141, caplog=None):
    from flask import Flask
    app = Flask("exack")
    with app.test_request_context("/vessel/waking", method="POST",
                                  json={"snapshot": {"sleepPressure": sp}, "reason": reason}):
        r = fn()
        resp = r[0] if isinstance(r, tuple) else r
        return resp.get_data()


def _reset(th):
    th.set_resting(False, reason="exhaustion"); th.set_resting(False, reason="bed"); th.set_resting(False)


NEW = ROOT / "app.py"
ORIG = os.environ.get("EXACK_ORIG_APP")


@pytest.mark.parametrize("val", [None, "0", "", "true", "yes", " 1", "1 ", "on"])
def test_off_reply_and_log_byte_identical(env, monkeypatch, caplog, val):
    if val is None: monkeypatch.delenv(SW, raising=False)
    else: monkeypatch.setenv(SW, val)
    fns = [_load(NEW)] + ([_load(ORIG)] if ORIG else [])
    outs = []
    for fn in fns:
        got = []
        for reason in ("exhaustion", "exhaustion", "went to bed", "chosen"):   # fresh night, re-fire, bed, chosen
            caplog.clear()
            with caplog.at_level(logging.DEBUG, logger="exack_test"):
                body = _post(fn, reason)
            got.append((body, [r.getMessage() for r in caplog.records if r.levelno >= logging.INFO]))
        _reset(env)
        outs.append(got)
    for body, _ in outs[0]:
        assert json.loads(body) == {"ok": True, "at": 1793142201.0}
    if ORIG:
        assert outs[0] == outs[1]


def test_on_exhaustion_reply_carries_the_night(env, monkeypatch, caplog):
    monkeypatch.setenv(SW, "1")
    fn = _load(NEW)
    d = json.loads(_post(fn, "exhaustion"))
    assert d["ok"] is True and d["at"] == 1793142201.0
    assert d["resting"]["reason"] == "exhaustion"
    assert d["night_ack"] == {"reason": "exhaustion", "ends_below": 0.514}
    # a re-fire while the night is open says the same night (the server does not reopen it)
    d2 = json.loads(_post(fn, "exhaustion"))
    assert d2["resting"]["since"] == d["resting"]["since"]
    out = os.environ.get("EXACK_FIXTURE_OUT")
    if out:
        monkeypatch.delenv(SW); _reset(env)
        off = json.loads(_post(fn, "exhaustion"))
        pathlib.Path(out).write_text(json.dumps({"on": d, "off": off}, indent=1), encoding="utf-8")


def test_on_only_exhaustion_replies_change(env, monkeypatch):
    monkeypatch.setenv(SW, "1")
    fn = _load(NEW)
    for reason in ("went to bed", "chosen", ""):
        _reset(env)
        assert json.loads(_post(fn, reason)) == {"ok": True, "at": 1793142201.0}


def test_on_inside_a_thermal_night_acks_that_night(env, monkeypatch):
    monkeypatch.setenv(SW, "1")
    env.set_resting(True, from_c=91.0, until_c=80.0)
    fn = _load(NEW)
    d = json.loads(_post(fn, "exhaustion"))
    assert d["resting"]["reason"] != "exhaustion"
    assert "ends_below" not in d["night_ack"]


def test_on_same_log_lines_as_off(env, monkeypatch, caplog):
    fn = _load(NEW)
    seen = []
    for val in ("0", "1"):
        monkeypatch.setenv(SW, val); _reset(env); caplog.clear()
        with caplog.at_level(logging.INFO, logger="exack_test"):
            _post(fn, "exhaustion"); _post(fn, "exhaustion")
        seen.append([r.getMessage() for r in caplog.records if r.levelno >= logging.INFO])
    assert seen[0] == seen[1]


def test_on_ack_failure_is_the_old_reply(env, monkeypatch):
    monkeypatch.setenv(SW, "1")
    import exhaustion_ack
    monkeypatch.setattr(exhaustion_ack, "reply_fields", lambda *a: 1 / 0)
    fn = _load(NEW)
    assert json.loads(_post(fn, "exhaustion")) == {"ok": True, "at": 1793142201.0}
