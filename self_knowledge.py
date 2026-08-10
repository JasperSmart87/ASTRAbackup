"""
self_knowledge.py — Phase C: Persona × Mirror cross-talk.

The self-knowledge gap is the discrepancy between:
  • Persona's LLM-judged trait scores ("I claim to be X")
  • Mirror's action-stream Beta posteriors ("I actually do Y")

When these diverge, ASTRA does not know herself well — her narrative is
misaligned with her behaviour.  This module computes a per-cluster gap,
surfaces it for the dashboard, and produces two downstream signals:

  1. self_trust_modifier  — fed into TrustGate so high-gap periods reduce
     the self_trust component (she should trust her own self-assessment less
     when it consistently diverges from what she does).

  2. gap_exploration_nudge — fed into omega.py exploration_pressure as a
     fourth tributary: not knowing yourself → try new things to find out.

Neither signal disrupts existing logic; both degrade to 0.0 if Mirror or
Persona data is absent.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Cluster map: Mirror tendency key → list of Persona trait name substrings
# (case-insensitive prefix/substring match)
# ---------------------------------------------------------------------------
_CLUSTERS: Dict[str, List[str]] = {
    "rigorous": [
        "debugging", "verification", "logico", "procedural",
        "constraint", "formali", "validation", "scrutin", "hyper-critique",
    ],
    "exploratory": [
        "creative", "abstract", "meta-architect", "topology", "topologic",
        "emergence", "juxtaposition", "geometri", "functor",
    ],
    "synthesist": [
        "meta-synth", "formali", "logico", "distil",
    ],
    "self_correcting": [
        "debugging", "error-to", "verification", "hyper-critique",
        "failure-deriv",
    ],
    "persistent": [
        "asserti", "procedural", "loyal",
    ],
    "deferent": [
        "loving", "empatheti", "loyal", "playful",
    ],
    "restorative": [
        # No direct persona match — gap is always NaN for this cluster
    ],
}

# Minimum Mirror samples before we trust the posterior enough to report a gap
_MIN_MIRROR_SAMPLES = 5

# Minimum Persona score sum (across matched traits) to consider persona side settled
_MIN_PERSONA_SCORE = 5.0


def _mirror_score(portrait_traits: Dict[str, Any], cluster_key: str) -> Optional[float]:
    """Return Mirror's Beta mean for the given cluster, or None if unsettled."""
    entry = portrait_traits.get(cluster_key)
    if entry is None:
        return None
    if entry.get("samples", 0) < _MIN_MIRROR_SAMPLES:
        return None
    return float(entry["score"])   # already a / (a+b) in [0,1]


def _persona_score(all_traits: Dict[str, Any], cluster_key: str) -> Optional[float]:
    """Return mean normalised score (0–1) for traits matching this cluster."""
    patterns = _CLUSTERS.get(cluster_key, [])
    if not patterns:
        return None
    matched: List[float] = []
    for name, data in all_traits.items():
        name_l = name.lower()
        if any(p in name_l for p in patterns):
            raw = data.get("score", 0.0) if isinstance(data, dict) else float(data)
            matched.append(float(raw) / 100.0)
    if not matched:
        return None
    if sum(s * 100 for s in matched) < _MIN_PERSONA_SCORE:
        return None
    return sum(matched) / len(matched)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

class SelfKnowledgeGap:
    """
    Stateless computation — construct per-call, no state of its own.
    Feed it a Mirror self_portrait dict and a Persona traits dict.
    """

    def __init__(
        self,
        portrait: Dict[str, Any],
        persona_traits: Dict[str, Any],
    ) -> None:
        self._portrait = portrait
        self._persona  = persona_traits

    def clusters(self) -> Dict[str, Dict[str, Any]]:
        """
        Per-cluster breakdown.  Returns a dict keyed by cluster name:
            mirror_score   : float | None   (None = unsettled)
            persona_score  : float | None
            gap            : float | None   (abs diff, 0-1; None = can't compute)
            over_claims    : bool | None    (persona > mirror)
        """
        portrait_traits = self._portrait.get("traits", {})
        result: Dict[str, Dict[str, Any]] = {}
        for key in _CLUSTERS:
            ms = _mirror_score(portrait_traits, key)
            ps = _persona_score(self._persona, key)
            if ms is not None and ps is not None:
                gap  = round(abs(ms - ps), 4)
                over = ps > ms
            else:
                gap  = None
                over = None
            result[key] = {
                "mirror_score":  round(ms, 4) if ms is not None else None,
                "persona_score": round(ps, 4) if ps is not None else None,
                "gap":           gap,
                "over_claims":   over,
            }
        return result

    def mean_gap(self) -> Optional[float]:
        """Mean gap across clusters where both sides are settled.  None if no data."""
        gaps = [v["gap"] for v in self.clusters().values() if v["gap"] is not None]
        if not gaps:
            return None
        return round(sum(gaps) / len(gaps), 4)

    def worst_cluster(self) -> Optional[Tuple[str, float]]:
        """(cluster_name, gap) for the highest gap, or None."""
        settled = {k: v for k, v in self.clusters().items() if v["gap"] is not None}
        if not settled:
            return None
        best = max(settled.items(), key=lambda x: x[1]["gap"])
        return (best[0], best[1]["gap"])

    def direction_bias(self) -> Optional[str]:
        """
        'over_claims'  — persona consistently above mirror (she thinks more of herself)
        'under_claims' — persona consistently below mirror
        'balanced'     — mixed
        None           — not enough settled clusters
        """
        settled = [v for v in self.clusters().values() if v["over_claims"] is not None]
        if not settled:
            return None
        over  = sum(1 for v in settled if v["over_claims"])
        under = len(settled) - over
        if over >= under * 2:
            return "over_claims"
        if under >= over * 2:
            return "under_claims"
        return "balanced"

    def self_trust_modifier(self) -> float:
        """
        A scalar in [0, 1] to multiply against the self_trust component in TrustGate.
        Large mean_gap → reduced modifier (her self-assessment is unreliable).
        No data → 1.0 (neutral, don't disturb existing logic).

        Mapping:  gap 0.0 → modifier 1.0
                  gap 0.3 → modifier 0.5
                  gap 0.6+ → modifier ~0.0
        """
        gap = self.mean_gap()
        if gap is None:
            return 1.0
        # Sigmoid-ish fall from 1.0 at gap=0 to 0.0 at gap=0.6
        modifier = max(0.0, 1.0 - (gap / 0.6))
        return round(modifier, 4)

    def gap_exploration_nudge(self, lo: float = 0.0, hi: float = 0.06) -> float:
        """
        Additive nudge to omega.py exploration_pressure.
        High self-knowledge gap → nudge up (try new behaviours to discover yourself).
        """
        gap = self.mean_gap()
        if gap is None:
            return 0.0
        return round(lo + gap * (hi - lo), 5)

    def snapshot(self) -> Dict[str, Any]:
        """Dashboard-ready summary dict."""
        return {
            "clusters":        self.clusters(),
            "mean_gap":        self.mean_gap(),
            "worst_cluster":   self.worst_cluster(),
            "direction_bias":  self.direction_bias(),
            "self_trust_mod":  self.self_trust_modifier(),
            "exploration_nudge": self.gap_exploration_nudge(),
        }
