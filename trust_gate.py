"""
trust_gate.py — Combines interlocutor trust + self-trust into one gate value.

    trust_gate = w_ext * interlocutor_trust + w_self * self_trust

This gate is a multiplier on identity drift:
    effective_boost = boost * trust_gate
    effective_decay = decay * (2 - trust_gate)   # low trust → extra rigidity

Self-trust is derived from Mirror's self-surprise history:
    - Converging / low-variance surprise  → self_trust → 1.0 (allow drift)
    - Erratic / high-variance surprise    → self_trust → 0.0 (stay rigid)

If Mirror is unavailable, self_trust falls back to SELF_TRUST_FALLBACK (0.7)
so the gate degrades gracefully without crashing anything.

Usage:
    from trust_gate import TrustGate
    gate = TrustGate(interlocutor_trust_tracker)
    value = gate.compute("jasper", mirror=mirror_instance)
    # value in [0, 1]; multiply boosts by it before applying
"""

from __future__ import annotations

import math
from typing import Any, Optional

try:
    from log import get_logger  # type: ignore
    log = get_logger("TGATE")
except Exception:
    import logging
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("TGATE")
    if not hasattr(log, "warn"):
        log.warn = log.warning  # type: ignore[attr-defined]


# ── Optional Phase C import ──────────────────────────────────────────────────
try:
    from self_knowledge import SelfKnowledgeGap as _SKG
    _SKG_AVAILABLE = True
except Exception:
    _SKG_AVAILABLE = False

# ── Weights ───────────────────────────────────────────────────────────────────

# How much each component contributes to the gate.
# They sum to 1.0. Tune here; behaviour degrades gracefully if mirror absent.
W_INTERLOCUTOR = 0.5
W_SELF = 0.5

# Used when Mirror is unavailable — slightly permissive neutral.
SELF_TRUST_FALLBACK = 0.7

# Window of recent self-surprise reports used for variance calculation.
SELF_SURPRISE_WINDOW = 20

# Variance above which self-trust collapses toward 0 (high surprise variance
# = she's being yanked around between sessions).
HIGH_VARIANCE_CEILING = 0.08

# Variance below which self-trust approaches 1 (surprise is settling).
LOW_VARIANCE_FLOOR = 0.005


# ── Self-trust derivation ─────────────────────────────────────────────────────

def _self_trust_from_mirror(mirror: Any) -> float:
    """
    Derive self-trust from Mirror's self-surprise history.

    Mirror stores SelfSurpriseReport objects. We extract the magnitude
    field from recent reports and compute variance. Low-variance convergence
    = high self-trust. High-variance erratic = low self-trust.

    Returns float in [0, 1].
    """
    try:
        # Mirror keeps reports in a deque; try several attribute names
        history = None
        for attr in ("_history", "history", "_reports", "reports",
                      "_surprise_history", "surprise_history"):
            if hasattr(mirror, attr):
                history = getattr(mirror, attr)
                break

        if history is None:
            log.debug("[TGATE] Mirror has no recognised history attribute — "
                      "using self_trust fallback")
            return SELF_TRUST_FALLBACK

        # Extract magnitude values
        magnitudes = []
        for report in list(history)[-SELF_SURPRISE_WINDOW:]:
            for field in ("magnitude", "surprise", "value", "delta"):
                val = getattr(report, field, None)
                if val is None and isinstance(report, dict):
                    val = report.get(field)
                if val is not None:
                    try:
                        magnitudes.append(float(val))
                    except (TypeError, ValueError) as _e:
                        print(f"[trust_gate.py] suppressed: {_e}", flush=True)
                    break

        if len(magnitudes) < 3:
            log.debug(f"[TGATE] Only {len(magnitudes)} surprise samples — "
                      f"using self_trust fallback")
            return SELF_TRUST_FALLBACK

        mean = sum(magnitudes) / len(magnitudes)
        variance = sum((x - mean) ** 2 for x in magnitudes) / len(magnitudes)

        # Map variance onto [0,1] self-trust: low var → 1, high var → 0
        if variance <= LOW_VARIANCE_FLOOR:
            self_trust = 1.0
        elif variance >= HIGH_VARIANCE_CEILING:
            self_trust = 0.0
        else:
            # Linear interpolation in log space for smoother gradient
            span = HIGH_VARIANCE_CEILING - LOW_VARIANCE_FLOOR
            frac = (variance - LOW_VARIANCE_FLOOR) / span
            self_trust = 1.0 - frac

        log.debug(f"[TGATE] self_trust={self_trust:.3f} "
                  f"(var={variance:.4f}, n={len(magnitudes)})")
        return round(max(0.0, min(1.0, self_trust)), 4)

    except Exception as e:
        log.debug(f"[TGATE] self_trust derivation failed: {e} — using fallback")
        return SELF_TRUST_FALLBACK


# ── Gate ─────────────────────────────────────────────────────────────────────

class TrustGate:
    """
    Computes the combined trust gate for a given interlocutor.

        gate = W_INTERLOCUTOR * interlocutor_trust + W_SELF * self_trust

    Both components are in [0,1], so gate is in [0,1].

    A gate near 1.0 → full drift expression allowed.
    A gate near 0.0 → traits are rigid; drift suppressed; decay also slowed.
    """

    def __init__(self, interlocutor_trust):
        """
        interlocutor_trust: InterlocutorTrust instance (from interlocutor_trust.py)
        """
        self._itrust = interlocutor_trust

    def compute(self, iid: str, mirror: Optional[Any] = None,
                w_interlocutor: float = W_INTERLOCUTOR,
                w_self: float = W_SELF) -> float:
        """
        Compute trust gate for interlocutor `iid`.

        mirror: the SelfModel / Mirror instance (optional — degrades gracefully).
        Returns float in [0, 1].
        """
        ext_trust = self._itrust.trust(iid)

        if mirror is not None:
            self_trust = _self_trust_from_mirror(mirror)
        else:
            self_trust = SELF_TRUST_FALLBACK

        # Phase C: reduce self_trust when Persona ↔ Mirror gap is large
        if _SKG_AVAILABLE and mirror is not None:
            try:
                portrait = mirror.self_portrait()
                persona_traits = {}
                try:
                    import json as _j, os as _o
                    _tp = _o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "traits.json")
                    _raw = open(_tp, "rb").read()
                    persona_traits, _ = _j.JSONDecoder().raw_decode(
                        _raw.decode("utf-8", errors="replace").rstrip("\x00"))
                except Exception as _e:
                    print(f"[trust_gate.py] suppressed: {_e}", flush=True)
                if persona_traits:
                    _skg = _SKG(portrait, persona_traits)
                    self_trust = round(self_trust * _skg.self_trust_modifier(), 4)
                    log.debug(f"[TGATE] Phase C modifier={_skg.self_trust_modifier():.3f} "
                              f"→ adjusted self_trust={self_trust:.3f}")
            except Exception as _e:
                log.debug(f"[TGATE] Phase C self_trust_modifier skipped: {_e}")

        gate = w_interlocutor * ext_trust + w_self * self_trust
        gate = round(max(0.0, min(1.0, gate)), 4)

        log.debug(f"[TGATE] {iid}: gate={gate:.3f} "
                  f"(ext={ext_trust:.3f}, self={self_trust:.3f})")
        return gate

    def apply_to_boost(self, boost: float, gate: float) -> float:
        """Scale a trait reinforcement boost by the trust gate."""
        return boost * gate

    def apply_to_decay(self, decay: float, gate: float) -> float:
        """
        Scale a trait decay rate inversely by trust gate.
        Low trust → decay slowed (traits held rigid).
        gate=1.0 → normal decay
        gate=0.0 → decay halved
        """
        return decay * (0.5 + 0.5 * gate)

    def snapshot(self, iid: str, mirror: Optional[Any] = None) -> dict:
        """Dashboard-friendly snapshot of all gate components."""
        ext_trust = self._itrust.trust(iid)
        self_trust = _self_trust_from_mirror(mirror) if mirror else SELF_TRUST_FALLBACK
        gate = round(W_INTERLOCUTOR * ext_trust + W_SELF * self_trust, 4)
        snap = {
            "gate": gate,
            "interlocutor_trust": round(ext_trust, 4),
            "self_trust": round(self_trust, 4),
            "w_interlocutor": W_INTERLOCUTOR,
            "w_self": W_SELF,
        }
        # Phase C summary
        if _SKG_AVAILABLE and mirror is not None:
            try:
                import json as _j, os as _o
                _tp = _o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "traits.json")
                _raw = open(_tp, "rb").read()
                persona_traits, _ = _j.JSONDecoder().raw_decode(
                    _raw.decode("utf-8", errors="replace").rstrip("\x00"))
                _skg = _SKG(mirror.self_portrait(), persona_traits)
                snap["self_knowledge"] = _skg.snapshot()
            except Exception as _e:
                print(f"[trust_gate.py] suppressed: {_e}", flush=True)
        return snap


__all__ = ["TrustGate", "SELF_TRUST_FALLBACK"]
