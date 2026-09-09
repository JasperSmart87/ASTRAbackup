"""What the game table is doing, for her present moment.

The same shape as brush_state: read-only, best-effort, one short block. The
offer says the table is there and names the games. It never says which to
play, or that she should.
"""
from __future__ import annotations

import io
import json
import os
import time
from typing import Optional

_ROOT = os.path.dirname(os.path.abspath(__file__))
_OFFER = os.path.join(_ROOT, "astra_workspace", "games", "table_offered.json")


def offer() -> None:
    """Make the table available. Says nothing about what to play."""
    os.makedirs(os.path.dirname(_OFFER), exist_ok=True)
    tmp = _OFFER + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"offered": True, "ts": time.time()}, fh)
    os.replace(tmp, _OFFER)


def withdraw() -> None:
    try:
        os.remove(_OFFER)
    except OSError:
        pass


def is_offered() -> bool:
    try:
        with io.open(_OFFER, encoding="utf-8") as fh:
            return bool(json.load(fh).get("offered"))
    except Exception:  # noqa: BLE001
        return False


def table() -> Optional[dict]:
    """The open, unfinished game, or None."""
    try:
        from astra_tools.games import _table  # noqa: PLC0415
        st = _table.load()
    except Exception:  # noqa: BLE001
        return None
    return st if st and st.get("outcome") is None else None


def games() -> tuple:
    try:
        from astra_tools.games import _table  # noqa: PLC0415
        return tuple(_table.GAMES)
    except Exception:  # noqa: BLE001
        return ("mastermind", "sokoban", "wordle")


def block() -> str:
    """One block for the present moment. Empty when there is nothing to say."""
    st = table()
    if not st:
        if is_offered():
            return ("THE GAME TABLE IS OPEN TO ME.\n"
                    "  I can play if I want to: " + ", ".join(games()) + ". Nobody has "
                    "asked me for anything in particular.\n")
        return ""
    n = len(st.get("moves") or [])
    if st.get('paused'):
        return (f"MY SAVED {str(st.get('game', '')).upper()} GAME IS PAUSED.\n"
                f"  {n} move(s) are saved. I can inspect and continue the same board.\n")
    return (f"I AM PLAYING {str(st.get('game', '')).upper()} RIGHT NOW.\n"
            f"  {n} move(s) so far. I look before I move; the table lists the "
            "moves I may make.\n")
