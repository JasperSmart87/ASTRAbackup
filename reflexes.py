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
from retained_state import read_json, write_json, path_lock, StateReadError

_HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(_HERE, "reflexes.json")
_LOCK = threading.RLock()

# what the code hard-coded before she had the pen
_SEEDS = {
    "heard_sound": "I heard {kind}.",
    "confused": "I'm sorry, were you talking to me?",
    "goodbye": "Goodbye, Jasper. Shutting down.",
}


def _validate(d: dict) -> None:
    if not isinstance(d, dict):
        raise ValueError("phrasebook must be an object")
    for entry in d.values():
        if not isinstance(entry, dict):
            raise ValueError("invalid phrase entry")
        for field in ("seed", "current"):
            if field in entry and not isinstance(entry[field], str):
                raise ValueError("invalid phrase")
        revisions = entry.get("revisions", [])
        if not isinstance(revisions, list) or any(
                not isinstance(r, dict) or not isinstance(r.get("text"), str)
                for r in revisions):
            raise ValueError("invalid revision history")


def _load(*, strict=False) -> dict:
    try:
        return read_json(PATH, {}, _validate)
    except StateReadError:
        if strict:
            raise
        return {}


def _save(d: dict) -> None:
    with _LOCK:
        write_json(PATH, d, _validate)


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
    text = str(text or "").strip()[:200]
    if not text or name not in _SEEDS:
        return False
    if "{kind}" in _SEEDS[name] and "{kind}" not in text:
        return False
    try:
        with _LOCK, path_lock(PATH):
            d = _load(strict=True)
            e = d.get(name) or {"seed": _SEEDS[name], "revisions": []}
            e.setdefault("seed", _SEEDS[name])
            e.setdefault("revisions", []).append(
                {"text": text, "reason": str(reason or "")[:200],
                 "at": time.time()})
            e["current"] = text
            d[name] = e
            _save(d)
    except (OSError, ValueError) as exc:
        print(f"[reflexes] revision not saved: {exc}", flush=True)
        return False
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
