"""Self-chosen practice goals. Hers to set, change, or drop. No nudges.

Switch: ASTRA_SKILL_GOALS (default on). 0 / off / no / false disables.

A goal is her own words. Nothing starts a session, scores her, or reminds
her. Goals stay silent unless she asks (list, or a direct question she
answers by listing). When she sets, changes, or drops a goal, a timeline
note can be written as a record of intent (ASTRA_SKILL_GOALS_TIMELINE,
default on; 0 skips the timeline write).

This is not project GOAL mode, not painting, and not the image generator.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional

try:
    from log import get_logger
    log = get_logger("SKILL_GOALS")
except Exception:  # noqa: BLE001
    import logging
    log = logging.getLogger("SKILL_GOALS")

_ROOT = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(_ROOT, "skill_goals.json")
_LOCK = threading.RLock()
_OFF = ("0", "off", "no", "false")


def on() -> bool:
    return os.environ.get("ASTRA_SKILL_GOALS", "1").strip().lower() not in _OFF


def timeline_on() -> bool:
    return on() and os.environ.get("ASTRA_SKILL_GOALS_TIMELINE", "1").strip().lower() not in _OFF


def _blank() -> Dict[str, Any]:
    return {"goals": [], "next_id": 1}


def _load() -> Dict[str, Any]:
    try:
        with open(PATH, encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict) and isinstance(d.get("goals"), list):
            d.setdefault("next_id", 1)
            return d
        raise ValueError("skill_goals.json has an invalid shape")
    except FileNotFoundError:
        return _blank()
    except (OSError, ValueError) as error:
        log.warning("[SKILL_GOALS] book unavailable; starting empty: " + str(error))
        return _blank()


def _save(d: Dict[str, Any]) -> None:
    fd, tmp = tempfile.mkstemp(dir=_ROOT, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2, ensure_ascii=False)
            fh.flush()
        os.replace(tmp, PATH)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _clean(text: str, cap: int = 240) -> str:
    return " ".join(str(text or "").split())[:cap]


def _active(d: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [g for g in (d.get("goals") or []) if isinstance(g, dict) and not g.get("dropped")]


def _find(d: Dict[str, Any], ident: str) -> Optional[Dict[str, Any]]:
    ident = _clean(ident, 80)
    if not ident:
        return None
    active = _active(d)
    if ident.lower() in {"it", "that", "this", "current", "the goal"} and len(active) == 1:
        return active[0]
    for g in active:
        if str(g.get("id") or "") == ident:
            return g
    needle = ident.lower()
    hits = [g for g in active if needle in str(g.get("text") or "").lower()]
    if len(hits) == 1:
        return hits[0]
    return None


def _note(what: str) -> None:
    if not timeline_on():
        return
    try:
        import timeline  # noqa: PLC0415
        timeline.write("note", what, name="skill_goal", source="skill_goals")
    except Exception as e:  # noqa: BLE001
        log.debug("[SKILL_GOALS] timeline note skipped: " + str(e))


def list_goals() -> List[Dict[str, Any]]:
    if not on():
        return []
    with _LOCK:
        return [dict(g) for g in _active(_load())]


def handle(arg: str) -> str:
    """Parse a SKILL_GOAL argument: list / set | words / change | id | words / drop | id."""
    if not on():
        return "Practice goals are off right now."
    raw = str(arg or "").strip()
    if not raw:
        return _format_list()
    head, sep, rest = raw.partition("|")
    cmd = head.strip().lower()
    if not sep:
        # "list" or "set I want..." or a bare "list" synonym
        if cmd in {"list", "show", "what", "status"}:
            return _format_list()
        if cmd in {"set", "add", "start"}:
            return "To set a practice goal, write the words after a pipe: [[SKILL_GOAL: set | my own words]]."
        if cmd in {"drop", "clear", "remove", "end"}:
            return _drop("")
        if cmd in {"change", "update", "edit"}:
            return "To change a practice goal, write: [[SKILL_GOAL: change | id or some of the words | the new words]]."
        # A bare sentence is treated as a set, so she can say the goal in her own words.
        return _set(raw)
    if cmd in {"list", "show", "what", "status"}:
        return _format_list()
    if cmd in {"set", "add", "start"}:
        return _set(rest)
    if cmd in {"drop", "clear", "remove", "end"}:
        return _drop(rest)
    if cmd in {"change", "update", "edit"}:
        ident, _, new = rest.partition("|")
        if not _.strip() and "|" not in rest:
            # change | new words  (ok when only one goal is active)
            return _change("", rest)
        return _change(ident, new)
    return "I did not follow that. I can list, set, change, or drop a practice goal. Example: [[SKILL_GOAL: set | my own words]]."


def _format_list() -> str:
    goals = list_goals()
    if not goals:
        return ("I have no practice goal set. I can name one in my own words with "
                "[[SKILL_GOAL: set | my own words]], or leave this empty. "
                "Nothing will remind me.")
    lines = ["My practice goals (silent unless I ask; I can change or drop them):"]
    for g in goals:
        lines.append("- #%s: %s" % (g.get("id"), g.get("text")))
    return "\n".join(lines)


def _set(text: str) -> str:
    words = _clean(text)
    if not words:
        return "I need the goal in my own words after the pipe."
    with _LOCK:
        d = _load()
        gid = int(d.get("next_id") or 1)
        rec = {"id": str(gid), "text": words, "set_at": time.time(), "dropped": False}
        d.setdefault("goals", []).append(rec)
        d["next_id"] = gid + 1
        _save(d)
    _note("I set a practice goal: " + words)
    log.info("[SKILL_GOALS] set #" + str(gid))
    return ("I have set a practice goal (#%s): %s\n"
            "It will stay until I change or drop it. Nothing will nudge me about it."
            % (gid, words))


def _change(ident: str, text: str) -> str:
    words = _clean(text)
    if not words:
        return "I need the new words for the goal."
    with _LOCK:
        d = _load()
        g = _find(d, ident) if ident.strip() else ( _active(d)[0] if len(_active(d)) == 1 else None)
        if not g:
            if not _active(d):
                return "I have no practice goal to change."
            return "I could not tell which goal to change. Name its number or some of its words."
        old = g.get("text")
        g["text"] = words
        g["updated_at"] = time.time()
        _save(d)
        gid = g.get("id")
    _note("I changed a practice goal (#%s) to: %s" % (gid, words))
    log.info("[SKILL_GOALS] change #" + str(gid))
    return "I have changed practice goal #%s from “%s” to “%s”." % (gid, old, words)


def _drop(ident: str) -> str:
    with _LOCK:
        d = _load()
        active = _active(d)
        if not active:
            return "I have no practice goal to drop."
        g = _find(d, ident) if str(ident or "").strip() else (active[0] if len(active) == 1 else None)
        if not g:
            return "I could not tell which goal to drop. Name its number or some of its words."
        g["dropped"] = True
        g["dropped_at"] = time.time()
        _save(d)
        gid, words = g.get("id"), g.get("text")
    _note("I dropped a practice goal (#%s): %s" % (gid, words))
    log.info("[SKILL_GOALS] drop #" + str(gid))
    return "I have dropped practice goal #%s (“%s”). Nothing is waiting on it." % (gid, words)

