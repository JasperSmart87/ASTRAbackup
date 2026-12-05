"""ASTRA_REST_RESTS (staged 25 Oct 2026, Wren; 0 or unset = exactly as before).

Live 25 Oct 2026: a heat rest opened at 11:15:14 (87.3 C, resting to 80 C) and was still open at 12:02 at
86-88.5 C. The rest only held the dream thread (ASTRA_COOL_CYCLES gates dream-thread background calls). The
painting she chose at 11:14:21 ran on in its own thread, one model call with the canvas image every ~25 s
(91 calls, 11:15-12:02), and kept the machine at the bar the rest was waiting to get under.

With the switch on, my own unattended model turns (paint rounds, game moves, the limit and lesson questions,
the after-activity question, solo turns) wait here, before the call and outside the cognitive lock, while a
thermal night is open. When the night ends they carry on from exactly where they were: same sitting, same
round, same canvas. Nothing is cancelled, dropped or re-labelled. Chat with a person is never held here; a
person speaking still ends the night the usual way (dream._thermal_night, "spoken to"), which releases this.
"""
import os
import sys
import time

try:
    from logging_setup import get_logger  # noqa: PLC0415
    log = get_logger("THERMAL")
except Exception:  # noqa: BLE001
    import logging
    log = logging.getLogger("THERMAL")

SWITCH = "ASTRA_REST_RESTS"


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


PAINT_SWITCH = "ASTRA_PAINT_OPEN_CANVAS"


def paint_on() -> bool:
    """ASTRA_PAINT_OPEN_CANVAS (26 Oct 2026; 0 = as before): a paint round waits out a heat rest even when another
    night (bed, exhaustion) owns the resting flag. Live 26 Oct 2026: from 15:41:21 GMT (a bed night opened) the
    paint rounds ran on through every heat rest -- 164 paint calls inside 34 rests up to 20:18 -- where before
    15:41 they had waited through 49 of 50."""
    return os.environ.get(PAINT_SWITCH, "0").strip() == "1"


def _night(heat=False):
    """The open thermal night, or None. Exhaustion nights are not held here (they have their own exits).

    heat=True (ASTRA_PAINT_OPEN_CANVAS, paint rounds): also a heat rest that is running while another night owns
    the resting flag (thermal.heat_rest())."""
    try:
        import thermal  # noqa: PLC0415
        r = thermal.resting()
    except Exception:  # noqa: BLE001
        return None
    if r and str(r.get("reason") or "thermal") == "thermal":
        return r
    if heat:
        try:
            return thermal.heat_rest()
        except Exception:  # noqa: BLE001
            return None
    return None


def _say():
    """Where a paint round's wait is said: Astra's own log (this module's std logger never reaches astra.log)."""
    try:
        import log_bridge  # noqa: PLC0415
        return log_bridge.logger("REST")
    except Exception:  # noqa: BLE001
        return log


def _person_waiting() -> bool:
    try:
        import chat_priority as _cp  # noqa: PLC0415
        return bool(_cp.human_active())
    except Exception:  # noqa: BLE001
        return False


def wait(what, stop=None, people_first=False, sleep=time.sleep, poll_s=2.0, paint=False) -> float:
    """Before one of my own unattended model calls: wait while a thermal night is open. Returns seconds waited.

    stop()        -> True ends the wait early (shutdown, autonomy paused).
    people_first  -> also stop waiting the moment a person is waiting, so a turn that holds the cognitive
                     lock (a solo turn) yields to them through its own yield path instead of sitting on it.
    """
    heat = bool(paint) and paint_on()   # ASTRA_PAINT_OPEN_CANVAS: a paint round, held by heat itself
    if not on() and not heat:
        return 0.0
    r = _night(heat)
    if r is None:
        return 0.0
    _log = _say() if heat else log
    t0 = time.monotonic()
    _log.info(f"[REST] {what} waits: I am in a heat rest ({r.get('fromC')}C, resting to {r.get('untilC')}C). "
             f"It carries on from here when the rest ends; nothing is dropped.")
    why = "the rest ended"
    while _night(heat) is not None:
        if getattr(sys.modules.get("app"), "_shutting_down", False):
            why = "shutdown"
            break
        if stop is not None:
            try:
                if stop():
                    why = "stopped"
                    break
            except Exception:  # noqa: BLE001
                pass
        if people_first and _person_waiting():
            why = "a person is waiting"
            break
        sleep(poll_s)
    waited = time.monotonic() - t0
    _log.info(f"[REST] {what} carries on after {waited:.0f}s ({why}).")
    try:
        __import__('latency_spans').rest(waited, 'rest_hold')   # latency2_pkg ASTRA_TIMING_SPANS: no-op when off
    except Exception:  # noqa: BLE001
        pass
    return waited


def plateau_may_end(now_c) -> bool:
    """ASTRA_REST_RESTS: a hot plateau (no 0.4 C gain in 5 min) or the 2 h backstop may end the night, as
    config.py describes, but only below thermal_sleep_c, so carrying on cannot re-open a night at once.
    With the hold above, a plateau is measured with all of my own work paused."""
    if not on():
        return False
    try:
        from config import CONFIG  # noqa: PLC0415
        bar = float(getattr(CONFIG.dream, "thermal_sleep_c", 87.0) or 87.0)
    except Exception:  # noqa: BLE001
        bar = 87.0
    try:
        return float(now_c) < bar
    except (TypeError, ValueError):
        return False
