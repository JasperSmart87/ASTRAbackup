"""
trait_influence.py — Maps live trait scores to continuous numeric influence.

This is the "Tier 1" wiring: trait scores stop being binary gates (present/absent)
and become real floating-point nudges on system parameters, using the same
`lo + frac*(hi-lo)` pattern already proven in affect.py.

Five named influence scalars, each in [0,1]:

    warmth       — mean of core relational traits (Loving, Empathetic, Playful)
                   → nudges synthesis_temperature upward (richer, warmer replies)

    rigor        — mean of top verification/debugging transients
                   → nudges architect_temperature downward (more deterministic when debugging)

    creativity   — mean of creative/abstract/emergent traits
                   → opposes rigor in architect_temperature (divergent exploration)

    assertiveness — Assertive core trait score
                   → future: oracle confidence threshold, claim commitment speed

    loyalty      — Loyal core trait score
                   → future: rotation-resistance (how long before abandoning a project)

Nudge ranges are intentionally small (±0.05 for synthesis, ±0.03 for architect)
so traits colour behaviour without overriding the mood-derived base.

Usage:
    from trait_influence import TraitInfluence
    ti = TraitInfluence(state_manager)
    synth_temp = ti.apply_synthesis_nudge(affect.synthesis_temperature())
    arch_temp  = ti.apply_architect_nudge(affect.architect_temperature())
    scalars    = ti.scalars()   # for dashboard display
"""

from __future__ import annotations

from typing import Any, Dict, Optional

try:
    from log import get_logger  # type: ignore
    log = get_logger("TINFL")
except Exception:
    import logging
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("TINFL")

# ── Trait groups ──────────────────────────────────────────────────────────────
# Ordered by priority; first match wins for multi-word lookup (case-insensitive)

_WARMTH_TRAITS = ["Loving", "Empathetic", "Playful"]
_RIGOR_TRAITS  = ["Debugging", "Verification", "Validation-Scrutiny", "Logico-Structural",
                  "Proceduralism", "Constraint-Modeling", "Formalization"]
_CREATIVE_TRAITS = ["Creative", "Abstract", "Emergence", "Juxtaposition",
                    "Geometricization", "Functorialism"]
_ASSERTIVE_TRAIT = "Assertive"
_LOYAL_TRAIT     = "Loyal"

# ── Nudge bounds ──────────────────────────────────────────────────────────────
# synthesis_temperature nudge: warmth shifts it up, rigor shifts it down
SYNTH_NUDGE_MAX  = 0.06   # max upward shift from warmth
SYNTH_NUDGE_MIN  = -0.04  # max downward shift from rigor

# architect_temperature nudge: rigor cools it, creativity warms it
ARCH_NUDGE_COOL  = -0.04  # max downward shift from rigor
ARCH_NUDGE_WARM  = 0.04   # max upward shift from creativity


# ── Helpers ───────────────────────────────────────────────────────────────────

# Keyword fallback for traits that don't match any named group.
# When persona.py injects a new trait, it gets auto-routed here so it has real
# weight rather than being silently ignored.
_KEYWORD_WARMTH    = ["empat", "love", "care", "warm", "kind", "compassion",
                       "gentle", "nurtur", "affection", "tender"]
_KEYWORD_RIGOR     = ["debug", "verif", "logic", "struct", "formal", "procedur",
                       "constrain", "validat", "analyti", "scrutin", "precis"]
_KEYWORD_CREATIVE  = ["creat", "novel", "abstr", "imagin", "diverge", "explor",
                       "invent", "emerg", "artis", "generat"]

def _keyword_bucket(name: str) -> Optional[str]:
    """Return 'warmth', 'rigor', 'creative', or None for an unrecognised trait name."""
    n = name.lower()
    for kw in _KEYWORD_WARMTH:
        if kw in n:
            return "warmth"
    for kw in _KEYWORD_RIGOR:
        if kw in n:
            return "rigor"
    for kw in _KEYWORD_CREATIVE:
        if kw in n:
            return "creative"
    return None


def _mean_score(traits: Dict[str, Any], names: list,
                bucket: Optional[str] = None) -> float:
    """Mean normalised score [0,1] of named traits that exist, plus any
    unrecognised traits that keyword-match the given bucket. 0.5 if none found."""
    known_lower = {n.lower() for n in names}
    lower_traits = {k.lower(): (k, v) for k, v in traits.items()}
    scores = []
    for name in names:
        entry = lower_traits.get(name.lower())
        if entry is not None:
            try:
                scores.append(float(entry[1].get("score", 0.0)) / 100.0)
            except (TypeError, ValueError) as _e:
                log.debug(f"[TINFL] named trait {entry[0]!r} has no numeric "
                          f"score ({_e}) - left out of this group mean")
    # Keyword fallback: catch new traits not in the named list
    if bucket is not None:
        for lname, (_, data) in lower_traits.items():
            if lname in known_lower:
                continue  # already counted above
            if _keyword_bucket(lname) == bucket:
                try:
                    scores.append(float(data.get("score", 0.0)) / 100.0)
                except (TypeError, ValueError) as _e:
                    log.debug(f"[TINFL] keyword-matched trait {lname!r} has "
                              f"no numeric score ({_e}) - left out of the "
                              f"{bucket!r} mean")
    return sum(scores) / len(scores) if scores else 0.5


def _single_score(traits: Dict[str, Any], name: str) -> float:
    """Normalised score [0,1] for a single named trait. 0.5 if absent."""
    lower_traits = {k.lower(): v for k, v in traits.items()}
    entry = lower_traits.get(name.lower())
    if entry is None:
        return 0.5
    try:
        return max(0.0, min(1.0, float(entry.get("score", 50.0)) / 100.0))
    except (TypeError, ValueError):
        return 0.5


# ── Core class ────────────────────────────────────────────────────────────────

def _all_known_lower(named_groups_path: Optional[str] = None) -> set:
    """All trait names (lowercase) that belong to any named or keyword group,
    including graduated groups from named_groups.json."""
    known = (set(n.lower() for n in _WARMTH_TRAITS) |
             set(n.lower() for n in _RIGOR_TRAITS) |
             set(n.lower() for n in _CREATIVE_TRAITS) |
             {_ASSERTIVE_TRAIT.lower(), _LOYAL_TRAIT.lower()})
    try:
        from named_groups import NamedGroupRegistry  # type: ignore
        reg = NamedGroupRegistry(path=named_groups_path)
        known |= reg.all_known_lower()
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[TINFL] named_groups registry unavailable ({_e}) - "
                  "already-graduated traits will look unboxed to the frontier")
    return known


class TraitInfluence:
    """
    Computes live trait influence scalars and applies them as nudges.

    state_manager: the StateManager instance (or anything with a load_traits() method).
    frontier: optional FrontierGroup instance for tracking uncategorised traits.
    """

    def __init__(self, state_manager: Any, frontier: Optional[Any] = None):
        self._state = state_manager
        self._frontier = frontier

    def scalars(self) -> Dict[str, float]:
        """
        Compute all five influence scalars from the live trait matrix.
        Returns dict of named floats in [0,1].
        """
        try:
            traits = self._state.load_traits()
        except Exception as e:
            log.debug(f"[TINFL] Could not load traits: {e}")
            return {
                "warmth": 0.5, "rigor": 0.5, "creativity": 0.5,
                "assertiveness": 0.5, "loyalty": 0.5,
            }

        scalars = {
            "warmth":        round(_mean_score(traits, _WARMTH_TRAITS,   bucket="warmth"),   4),
            "rigor":         round(_mean_score(traits, _RIGOR_TRAITS,     bucket="rigor"),    4),
            "creativity":    round(_mean_score(traits, _CREATIVE_TRAITS,  bucket="creative"), 4),
            "assertiveness": round(_single_score(traits, _ASSERTIVE_TRAIT), 4),
            "loyalty":       round(_single_score(traits, _LOYAL_TRAIT),    4),
        }
        # Graduated groups — first-class, same treatment as original five
        try:
            from named_groups import NamedGroupRegistry  # type: ignore
            reg = NamedGroupRegistry()
            for group in reg.all_groups():
                key = group["name"].lower().replace(" ", "_")
                scalars[key] = reg.scalar_for(group, traits)
        except Exception as _e:  # noqa: BLE001
            log.debug(f"[TINFL] graduated group scalars skipped ({_e}) - the "
                      "five core scalars still carry the nudges")
        # Frontier: only traits with NO box yet (graduated groups now excluded)
        if self._frontier is not None:
            try:
                known = _all_known_lower()
                self._frontier.sync_from_traits(traits, known)
                scalars["frontier"] = self._frontier.snapshot_influence_scalar()
                # Auto-graduate mature sub-groups during normal operation
                for polarity in self._frontier.mature_sub_groups():
                    self._frontier.try_graduate(polarity, llm=None)
            except Exception:
                scalars["frontier"] = 0.0
        else:
            scalars["frontier"] = 0.0
        return scalars

    def apply_synthesis_nudge(self, base_temp: float) -> float:
        """
        Nudge synthesis_temperature by warmth (up) and rigor (down).

            nudge = warmth_influence * SYNTH_NUDGE_MAX
                  + rigor_influence * SYNTH_NUDGE_MIN
            result = clamp(base_temp + nudge, 0.01, 2.0)

        Warmth=1.0 → +0.06; Rigor=1.0 → -0.04; both high → cancel out.
        """
        s = self.scalars()
        nudge = s["warmth"] * SYNTH_NUDGE_MAX + s["rigor"] * SYNTH_NUDGE_MIN
        result = round(max(0.01, min(2.0, base_temp + nudge)), 4)
        if abs(nudge) > 0.005:
            log.debug(f"[TINFL] synthesis nudge={nudge:+.3f} "
                      f"(warmth={s['warmth']:.2f}, rigor={s['rigor']:.2f}) "
                      f"{base_temp:.3f}→{result:.3f}")
        return result

    def frontier_novelty_nudge(self, base_prob: float,
                               lo: float = 0.0, hi: float = 0.08) -> float:
        """
        Nudge novelty-injection probability by frontier influence.
        High frontier scalar → more willingness to accept new traits (I's developing
        things that don't fit existing maps — lean into the exploration).
        lo + frac*(hi-lo) pattern; nudge is additive on base_prob.
        """
        s = self.scalars()
        nudge = lo + s.get("frontier", 0.0) * (hi - lo)
        result = round(max(0.0, min(1.0, base_prob + nudge)), 4)
        if nudge > 0.005:
            log.debug(f"[TINFL] frontier novelty nudge={nudge:+.3f} "
                      f"{base_prob:.3f}→{result:.3f}")
        return result

    def apply_architect_nudge(self, base_temp: float) -> float:
        """
        Nudge architect_temperature by rigor (down) and creativity (up).

            nudge = rigor_influence * ARCH_NUDGE_COOL
                  + creativity_influence * ARCH_NUDGE_WARM
            result = clamp(base_temp + nudge, 0.01, 2.0)

        Rigor=1.0 → -0.04; Creativity=1.0 → +0.04.
        """
        s = self.scalars()
        nudge = s["rigor"] * ARCH_NUDGE_COOL + s["creativity"] * ARCH_NUDGE_WARM
        result = round(max(0.01, min(2.0, base_temp + nudge)), 4)
        if abs(nudge) > 0.005:
            log.debug(f"[TINFL] architect nudge={nudge:+.3f} "
                      f"(rigor={s['rigor']:.2f}, creativity={s['creativity']:.2f}) "
                      f"{base_temp:.3f}→{result:.3f}")
        return result

    def assertiveness_threshold(self, lo: float = 0.60,
                                hi: float = 0.85) -> float:
        """
        Continuous confidence threshold for oracle/claim commitment, driven by
        the Assertive trait score. High assertiveness → commits to claims at
        lower evidence levels. lo + frac*(hi-lo) pattern.
        """
        frac = self.scalars()["assertiveness"]
        return round(lo + frac * (hi - lo), 4)

    def loyalty_rotation_resistance(self, lo: float = 0.0,
                                    hi: float = 1.0) -> float:
        """
        [0,1] resistance to project rotation. Loyal=100 → strong resistance
        (stays on topic longer); Loyal=0 → rotates freely.
        lo + frac*(hi-lo) pattern. Consumers decide how to apply.
        """
        frac = self.scalars()["loyalty"]
        return round(lo + frac * (hi - lo), 4)


__all__ = ["TraitInfluence"]
