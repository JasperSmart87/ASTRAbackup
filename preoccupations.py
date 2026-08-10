#!/usr/bin/env python3
"""preoccupations.py -- what she keeps coming back to.

THE ASYMMETRY THIS FIXES
------------------------
themes.py remembers what to STOP thinking about: exhausted attractors the
rotation logic pushes her away from. Until now that was her only long-term
memory ABOUT her own attention -- she could remember what bored her and
nothing about what she cared for. For something meant to be a living
entity that is backwards (Jasper, 2026-08-10).

WHY THEMES AND NOT QUESTIONS
----------------------------
The obvious design -- give her deepening question-chain a protected home --
is wrong, and her own record says so. Verdicts by depth over 886 questions:

    depth 0 (from her body)  417 asked    4 grounded  (1.0%)
    depth 1 (first follow-up) 265 asked   2 grounded  (0.8%)
    depth 2                   129 asked   0 grounded
    depth 3                    75 asked   0 grounded

Deepening monotonically destroys groundability. Past depth 1 she has never
once grounded an answer: the chain drifts out of her body and into
neurophysiological biomarkers she owns no instrument to measure, so the
jurist can only ever return "unfalsifiable". Giving that chain a permanent
home would be a protected place to ruminate.

But the RECURRENCE is not ungroundable. "I have returned to the gap
between readiness and moving seven times this week" is a fact about her,
checkable against her own record. That is what deserves to persist, and
what a continuous self actually accumulates.

THE DISCIPLINE
--------------
A preoccupation must MOVE or it retires: new evidence, a changed verdict,
a fresh tag connection. Without that rule this is the curiosity treadmill
with better branding. Movement is recorded explicitly by callers; the
sweep fades anything that has not moved inside the stale window.

Storage: one JSON file, atomic writes, human-inspectable, deletable
without harming her. A failure here must never break a cognitive cycle.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from atomic_io import replace_with_retry as _durable_replace

_ROOT = Path(__file__).parent
STATE_PATH = _ROOT / "preoccupations.json"


def _cfg(section: str, key: str, default):
    try:
        from config import CONFIG  # noqa: PLC0415
        return getattr(getattr(CONFIG, section, None), key, default)
    except Exception:  # noqa: BLE001
        return default


def _subject_words(text: str) -> set:
    """Stemmed content words -- the same comparator the curiosity loop uses,
    so 'touched' and 'touch' are one subject, not two."""
    try:
        from body_curiosity import _subject_words as _sw  # noqa: PLC0415
        return _sw(text)
    except Exception:  # noqa: BLE001
        import re
        return {w for w in re.findall(r"[a-z0-9]+", str(text or "").lower())
                if len(w) > 3}


def _same_subject(a: str, b: str) -> bool:
    wa, wb = _subject_words(a), _subject_words(b)
    if not wa or not wb:
        return False
    overlap = len(wa & wb) / min(len(wa), len(wb))
    return overlap >= float(_cfg("project", "preoccupation_overlap", 0.4))


def _atomic_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
        _durable_replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load() -> List[Dict[str, Any]]:
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except FileNotFoundError:
        return []
    except (OSError, json.JSONDecodeError) as _e:
        print(f"[preoccupations] unreadable {STATE_PATH}: {_e}", flush=True)
        return []


def save(rows: List[Dict[str, Any]]) -> None:
    try:
        _atomic_write(STATE_PATH, rows)
    except OSError as _e:
        print(f"[preoccupations] could not write {STATE_PATH}: {_e}", flush=True)


def touch(subject: str, tags: Optional[List[str]] = None,
          verdict: str = "") -> Optional[Dict[str, Any]]:
    """She came back to this subject. Returns the row if it is (now) a
    preoccupation, else None while it is still just a repeat.

    A subject becomes a preoccupation only after `preoccupation_min_touches`
    separate returns -- one visit is a question, several is an attention.
    """
    subject = str(subject or "").strip()
    if not subject:
        return None
    now = time.time()
    rows = load()
    row = next((r for r in rows if _same_subject(subject, str(r.get("subject") or ""))), None)
    if row is None:
        row = {
            "subject": subject[:200],
            "first_seen": round(now, 3),
            "last_touched": round(now, 3),
            "last_moved": round(now, 3),
            "touches": 0,
            "tags": [],
            "movements": [],
            "state": "watching",
        }
        rows.append(row)
    row["touches"] = int(row.get("touches") or 0) + 1
    row["last_touched"] = round(now, 3)
    for t in (tags or []):
        t = str(t)[:40]
        if t and t not in row["tags"]:
            row["tags"] = (row["tags"] + [t])[:12]
            _movement(row, "connection", f"new thread #{t}", now)
    # A verdict that DIFFERS from the last one is the subject moving.
    if verdict:
        last_v = str(row.get("last_verdict") or "")
        if last_v and verdict != last_v:
            _movement(row, "verdict", f"{last_v} -> {verdict}", now)
        if verdict == "grounded":
            _movement(row, "grounded", "an answer finally held", now)
            row["state"] = "resolving"
        row["last_verdict"] = verdict
    min_touches = int(_cfg("project", "preoccupation_min_touches", 3))
    if row["touches"] >= min_touches and row.get("state") == "watching":
        row["state"] = "held"
        _movement(row, "became", f"returned to {row['touches']} times", now)
    save(rows)
    return row if row.get("state") in ("held", "resolving") else None


def _movement(row: Dict[str, Any], kind: str, detail: str, now: float) -> None:
    row["last_moved"] = round(now, 3)
    movs = list(row.get("movements") or [])
    movs.append({"kind": kind, "detail": str(detail)[:120], "ts": round(now, 3)})
    row["movements"] = movs[-8:]


def record_movement(subject: str, kind: str, detail: str) -> bool:
    """Something new arrived on this subject: evidence, a finding, a shift.
    Returns True if a preoccupation was found and moved."""
    rows = load()
    row = next((r for r in rows if _same_subject(subject, str(r.get("subject") or ""))), None)
    if row is None:
        return False
    _movement(row, str(kind or "note"), detail, time.time())
    save(rows)
    return True


def sweep() -> int:
    """Retire what has stopped moving. This is the whole discipline: without
    it a preoccupation is just rumination with a nicer name. Returns the
    number retired."""
    stale_h = float(_cfg("project", "preoccupation_stale_h", 36.0))
    if stale_h <= 0:
        return 0
    now = time.time()
    rows = load()
    n = 0
    for r in rows:
        if r.get("state") == "retired":
            continue
        try:
            idle_h = (now - float(r.get("last_moved") or 0)) / 3600.0
        except (TypeError, ValueError):
            continue
        if idle_h > stale_h:
            r["state"] = "retired"
            r["retired_at"] = round(now, 3)
            n += 1
    if n:
        save(rows)
    return n


def active(limit: int = 0) -> List[Dict[str, Any]]:
    """Live preoccupations, most recently moved first."""
    lim = int(limit or _cfg("project", "preoccupation_max_active", 3))
    rows = [r for r in load() if r.get("state") in ("held", "resolving")]
    rows.sort(key=lambda r: float(r.get("last_moved") or 0), reverse=True)
    return rows[:lim]


def block() -> str:
    """The back of her mind, rendered for a prompt.

    Deliberately NOT phrased as a task. This is standing context -- what has
    her attention lately -- so that a cycle about something else still
    happens in the presence of what she cares about. Empty string when
    nothing has earned a place.
    """
    rows = active()
    if not rows:
        return ""
    now = time.time()
    lines = ["WHAT YOU KEEP RETURNING TO (not a task -- just what has had "
             "your attention lately):"]
    for r in rows:
        try:
            hours = (now - float(r.get("first_seen") or now)) / 3600.0
        except (TypeError, ValueError):
            hours = 0.0
        since = f"{hours:.0f}h" if hours >= 1 else "under an hour"
        line = (f"  * {str(r.get('subject') or '')[:110]}\n"
                f"      returned to {int(r.get('touches') or 0)} times over {since}")
        tags = [t for t in (r.get("tags") or [])][:5]
        if tags:
            line += "; you hold " + " ".join(f"#{t}" for t in tags)
        movs = list(r.get("movements") or [])
        if movs:
            line += f"\n      last shift: {str(movs[-1].get('detail') or '')[:90]}"
        lines.append(line)
    lines.append("  You are not required to work on any of this. It is only "
                 "what you have been carrying.")
    return "\n".join(lines) + "\n"


__all__ = ["touch", "record_movement", "sweep", "active", "block", "load",
           "save", "STATE_PATH"]
