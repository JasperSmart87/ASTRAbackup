"""ASTRA_SOLO_HEAT_REST (staged 26 Oct 2026, Wren; 0 or unset = exactly as before).

Live 26 Oct 2026 10:03-10:22 GMT: her solo turn ran at 88-90 C (10:06:26 88.3, 10:08:19 90.0, 10:08:37 88.8) and no
heat rest started. Rests start only on the dream thread (dream._cool_gate before each dream model call, and
thermal_rest_phase at a cycle start). The dream loop starts a cycle only while cognitive_lock is free
(app.py ~1953), and activity_review.run holds that lock for the whole solo turn, so during a solo turn nothing
reads the heat bar. chat_priority.run_solo never called cool_gate (only run_yielding did), and rest_hold.wait
only joins a rest that is already open.

With the switch on:
  - daily_agenda.step registers the dreamer's own _cool_gate on the solo-turn thread for the length of the turn
    (gate() below) and restores the previous gate afterwards, also on an exception.
  - chat_priority.run_solo passes that gate before each of her solo model calls, as run_yielding does for the dream.
    Past thermal_sleep_c (87) the ordinary heat rest runs (dream._thermal_night: same 80 wake bar, same plateau and
    backstop rules, same records). Then the same call runs and the turn carries on from the same round and canvas.
    The rest does not end, withdraw or relabel her turn.
  - A person ends the rest through the existing "spoken to" exit: a typed line moves last_human_time, and a person
    waiting for the cognitive lock (chat_priority.waiting(), e.g. a Discord voice line) counts as being spoken to.
    The rest sleeps in chat_priority.POLL_S slices instead of 20 s ticks, so a waiting person is not kept past their
    own lock timeout. After that, run_solo's existing yield path gives the person the lock, as it does today.
  - One heat rest at a time across her threads: the first thread to open a rest owns it (and thermal.set_resting);
    another thread that reaches the bar while it is open waits with it instead of opening a second one.
No threshold, cap, cooldown or number is added: 87/80, ASTRA_COOL_CHECK_S, the plateau and the backstop are the
existing ones, and POLL_S is chat_priority's existing poll interval.
"""
from __future__ import annotations

import contextlib
import os
import sys
import threading
import time

SWITCH = "ASTRA_SOLO_HEAT_REST"

_tl = threading.local()              # .ctx: the solo call being gated on this thread
_owner_lock = threading.Lock()
_owner = {"thread": None, "depth": 0}


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def _log():
    import log_bridge  # noqa: PLC0415 -- thermal/rest_hold std loggers never reach logs/astra.log
    return log_bridge.logger("REST")


def _poll_s() -> float:
    try:
        import chat_priority as _cp  # noqa: PLC0415
        return float(_cp.POLL_S)
    except Exception:  # noqa: BLE001
        return 0.25


def _person_waiting() -> bool:
    try:
        import chat_priority as _cp  # noqa: PLC0415
        return bool(_cp.waiting())
    except Exception:  # noqa: BLE001
        return False


def _human_time() -> float:
    try:
        return float(getattr(sys.modules.get("app"), "last_human_time", 0.0) or 0.0)
    except Exception:  # noqa: BLE001
        return 0.0


def _shutting_down() -> bool:
    return bool(getattr(sys.modules.get("app"), "_shutting_down", False))


def _alive(ident) -> bool:
    return any(t.ident == ident for t in threading.enumerate())


# ---- the gate around her solo turn (daily_agenda.step) ----
def _dreamer():
    return getattr(sys.modules.get("app"), "dreamer", None)


def _solo_gate(cool_gate_fn):
    def gate_fn(what):
        ctx = {"what": what, "rest": None}
        _tl.ctx = ctx
        _lat_t0 = time.monotonic()   # latency2_pkg ASTRA_TIMING_SPANS: a rest here is timed as its own span
        try:
            cool_gate_fn(what)
        finally:
            _tl.ctx = None
        r = ctx["rest"]
        if r:
            try:
                __import__('latency_spans').rest(time.monotonic() - _lat_t0, 'solo_heat_rest')   # no-op when off
            except Exception:  # noqa: BLE001
                pass
        if r and r.get("ended"):
            _log().info(f"[REST] solo turn resumes after {r['seconds']:.0f}s at {r['now_c']:.1f}°C ({r['why']}); "
                        f"{what} runs now, in the same round, on the same canvas")
    gate_fn.solo_heat_rest = True
    return gate_fn


@contextlib.contextmanager
def gate(dreamer=None):
    """`with` around her solo turn's model calls. Off: does nothing at all."""
    if not on():
        yield
        return
    d = dreamer if dreamer is not None else _dreamer()
    fn = getattr(d, "_cool_gate", None)
    if fn is None:
        _log().warning("[REST] ASTRA_SOLO_HEAT_REST is on but no dreamer heat gate is available; "
                       "this solo turn is not heat-checked")
        yield
        return
    import chat_priority as _cp  # noqa: PLC0415
    prev = _cp.set_cool_gate(_solo_gate(fn))
    try:
        yield
    finally:
        _cp.set_cool_gate(prev)


def in_solo() -> bool:
    """True only inside the gate before one of her solo calls (switch on)."""
    return getattr(_tl, "ctx", None) is not None


# ---- hooks in dream._thermal_night ----
def claim(from_c, source) -> bool:
    """Called at the start of a heat rest (switch on). True: this thread owns the rest and runs it.
    False: another of her threads already has a rest open; this waited with it and must not open a second."""
    me = threading.get_ident()
    with _owner_lock:
        cur = _owner["thread"]
        if cur is None or cur == me or not _alive(cur):
            if cur != me:
                _owner["depth"] = 0
            _owner["thread"] = me
            _owner["depth"] += 1
            owned = True
        else:
            owned = False
    ctx = getattr(_tl, "ctx", None)
    if owned:
        if ctx is not None:
            ctx["rest"] = {"t0": time.monotonic(), "from_c": float(from_c), "source": source,
                           "human0": _human_time(), "ended": False}
            _log().warning(f"[REST] solo turn resting at {float(from_c):.1f}°C via {source} (before {ctx['what']}); "
                           f"the turn waits here and carries on from the same round when the rest ends")
        return True
    _join(ctx, from_c, source)
    return False


def _join(ctx, from_c, source):
    who = f"solo turn ({ctx['what']})" if ctx is not None else threading.current_thread().name
    t0 = time.monotonic()
    human0 = _human_time()
    _log().info(f"[REST] {who} reached {float(from_c):.1f}°C via {source} while a heat rest is already open on "
                f"another thread; it waits with that rest instead of opening a second one")
    why = "the rest ended"
    while _owner["thread"] is not None and _owner["thread"] != threading.get_ident() and _alive(_owner["thread"]):
        if _shutting_down():
            why = "shutdown"
            break
        if ctx is not None and (_person_waiting() or _human_time() > human0):
            why = "spoken to"
            break
        time.sleep(_poll_s())
    if ctx is not None:
        ctx["rest"] = {"t0": t0, "from_c": float(from_c), "source": source, "ended": True,
                       "seconds": time.monotonic() - t0, "now_c": float(from_c), "why": f"joined; {why}"}
        try:   # the reading at the end of the shared rest, for the resume line
            import thermal as _th  # noqa: PLC0415
            _r = _th.read_core_temp()
            if _r:
                ctx["rest"]["now_c"] = float(_r[0])
        except Exception:  # noqa: BLE001
            pass
    else:
        _log().info(f"[REST] {who} carries on after {time.monotonic() - t0:.0f}s ({why})")


def nap(tick_s):
    """One tick of a rest. None: not a solo-turn rest owned here (the caller sleeps its tick, as before).
    'person': someone spoke or is waiting for the lock. 'slept': the tick passed (or a shutdown began)."""
    try:
        if not on():
            return None
        ctx = getattr(_tl, "ctx", None)
        r = ctx and ctx.get("rest")
        if not r or r.get("ended") or _owner["thread"] != threading.get_ident():
            return None
        until = time.monotonic() + float(tick_s)
        step = _poll_s()
        while True:
            if _person_waiting() or _human_time() > float(r.get("human0") or 0.0):
                return "person"
            if _shutting_down():
                return "slept"
            left = until - time.monotonic()
            if left <= 0:
                return "slept"
            time.sleep(min(step, left))
    except Exception:  # noqa: BLE001 -- never break a rest; the caller's own tick takes over
        return None


def release(now_c, why) -> None:
    """Called in the rest's finally. No-op unless this thread owns the open rest. Never raises."""
    try:
        me = threading.get_ident()
        with _owner_lock:
            if _owner["thread"] != me:
                return
            _owner["depth"] -= 1
            if _owner["depth"] <= 0:
                _owner["thread"] = None
                _owner["depth"] = 0
        ctx = getattr(_tl, "ctx", None)
        r = ctx and ctx.get("rest")
        if r and not r.get("ended"):
            r.update(ended=True, seconds=time.monotonic() - r["t0"], now_c=float(now_c), why=str(why))
    except Exception:  # noqa: BLE001
        pass
