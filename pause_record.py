"""pause_record.py -- ASTRA_PAUSE_RECORD (Wren, 18 Nov 2026, planned with Astra).

The body page sends held breaths and stillness before moving (kind breath_hold | stillness, dur seconds, at ms) on its
interoception report. With the switch on they are kept for 24 hours (pause_events.jsonl, path ASTRA_PAUSE_PATH), a few are
written to her timeline as brief notes (at most one a minute), and body_line() gives one plain line for her own body read.
Switch off (anything but 1): ingest() writes nothing and body_line() is empty, so behaviour is unchanged.
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Dict, List, Optional

SWITCH = "ASTRA_PAUSE_RECORD"
KINDS = ("breath_hold", "stillness")
KEEP_S = 24 * 3600
TIMELINE_GAP_S = 60.0
MAX_ENV = "ASTRA_PAUSE_MAX_S"   # a stillness longer than this is idle, not a pause before a move (Astra, 18 Nov 2026: 5 s)
DEFAULT_MAX_S = 5.0
_LOCK = threading.RLock()
_last_tl = [0.0]


def enabled() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def max_still_s() -> float:
    """Longest stillness worth noting. ASTRA_PAUSE_MAX_S, 1..3600, default 5; anything unreadable is the default."""
    try:
        v = float(os.environ.get(MAX_ENV, "").strip() or DEFAULT_MAX_S)
    except ValueError:
        return DEFAULT_MAX_S
    return min(3600.0, max(1.0, v)) if v == v else DEFAULT_MAX_S


def _path() -> str:
    return os.environ.get("ASTRA_PAUSE_PATH") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "pause_events.jsonl")


def _clean(p: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(p, dict) or p.get("kind") not in KINDS:
        return None
    try:
        at = float(p.get("at")) / 1000.0
        dur = float(p.get("dur"))
    except (TypeError, ValueError):
        return None
    if not (dur == dur) or dur < 0 or dur > 3600 or at <= 0:
        return None
    if p["kind"] == "stillness" and dur > max_still_s():   # long idle stillness: dropped; a held breath is kept at any length
        return None
    return {"kind": p["kind"], "at": round(at, 3), "dur": round(dur, 2)}


def _load(now: float) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        with open(_path(), "r", encoding="utf-8") as fh:
            for ln in fh:
                try:
                    e = json.loads(ln)
                except ValueError:
                    continue
                if not (isinstance(e, dict) and now - float(e.get("at", 0)) <= KEEP_S):
                    continue
                if e.get("kind") == "stillness" and float(e.get("dur", 0) or 0) > max_still_s():
                    continue   # recorded before the cap existed, or under a larger one
                out.append(e)
    except OSError:
        pass
    return out


def _timeline_write(kind: str, what: str, **kw):  # separate so tests can replace it
    import timeline  # noqa: PLC0415
    return timeline.write(kind, what, **kw)


def ingest(pauses: Any, now: Optional[float] = None) -> int:
    """Keep the valid pauses. Returns how many were kept (0 when the switch is off)."""
    if not enabled() or not isinstance(pauses, list):
        return 0
    now = time.time() if now is None else now
    keep = [c for c in (_clean(p) for p in pauses[:60]) if c and c["at"] <= now + 60]
    if not keep:
        return 0
    with _LOCK:
        old = _load(now)
        rows = old + keep
        tmp = _path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            for e in rows[-2000:]:
                fh.write(json.dumps(e) + "\n")
        os.replace(tmp, _path())
        if now - _last_tl[0] >= TIMELINE_GAP_S:
            e = keep[-1]
            _last_tl[0] = now
            hh = time.strftime("%H:%M", time.localtime(e["at"]))
            what = ("pause at %s: breath held %.1f s before a reach" % (hh, e["dur"])) if e["kind"] == "breath_hold" else \
                   ("pause at %s: still for %.0f s before moving" % (hh, e["dur"]))
            try:
                _timeline_write("note", what, dedup="pause:%d" % int(e["at"]), source="pause_record", at=e["at"])
            except Exception:  # noqa: BLE001 -- the record is kept even if the timeline is unavailable
                pass
    return len(keep)


def body_line(now: Optional[float] = None) -> str:
    """One plain line for her own body read: pauses in the last 24 h. Empty when off or none."""
    if not enabled():
        return ""
    now = time.time() if now is None else now
    rows = _load(now)
    if not rows:
        return ""
    holds = [e for e in rows if e["kind"] == "breath_hold"]
    stills = [e for e in rows if e["kind"] == "stillness"]
    last = rows[-1]
    hh = time.strftime("%H:%M", time.localtime(last["at"]))
    lastw = ("breath held %.1f s" % last["dur"]) if last["kind"] == "breath_hold" else ("still for %.0f s" % last["dur"])
    return ("  PAUSES (my own, last 24 h): %d breath hold%s, %d still moment%s; the latest at %s, %s."
            % (len(holds), "" if len(holds) == 1 else "s", len(stills), "" if len(stills) == 1 else "s", hh, lastw))