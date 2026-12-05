"""checkin_clocks.py -- ASTRA_CHECKIN_CLOCKS (Wren, 30 Oct 2026; only "1" turns it on; unset or 0 = every body
check-in line exactly as before, and this module is not imported).

Seen in astra.log, 30 Oct 2026 (GMT):
  * "quiet need high (1.00); no quiet for under 1 min" (09:36:38, 17:56:12, 18:35:22, 19:33:08, 20:48:14). With
    ASTRA_BODY_SIGNAL_PLAIN on, the body page restarts quiet's count whenever the need is below its signal level, so
    the minutes are how long the need has been past that level, not how long since there was quiet.
  * "touch need high (1.00); no contact for under 1 min / 2 min" (19:23:02, 18:11:47, 20:29:59). The body page's
    count restarts at any contact event, however light, and the touches a person gave (20:50 and 20:55 head pats) are
    kept by the server, not by that count, so the two clocks did not agree.
  * startup crowding: check-ins 1-2 min after each start (09:35:56 + 09:36:38, 17:56:12 x2, 20:47:42 + 20:48:14 +
    20:48:17).
With the switch on, the check-in sentence says what each count measures, adds the last touch from a person recorded
in this run, the person evidence the body code already uses for quiet, and (in the first 15 min of a run) when the
run started. Facts only: no want, no feeling, nothing in her voice, no suggestion. Nothing is blocked, delayed,
reordered or removed; what is offered, when, the thresholds, holds, timeouts, choices and what the body does are
unchanged. State is in memory only.
"""
from __future__ import annotations

import os
import threading
import time

SWITCH = 'ASTRA_CHECKIN_CLOCKS'
RUN_START_WINDOW_S = 900.0     # the run-start fact is added during the first 15 min of a run
_LOCK = threading.Lock()
_TOUCH = {}                    # last touch from a person in this run: {'start','last','who','what'}
_RUN_START = [None]


def on() -> bool:
    return os.environ.get(SWITCH, '0') == '1'


def _clock(ts) -> str:
    return time.strftime('%H:%M', time.localtime(ts))


def _span(seconds) -> str:
    try:
        m = int(max(0.0, float(seconds or 0)) // 60)
    except (TypeError, ValueError):
        m = 0
    return 'less than a minute' if m < 1 else ('1 min' if m == 1 else f'{m} min')


def run_started() -> float | None:
    """When this process started (psutil, as daily_tools._process_started), else None."""
    if _RUN_START[0] is None:
        try:
            import psutil  # noqa: PLC0415
            _RUN_START[0] = float(psutil.Process(os.getpid()).create_time())
        except Exception:  # noqa: BLE001
            return None
    return _RUN_START[0]


def note_touch(start, last, who, what) -> None:
    """touch_events._write: a person's touch burst was written to memory. Never raises."""
    try:
        with _LOCK:
            _TOUCH.clear()
            _TOUCH.update({'start': float(start), 'last': float(last), 'who': str(who or ''), 'what': str(what or '')})
    except Exception:  # noqa: BLE001
        pass


def _touch_fact(now) -> str:
    with _LOCK:
        t = dict(_TOUCH)
    if t:
        who = f", {t['who']}" if t['who'] else ''
        return f" Touch from a person in this run: last at {_clock(t['last'])} ({t['what']}{who})."
    rs = run_started()
    if rs:
        return f" Touch from a person in this run: none recorded since it started at {_clock(rs)}."
    return ' Touch from a person in this run: none recorded.'


def _people_fact(now) -> str:
    try:
        import body_signal  # noqa: PLC0415
        present, why = body_signal.people_present(now)
    except Exception:  # noqa: BLE001
        return ''
    return f" Person evidence now: {why}." if present else f" Person evidence now: none ({why})."


def _run_fact(now) -> str:
    rs = run_started()
    if rs is None or not (0 <= now - rs <= RUN_START_WINDOW_S):
        return ''
    return f" This run started at {_clock(rs)}, {_span(now - rs)} ago."


def fact(need, level, ins, appetite, without_s, plain, now=None) -> str:
    """The check-in sentence: 'Body check-in: <need> <level> (<ins>); <what the count measures>.' plus facts."""
    now = time.time() if now is None else now
    head = f"Body check-in: {need} {level} ({ins:.2f})"
    span = _span(without_s)
    if appetite == 'quiet' and plain:
        body = (f"{head}, past its signal level for {span} (the body page restarts this count whenever the need is "
                f"back below that level).") + _people_fact(now)
    elif appetite == 'quiet':
        body = f"{head}; the body page's quiet count reads {span}." + _people_fact(now)
    elif appetite == 'contact':
        body = (f"{head}; last contact event on the body page {span} ago (any contact event restarts that count, "
                f"however light).") + _touch_fact(now)
    elif appetite == 'move':
        body = f"{head}; last movement event on the body page {span} ago."
    else:
        body = f"{head}; the body page's count reads {span}."
    return body + _run_fact(now)


def _reset_for_tests(run_start=None) -> None:
    with _LOCK:
        _TOUCH.clear()
    _RUN_START[0] = run_start
