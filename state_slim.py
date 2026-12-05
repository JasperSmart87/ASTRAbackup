"""ASTRA_STATE_SLIM (fix173, Wren for Jasper, 30 Nov 2026; only "1" = on).

Live 30 Nov 2026 ~02:10: GET /state took 4-10 s and returned 1.73 MB. py-spy showed five /state requests running at
once, each re-reading her run logs, journal and lessons through build_continuity_payload -> resolve_obligation ->
pattern_aggregator.aggregate, and each re-reading self_state for _carrying_load, while the disk was busy. The body
page polls /state every 2.5 s, so the slow answers overlapped and held Chrome's per-host connections. 1.73 MB of the
answer was project.history (2,885 lines) that no page reads (the dashboard shows only project.title and step).

With the switch on:
  * /state answers project without "history" (adds "history_count"); /state?full=1 still gives the whole project;
  * the continuity payload is shared for CONT_TTL_S (10 s) and the carrying load for CARRY_TTL_S (3 s); while one
    request is computing, the others take the last answer instead of computing it again at the same time;
  * GET /api/life/status is answered from one shared reading for LIFE_TTL_S (2 s), computed by one request at a time.
All three are reads (build_continuity_payload already runs with persist=False). Off: app.py never imports this.
"""
import json
import threading
import time

CONT_TTL_S = 10.0
CARRY_TTL_S = 3.0
LIFE_TTL_S = 2.0
LIFE_PATH = "/api/life/status"


class Shared:
    """One computation at a time; a fresh answer is reused for ttl_s; while one caller computes, the others get the
    previous answer if there is one (or wait for this one if there is none)."""

    def __init__(self, ttl_s):
        self.ttl_s = float(ttl_s)
        self._lock = threading.Lock()
        self._busy = threading.Lock()
        self._val = None
        self._at = 0.0
        self._have = False
        self.computed = 0

    def get(self, fn, now=time.monotonic):
        with self._lock:
            if self._have and now() - self._at < self.ttl_s:
                return self._val
        if not self._busy.acquire(blocking=not self._have):
            with self._lock:
                return self._val
        try:
            with self._lock:   # another caller may have just finished
                if self._have and now() - self._at < self.ttl_s:
                    return self._val
            val = fn()
            with self._lock:
                self._val, self._at, self._have = val, now(), True
                self.computed += 1
            return val
        finally:
            self._busy.release()


def slim_state(payload):
    """Drop project.history from a /state payload dict (adds history_count). Returns True if it changed."""
    proj = payload.get("project") if isinstance(payload, dict) else None
    if not isinstance(proj, dict) or "history" not in proj:
        return False
    hist = proj.pop("history")
    proj["history_count"] = len(hist) if isinstance(hist, list) else 0
    return True


def _wrap_globals(mod, log):
    """Swap app.py's build_continuity_payload and _carrying_load for shared versions (get_state looks them up at
    call time, so the swap applies from the next request)."""
    cont = Shared(CONT_TTL_S)
    carry = Shared(CARRY_TTL_S)
    done = []
    orig_cont = getattr(mod, "build_continuity_payload", None)
    if callable(orig_cont) and not getattr(orig_cont, "_astra_shared", False):
        def shared_cont(*a, **k):
            return cont.get(lambda: orig_cont(*a, **k))
        shared_cont._astra_shared = True
        mod.build_continuity_payload = shared_cont
        done.append("continuity")
    orig_carry = getattr(mod, "_carrying_load", None)
    if callable(orig_carry) and not getattr(orig_carry, "_astra_shared", False):
        def shared_carry():
            return carry.get(orig_carry)
        shared_carry._astra_shared = True
        mod._carrying_load = shared_carry
        done.append("carrying")
    return done


def install(app, app_module, log=None):
    from flask import request  # noqa: PLC0415

    state = {"wrapped": False}
    life = Shared(LIFE_TTL_S)
    life_box = {}

    @app.before_request
    def _astra_state_slim_before():  # noqa: ANN202
        if not state["wrapped"]:
            state["wrapped"] = True
            try:
                done = _wrap_globals(app_module, log)
                if log is not None:
                    log.info(f"[STATE_SLIM] shared reads on: {', '.join(done) or 'none found'}")
            except Exception as e:  # noqa: BLE001
                if log is not None:
                    log.warn(f"[STATE_SLIM] shared reads not installed: {type(e).__name__}: {e}")
        if request.method == "GET" and request.path == LIFE_PATH:
            view = app.view_functions.get(request.endpoint) if request.endpoint else None
            if view is None:
                return None

            def compute():
                rv = app.make_response(view(**(request.view_args or {})))
                if rv.status_code != 200 or rv.is_streamed:
                    raise _NotShareable(rv)
                return (rv.get_data(), rv.status_code, rv.mimetype)

            try:
                data, code, mt = life.get(compute)
            except _NotShareable as ns:
                return ns.resp
            from flask import Response  # noqa: PLC0415
            r = Response(data, status=code, mimetype=mt)
            r.headers["Cache-Control"] = "no-store"
            return r
        return None

    @app.after_request
    def _astra_state_slim_after(resp):  # noqa: ANN001, ANN202
        try:
            if (request.path == "/state" and request.method == "GET" and request.args.get("full") != "1"
                    and resp.status_code == 200 and resp.mimetype == "application/json"
                    and not resp.direct_passthrough and not resp.is_streamed):
                payload = json.loads(resp.get_data())
                if slim_state(payload):
                    resp.set_data(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        except Exception as e:  # noqa: BLE001 -- the full answer still goes out
            if log is not None:
                log.debug(f"[STATE_SLIM] /state left whole: {type(e).__name__}: {e}")
        return resp

    if log is not None:
        log.info("[STATE_SLIM] on (fix173): /state without project.history (?full=1 for all); continuity, carrying "
                 "and /api/life/status shared between overlapping polls")


class _NotShareable(Exception):
    def __init__(self, resp):
        super().__init__("not shareable")
        self.resp = resp
