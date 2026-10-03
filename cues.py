"""Current environmental cue bundle. Encoding specificity needs this at recall."""
from __future__ import annotations

import time
from typing import Any, Dict, Set


def _tokens(*parts: Any) -> Set[str]:
    words: Set[str] = set()
    for p in parts:
        for w in str(p or "").lower().replace("-", " ").split():
            w = "".join(ch for ch in w if ch.isalnum())
            if len(w) > 2:
                words.add(w)
    return words


def current(body: Any = None) -> Dict[str, Any]:
    """What is present now: place, who, sense, felt, title."""
    if body is None:
        try:
            import interoception as io  # noqa: PLC0415
            body = io.read()
        except Exception:
            body = {}
    body = body or {}
    sees = body.get("sees") or {}
    watch = body.get("watch") or {}
    on = str(sees.get("on") or "").strip()
    title = str(watch.get("title") or "").strip()
    who = ""
    for t in (sees.get("things") or []):
        if isinstance(t, dict) and str(t.get("id") or "") == "viewer":
            who = "viewer"
            break
    try:
        import waking_mind as wm  # noqa: PLC0415
        kind = str((wm._last_sound or {}).get("kind") or "")
        hear_at = float((wm._last_sound or {}).get("at") or 0)
        hear = kind if kind and (time.time() - hear_at) < 10 else ""
    except Exception:
        hear = ""
    if watch.get("on") and title:
        where = title
        sense = "watch"
    elif on:
        where = on
        sense = "see"
    elif hear:
        where = "here"
        sense = "hear"
    else:
        where = "dashboard"
        sense = "speech"
    mood = body.get("mood") or {}
    felt = {
        "valence": float(mood.get("valence") or 0.0),
        "arousal": float(mood.get("arousal") or 0.0),
    }
    return {
        "when": time.time(),
        "where": where[:160],
        "who": who,
        "title": title[:160],
        "sense": sense,
        "felt": felt,
        "hear": hear,
        "tokens": sorted(_tokens(where, title, who, sense, hear, on)),
    }


def envelope_from(event: Dict[str, Any]) -> Dict[str, Any]:
    """Cue envelope stored on an episode."""
    looks = event.get("looks") or []
    first = str((looks[0] or {}).get("text") or "") if looks else ""
    title = str(event.get("title") or "")
    where = str(event.get("where") or title or "")
    who = str(event.get("who") or "")
    sense = str(event.get("sense") or "watch")
    return {
        "where": where[:160],
        "who": who,
        "title": title[:160],
        "sense": sense,
        "felt": event.get("felt") or {},
        "tokens": sorted(_tokens(where, title, who, sense, first)),
    }
