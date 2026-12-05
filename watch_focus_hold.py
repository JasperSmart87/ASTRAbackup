"""watch_focus_hold.py -- watch_music_pkg (Wren for Jasper, 4 Nov 2026). ASTRA_WATCH_FOCUS (only "1"; unset or 0 = never used).

While Watch is on, the page's mirror cadence (every 20 s while her gaze rests on the glass) is not sent to her
vision: /vessel/mirror answers held ("watching without describing"), so the watch looks keep the vision engine.
A look SHE chose is still described: one of her own body commands (source astra_choice or checkin_yield) aimed at
the mirror in the last CHOSE_MIRROR_S, or one of her own head/look/pad moves in the last OWN_LOOK_S.
Nothing here blocks, delays or relabels her own moves, chat turns, or stopping Watch; it only reads them.
State is in memory only.
"""
from __future__ import annotations

import os
import threading
import time

SWITCH = "ASTRA_WATCH_FOCUS"
HER_SOURCES = frozenset({"astra_choice", "checkin_yield"})
CHOSE_MIRROR_S = 120.0
OWN_LOOK_S = 30.0
LOG_EVERY_S = 60.0

_LOCK = threading.Lock()
_LAST = {"mirror": -1e18, "look": -1e18, "logged": -1e18}


def on() -> bool:
    return os.environ.get(SWITCH, "0") == "1"


def note_intent(rec, now=None) -> None:
    """Called for every vessel intent as it is queued (read only)."""
    if not isinstance(rec, dict) or str(rec.get("source") or "") not in HER_SOURCES:
        return
    now = time.time() if now is None else now
    aims = {str(rec.get(k) or "").lower() for k in ("target", "id", "look", "at", "what")}
    op = str(rec.get("op") or "").lower()
    with _LOCK:
        if "mirror" in aims:
            _LAST["mirror"] = now
        if any(w in op for w in ("look", "head", "pad", "gaze", "attend")):
            _LAST["look"] = now


def her_look(now=None) -> bool:
    now = time.time() if now is None else now
    with _LOCK:
        return now - _LAST["mirror"] <= CHOSE_MIRROR_S or now - _LAST["look"] <= OWN_LOOK_S


def mirror_held(watching: bool, now=None) -> bool:
    """True: do not describe this mirror picture (Watch on, not a look she chose)."""
    if not on() or not watching:
        return False
    now = time.time() if now is None else now
    if her_look(now):
        return False
    with _LOCK:
        say = now - _LAST["logged"] >= LOG_EVERY_S
        if say:
            _LAST["logged"] = now
    if say:
        from log import get_logger  # noqa: PLC0415
        get_logger("APP").info("[WATCH] mirror held: watching without describing (not a look she chose)")
    return True


def _reset_for_tests():
    with _LOCK:
        _LAST.update({"mirror": -1e18, "look": -1e18, "logged": -1e18})
