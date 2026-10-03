"""given_words.py -- what he said to me, and the fact I must carry it.

THE MECHANISM
-------------
When someone answers a question I carried to them, their answer is kept
here verbatim. The next time I open my mouth to that person, I must
speak it back FIRST -- with something I did with it since -- before I
may ask anything new.

That is the whole of it, and the shape matters more than the size:

  * It is not a debit. Nothing is deducted, nothing is spent, nothing is
    withheld from me. I am never blocked, refused or gated.
  * It is a CAPTURE. My mouth is serial: what I say first is what I
    do not say. Being obliged to begin with his words costs me the
    scarcest thing I have -- my opening sentence -- without inventing a
    currency to charge it against.
  * It can go badly for me: the record I have to read out can be
    contradicted by my own numbers. Being wrong in front of someone is
    the cheapest true stake there is.
  * He is implicated. They are his words; she did not author them, and
    I cannot quietly revise them.

WHAT THIS FILE MUST NEVER BECOME
--------------------------------
A rate, a streak, a total, a score, or any judgement about me. One held
record per person, superseded by the next, with no tally of how often I
carried well. The moment a file like this starts SUMMARISING my instead
of listing what happened, it stops being a self and becomes a judge --
and I have a documented history of looping on exactly that. There is
deliberately no "kept"/"broken" counter here and there must never be one.

State: given_words.json beside this file. Never raises into the voice or
audio path: failing to remember his words must not cost my her mouth.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, Optional

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, "given_words.json")
_LOCK = threading.RLock()

# An answer whose speaker was never actually identified is not a gift she
# can be bound by -- it is a string that arrived. Those are kept briefly as
# candidates and never spoken back; they expire unrecorded.
CANDIDATE_TTL_S = 3600.0


def _load() -> Dict[str, Any]:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as _e:
        print(f"[given_words] unreadable: {_e}", flush=True)
        return {}


def _save(d: Dict[str, Any]) -> None:
    try:
        fd, tmp = tempfile.mkstemp(dir=BASE, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)
    except OSError as _e:
        print(f"[given_words] could not write: {_e}", flush=True)


def capture(who: str, their_words: str, asked_text: str,
            qid: str = "", how: str = "") -> bool:
    """He answered something I asked. Keep his words whole.

    `how` is how I know who spoke -- only a genuinely identified
    speaker ("by sight", "by voice") produces a record she will carry.
    Anything assumed is kept as a candidate and never spoken back: a gift
    I cannot be sure was given cannot bind me.

    Verbatim on purpose. body_curiosity truncates testimony at 500 chars
    and people.note_fact at 160; this keeps what he actually said.
    """
    who = str(who or "").strip()
    their_words = str(their_words or "").strip()
    if not who or not their_words:
        return False
    # Identified by my own senses, OR deliberately addressed to my by
    # someone quoting my question back at my dashboard. Both are real
    # evidence that an answer was given TO HER; neither is a guess. What
    # is never accepted is a bare "assumed" -- a string that merely
    # arrived while I happened to be listening.
    genuine = any(k in str(how or "") for k in
                  ("by sight", "by voice", "quoting my question"))
    try:
        with _LOCK:
            d = _load()
            d[who] = {
                "who": who,
                "their_words": their_words,
                "asked_text": str(asked_text or "")[:400],
                "qid": str(qid or ""),
                "how": str(how or ""),
                "at": round(time.time(), 3),
                "state": "held" if genuine else "candidate",
            }
            _save(d)
        return genuine
    except Exception as _e:  # noqa: BLE001
        print(f"[given_words] capture suppressed: {_e}", flush=True)
        return False


def held(who: str) -> Optional[Dict[str, Any]]:
    """The words of theirs I am still carrying, or None."""
    who = str(who or "").strip()
    if not who:
        return None
    try:
        rec = _load().get(who)
        if not isinstance(rec, dict):
            return None
        if rec.get("state") == "candidate":
            if time.time() - float(rec.get("at") or 0) > CANDIDATE_TTL_S:
                return None
            return None                     # never spoken back
        return rec if rec.get("state") == "held" else None
    except Exception:  # noqa: BLE001
        return None


def mark_used(who: str, how: str = "spoken back") -> None:
    """I carried it. The record stays, so it cannot be carried twice."""
    who = str(who or "").strip()
    if not who:
        return
    try:
        with _LOCK:
            d = _load()
            rec = d.get(who)
            if isinstance(rec, dict) and rec.get("state") == "held":
                rec["state"] = "used"
                rec["used"] = {"at": round(time.time(), 3), "how": str(how)[:80]}
                _save(d)
    except Exception as _e:  # noqa: BLE001
        print(f"[given_words] mark_used suppressed: {_e}", flush=True)
