"""beat_backoff.py -- round 11 (Wren, 31 Oct 2026; Jasper t999u "Yes, also why is access denied?").

ASTRA_BEAT_REPLACE_BACKOFF (ON only when exactly "1"; unset or anything else = the old beat() runs, unchanged).

What was seen: discord_bridge.log, "could not write my heartbeat: [WinError 5] Access is denied:
'...bridge.json.tmp' -> '...bridge.json'", 1-10 times a day since 7 Oct (31 Oct: 01:56:55, 04:05:22, 04:50:27 GMT).
Why: Windows refuses os.replace onto a file while any other handle has it open without FILE_SHARE_DELETE, and every
Python open() is like that. Her app reads bridge.json every few seconds (dashboard status, abilities, daily_tools via
discord_state.bridge_beat; the voice room check in discord_voice_choice). Reproduced on this PC 31 Oct 10:39 GMT: a
plain reader open -> PermissionError 5; a reader opened WITH FILE_SHARE_DELETE -> still PermissionError 5, so changing
the readers does not help on this machine. ASTRA_BEAT_REPLACE_RETRY (15 Oct, 3 tries 50 ms apart) took the count from
~10 a day to 1-7; the ones left were open longer than ~150 ms.

On: the heartbeat goes through its own temp file (bridge.json.<pid>.tmp, so no two writers share one) and a refused
replace is tried again after 50, 100, 200, 400 and 800 ms (at most ~1.55 s, inside the 2 s beat and far inside
BRIDGE_BEAT_S = 10 s). Only the last refusal is logged, as before, with how long it waited. Nothing else changes.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Callable, Dict

GAPS_S = (0.05, 0.1, 0.2, 0.4, 0.8)


def on() -> bool:
    return os.environ.get('ASTRA_BEAT_REPLACE_BACKOFF', '0') == '1'


def tmp_path(p: str) -> str:
    return f"{p}.{os.getpid()}.tmp"


def write(p: str, row: Dict[str, Any], sleep: Callable[[float], Any] = time.sleep,
          replace: Callable[[str, str], Any] = None) -> int:
    """Write row to p via this process's own temp file. Returns the number of refused tries before it went in.
    Raises the last PermissionError (or any other OSError at once) for beat() to log."""
    replace = replace or os.replace
    t = tmp_path(p)
    with open(t, 'w', encoding='utf-8') as fh:
        json.dump(row, fh)
    waited = 0.0
    for n, gap in enumerate(GAPS_S):
        try:
            replace(t, p)
            return n
        except PermissionError:
            sleep(gap)
            waited += gap
    try:
        replace(t, p)
        return len(GAPS_S)
    except PermissionError as e:
        raise PermissionError(e.errno, f"{e.strerror} (still refused after {len(GAPS_S) + 1} tries over "
                              f"{waited:.2f} s)", e.filename, getattr(e, 'winerror', None), e.filename2) from None
