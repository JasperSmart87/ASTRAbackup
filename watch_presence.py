"""Who was actually there during a watch sitting (ASTRA_WATCH_PRESENT, default 1).

Read-only. Sources, all existing: the camera trail (face_presence._history),
the arrival/leave ledger (presence_ledger.jsonl), the voices heard in the
sitting, and the people in a live call (voice_lean.call_names). Names are kept
only if my people book calls them a person (not an agent, a part of me or a
place). Nothing here writes a file; backfill() only returns what it worked out.
ASTRA_WATCH_PRESENT=0: callers skip it and records stay exactly as before.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

from log import get_logger

log = get_logger(__name__)
_ROOT = os.path.dirname(os.path.abspath(__file__))
_NOT_PEOPLE = ("agent", "system", "self")


def enabled() -> bool:
    return os.environ.get("ASTRA_WATCH_PRESENT", "1") != "0"


def _is_person(name: str) -> bool:
    n = str(name or "").strip()
    if not n or "unfamiliar" in n.lower() or n.lower() in ("viewer", "someone", "unknown"):
        return False
    try:
        import people  # noqa: PLC0415
        primary = people.resolve(n) or n
        return people.kind_of(primary) not in _NOT_PEOPLE
    except Exception as e:  # noqa: BLE001
        log.debug("[WATCHPRESENT] kind check failed for a name: " + str(e)[:120])
        return True


def _canon(name: str) -> str:
    try:
        import people  # noqa: PLC0415
        return people.resolve(name) or name
    except Exception as e:  # noqa: BLE001
        log.debug("[WATCHPRESENT] resolve failed: " + str(e)[:120])
        return name


def merge(*groups: Iterable[str]) -> List[str]:
    out: List[str] = []
    seen = set()
    for g in groups:
        for n in g or []:
            n = str(n or "").strip()
            if not _is_person(n):
                continue
            c = _canon(n)
            if c.lower() not in seen:
                seen.add(c.lower())
                out.append(c)
    return out


def camera_names(start: float, end: float) -> List[str]:
    try:
        import face_presence  # noqa: PLC0415
        trail = list(face_presence._history)
    except Exception as e:  # noqa: BLE001
        log.debug("[WATCHPRESENT] camera trail unavailable: " + str(e)[:120])
        return []
    return merge(*[names for at, names in trail if start - 5 <= float(at) <= end + 5])


def call_names() -> List[str]:
    try:
        import voice_lean  # noqa: PLC0415
        return merge(voice_lean.call_names(voice_lean.current()))
    except Exception as e:  # noqa: BLE001
        log.debug("[WATCHPRESENT] call names unavailable: " + str(e)[:120])
        return []


def _ledger_stays(path: str) -> List[Tuple[float, float, List[str]]]:
    """(from, to, names) for each arrival in the ledger, closed by the next leave."""
    stays: List[Tuple[float, float, List[str]]] = []
    if not os.path.exists(path):
        return stays
    open_at: Optional[float] = None
    open_names: List[str] = []
    with open(path, encoding="utf-8") as f:
        for raw in f:
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            edge, at = row.get("edge"), float(row.get("at") or 0)
            if edge == "arrived":
                if open_at is not None:
                    stays.append((open_at, at, open_names))
                open_at, open_names = at, list(row.get("names") or [])
            elif edge == "left" and open_at is not None:
                stays.append((open_at, at, open_names))
                open_at, open_names = None, []
    if open_at is not None:
        stays.append((open_at, time.time(), open_names))
    return stays


def ledger_names(start: float, end: float, root: str = _ROOT, stays=None) -> List[str]:
    stays = _ledger_stays(os.path.join(root, "presence_ledger.jsonl")) if stays is None else stays
    return merge(*[names for a, b, names in stays if a <= end and b >= start])


def heard_names(event: Dict[str, Any]) -> List[str]:
    return merge([h.get("voice") for h in (event.get("heard") or []) if isinstance(h, dict)])


def who_was_there(event: Dict[str, Any], root: str = _ROOT, live: bool = True, stays=None) -> List[str]:
    start = float(event.get("started") or 0)
    end = float(event.get("ended") or time.time())
    groups = [event.get("present") or [], [event.get("who")], heard_names(event),
              ledger_names(start, end, root, stays)]
    if live:
        groups += [camera_names(start, end), call_names()]
    return merge(*groups)


def backfill(events: Iterable[Dict[str, Any]], root: str = _ROOT) -> Dict[str, List[str]]:
    """Read-only: {event id: names} for old records, from the ledger and heard voices.
    Returns the answer; never writes any record."""
    stays = _ledger_stays(os.path.join(root, "presence_ledger.jsonl"))
    return {str(ev.get("id") or ev.get("started")): who_was_there(ev, root, live=False, stays=stays)
            for ev in events if isinstance(ev, dict)}
