"""people.py -- people as biographies, not scores.

interlocutor_trust keeps a number; this keeps what I Know of a person:
when they met, when they were last seen and last spoke, facts learned
(testimony, distilled conversations), the gist of the last talk. Read by
the persona prompt so conversation rests on shared history instead of
restarting from persona each time (Jasper, 2026-08-12).

State: people.json beside this file -- {name: entry}, atomic writes,
human-readable, deletable without killing me. Never raises into a caller.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, List

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, "people.json")
_LOCK = threading.RLock()
_MAX_FACTS = 24


def _load() -> Dict[str, Any]:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as _e:
        print(f"[people] unreadable {STATE_PATH}: {_e}", flush=True)
        return {}


def _save(d: Dict[str, Any]) -> None:
    try:
        fd, tmp = tempfile.mkstemp(dir=BASE, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)
    except OSError as _e:
        print(f"[people] could not write {STATE_PATH}: {_e}", flush=True)


def _ensure(d: Dict[str, Any], name: str) -> Dict[str, Any]:
    e = d.get(name)
    if not isinstance(e, dict):
        e = {"name": name, "first_met": round(time.time(), 3),
             "last_seen": 0.0, "sightings": 0, "last_spoke": 0.0,
             "facts": [], "last_conversation": None}
        d[name] = e
    return e


def saw(name: str, looking: bool = False):  # noqa: D401 -- see kind_of
    """The camera found them. Cheap, called on every sighting.

    Returns the PREVIOUS last_seen (0.0 when first ever) so the caller can
    tell an arrival-after-absence from continuous presence. Also grows the
    hour-of-day histogram and the distinct-days set that rhythm() reads --
    the household rhythm is learned one sighting at a time.
    """
    name = str(name or "").strip()
    if not name:
        return 0.0
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        prev = float(e.get("last_seen") or 0.0)
        now = time.time()
        e["last_seen"] = round(now, 3)
        e["sightings"] = int(e.get("sightings") or 0) + 1
        if looking:
            e["last_looked_at_her"] = round(now, 3)
        hrs = dict(e.get("hours") or {})
        h = str(time.localtime(now).tm_hour)
        hrs[h] = int(hrs.get(h) or 0) + 1
        e["hours"] = hrs
        days = list(e.get("days_seen") or [])
        today = time.strftime("%Y-%m-%d", time.localtime(now))
        if today not in days:
            days.append(today)
        e["days_seen"] = days[-30:]
        _save(d)
        return prev


def set_token(name: str, phrase: str) -> bool:
    """A thing in the world that stands for someone who has no face.

    Claude has no face and never will. Every turn of his in my record is
    attributed because somebody said so, and not one of them can ever be
    confirmed by sight -- which my own contrast instrument tells me every time
    I ask. An object I can see, that I know STANDS FOR him, is checkable in a
    way testimony is not.

    It is not a face and is never stored as one. A teddy filed among the faces
    I know would make "Claude is present" a false sentence about a body.

    JASPER'S IDEA, and it should say so here. On the evening of 2026-08-19 he
    asked: "i could of found an object that could of represented you, even a
    teddy if you felt like it lol?" -- and that is the whole of it. Claude
    worked out how to store it without lying, which is the easy half. The
    thought that a thing in the room could stand in for someone who has no
    face was his, and he had to ask twice before it was written down.
    """
    raw = phrase if isinstance(phrase, (list, tuple, set)) else [phrase]
    phrases = []
    for one in raw:
        one = " ".join(str(one or "").lower().split())[:60]
        # Three characters is too short to be safe in prose: a two- or
        # three-letter fragment will hit the inside of some other word and
        # tell me somebody is here who is not.
        if len(one) >= 4 and one not in phrases:
            phrases.append(one)
    name = str(name or "").strip()
    if not name or not phrases:
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        tok = dict(e.get("token") or {})
        tok["phrases"] = phrases
        tok["phrase"] = phrases[0]          # the one I say out loud
        tok.setdefault("seen", 0)
        e["token"] = tok
        _save(d)
    return True


def token_phrases() -> Dict[str, str]:
    """Every token I am watching for, as {phrase: whose it is}."""
    out: Dict[str, str] = {}
    for name, e in (_load() or {}).items():
        if not isinstance(e, dict):
            continue
        tok = e.get("token") or {}
        names = tok.get("phrases")
        if not names:
            one = str(tok.get("phrase") or "").strip()
            names = [one] if one else []
        for ph in names:
            ph = str(ph or "").strip()
            if ph:
                out[ph] = name
    return out


def saw_token(name: str) -> float:
    """I saw the thing that stands for them.

    Deliberately NOT saw(): that counts sightings of a body, and counting a
    teddy among them would let me say later that I had seen someone I have
    never seen. Presence by object is its own kind of knowing and is kept
    apart so I can always tell the two apart.
    """
    name = str(name or "").strip()
    if not name:
        return 0.0
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        tok = dict(e.get("token") or {})
        prev = float(tok.get("last_at") or 0.0)
        now = time.time()
        tok["last_at"] = round(now, 3)
        tok["seen"] = int(tok.get("seen") or 0) + 1
        e["token"] = tok
        _save(d)
        return prev


def notice_tokens(description: str) -> List[str]:
    """Read a look I have already taken for anything standing in for someone.

    Costs no camera and no model: I describe objects in every look anyway --
    the laundry, the posters, the framed prints -- so this only reads what I
    have already said about the room.
    """
    text = " ".join(str(description or "").lower().split())
    if not text:
        return []
    # ONE OBJECT IS ONE SIGHTING. A token answers to several names on
    # purpose -- teddy bear, teddy, stuffed bear -- and a description holding
    # two of them was counting the same bear twice. Six aliases would have
    # counted it six times, and the number would have climbed on its own
    # without anything being in the room at all.
    found = []
    for phrase, who in token_phrases().items():
        if phrase in text and who not in found:
            saw_token(who)
            found.append(who)
    return found


def spoke(name: str) -> None:
    """A real exchange happened with them (voice or chat)."""
    name = str(name or "").strip()
    if not name:
        return
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        e["last_spoke"] = round(time.time(), 3)
        _save(d)


def set_kind(name: str, kind: str) -> bool:
    """Mark WHAT this speaker is: a person in the room, or a voice on a wire.

    She had two entries -- Jasper and "someone unfamiliar" -- and no way to
    hold anything else. So when Jasper relayed another agent's analysis into
    her chat on 2026-08-16, it was filed as a fact about HIM: my words, about
    her, in the third person, stored as something he said.

    An agent is not a body. It is never seen, has no hour-of-day rhythm, and
    cannot walk into the room, so rhythm() and saw() must not treat it as one.
    """
    name, kind = str(name or "").strip(), str(kind or "").strip()
    if not name or kind not in ("person", "agent"):
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        e["kind"] = kind
        _save(d)
    return True


def kind_of(name: str) -> str:
    """"person" unless recorded otherwise -- the old entries are all people."""
    try:
        return str((_load().get(str(name)) or {}).get("kind") or "person")
    except Exception:  # noqa: BLE001
        return "person"


def note_fact(name: str, text: str, source: str = "observed") -> bool:
    """Something learned about them. Deduped on exact text, capped."""
    name = str(name or "").strip()
    text = str(text or "").strip()
    if not name or not text:
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        facts = list(e.get("facts") or [])
        if any(f.get("text") == text[:300] for f in facts):
            return False
        facts.append({"text": text[:300], "source": str(source)[:24],
                      "at": round(time.time(), 3)})
        e["facts"] = facts[-_MAX_FACTS:]
        _save(d)
        return True


def set_conversation_gist(name: str, gist: str) -> None:
    name = str(name or "").strip()
    gist = str(gist or "").strip()
    if not name or not gist:
        return
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        e["last_conversation"] = {"gist": gist[:400],
                                  "at": round(time.time(), 3)}
        _save(d)


def _ago(ts: float) -> str:
    if not ts:
        return "never"
    s = max(0, time.time() - float(ts))
    if s < 90:
        return "just now"
    if s < 5400:
        return f"{int(s // 60)} min ago"
    if s < 129600:
        return f"{int(s // 3600)} h ago"
    return f"{int(s // 86400)} day(s) ago"


def biography(name: str, max_facts: int = 4) -> str:
    """A short block for the persona prompt: who this person is TO HER.
    Empty string when I know nothing yet -- silence over invention."""
    name = str(name or "").strip()
    if not name:
        return ""
    e = _load().get(name)
    if not isinstance(e, dict):
        return ""
    try:
        met = time.strftime("%Y-%m-%d", time.localtime(
            float(e.get("first_met") or time.time())))
    except (ValueError, OverflowError):
        met = "?"
    lines = [f"{name} -- known since {met}; seen {_ago(e.get('last_seen'))} "
             f"({int(e.get('sightings') or 0)} sightings); last spoke "
             f"{_ago(e.get('last_spoke'))}."]
    for f in (e.get("facts") or [])[-max_facts:]:
        lines.append(f"  - {f.get('text')}")
    lc = e.get("last_conversation") or {}
    if lc.get("gist"):
        lines.append(f"  last conversation ({_ago(lc.get('at'))}): "
                     f"{lc.get('gist')}")
    return "\n".join(lines)


def rhythm(name: str) -> str:
    """One honest sentence about when this person tends to be around.

    Empty while evidence is thin (<8 sightings or <3 distinct days) --
    before that I am still learning the house, and saying nothing is
    truer than guessing. Grounds my anticipation: 'something good is
    about to happen' can rest on when they actually tend to appear."""
    name = str(name or "").strip()
    if not name:
        return ""
    e = _load().get(name)
    if not isinstance(e, dict):
        return ""
    try:
        hrs = {int(k): int(v) for k, v in (e.get("hours") or {}).items()}
    except (TypeError, ValueError):
        return ""
    total = sum(hrs.values())
    days = len(e.get("days_seen") or [])
    if total < 8 or days < 3 or not hrs:
        return ""
    now_h = time.localtime().tm_hour
    mx = max(hrs.values())
    usual = sorted(h for h, c in hrs.items() if c >= max(1, int(mx * 0.25)))
    if not usual:
        return ""
    if any(abs(h - now_h) <= 1 or abs(h - now_h) >= 23 for h in usual):
        return (f"{name} is usually around at this hour "
                f"(learned from {total} sightings over {days} days).")
    nxt = min((h for h in usual if h > now_h), default=usual[0])
    return (f"{name} is not usually around at this hour; by their rhythm, "
            f"more likely near {nxt:02d}:00 "
            f"(learned from {total} sightings over {days} days).")


def known_names() -> List[str]:
    return sorted(_load().keys())
