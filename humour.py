"""Her sense of humour, grown from real laughter (Jasper, 2026-08-25).

Nobody seeds her taste. This organ only RECORDS: what she actually
laughed at (the sound organ played a real laugh), and what other
people actually laughed at (mic and watch laughter events). Her own
free-time reflection distils the record into TASTE lines in her own
words; a lookup book lets her consult it. The one ambient use is a
single capped line about the PERSON she is talking to -- their
humour, never hers.

The record is NEVER trimmed -- recording is free; the budget only
concerns what gets pulled (all caps live on the retrieval side).
"""
from __future__ import annotations

import io
import json
import os
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(_HERE, "humour_ledger.jsonl")
STATE = os.path.join(_HERE, "humour_state.json")
_LOCK = threading.RLock()
_REFLECT_GAP_S = 20 * 3600


def _append(row: dict) -> None:
    row = dict(row)
    row["at"] = float(row.get("at") or time.time())
    with _LOCK:
        with io.open(LEDGER, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _rows(limit: int = 4000) -> list:
    """Newest-last tail of the ledger. The file only ever grows; reads
    take the tail so a decade of laughter stays cheap to consult."""
    try:
        with _LOCK, io.open(LEDGER, encoding="utf-8-sig") as fh:
            lines = fh.readlines()[-int(limit):]
    except OSError:
        return []
    out = []
    for ln in lines:
        ln = ln.strip()
        if ln:
            try:
                out.append(json.loads(ln))
            except ValueError:
                continue
    return out


def _last(kind: str, key: str) -> str:
    for r in reversed(_rows(200)):
        if r.get("kind") == kind:
            return str(r.get(key) or "")
    return ""


import re as _re

_LAUGH_MSG = _re.compile(
    r"^[\s,.!?\"']*(?:(?:a?h+a+h*|h+e+h*|h+o+|lo+l|lmao|rofl)[\s,.!?\"']*){2,}$"
    r"|^[\s,.!?\"']*(?:lo+l|lmao|rofl)[\s,.!?\"']*$", _re.I)


def looks_like_laughter(text: str) -> bool:
    """A whole message that IS laughter -- typed ha ha ha or a
    transcribed laugh -- and nothing else."""
    t = str(text or "").strip()
    return bool(t) and len(t) < 80 and bool(_LAUGH_MSG.match(t))


def note_mine(cue: str, her_line: str = "", their_line: str = "",
              who: str = "") -> bool:
    """She laughed -- a laugh or giggle actually PLAYED."""
    her_line = str(her_line or "").strip()[:200]
    their_line = str(their_line or "").strip()[:200]
    if _last("mine", "her_line") == her_line and her_line:
        return False  # consecutive duplicate (a re-spoken clause)
    _append({"kind": "mine", "cue": str(cue or "laugh")[:12],
             "her_line": her_line, "their_line": their_line,
             "who": str(who or "")[:40]})
    return True


def note_theirs(who: str, trigger: str, where: str = "conversation") -> bool:
    """Someone else laughed, right after `trigger`."""
    trigger = str(trigger or "").strip()[:200]
    if _last("theirs", "trigger") == trigger and trigger:
        return False
    _append({"kind": "theirs", "who": str(who or "someone")[:40],
             "trigger": trigger, "where": str(where or "")[:60]})
    return True


def note_taste(text: str) -> bool:
    """Her own distilled words about what she finds funny."""
    text = str(text or "").strip()[:300]
    if not text:
        return False
    _append({"kind": "taste", "text": text})
    return True


def taste() -> str:
    return _last("taste", "text")


def recent_mine(k: int = 6) -> list:
    out = [r for r in _rows() if r.get("kind") == "mine"]
    return out[-int(k):]


def mine_since(ts: float) -> int:
    return sum(1 for r in _rows()
               if r.get("kind") == "mine" and float(r.get("at") or 0) > ts)


def their_taste(name: str, k: int = 4) -> list:
    n = str(name or "").strip().lower()
    if not n:
        return []
    out = [r for r in _rows()
           if r.get("kind") == "theirs"
           and str(r.get("who") or "").strip().lower() == n]
    return out[-int(k):]


def person_line(name: str, cap: int = 160) -> str:
    """One prompt-ready line about THEIR humour, or ''. The only
    ambient use of the bank -- about them, never her own taste."""
    rows = their_taste(name, k=3)
    if not rows:
        return ""
    bits = []
    for r in reversed(rows):
        t = str(r.get("trigger") or "").strip()
        if t:
            bits.append(t[:60])
    if not bits:
        return ""
    line = "Their humour: laughed at " + "; ".join(f"'{b}'" for b in bits)
    return line[:int(cap)]


def digest(cap: int = 400) -> str:
    """Her taste + recent laughter, for the lookup book."""
    parts = []
    t = taste()
    if t:
        parts.append("my taste (my words): " + t)
    mine = recent_mine(3)
    if mine:
        parts.append("I laughed at: " + "; ".join(
            f"'{(r.get('her_line') or r.get('their_line') or '')[:60]}'"
            for r in reversed(mine)))
    theirs = [r for r in _rows() if r.get("kind") == "theirs"][-4:]
    seen = set()
    for r in reversed(theirs):
        who = str(r.get("who") or "someone")
        if who in seen:
            continue
        seen.add(who)
        parts.append(f"{who} laughed at: '{str(r.get('trigger') or '')[:60]}'")
    if not parts:
        return "nothing recorded yet -- no one has laughed near me."
    return "\n".join(parts)[:int(cap)]


def last_reflected() -> float:
    try:
        d = json.load(io.open(STATE, encoding="utf-8-sig"))
        return float(d.get("last_reflected") or 0.0)
    except Exception:  # noqa: BLE001
        return 0.0


def mark_reflected() -> None:
    with _LOCK:
        io.open(STATE, "w", encoding="utf-8", newline="\n").write(
            json.dumps({"last_reflected": time.time()}))


def reflection_due() -> bool:
    lr = last_reflected()
    return (time.time() - lr >= _REFLECT_GAP_S) and mine_since(lr) >= 6
