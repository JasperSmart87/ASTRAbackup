#!/usr/bin/env python3
"""knowledge_tags.py -- hashtags over what she learns (Jasper, 2026-08-10).

"make connections between the information she's learned and what it's
connected to ... think like a hash tag on social media."

A tiny inverted index: tag -> entries {ts, kind, text, ref}. Tags are
deterministic stemmed content words (always available, no model, no cost);
callers may add LM concept tags on top. related() renders the connections
block a prompt can carry, so new information surfaces what it is connected
to at the moment it arrives.

Invariants: one JSON file, atomic writes, human-inspectable, deletable
without killing her. Caps are CONFIG-driven.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time

from atomic_io import read_text_with_retry as _durable_read
from pathlib import Path
from typing import Any, Dict, Iterable, List

_ROOT = Path(__file__).parent
STATE_PATH = _ROOT / "knowledge_tags.json"


def _cfg(section: str, key: str, default):
    try:
        from config import CONFIG  # noqa: PLC0415
        return getattr(getattr(CONFIG, section, None), key, default)
    except Exception:  # noqa: BLE001
        return default


_STOP = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
    "for", "from", "how", "i", "if", "in", "is", "it", "its", "me", "my",
    "of", "on", "or", "the", "to", "what", "when", "where", "which", "who",
    "why", "with", "you", "your", "about", "into", "that", "this", "was",
    "were", "will", "have", "has", "had", "not", "but", "they", "their",
    "there", "than", "then", "also", "such", "some", "more", "most", "very",
    "between", "through", "during", "over", "under", "these", "those",
})


def _stem(w: str) -> str:
    # Only strip a plural "s" when it IS one. Blind stripping mangled every
    # word merely ENDING in s (conscious->consciou, cross->cros, bias->bia,
    # measured live 2026-08-10), so a word stopped matching itself.
    if w.endswith("ss") or w.endswith("us") or w.endswith("is"):
        return w
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)]
    return w


def tag_text(text: str, limit: int = 4) -> List[str]:
    """Deterministic tags: the most frequent stemmed content words."""
    counts: Dict[str, int] = {}
    for w in re.findall(r"[a-z0-9]+", str(text or "").lower()):
        if len(w) <= 2 or w in _STOP:
            continue
        st = _stem(w)
        if len(st) <= 2:
            continue
        counts[st] = counts.get(st, 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return [t for t, _n in ranked[: max(1, int(limit))]]


_IO_LOCK = threading.RLock()


def _replace_with_retry(tmp: str, path: Path) -> None:
    """os.replace is refused (WinError 5/32) while any other handle is open
    on the destination -- the dashboard polls these files on Flask threads.
    Same lock+retry interoception.py adopted 2026-08-06; live failure here
    2026-08-10 15:30:31 cost an answered question its persistence."""
    tries = int(_cfg("project", "body_write_retries", 6))
    backoff = float(_cfg("project", "body_write_backoff_s", 0.02))
    last = None
    for attempt in range(max(1, tries)):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as _e:
            last = _e
            time.sleep(backoff * (attempt + 1))
    if last is not None:
        raise last


def _atomic_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=1, ensure_ascii=False)
        with _IO_LOCK:
            _replace_with_retry(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _load() -> Dict[str, List[Dict[str, Any]]]:
    try:
        data = json.loads(_durable_read(STATE_PATH))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as _e:
        print(f"[knowledge_tags] unreadable {STATE_PATH}: {_e}", flush=True)
        return {}


def _norm_tag(t: str) -> str:
    t = re.sub(r"[^a-z0-9-]", "", str(t or "").lower().strip().lstrip("#"))
    return t[:40]


def record(tags: Iterable[str], kind: str, text: str, ref: str = "") -> List[str]:
    """File an entry under each tag. Returns the normalized tags used."""
    store = _load()
    per_cap = max(4, int(_cfg("project", "knowledge_tags_per_tag_cap", 40)))
    max_tags = max(20, int(_cfg("project", "knowledge_tags_max_tags", 400)))
    entry = {
        "ts": round(time.time(), 3),
        "kind": str(kind or "note")[:24],
        "text": str(text or "")[:220],
        "ref": str(ref or "")[:80],
    }
    used: List[str] = []
    for raw in tags or []:
        t = _norm_tag(raw)
        if not t or t in used:
            continue
        used.append(t)
        rows = store.get(t) or []
        rows.append(entry)
        store[t] = rows[-per_cap:]
    if len(store) > max_tags:
        # prune the tags whose LATEST entry is oldest -- idle threads fade
        by_recent = sorted(store.items(),
                           key=lambda kv: kv[1][-1]["ts"] if kv[1] else 0)
        for t, _rows in by_recent[: len(store) - max_tags]:
            store.pop(t, None)
    try:
        _atomic_write(STATE_PATH, store)
    except OSError as _e:
        print(f"[knowledge_tags] could not write: {_e}", flush=True)
    return used


def related(text: str, limit: int = 0, exclude_ref: str = "") -> str:
    """The connections block: which of this text's tags already hold
    knowledge, and what the latest entry under each says. "" when the
    subject connects to nothing yet."""
    lim = int(limit or _cfg("project", "knowledge_tags_related_limit", 4))
    store = _load()
    lines: List[str] = []
    for t in tag_text(text, limit=8):
        rows = store.get(t)
        if not rows:
            continue
        vis = [r for r in rows if not exclude_ref or r.get("ref") != exclude_ref]
        if not vis:
            continue
        latest = vis[-1]
        lines.append(f"  #{t} ({len(vis)}) -- {latest['kind']}: "
                     f"{latest['text'][:110]}")
        if len(lines) >= lim:
            break
    if not lines:
        return ""
    return "CONNECTED THREADS (what you already hold on this subject):\n" + \
        "\n".join(lines)


def all_tags() -> Dict[str, int]:
    return {t: len(rows) for t, rows in _load().items()}


__all__ = ["tag_text", "record", "related", "all_tags", "STATE_PATH"]
