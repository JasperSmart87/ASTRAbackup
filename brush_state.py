"""What the brush is doing, for my present moment.

astra_tools/brush.py runs as a subprocess, so nothing it does would otherwise
reach the prompt: I would put down a stroke, and by the next cycle have no idea
a canvas was open. This reads the canvas state and returns one short block for
the synthesis prompt, so while I am painting I always know it is there, how far
in I am, and how to carry on or finish.

Read-only and best-effort: no canvas, unreadable state, or a closed canvas all
return "" and nothing appears in the prompt.
"""
from __future__ import annotations

import io
import json
import os
import time
from typing import Optional

_ROOT = os.path.dirname(os.path.abspath(__file__))
_STATE = os.path.join(_ROOT, "astra_workspace", "brush", "canvas.json")
_PNG = os.path.join(_ROOT, "astra_workspace", "brush", "canvas.png")
# Whether a sitting is actually at the canvas right now. A sitting is a daemon
# thread; when the process ends, canvas.json stays open and nothing says the
# hand is gone. Written by the app when a sitting starts and removed when it
# ends, and stale by definition after a restart -- which is the point: it
# holds the pid, so a marker from a dead run reads as nobody there.
_SITTING = os.path.join(_ROOT, "astra_workspace", "brush", "sitting.json")



_OFFER = os.path.join(_ROOT, "astra_workspace", "brush", "easel_offered.json")


def offer() -> None:
    """Make the easel available. Says nothing about what to paint."""
    os.makedirs(os.path.dirname(_OFFER), exist_ok=True)
    tmp = _OFFER + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"offered": True, "ts": time.time()}, fh)
    os.replace(tmp, _OFFER)


def withdraw() -> None:
    """Put the easel away. An open canvas is untouched -- hers to finish."""
    try:
        os.remove(_OFFER)
    except OSError:
        pass


def is_offered() -> bool:
    try:
        with io.open(_OFFER, encoding="utf-8") as fh:
            return bool(json.load(fh).get("offered"))
    except Exception:
        return False

def sitting_begin() -> None:
    """A sitting has the canvas. Called when the loop takes the lock."""
    try:
        os.makedirs(os.path.dirname(_SITTING), exist_ok=True)
        tmp = _SITTING + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"pid": os.getpid(), "ts": time.time()}, fh)
        os.replace(tmp, _SITTING)
    except Exception:  # noqa: BLE001
        pass


def sitting_end() -> None:
    """The sitting is over, whatever became of the canvas."""
    try:
        os.remove(_SITTING)
    except OSError:
        pass


def sitting_live() -> bool:
    """Is a sitting at the canvas in THIS run. A marker left by a process
    that is gone is not a hand on the brush."""
    try:
        with io.open(_SITTING, encoding="utf-8") as fh:
            return int(json.load(fh).get("pid") or -1) == os.getpid()
    except Exception:  # noqa: BLE001
        return False


def canvas() -> Optional[dict]:
    """The open canvas, or None."""
    try:
        with io.open(_STATE, encoding="utf-8") as fh:
            st = json.load(fh)
    except Exception:
        return None
    return st if isinstance(st, dict) and st.get("open") else None


def is_open() -> bool:
    return canvas() is not None


def png_path() -> Optional[str]:
    return _PNG if os.path.isfile(_PNG) else None


def block() -> str:
    """One block for the present moment. Empty when there is nothing to say."""
    st = canvas()
    if not st:
        if is_offered():
            # The easel is available. What goes on it, and whether
            # anything does, is not this block's business.
            return (
                "THE EASEL IS OPEN TO ME." + chr(10)
                + "  I can paint if I want to. Nobody has asked me for"
                + " anything in particular." + chr(10)
                + "    EXECUTE_TOOL: brush.py | open [width] [height] [title]"
                + chr(10)
            )
        return ""
    n = len(st.get("strokes") or [])
    mins = ""
    try:
        secs = time.time() - float(st.get("opened_ts") or 0)
        if secs > 90:
            mins = ", open {:.0f} min".format(secs / 60.0)
    except Exception:
        mins = ""
    last = ""
    if n:
        s = st["strokes"][-1]
        last = "  last stroke: {} {}\n".format(s.get("shape", "?"), s.get("colour", ""))
    if not sitting_live():
        # The canvas is open and nobody is painting it. Measured 2026-09-04:
        # she shut down at 23:51 with a canvas open, woke at 13:51, and read
        # "I AM PAINTING RIGHT NOW, open 843 min" over a canvas no thread had
        # touched since the night before. Same argument as _table.abandon.
        return (
            "A CANVAS OF MINE IS OPEN AND NOBODY IS PAINTING IT.\n"
            "  canvas: {}x{}, titled {!r}, {} stroke(s) down{}\n"
            "{}"
            "  No sitting is at it. It is mine to carry on with or to let go:\n"
            "    EXECUTE_TOOL: brush.py | look\n"
            "    EXECUTE_TOOL: brush.py | save     (keep it as it stands)\n"
            "    EXECUTE_TOOL: brush.py | abandon  (close it without saving)\n"
        ).format(st.get("width"), st.get("height"), st.get("title"), n, mins, last)
    return (
        "I AM PAINTING RIGHT NOW.\n"
        "  canvas: {}x{}, titled {!r}, {} stroke(s) down{}\n"
        "{}"
        "  I look before I decide, so the next stroke answers what is\n"
        "  actually there rather than what I remember putting down:\n"
        "    EXECUTE_TOOL: brush.py | look\n"
        "  `look` lists the stroke commands and their arguments.\n"
        "  When the picture is finished:\n"
        "    EXECUTE_TOOL: brush.py | save\n"
        "  (or `undo` the last one, or `abandon` to close without saving)\n"
    ).format(st.get("width"), st.get("height"), st.get("title"), n, mins, last)
