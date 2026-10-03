"""
loop_fine.py -- an escalating FINE for repeating behaviour (Jasper, 2026-07-14).

Diagnosis (18:17 run): RESEARCH reliably scored ~0.70 while a syntax-errored EXPERIMENT
scored ~0.35, so the bandit correctly learned that looping is the safe move -- she
re-ran the SAME concept (reworded to dodge the exact-match cap) ~30 times in one hour.
A one-off clamp is not enough: repetition has to get *more* painful the longer it goes.

This module turns a detected loop into a fine that DEEPENS with the streak. The fine is
subtracted from the cycle's critic ground-truth (and the logged reward), so in
advantage mode the looping (context, arm) takes an escalating negative advantage every
time it repeats -- the arm becomes unattractive fast.

Design decisions (Jasper):
  * CONCEPT-level, not byte-level: reworded-but-same-idea repeats count (glue words
    stripped via command_model's shared tokenizer), because rewording WAS the dodge.
  * SPARE productive retries: a repeat that SUCCEEDS is never fined and RESETS that
    concept's streak, so legitimate iteration (READ->PATCH->re-READ on a live repair,
    or a genuinely new line of research) is not punished. Two repeats are always free
    (threshold=3); the fine only bites once something is truly circling.

Kill-switch: OFF unless ASTRA_LOOP_FINE=1 (risky-behaviour default per the AASI plan).
All constants are CONFIG.loop_fine.* with getattr fallbacks so ASTRA can see/tune them.
Best-effort throughout: any failure yields "no fine", never a broken cycle.
"""
from __future__ import annotations

import os
import re
from collections import deque
from typing import Any

try:
    from config import CONFIG
except Exception:  # noqa: BLE001
    CONFIG = None


def _cfg(key: str, default):
    try:
        return getattr(getattr(CONFIG, "loop_fine", None), key, default)
    except Exception:  # noqa: BLE001
        return default


def enabled() -> bool:
    """OFF by default; enable per-run with ASTRA_LOOP_FINE=1 (set in run_astra.bat)."""
    return os.environ.get("ASTRA_LOOP_FINE", "0") == "1"


_WORD = re.compile(r"[a-z]+")


def _tokens(payload) -> set:
    """Content tokens (glue-stripped). Reuse command_model's tokenizer so 'same idea'
    means the same thing here as it does in the research-novelty gate."""
    try:
        from command_model import _web_query_tokens
        return set(_web_query_tokens(payload))
    except Exception:  # noqa: BLE001
        return {t for t in _WORD.findall(str(payload).lower()) if len(t) > 3}


def concept_sig(command) -> tuple:
    """(VERB, frozenset(content_tokens)) -- order-independent so a reworded payload
    with the same concepts hashes to the same idea."""
    s = str(command or "").strip()
    if ":" in s:
        verb = s.split(":", 1)[0].strip().upper()
        payload = s.split(":", 1)[1]
    else:
        verb = (s.split() or [""])[0].upper()
        payload = ""
    return (verb, frozenset(_tokens(payload)))


def _same_concept(a: tuple, b: tuple, jaccard: float) -> bool:
    va, sa = a
    vb, sb = b
    if va != vb:
        return False
    if not sa and not sb:
        return True                     # both payload-less (e.g. SLEEP) -> same act
    if not sa or not sb:
        return False
    inter = len(sa & sb)
    union = len(sa | sb)
    return union > 0 and inter / union >= jaccard


def fine_for_level(level: int) -> float:
    """The reward/ground-truth fine for an escalation level (>=1)."""
    if level <= 0:
        return 0.0
    return min(float(_cfg("step", 0.20)) * level, float(_cfg("cap", 1.0)))


class LoopTracker:
    """Per-core rolling memory of recent concept signatures. observe() returns the
    escalation LEVEL for the current command (0 = no fine) and records it."""

    def __init__(self):
        self.recent: deque = deque(maxlen=int(_cfg("window", 12)))

    def observe(self, command, productive: bool) -> int:
        if not enabled():
            return 0
        try:
            sig = concept_sig(command)
            jac = float(_cfg("jaccard", 0.6))
            thr = int(_cfg("threshold", 3))
            if productive:
                # spare the retry AND reset this concept's streak so a genuine advance
                # wipes the slate -- legitimate iteration never accrues a fine.
                self.recent = deque(
                    (s for s in self.recent if not _same_concept(sig, s, jac)),
                    maxlen=self.recent.maxlen)
                return 0
            occ = 1 + sum(1 for s in self.recent if _same_concept(sig, s, jac))
            self.recent.append(sig)
            if occ < thr:
                return 0
            level = occ - thr + 1
            return min(level, int(_cfg("max_level", 4)))
        except Exception:  # noqa: BLE001
            return 0


__all__ = ["enabled", "concept_sig", "fine_for_level", "LoopTracker"]
