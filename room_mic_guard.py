"""room_mic_guard.py -- ASTRA_ROOM_MIC_GUARD (Wren, 21 Oct 2026; Jasper approved 11:00 BST).

app.py:audio_process_loop drains the room-voice buffer forever on one daemon thread. Nothing caught an
exception in a turn (brain.think, append_chat, _deliver_reply, mouth.speak), so one error ended the thread
and the room mic stayed deaf until the next restart, with only a stderr traceback to show for it.

On: run_guarded() re-enters the loop after an exception. Each failure logs its full traceback, then waits a
short back-off (1 s, doubling to a 30 s cap; back to 1 s once the loop has run a minute without failing).
KeyboardInterrupt and SystemExit always pass through, and once the app is shutting down the loop is not
re-entered. The line being handled when it failed is not retried (it was already taken from the buffer).
Off (default): app.py runs the old loop directly, exactly as before.
"""
from __future__ import annotations

import os
import time
import traceback

FIRST_S = 1.0
CAP_S = 30.0
CALM_S = 60.0


def on() -> bool:
    return os.environ.get("ASTRA_ROOM_MIC_GUARD", "0").strip().lower() in ("1", "on", "true", "yes")


def run_guarded(loop, *, log, shutting_down=lambda: False, sleep=time.sleep, clock=time.monotonic,
                max_restarts=None):
    """Call loop() until it returns; after an exception log it, back off, and call it again.

    max_restarts is for tests only (None = no limit)."""
    delay = FIRST_S
    restarts = 0
    while True:
        started = clock()
        try:
            return loop()
        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception as error:  # noqa: BLE001 -- logged in full below; the thread must outlive one bad turn
            if clock() - started >= CALM_S:
                delay = FIRST_S
            if shutting_down():
                log.warning(f"[ROOM_MIC] voice loop stopped by {type(error).__name__} during shutdown; not restarted")
                return None
            log.error(f"[ROOM_MIC] voice loop raised {type(error).__name__}: {str(error)[:200]}; the line in hand "
                      f"is dropped, listening again in {delay:.0f}s (ASTRA_ROOM_MIC_GUARD)\n{traceback.format_exc()}")
            restarts += 1
            if max_restarts is not None and restarts > max_restarts:
                return None
            sleep(delay)
            delay = min(CAP_S, delay * 2.0)
            if shutting_down():
                return None
