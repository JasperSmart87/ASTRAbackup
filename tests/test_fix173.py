"""fix173 (Wren for Jasper, 30 Nov 2026): net budget, slim /state, shared reads. Off = app.py never imports them."""
import json
import os
import sys
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import net_budget as nb  # noqa: E402
import state_slim as ss  # noqa: E402
from flask import Flask, jsonify  # noqa: E402


def test_inject_first_in_head_once():
    html = "<!doctype html><html><head><meta charset=utf-8><script>x()</script></head><body></body></html>"
    out = nb.inject(html)
    assert out.index('data-astra-net="1"') < out.index("<meta")
    assert nb.inject(out) == out


def test_slim_state_drops_history_only():
    p = {"project": {"title": "T", "step": 3, "history": ["a", "b"]}, "mood": {}}
    assert ss.slim_state(p)
    assert p["project"] == {"title": "T", "step": 3, "history_count": 2}
    assert not ss.slim_state({"project": {"title": "T"}})


def test_shared_one_compute_for_overlapping_callers():
    sh = ss.Shared(5.0)
    n = {"c": 0}

    def slow():
        n["c"] += 1
        time.sleep(0.3)
        return n["c"]

    out = []
    ts = [threading.Thread(target=lambda: out.append(sh.get(slow))) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert n["c"] == 1 and out == [1] * 6


def test_shared_stale_answer_while_recomputing():
    clock = {"t": 0.0}
    sh = ss.Shared(1.0)
    assert sh.get(lambda: "old", now=lambda: clock["t"]) == "old"
    clock["t"] = 5.0
    started, release = threading.Event(), threading.Event()

    def slow_new():
        started.set()
        release.wait(2)
        return "new"

    th = threading.Thread(target=lambda: sh.get(slow_new, now=lambda: clock["t"]))
    th.start()
    started.wait(2)
    assert sh.get(lambda: "never", now=lambda: clock["t"]) == "old"   # does not compute in parallel
    release.set()
    th.join()
    assert sh.get(lambda: "never", now=lambda: clock["t"]) == "new"


def _app(slim=True, budget=True):
    app = Flask("t173")
    calls = {"state": 0, "life": 0, "cont": 0}
    mod = types.SimpleNamespace()

    def build_continuity_payload(ws, project):
        calls["cont"] += 1
        return {"available": True, "n": len(project.get("history") or [])}

    def _carrying_load():
        return 0.1
    mod.build_continuity_payload, mod._carrying_load = build_continuity_payload, _carrying_load

    @app.route("/state")
    def get_state():
        calls["state"] += 1
        project = {"title": "T", "step": 1, "history": ["x"] * 50}
        return jsonify({"project": project, "continuity": mod.build_continuity_payload("w", project),
                        "carrying": mod._carrying_load()})

    @app.route("/api/life/status")
    def life_status():
        calls["life"] += 1
        return jsonify({"n": calls["life"]})

    @app.route("/")
    def index():
        return "<html><head><title>a</title></head><body>hi</body></html>"

    @app.route("/stream")
    def stream():
        return app.response_class(iter(["data: 1\n\n"]), mimetype="text/event-stream")

    if budget:
        nb.COUNTER = nb.Counter()
        nb.install(app, None)
    if slim:
        ss.install(app, mod, None)
    return app, calls


def test_state_slim_and_full():
    app, calls = _app()
    c = app.test_client()
    d = c.get("/state").get_json()
    assert "history" not in d["project"] and d["project"]["history_count"] == 50
    assert d["continuity"]["n"] == 50          # continuity still sees the whole project
    d2 = c.get("/state?full=1").get_json()
    assert len(d2["project"]["history"]) == 50
    assert calls["cont"] == 1                  # second call within 10 s reuses the shared continuity


def test_life_status_shared():
    app, calls = _app()
    c = app.test_client()
    a = c.get("/api/life/status").get_json()
    b = c.get("/api/life/status").get_json()
    assert a == b and calls["life"] == 1


def test_off_is_unchanged():
    app, calls = _app(slim=False, budget=False)
    c = app.test_client()
    assert len(c.get("/state").get_json()["project"]["history"]) == 50
    c.get("/api/life/status")
    c.get("/api/life/status")
    assert calls["life"] == 2
    assert b"astra_net_budget" not in c.get("/").data


def test_budget_injects_and_counts():
    app, _ = _app(slim=False)
    c = app.test_client()
    r = c.get("/")
    assert b'data-astra-net="1"' in r.data
    r.close()                                 # the real server closes every response; the counter frees on close
    c.get("/stream").close()
    st = c.get("/api/net_budget/stats").get_json()
    assert st["now"] == 1                     # only the stats request itself
    assert "/stream" not in st["this_minute_at_max"]
    c.post("/api/net_budget/client", json={"page": "/", "max_active": 3})
    assert c.get("/api/net_budget/stats").get_json()["pages"][-1]["max_active"] == 3


def test_counter_peak_and_minute_roll():
    k = nb.Counter()
    k.enter("/state"); k.enter("/state"); k.enter("/api/life/status")
    k.leave("/state")
    out = k.roll(now=k.minute["start"] + 61)
    assert out["max"] == 3 and out["at_max"] == {"/state": 2, "/api/life/status": 1}
    assert k.minute["max"] == 2              # still-open requests carry into the new minute


def _rest_block():
    import textwrap
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py"),
               encoding="utf-8").read()
    i = src.index('        if os.environ.get("ASTRA_REST_LABEL"')
    j = src.index('    except Exception:  # noqa: BLE001\n        g["heat state unknown"]', i)
    return textwrap.dedent(src[i:j])


def _gates(rest, heat):
    g = {}
    th = types.SimpleNamespace(resting=lambda: rest, heat_rest=lambda: heat)
    exec(_rest_block(), {"os": os, "_th_mb": th, "g": g})  # noqa: S102
    return {k for k, v in g.items() if v}


def test_rest_label_names_the_night(monkeypatch):
    monkeypatch.setenv("ASTRA_REST_LABEL", "1")
    assert _gates({"reason": "exhaustion"}, None) == {"exhaustion night (sleep pressure)"}
    assert _gates({"reason": "bed"}, None) == {"bed night"}
    assert _gates({"reason": "thermal"}, {"since": 1}) == {"heat rest"}
    assert _gates(None, None) == set()
    monkeypatch.setenv("ASTRA_REST_LABEL", "0")
    assert _gates({"reason": "exhaustion"}, None) == {"heat rest"}     # off: as before


def test_count_freed_when_body_sent_without_close():
    k = nb.Counter()
    mw = nb.Middleware(lambda env, sr: [b"a", b"b"], k)
    it = mw({"PATH_INFO": "/vessel/sees"}, None)
    assert k.now_n == 1
    assert b"".join(it) == b"ab"            # body sent; close() never called (werkzeug drain raised)
    assert k.now_n == 0 and dict(+k.inflight) == {}
    it.close()
    assert k.now_n == 0                      # not freed twice
