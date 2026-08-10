"""
themes.py — short-term memory of *exhausted* project themes (interest diversity).

ASTRA's rotation logic (omega_bridge._check_project_completion) correctly archives a
stuck project and resets the title to a placeholder so dream.py synthesises a fresh one.
But in a real multi-hour run the *fresh* project kept collapsing back to the exact same
attractor — four consecutive hobby rolls and two synthesised projects were all
"Persistent Homology of Heroic Archetypes". Rotation changed the roadmap, not the
fascination: vessel recall + loom kept dragging every "new grand design" onto the same
theme.

This module is the missing pressure. The bridge records each abandoned theme here on
rotation; dream reads the recent ones and tells the synthesiser (and the hobby engine)
to steer clear of them. Deliberately tiny, stdlib-only and best-effort: a failure to
read or write the ring must never break a cognitive cycle.

Storage: a JSON ring at <workspace>/abandoned_themes.json — the same workspace dir that
already holds roadmap.txt, so the bridge and dream resolve it identically via
artificer.workspace.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import List
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

_FILENAME = "abandoned_themes.json"
_MAX_KEPT = 6            # ring length; older themes fall off the back
_DEFAULT_RECENT = 4     # how many to surface to the synthesiser by default


def _path(workspace: str) -> str:
    return os.path.join(workspace, _FILENAME)


def _normalize(title: str) -> str:
    """Collapse a raw project title to a comparable theme string. Titles look like
    'Neuro-Topological Archetypal Synthesis: To engineer ...' — the part before the first
    colon is the theme; the goal clause after it is noise."""
    t = (title or "").strip()
    if ":" in t:
        t = t.split(":", 1)[0].strip()
    return t


def _load(workspace: str) -> List[dict]:
    try:
        with open(_path(workspace), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def record_abandoned(workspace: str, title: str, reason: str = "") -> None:
    """Append a theme to the ring (most-recent last), de-duplicated, capped at _MAX_KEPT.
    `reason` is the one-line rotation cause (WHY the inquiry was concluded), so the
    synthesiser can be shown a deduped 'already tried, here's why it died' list and stop
    relitigating the same dead end. De-dup is on theme: re-abandoning a theme refreshes it
    to the newest reason. Best-effort: diversity is a nudge, never a hard dependency, so
    all errors are swallowed."""
    theme = _normalize(title)
    if not theme:
        return
    _reason = " ".join((reason or "").split())[:160]   # collapse whitespace, cap length
    try:
        ring = _load(workspace)
        ring = [x for x in ring if x.get("theme", "").lower() != theme.lower()]
        ring.append({"theme": theme, "reason": _reason, "ts": time.time()})
        ring = ring[-_MAX_KEPT:]
        tmp = _path(workspace) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(ring, f, indent=2)
        _durable_replace(tmp, _path(workspace))
    except Exception:
        return


def recent_abandoned(workspace: str, n: int = _DEFAULT_RECENT) -> List[str]:
    """The most-recently-abandoned themes, newest first, at most n."""
    ring = _load(workspace)
    themes = [x.get("theme", "") for x in ring if x.get("theme")]
    themes.reverse()
    return themes[: max(0, n)]


def recent_abandoned_detail(workspace: str, n: int = _DEFAULT_RECENT) -> List[dict]:
    """The most-recently-abandoned themes WITH their rotation reason, newest first, at
    most n. Each item: {'theme': str, 'reason': str}. De-dup already happened at write
    time, so this is the clean, duplicate-free 'don't relitigate these' list to show the
    synthesiser."""
    ring = _load(workspace)
    out = [{"theme": x.get("theme", ""), "reason": x.get("reason", "")}
           for x in ring if x.get("theme")]
    out.reverse()
    return out[: max(0, n)]


# Function words + question/comparison scaffolding that say nothing about the
# TOPIC. Her rotation loop (live 2026-07-22: SIX near-identical
# "computational efficiency of using NumPy to generate synthetic fractal-like
# structures ..." variants in the ring, rotation looped 4x) defeated raw-word
# Jaccard: verbose rewordings swap connective tissue while the content
# (numpy, fractal, efficiency, rendering) stays fixed, so overlap dipped under
# the 0.6 bar. Compare on CONTENT words and use CONTAINMENT, so a reworded
# superset/subset of the same attractor is still caught.
_THEME_STOPWORDS = frozenset({
    "the", "a", "an", "of", "to", "and", "or", "in", "on", "for", "with", "is",
    "are", "be", "how", "what", "why", "which", "does", "do", "using", "use",
    "used", "this", "that", "these", "those", "it", "its", "by", "as", "can",
    "could", "would", "should", "will", "between", "across", "from", "into",
    "than", "then", "some", "any", "other", "more", "most", "compare",
    "compared", "comparison", "versus", "vs", "against", "when", "where",
}
)


def _content_words(text: str) -> set:
    words = re.findall(r"[a-z0-9]+", _normalize(text).lower())
    return {w for w in words if len(w) > 2 and w not in _THEME_STOPWORDS}


def is_too_similar(candidate: str, recent: List[str], threshold: float = 0.6) -> bool:
    """Is candidate basically a recent theme reworded? Content-word gate that
    survives verbose rephrasing: strip stopwords/scaffolding, then flag when the
    smaller topic is mostly CONTAINED in a recent one (containment >= 0.7) or the
    content-word Jaccard clears 0.5. Genuinely different subjects share few
    content words, so they pass. A nudge to a free chooser, never a hard cage."""
    c = _content_words(candidate)
    if not c:
        return False
    for r in recent:
        rset = _content_words(r)
        if not rset:
            continue
        inter = len(c & rset)
        if not inter:
            continue
        containment = inter / min(len(c), len(rset))
        jaccard = inter / len(c | rset)
        if containment >= 0.7 or jaccard >= 0.5:
            return True
    return False


__all__ = ["record_abandoned", "recent_abandoned", "recent_abandoned_detail",
           "is_too_similar"]
