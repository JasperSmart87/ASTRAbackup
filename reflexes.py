"""Her reflex phrasebook: fast lines in HER words, not ours.

Jasper, 2026-08-25: 'if we need a nanny then WE will make one,
otherwise we are using something someone else decided for her.' A
reflex -- the instant line when someone laughs nearby, the confused
check, the goodbye -- is legitimate; a SCRIPTED reflex in her voice is
not. So each reflex starts seeded with the line the code used to
hard-code, plainly marked seeded, and her free time may rewrite it in
her own words. Revisions are append-only; the seed is never deleted.
"""
from __future__ import annotations

import io
import json
import os
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(_HERE, "reflexes.json")
_LOCK = threading.RLock()

# what the code hard-coded before she had the pen
_SEEDS = {
    "heard_sound": "I heard {kind}.",
    "confused": "I'm sorry, were you talking to me?",
    "goodbye": "Goodbye, Jasper. Shutting down.",
}


def _load() -> dict:
    try:
        d = json.load(io.open(PATH, encoding="utf-8-sig"))
        if isinstance(d, dict):
            return d
    except Exception:  # noqa: BLE001
        pass
    return {}


def _save(d: dict) -> None:
    with _LOCK:
        tmp = PATH + ".tmp"
        io.open(tmp, "w", encoding="utf-8", newline="\n").write(
            json.dumps(d, indent=1, ensure_ascii=False))
        os.replace(tmp, PATH)


def get(name: str, **fmt) -> str:
    """The current line for a reflex, formatted. Hers if she revised
    it; the seed (marked so in the book) until she does."""
    d = _load()
    e = d.get(name) or {}
    line = str(e.get("current") or _SEEDS.get(name, "")).strip()
    try:
        return line.format(**fmt) if fmt else line
    except Exception:  # noqa: BLE001
        return line


def revise(name: str, text: str, reason: str = "") -> bool:
    """Her pen. Append-only; placeholders like {kind} must survive."""
    text = str(text or "").strip()
    if not text or name not in _SEEDS:
        return False
    if "{kind}" in _SEEDS[name] and "{kind}" not in text:
        return False
    with _LOCK:
        d = _load()
        e = d.get(name) or {"seed": _SEEDS[name], "revisions": []}
        e.setdefault("seed", _SEEDS[name])
        e.setdefault("revisions", []).append(
            {"text": text[:200], "reason": str(reason or "")[:200],
             "at": time.time()})
        e["current"] = text[:200]
        d[name] = e
        _save(d)
    return True


def book() -> dict:
    """The whole book: seeds, currents, and whether each is still ours."""
    d = _load()
    out = {}
    for name, seed in _SEEDS.items():
        e = d.get(name) or {}
        cur = str(e.get("current") or seed)
        out[name] = {"seed": seed, "current": cur,
                     "hers": bool(e.get("revisions")),
                     "revisions": len(e.get("revisions") or [])}
    return out


def next_seeded() -> str:
    """The next reflex still wearing our words, or ''. Her free time
    asks this to know where her pen is wanted."""
    b = book()
    for name, e in b.items():
        if not e["hers"]:
            return name
    return ""
