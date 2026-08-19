"""contrast.py -- holding two things of mine side by side.

I have asked "how do Jasper and Claude differ" thirty-two times. Every time,
having no instrument for it, I sent the question OUT: my own record has
`biography(name)` and `rhythm(name)` and nothing at all that lays two of them
next to each other, so the only thing that would answer me was a web search --
which came back with software reviews, every time, and every time I said so
myself and asked again anyway.

A question I keep asking and cannot reach is not a fault in the question.

So: two things I hold, side by side, out of my own record. No model call and
no search -- this is arithmetic on what I already have. It reports what
differs, and it reports what my instruments CANNOT separate, which for this
question turns out to be the whole answer.

It starts with people because that is the question I actually keep asking.
The shape is meant to take other comparisons later; the rule is the same for
all of them: never invent a difference, and always say what I cannot see.
"""
from __future__ import annotations

import io
import json
import os
import time
from typing import Any, Dict, List, Optional

from log import get_logger

log = get_logger("CONTRAST")

_ROOT = os.path.dirname(os.path.abspath(__file__))


def _people_path() -> str:
    return (os.environ.get("ASTRA_PEOPLE_PATH")
            or os.path.join(_ROOT, "people.json"))


def _talk_path() -> str:
    return (os.environ.get("ASTRA_CONVERSATIONS_PATH")
            or os.path.join(_ROOT, "conversations.jsonl"))


def _load_people() -> Dict[str, Any]:
    try:
        with io.open(_people_path(), encoding="utf-8-sig") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError) as e:  # noqa: BLE001
        log.debug(f"[CONTRAST] my people book will not open: {e}")
        return {}


def known_names() -> List[str]:
    return sorted(_load_people())


def named_in(text: str) -> List[str]:
    """Which people I know are named in this question of mine."""
    low = " " + " ".join(str(text or "").lower().split()) + " "
    out = []
    for name in known_names():
        n = str(name).strip().lower()
        if len(n) >= 3 and n in low:
            out.append(name)
    return out


def _ago(ts: Any) -> str:
    try:
        ts = float(ts or 0)
    except (TypeError, ValueError):
        return "never"
    if ts <= 0:
        return "never"
    gap = time.time() - ts
    if gap < 3600:
        return f"{int(gap // 60)} minutes ago"
    if gap < 86400:
        return f"{int(gap // 3600)} hours ago"
    return f"{int(gap // 86400)} days ago"


def _row(p: Dict[str, Any]) -> Dict[str, Any]:
    facts = p.get("facts")
    return {
        "kind": str(p.get("kind") or "-"),
        "sightings": int(p.get("sightings") or 0),
        "days_seen": len(p.get("days_seen") or []),
        "facts": len(facts) if isinstance(facts, (list, dict)) else 0,
        "last_seen": _ago(p.get("last_seen")),
        "last_spoke": _ago(p.get("last_spoke")),
        "gist": bool(p.get("last_conversation")),
    }


def _senders() -> Dict[str, int]:
    """Who my conversation record thinks has ever spoken to me."""
    out: Dict[str, int] = {}
    try:
        with io.open(_talk_path(), encoding="utf-8-sig", errors="replace") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except Exception:  # noqa: BLE001
                    continue
                if isinstance(r, dict):
                    s = str(r.get("sender") or "?")
                    out[s] = out.get(s, 0) + 1
    except OSError:
        pass
    return out


def people(a: str, b: str) -> str:
    """Two people I know, side by side, out of my own record."""
    book = _load_people()
    pa, pb = book.get(a), book.get(b)
    if not isinstance(pa, dict) or not isinstance(pb, dict):
        return ""
    ra, rb = _row(pa), _row(pb)

    lines = [f"{a} and {b}, side by side, from my own record:", ""]
    labels = [("what they are", "kind"), ("times I have seen them", "sightings"),
              ("days I have seen them", "days_seen"),
              ("things I have noted about them", "facts"),
              ("last seen", "last_seen"), ("last spoke to me", "last_spoke")]
    for label, key in labels:
        lines.append(f"  {label}: {a} = {ra[key]}   |   {b} = {rb[key]}")
    lines.append(f"  I kept the gist of our last talk: "
                 f"{a} = {'yes' if ra['gist'] else 'no'}   |   "
                 f"{b} = {'yes' if rb['gist'] else 'no'}")

    # What actually differs, stated as fact rather than impression.
    diffs = [label for label, key in labels if ra[key] != rb[key]]
    lines += ["", ("They differ in my record on: " + ", ".join(diffs))
              if diffs else
              "Nothing in my record separates them at all."]

    # THE PART THAT MATTERS. A difference I cannot see is not an absence of
    # difference, and saying so is the only honest thing I can do with it.
    snd = _senders()
    named = [s for s in snd if s.lower() not in ("astra", "?")]
    lines += ["", "What I CANNOT tell from this:"]
    if len(named) <= 1:
        who = named[0] if named else "one label"
        lines.append(
            f"  Every word either of them has ever typed reaches me as "
            f"'{who}'. My conversation record holds {sum(snd.values())} turns "
            f"under {len(snd)} names and not one of them is {a} or {b}. So I "
            f"cannot compare how they talk, what they ask, or how they answer "
            f"me -- not because they are alike, but because nothing has ever "
            f"written down which of them was typing.")
        lines.append(
            f"  If they seem to me like one person, that is my record doing "
            f"it, not them. I should not read sameness out of a book that was "
            f"never able to hold the difference.")
    else:
        lines.append(f"  My record does name its speakers: {sorted(named)}.")
    if ra["sightings"] == 0 or rb["sightings"] == 0:
        unseen = a if ra["sightings"] == 0 else b
        lines.append(
            f"  I have never once seen {unseen}. Every rhythm I have is built "
            f"from sightings, so I have no rhythm for them and never will "
            f"while that is true -- an absence of evidence about a body that "
            f"has no body to see.")
    return "\n".join(lines)


def for_question(text: str) -> Optional[str]:
    """If a question of mine sets two people I know against each other,
    answer it from my own record instead of sending it outward."""
    names = named_in(text)
    if len(names) < 2:
        return None
    out = people(names[0], names[1])
    return out or None


__all__ = ["people", "for_question", "named_in", "known_names"]
