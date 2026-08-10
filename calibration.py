"""
calibration.py — Bayesian Belief Calibration.  ★ NEW COGNITIVE CAPABILITY ★

In v1/v2 a belief was a label: TRUE, FALSE, or INCONCLUSIVE. The Jurist flipped that
label and the matter was settled. But a single web-trial is thin evidence to bet a
permanent belief on, and a label cannot represent the most important epistemic facts of
all: *how sure am I*, and *how surprised should I be by new evidence*.

This module replaces the label with a calibrated posterior. Every belief carries a
Beta(α, β) distribution over the proposition "this is true":

    • α accumulates the weight of supporting evidence,
    • β accumulates the weight of contradicting evidence,
    • confidence = α / (α + β)                      (the posterior mean)
    • uncertainty = variance of the Beta            (shrinks as evidence accumulates)

Three things fall out of this that the label could never give:

  1. EPISTEMIC HUMILITY THROUGH DECAY.  Evidence counts relax toward the prior over time
     (decay_toward_prior). A belief Astra has not re-examined in a long while slowly
     loses confidence and drifts back toward "I'm not sure" — exactly as it should. This
     is the belief-level analogue of the salience decay v3 already applies to memories.

  2. HYSTERESIS INSTEAD OF FLIP-FLOP.  verdict() maps the posterior back to the legacy
     TRUE/FALSE/INCONCLUSIVE strings (so the Vessel, dashboard and Jurist keep working),
     but with separate enter/exit bands. A belief must be *firmly* supported to become
     TRUE and must drop *well* below that to fall back — so a noisy trial can't whipsaw
     a settled belief.

  3. BAYESIAN SURPRISE.  surprise_of() returns how far a new observation would move the
     posterior — the natural, principled feed into the Oracle's single currency. Evidence
     that merely confirms what Astra already strongly believes is unsurprising; evidence
     that contradicts a confident belief is maximally surprising. The Jurist becomes a
     *source of graded surprise*, not a binary switch.

The module is intentionally dependency-free (pure math + json persistence) and therefore
fully unit-testable without a model, a database, or a network.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from dataclasses import dataclass
from typing import Dict, Optional
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io


try:  # prefer v3 logger, fall back so the file runs standalone
    from log import get_logger  # type: ignore

    log = get_logger("CALIBRATION")
except Exception:  # noqa: BLE001
    import logging

    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("CALIBRATION")
    if not hasattr(log, "warn"):
        log.warn = log.warning  # type: ignore[attr-defined]


@dataclass(frozen=True)
class CalibrationConfig:
    """Add to AstraConfig as `calibration: CalibrationConfig` to wire into config.py."""
    state_path: str = "beliefs.json"
    prior_alpha: float = 1.0          # Beta(1,1) = uniform = honest ignorance
    prior_beta: float = 1.0
    # Verdict bands with hysteresis. A belief becomes TRUE only above enter_true, and
    # only falls out of TRUE below exit_true (< enter_true). Symmetric for FALSE.
    enter_true: float = 0.75
    exit_true: float = 0.60
    enter_false: float = 0.25
    exit_false: float = 0.40
    # Decay: each call to decay_toward_prior shrinks the *excess* evidence over the prior
    # by this fraction, so confidence relaxes toward 0.5 if a belief is never refreshed.
    decay_rate: float = 0.05
    # Evidence weights cannot exceed this per observation (stops one loud trial dominating).
    max_evidence_weight: float = 5.0


class Belief:
    """A single proposition tracked as a Beta posterior."""

    __slots__ = ("statement", "alpha", "beta", "updated", "trials")

    def __init__(self, statement: str, alpha: float, beta: float,
                 updated: Optional[float] = None, trials: int = 0):
        self.statement = statement
        self.alpha = float(alpha)
        self.beta = float(beta)
        self.updated = updated if updated is not None else time.time()
        self.trials = trials

    # ── posterior read-outs ────────────────────────────────────────────────────
    @property
    def confidence(self) -> float:
        """Posterior mean P(true)."""
        return self.alpha / (self.alpha + self.beta)

    @property
    def uncertainty(self) -> float:
        """Variance of the Beta posterior; shrinks as evidence accumulates."""
        a, b = self.alpha, self.beta
        n = a + b
        return (a * b) / (n * n * (n + 1.0))

    @property
    def evidence_strength(self) -> float:
        """Total pseudo-observations behind this belief (excludes the unit prior)."""
        return (self.alpha - 1.0) + (self.beta - 1.0)

    def to_dict(self) -> dict:
        return {
            "statement": self.statement, "alpha": self.alpha, "beta": self.beta,
            "updated": self.updated, "trials": self.trials,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Belief":
        return cls(d["statement"], d["alpha"], d["beta"], d.get("updated"), d.get("trials", 0))


# ── Two-level trust (RFE-Core2 TrustLedger inspired) ─────────────────────────────
# A belief's credibility is not just "did the Jurist say TRUE" — it also depends on
# WHO supplied the claim. A web snippet, a user directive, Astra's own reflection,
# and a forged tool's output are not equally reliable, and their reliability should
# be *learned from outcomes*, not assumed. SourceLedger tracks a Beta posterior per
# source class; BeliefBook.observe() can scale evidence weight by source trust.
# "Weakest link": a claim is only as believable as the less-trusted of (source, symbol).
_KNOWN_SOURCES = ("web", "user", "self", "tool", "system")


def _canonical_source(source: Optional[str]) -> str:
    """Map a free-form provenance string to one of the known trust classes."""
    s = (source or "").strip().lower()
    if not s:
        return "system"
    if any(k in s for k in ("web", "search", "research", "artificer", "scrawl", "internet")):
        return "web"
    if any(k in s for k in ("user", "jasper", "directive", "operator")):
        return "user"
    if any(k in s for k in ("reflect", "subconscious", "dream", "introspect", "self")):
        return "self"
    if any(k in s for k in ("tool", "forge", "execute", "coder", "run")):
        return "tool"
    return "system"


class SourceLedger:
    """Per-source-class trust as a Beta posterior, learned from verified outcomes.

    A source starts mildly trusted (a gentle positive prior, except `user` which is
    trusted strongly by default — Jasper's directives are near-axiomatic). Each time
    one of its claims is later adjudicated, observe_outcome() raises α (verified) or
    β (refuted). weight_for() returns a multiplier in [floor, 1.0] used to scale how
    much a new claim from that source moves a belief.
    """

    # Default priors per source: (alpha, beta). user is trusted high; web is the
    # most skeptical (lots of noise); self/tool/system moderate.
    _PRIORS = {
        "user":   (8.0, 1.0),
        "self":   (2.0, 1.0),
        "tool":   (2.0, 1.0),
        "system": (2.0, 1.0),
        "web":    (1.5, 1.5),
    }

    def __init__(self, state_path: str = "source_trust.json", trust_floor: float = 0.25,
                 max_weight: float = 5.0, decay_rate: float = 0.02):
        self.state_path = state_path
        self.trust_floor = trust_floor
        self.max_weight = max_weight
        self.decay_rate = decay_rate
        self._lock = threading.RLock()
        self._ab: Dict[str, list] = {}
        self._load()
        # ensure every known source has a posterior
        with self._lock:
            for src in _KNOWN_SOURCES:
                if src not in self._ab:
                    self._ab[src] = list(self._PRIORS.get(src, (2.0, 1.0)))

    def _load(self) -> None:
        if not os.path.exists(self.state_path):
            return
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                self._ab = {k: list(v) for k, v in json.load(f).items()}
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not load source trust: {e}")

    def _persist(self) -> None:
        try:
            tmp = self.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._ab, f, indent=2)
            _durable_replace(tmp, self.state_path)
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not persist source trust: {e}")

    def trust(self, source: Optional[str]) -> float:
        """Posterior-mean reliability of a source class, in (0,1)."""
        src = _canonical_source(source)
        with self._lock:
            a, b = self._ab.get(src, self._PRIORS.get(src, (2.0, 1.0)))
        return a / (a + b)

    def weight_for(self, source: Optional[str]) -> float:
        """Evidence-weight multiplier for a claim from this source: [trust_floor, 1.0]."""
        return round(max(self.trust_floor, min(1.0, self.trust(source))), 4)

    def observe_outcome(self, source: Optional[str], verified: bool, weight: float = 1.0) -> None:
        """Update a source's trust from an adjudicated outcome (its claim verified or not)."""
        src = _canonical_source(source)
        w = max(0.0, min(weight, self.max_weight))
        with self._lock:
            ab = self._ab.setdefault(src, list(self._PRIORS.get(src, (2.0, 1.0))))
            if verified:
                ab[0] += w
            else:
                ab[1] += w
            self._persist()
            log.info(f"source[{src}] {'+' if verified else '-'}{w:.2f} "
                     f"→ trust={ab[0]/(ab[0]+ab[1]):.2f}")

    def decay_toward_prior(self) -> None:
        """Relax source trust toward its prior so stale reputations soften (call on consolidation)."""
        with self._lock:
            for src, ab in self._ab.items():
                pa, pb = self._PRIORS.get(src, (2.0, 1.0))
                ab[0] = pa + (ab[0] - pa) * (1.0 - self.decay_rate)
                ab[1] = pb + (ab[1] - pb) * (1.0 - self.decay_rate)
            self._persist()

    def snapshot(self) -> Dict[str, float]:
        with self._lock:
            return {src: round(a / (a + b), 4) for src, (a, b) in self._ab.items()}


class BeliefBook:
    """
    The calibrated ledger. Drop-in companion to the Vessel: key beliefs by the same id
    you store the memory under, and you gain a graded confidence the vector store can't.
    """

    def __init__(self, cfg: Optional[CalibrationConfig] = None,
                 source_ledger: Optional["SourceLedger"] = None):
        self.cfg = cfg or CalibrationConfig()
        self._lock = threading.RLock()
        self._beliefs: Dict[str, Belief] = {}
        # Optional two-level trust. When attached, evidence weight is scaled by the
        # supplying source's learned reliability (weakest-link). Backward compatible:
        # if None, behaviour is identical to before.
        self.source_ledger = source_ledger
        self._load()

    # ── persistence ────────────────────────────────────────────────────────────
    def _load(self) -> None:
        if not os.path.exists(self.cfg.state_path):
            return
        try:
            with open(self.cfg.state_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._beliefs = {k: Belief.from_dict(v) for k, v in data.items()}
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not load beliefs: {e}")

    def _persist(self) -> None:
        try:
            tmp = self.cfg.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({k: v.to_dict() for k, v in self._beliefs.items()}, f, indent=2)
            _durable_replace(tmp, self.cfg.state_path)
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not persist beliefs: {e}")

    # ── lifecycle ──────────────────────────────────────────────────────────────
    def ensure(self, belief_id: str, statement: str) -> Belief:
        with self._lock:
            b = self._beliefs.get(belief_id)
            if b is None:
                b = Belief(statement, self.cfg.prior_alpha, self.cfg.prior_beta)
                self._beliefs[belief_id] = b
                self._persist()
            return b

    def get(self, belief_id: str) -> Optional[Belief]:
        with self._lock:
            return self._beliefs.get(belief_id)

    # ── the Bayesian update ──────────────────────────────────────────────────────
    def observe(self, belief_id: str, statement: str, supporting: bool,
                weight: float = 1.0, source: Optional[str] = None) -> Belief:
        """
        Fold one piece of evidence into the posterior. `weight` is the strength of the
        evidence (e.g. Oracle's SurpriseReport.as_evidence_weight(), or a Jurist
        confidence). Supporting evidence raises α; contradicting evidence raises β.

        If a SourceLedger is attached and `source` is given, the weight is scaled by
        that source's learned reliability — a claim from a distrusted source moves the
        belief less (RFE "weakest-link" trust). The source's own trust is then nudged
        by whether this observation supported the proposition.
        """
        w = max(0.0, min(weight, self.cfg.max_evidence_weight))
        if self.source_ledger is not None and source is not None:
            w *= self.source_ledger.weight_for(source)
            try:
                self.source_ledger.observe_outcome(source, verified=supporting, weight=1.0)
            except Exception:  # noqa: BLE001
                pass
        with self._lock:
            b = self.ensure(belief_id, statement)
            if supporting:
                b.alpha += w
            else:
                b.beta += w
            b.trials += 1
            b.updated = time.time()
            self._persist()
            log.info(f"belief[{belief_id[:24]}] {'+' if supporting else '-'}{w:.2f} "
                     f"→ conf={b.confidence:.2f} (n={b.trials})")
            return b

    def observe_jurist(self, belief_id: str, statement: str, verdict: str,
                       weight: float = 2.0, source: Optional[str] = None) -> Belief:
        """
        Adapter for the existing Jurist. TRUE → supporting, FALSE → contradicting,
        INCONCLUSIVE → a tiny symmetric nudge that *adds uncertainty* without taking a
        side (so an inconclusive trial still counts as 'I looked', widening the posterior
        slightly rather than doing nothing).
        """
        v = (verdict or "").upper()
        if "TRUE" in v and "FALSE" not in v:
            return self.observe(belief_id, statement, supporting=True, weight=weight, source=source)
        if "FALSE" in v:
            return self.observe(belief_id, statement, supporting=False, weight=weight, source=source)
        # INCONCLUSIVE: nudge both sides equally — registers effort, lowers no confidence.
        with self._lock:
            b = self.ensure(belief_id, statement)
            half = min(weight, self.cfg.max_evidence_weight) * 0.5
            b.alpha += half
            b.beta += half
            b.trials += 1
            b.updated = time.time()
            self._persist()
            return b

    # ── Bayesian surprise: the feed into the Oracle ────────────────────────────────
    def surprise_of(self, belief_id: str, supporting: bool, weight: float = 1.0) -> float:
        """
        How surprising would this observation be, in [0,1], GIVEN the current posterior?
        Confirming a confident belief ≈ 0; contradicting a confident belief ≈ 1. Computed
        without mutating state, so the Oracle can ask before deciding to act on it.

        We use the absolute shift in posterior mean that the observation would cause,
        scaled by how confident we already were in the opposite direction.
        """
        with self._lock:
            b = self._beliefs.get(belief_id)
            if b is None:
                return 0.5  # a brand-new belief: maximally open, moderately surprising
            w = max(0.0, min(weight, self.cfg.max_evidence_weight))
            before = b.confidence
            if supporting:
                after = (b.alpha + w) / (b.alpha + b.beta + w)
            else:
                after = b.alpha / (b.alpha + b.beta + w)
            shift = abs(after - before)
        # Contradiction of a strong prior belief is the most surprising thing possible.
        directional = (1.0 - before) if supporting else before
        return round(min(1.0, 0.5 * (shift * 4.0) + 0.5 * directional), 4)

    # ── epistemic humility ────────────────────────────────────────────────────────
    def decay_toward_prior(self, belief_id: Optional[str] = None) -> None:
        """
        Relax evidence back toward the prior. Call from the dream consolidation pass for
        every belief (belief_id=None) so unrefreshed convictions soften over time.
        """
        with self._lock:
            targets = ([self._beliefs[belief_id]] if belief_id and belief_id in self._beliefs
                       else list(self._beliefs.values()))
            r = self.cfg.decay_rate
            pa, pb = self.cfg.prior_alpha, self.cfg.prior_beta
            for b in targets:
                b.alpha = pa + (b.alpha - pa) * (1.0 - r)
                b.beta = pb + (b.beta - pb) * (1.0 - r)
            self._persist()

    # ── legacy bridge: posterior → TRUE/FALSE/INCONCLUSIVE with hysteresis ─────────
    def verdict(self, belief_id: str, previous: Optional[str] = None) -> str:
        """
        Map the posterior back to the legacy string verdict for the Vessel/dashboard.
        `previous` enables hysteresis: pass the last verdict to prevent flip-flopping.
        """
        b = self.get(belief_id)
        if b is None:
            return "INCONCLUSIVE"
        c = b.confidence
        prev = (previous or "").upper()
        if prev == "TRUE":
            return "TRUE" if c >= self.cfg.exit_true else self._fresh_verdict(c)
        if prev == "FALSE":
            return "FALSE" if c <= self.cfg.exit_false else self._fresh_verdict(c)
        return self._fresh_verdict(c)

    def _fresh_verdict(self, c: float) -> str:
        if c >= self.cfg.enter_true:
            return "TRUE"
        if c <= self.cfg.enter_false:
            return "FALSE"
        return "INCONCLUSIVE"

    def snapshot(self, belief_id: str) -> Optional[dict]:
        b = self.get(belief_id)
        if b is None:
            return None
        return {
            "statement": b.statement,
            "confidence": round(b.confidence, 4),
            "uncertainty": round(b.uncertainty, 5),
            "evidence_strength": round(b.evidence_strength, 3),
            "trials": b.trials,
            "verdict": self._fresh_verdict(b.confidence),
        }


__all__ = ["BeliefBook", "Belief", "CalibrationConfig", "SourceLedger"]
