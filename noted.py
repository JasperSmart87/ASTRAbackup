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
import re
import threading
import time
from typing import Any, Dict, List, Optional

BASE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(BASE, "noted.jsonl")
_LOCK = threading.RLock()
MAX_ABOUT = 60
MAX_FACT = 300
# WHERE A KEEPING IS FILED. Her own domains -- the ones her curiosity prompt
# already hands her (body, moves, asking, people, reading) -- plus the game
# table's, plus herself. She names one when she keeps a thing; a keeping
# without one is filed from its subject; a category name opens the category
# instead of word-matching across everything ("so she's not fumbling for
# info" -- Jasper, 2026-09-03).
KINDS = ("myself", "my body", "my moves", "my asking", "people", "games", "the world")
_KIND_WORDS = {
    "myself": ("myself", "me", "self", "my self", "astra", "i"),
    "my body": ("my body", "body", "bodily"),
    "my moves": ("my moves", "moves", "move", "movement", "motor"),
    "my asking": ("my asking", "asking", "questions", "question", "curiosity"),
    "people": ("people", "person", "someone", "who"),
    "games": ("games", "game", "play", "playing"),
    "the world": ("the world", "world", "topic", "topics", "reading", "read"),
}


def normalize_kind(text: str) -> str:
    """Her word for a category -> the category, or '' when it is not one."""
    t = " ".join(str(text or "").lower().replace("_", " ").split()).strip("`*\"'.: ")
    if not t:
        return ""
    if t in KINDS:
        return t
    for kind, words in _KIND_WORDS.items():
        if t in words:
            return kind
    return ""


def parse_keep_line(text: str) -> Dict[str, str]:
    """One keep-line, the way she writes it, for every keep-ask.

    Measured 2026-09-04 over 36 asks: "my body: fact", "my body - fact",
    "my body / fact", "about (category: my moves): fact", "**my body** --
    *fact*", a bare "my body". Returns {status, kind, about, fact}:
      none   she wrote NONE
      shelf  a category and nothing on it
      not    not a keep (no separator, or a fact under three words)
      ok     kind (may be ""), about, fact
    """
    first = next((ln.strip() for ln in str(text or "").splitlines() if ln.strip()), "")
    line = re.sub(r"[*_`]+", "", first).strip().strip("\"'").strip()
    out = {"status": "not", "kind": "", "about": "", "fact": "", "line": line}
    if not line or line.upper().startswith("NONE"):
        out["status"] = "none"
        return out
    kind_hint = ""
    m = re.search(r"\(\s*category\s*:\s*([^)]+)\)", line, re.I)
    if m:
        kind_hint = normalize_kind(m.group(1))
        line = (line[:m.start()] + " " + line[m.end():]).strip()
        out["line"] = line
    sep = next((s for s in (":", " -- ", " - ", " \u2014 ", " \u2013 ", " -> ", "/")
                if s in line[1:]), "")
    if not sep:
        out["status"] = "shelf" if normalize_kind(line) else "not"
        return out
    pos = line.find(sep, 1)
    head, fact = line[:pos].strip(), line[pos + len(sep):].strip()
    kind, about = "", head
    if "/" in head:
        k_txt, _, a_txt = head.partition("/")
        kind, about = normalize_kind(k_txt), a_txt.strip()
    elif normalize_kind(head):
        kind, about = normalize_kind(head), ""
    kind = kind or kind_hint
    fact = " ".join(fact.split()).strip("\"'.;,- ")
    about = " ".join(about.split()).strip("\"'.;,- ")
    if len(fact.split()) < 3 or normalize_kind(fact):
        return out
    out.update(status="ok", kind=kind, about=about or kind or "myself", fact=fact)
    return out


def kind_of(row: Dict[str, Any]) -> str:
    """The category a keeping is filed under: the one she named, else from
    its subject -- a game's under games, a person's under people, one about
    herself under myself, the rest the world."""
    k = normalize_kind(row.get("kind") or "")
    if k:
        return k
    about = " ".join(str(row.get("about") or "").lower().split())
    # She wrote the category as the subject -- "my body: ..." -- which is
    # what she does most: 7 of 9 keepings on 2026-09-04 were filed under
    # "the world" for want of this line.
    k2 = normalize_kind(about)
    if k2:
        return k2
    if about.startswith("game:"):
        return "games"
    if about in _KIND_WORDS["myself"]:
        return "myself"
    if _match_person(about):
        return "people"
    return "the world"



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
           source: str = "chosen", kind: str = "") -> Optional[Dict[str, Any]]:
    """One keeping. Returns the row, or None when there was nothing to keep
    or I already had exactly this. `kind` is the category she filed it
    under; empty means filed from its subject when read."""
    about = " ".join(str(about or "").split())[:MAX_ABOUT]
    fact = " ".join(str(fact or "").split())[:MAX_FACT]
    kind = normalize_kind(kind)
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
        if kind:
            row["kind"] = kind
        # WHERE I WAS when I kept this. Nothing I wrote down used to say, so
        # nothing could ask what I had kept the last time I felt like this.
        try:
            import qualia as _ql  # noqa: PLC0415
            _p = _ql.here()
            if _p:
                row["place"] = _p
        except Exception:  # noqa: BLE001
            pass
        os.makedirs(os.path.dirname(os.path.abspath(PATH)), exist_ok=True)
        with io.open(PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    try:
        import boredom as _bo  # noqa: PLC0415
        _bo.note_return("something I kept")     # my own loop yielded something
    except Exception:  # noqa: BLE001
        pass
    return row


def search(about: str, limit: int = 3, kind: str = "") -> List[Dict[str, Any]]:
    """Keepings whose subject or fact overlaps `about`, newest first. The
    matching is lookup's own word overlap; nothing from `about` becomes a
    regex. With `kind`, only that category -- and an empty `about` then
    means the whole category."""
    try:
        from lookup import _subject_hit  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        def _subject_hit(text: str, about_: str) -> bool:  # type: ignore[misc]
            want = {w for w in str(about_).lower().split() if len(w) > 2}
            have = {w for w in str(text).lower().split() if len(w) > 2}
            return not want or bool(want & have)
    kind = normalize_kind(kind)
    pool = [r for r in rows() if not kind or kind_of(r) == kind]
    if kind and not str(about or "").strip():
        hits = list(pool)
    else:
        hits = [r for r in pool
                if _subject_hit(str(r.get("about", "")) + " " + str(r.get("fact", "")), about)]
    hits.sort(key=lambda r: float(r.get("at") or 0.0), reverse=True)
    return hits[: max(1, int(limit or 1))]


def render(rs: List[Dict[str, Any]]) -> str:
    lines = []
    for r in rs:
        who = f" (said by {r.get('speaker')})" if r.get("speaker") else ""
        k = kind_of(r)
        about = str(r.get("about") or "")
        head = f"[{k}]" if normalize_kind(about) == k else f"[{k}] {about}:"
        lines.append(f"    {r.get('day', '?')} {head} {r.get('fact')}{who}")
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


def keep(about: str, fact: str, speaker: str = "", source: str = "chosen",
         kind: str = "") -> str:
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
    row = append(about, fact, speaker=speaker, source=source, kind=kind)
    if row is None:
        return f"I already had that about {about[:MAX_ABOUT]}."
    return f"Kept, about {row['about']}: {row['fact']} (in my noted book, under {kind_of(row)})"


__all__ = ["PATH", "rows", "append", "search", "render", "keep"]
