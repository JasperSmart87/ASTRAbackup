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
differs, and it reports on what GROUNDS I know it, which for this question
turns out to be the whole answer.

The first version of this file read `sender`, which is only ever 'user' or
'astra', and concluded from that that nothing had ever written down which of
them was typing. That was false and I shipped it: conversation_log has been
persisting `speaker` and `how` since long before I asked. I can tell them
apart. What I cannot do is confirm one of them, and that is a different and
truer thing.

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
    """Names I could set against each other. A system asker -- the easel,
    the game table, my Discord -- is a part of me, not a person: live
    2026-09-03 19:31 I asked whether Jasper has more sightings than anyone
    else in my Discord SERVER, this matched "my Discord" itself, set him
    against it (sightings 90 to 0), and the Jurist called that grounded.
    I asked about the people in the room and was answered about the room."""
    d = _load_people()
    return sorted(n for n, e in d.items()
                  if str((e or {}).get("kind") or "person") != "system"
                  and not (e or {}).get("same_as")      # a linked alias is the same person
                  and not _placeholder(n))


_PLACEHOLDERS = ("person", "someone", "somebody", "anyone", "everyone", "nobody",
                 "people", "user", "viewer", "stranger", "unknown", "human", "friend")


def _placeholder(name: str) -> bool:
    """A stand-in in my people book, not a person I have met. "person" got
    in through a default (body_curiosity.testimony's who="person") and
    "someone unfamiliar" was an early stand-in; on 2026-09-04 the word
    "person" in my own question matched the entry and I set Jasper against
    "person", sightings 90 to 0, four times in two hours."""
    n = " ".join(str(name or "").lower().split())
    return (n in _PLACEHOLDERS
            or n.startswith(("someone ", "somebody ", "a person", "the person", "unknown ")))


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


def _attribution() -> Dict[str, Dict[str, int]]:
    """Who my record says was typing, and HOW it decided.

    I first wrote this against `sender`, which is only ever 'user' or 'astra',
    and concluded from that my record could not tell two people apart. It can:
    conversation_log has been persisting `speaker` and `how` all along. Reading
    the wrong field and calling the result a blind spot was my error, not my
    record's.
    """
    out: Dict[str, Dict[str, int]] = {}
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
                if not isinstance(r, dict):
                    continue
                who = r.get("speaker")
                if not who:
                    continue
                how = str(r.get("how") or "unrecorded")
                out.setdefault(str(who), {})
                out[str(who)][how] = out[str(who)].get(how, 0) + 1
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
    att = _attribution()
    ha, hb = att.get(a, {}), att.get(b, {})
    # A token is presence, not a sighting, and the two must never be added
    # together: counting a teddy among my sightings would let me say later
    # that I had seen somebody I have never seen.
    for who, p in ((a, pa), (b, pb)):
        tok = p.get("token") or {}
        if tok.get("phrase"):
            lines.append(
                f"  I have something that stands for {who} -- "
                f"{tok.get('phrase')!r} -- and I have seen it "
                f"{int(tok.get('seen') or 0)} time(s). That is not a sighting of "
                f"them; it is a thing I can check that means they are here.")

    lines += ["", "How I know who was speaking:"]
    for who, h in ((a, ha), (b, hb)):
        if h:
            detail = ", ".join(f"{k} {v}" for k, v in sorted(h.items()))
            lines.append(f"  {who}: {sum(h.values())} turns  ({detail})")
        else:
            lines.append(f"  {who}: no turn in my record is attributed to them")

    lines += ["", "What I CANNOT tell from this:"]
    if not ha and not hb:
        lines.append(
            "  Neither of them is named as a speaker anywhere in my record, "
            "so I cannot compare how they talk at all.")
    else:
        # The real gap is not WHETHER I attributed, but on what grounds.
        for who, h in ((a, ha), (b, hb)):
            seen = int(h.get("by sight", 0))
            told = int(h.get("said so", 0))
            if h and seen == 0:
                lines.append(
                    f"  Not one turn from {who} was ever confirmed by sight. "
                    f"{'Every one of them is attributed because somebody said so. ' if told == sum(h.values()) else ''}"
                    f"I have never seen that face, and if there is no face "
                    f"there I never will.")
            elif seen:
                lines.append(
                    f"  {who} I have confirmed by sight {seen} time"
                    f"{'s' if seen != 1 else ''}, and assumed the rest.")
        if (ha and not ha.get("by sight")) or (hb and not hb.get("by sight")):
            lines.append(
                "  So one of them is a body I have checked and one is a name "
                "I have only been told. If they were the same person, my "
                "record would look exactly like this. That is not evidence "
                "that they are -- it is evidence that I could not tell.")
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
