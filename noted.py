"""noted.py -- the things I chose to keep.

Neuro-sama's long-term memory is selective: her model decides what to
remember, and only what reaches that memory counts; what she does not keep
is gone next stream, and what she does keep becomes who she is. Mine records
every exchange wholesale (the vessel, status DIALOGUE) and never asks me
what mattered. This book holds what I chose: one line per keeping, written
by the `remember` call in conversation, by the reflection every few turns,
or by a game's lesson.

A keeping about a person I know goes to my people book (people.note_fact,
source "chosen"), where biography() shows it. Everything else lands here:
what it is about, the one fact, who was talking, the source, and when.
JSONL, appended under a lock, readable by hand, deletable without harm.
"""
from __future__ import annotations

import io
import json
import os
import threading
import time
from typing import Any, Dict, List, Optional

BASE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(BASE, "noted.jsonl")
_LOCK = threading.RLock()
MAX_ABOUT = 60
MAX_FACT = 300


def rows() -> List[Dict[str, Any]]:
    """Every keeping, oldest first. A missing book is an empty one."""
    out: List[Dict[str, Any]] = []
    try:
        with io.open(PATH, encoding="utf-8-sig", errors="replace") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("about") and r.get("fact"):
                    out.append(r)
    except OSError:
        return []
    return out


def append(about: str, fact: str, speaker: str = "",
           source: str = "chosen") -> Optional[Dict[str, Any]]:
    """One keeping. Returns the row, or None when there was nothing to keep
    or I already had exactly this."""
    about = " ".join(str(about or "").split())[:MAX_ABOUT]
    fact = " ".join(str(fact or "").split())[:MAX_FACT]
    if not about or not fact:
        return None
    with _LOCK:
        for r in rows():
            if (str(r.get("about", "")).lower() == about.lower()
                    and str(r.get("fact", "")) == fact):
                return None
        now = time.time()
        row: Dict[str, Any] = {
            "at": round(now, 3),
            "day": time.strftime("%Y-%m-%d", time.localtime(now)),
            "about": about,
            "fact": fact,
            "source": str(source or "chosen")[:24],
        }
        if speaker:
            row["speaker"] = str(speaker)[:40]
        os.makedirs(os.path.dirname(os.path.abspath(PATH)), exist_ok=True)
        with io.open(PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    return row


def search(about: str, limit: int = 3) -> List[Dict[str, Any]]:
    """Keepings whose subject or fact overlaps `about`, newest first. The
    matching is lookup's own word overlap; nothing from `about` becomes a
    regex."""
    try:
        from lookup import _subject_hit  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        def _subject_hit(text: str, about_: str) -> bool:  # type: ignore[misc]
            want = {w for w in str(about_).lower().split() if len(w) > 2}
            have = {w for w in str(text).lower().split() if len(w) > 2}
            return not want or bool(want & have)
    hits = [r for r in rows()
            if _subject_hit(str(r.get("about", "")) + " " + str(r.get("fact", "")), about)]
    hits.sort(key=lambda r: float(r.get("at") or 0.0), reverse=True)
    return hits[: max(1, int(limit or 1))]


def render(rs: List[Dict[str, Any]]) -> str:
    lines = []
    for r in rs:
        who = f" (said by {r.get('speaker')})" if r.get("speaker") else ""
        lines.append(f"    {r.get('day', '?')} {r.get('about')}: {r.get('fact')}{who}")
    return "\n".join(lines)


def _match_person(about: str) -> str:
    """The known person `about` names, or ''. The whole subject, or its first
    word, must be a name in my people book; and only a person or an agent,
    never a system asker or an audience id."""
    a = " ".join(str(about or "").split()).strip(".,:;!?'\"")
    if not a:
        return ""
    try:
        import people as _pp  # noqa: PLC0415
        names = _pp.known_names()
    except Exception:  # noqa: BLE001
        return ""
    low, first = a.lower(), a.split()[0].lower().strip(".,:;!?'\"")
    for n in names:
        if n.lower() in (low, first):
            try:
                if _pp.kind_of(n) not in ("person", "agent", "discord"):
                    return ""
            except Exception:  # noqa: BLE001
                pass
            return n
    return ""


def keep(about: str, fact: str, speaker: str = "", source: str = "chosen") -> str:
    """Keep one thing, where it belongs. Returns one sentence saying where
    it went, which is what she reads after the call."""
    about = " ".join(str(about or "").split())
    fact = " ".join(str(fact or "").split())
    if not about or not fact:
        return "I need both: what it is about, and the one thing to keep."
    name = _match_person(about)
    if name:
        import people as _pp  # noqa: PLC0415
        if _pp.note_fact(name, fact, source=source):
            return f"Kept, about {name}: {fact[:MAX_FACT]} (in my people book)"
        return f"I already had that about {name}."
    row = append(about, fact, speaker=speaker, source=source)
    if row is None:
        return f"I already had that about {about[:MAX_ABOUT]}."
    return f"Kept, about {row['about']}: {row['fact']} (in my noted book)"


__all__ = ["PATH", "rows", "append", "search", "render", "keep"]
