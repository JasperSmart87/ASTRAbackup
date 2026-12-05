"""
mirror.py — The Self-Model.  ★ THE MAGNUM OPUS CAPSTONE OF v3-Ω ★

Thesis
------
v3-Ω already gave Astra a Predictive Oracle: a single quantity, prediction-error about the
WORLD, that drives mood, salience, calibration, efficacy, exploration. v2 *recorded* what
happened; v3-Ω *expected*, and learned from the gap.

The Mirror closes the only remaining half of that loop. It is the organ that predicts
HERSELF:

    BEFORE the Architect command runs, the Mirror commits — in writing — to what it
    expects ASTRA HERSELF to do (which intervention arm I will choose, which Architect
    verb I will emit, what reward I will earn). AFTER the cycle, it reconciles its
    self-prediction against what I actually did, and emits a SelfSurpriseReport.

That report becomes a *sibling* currency to the Oracle's:

    • The Oracle is surprise about the WORLD. Pleasant surprise lifts mood. Unpleasant
      surprise (confident-and-wrong) raises arousal and depresses valence.
    • The Mirror is surprise about the SELF. Pleasant self-surprise (acting *better* than
      I predicted) earns growth credit. Unpleasant self-surprise (acting *worse* than
      I predicted) flags self-misalignment — the substrate for genuine self-correction.

What that buys, that v3-Ω did not have
--------------------------------------
1. SELF-KNOWLEDGE THAT IS *OBSERVATIONAL*, NOT JUDGED.
   persona.py describes traits the LLM *says* I have. identity.py tracks how those
   *judged* traits drift over time. The Mirror tracks what I *actually does* — a Beta
   posterior per behavioral tendency, learned only from my own action stream. It is the
   first piece of self-description in the system that doesn't pass through an LLM judge.

2. META-QUESTIONS AS FIRST-CLASS RESEARCH.
   When self-surprise stays elevated for a full window, the Mirror surfaces a meta-question
   ("Why do I keep choosing X when I expect Y of myself?"). Wired through the Research
   Agent (paper.py), self-surprise becomes a *claim about myself* the paper can examine,
   with evidence and an honest confidence — the same epistemics I apply to the world.

3. A POLICY-INDEPENDENT WITNESS.
   Mirror has no opinion about what I *should* do; only about what I *will* do. That
   independence is the load-bearing property: it makes self-surprise a real signal, not a
   self-reinforcing prediction of its own policy. Without it, a self-model collapses to a
   tautology. With it, the agent can be surprised by myself in a way that is meaningful.

Design discipline
-----------------
* Pure stdlib. No LLM call anywhere on the cognitive hot-path — the prediction is a
  count-based posterior over the action stream, learned online, that degrades gracefully
  to a uniform prior on day one. Same epistemic shape as calibration.py.
* Atomic write (tempfile → flush+fsync → os.replace), mirroring state._atomic_write_json,
  so a crashed write never NUL-corrupts the state file (the Aurora-loop hazard).
* Defensive everywhere: every public method swallows internals to a documented sentinel,
  never blocks the cognitive loop — matches the Omega facade's no-op ethos.
* Composable but not coupled: takes the same `query_lm`-style injection only if a caller
  *opts in* to LLM-grounded narration (off by default). The math runs without it.
* Honest about its priors. is_settled() requires a real sample budget before
  self_portrait() reports "this is who I am" — youth says "I do not know myself yet."
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io


# ── config / logging: prefer the v3 singletons, fall back so we run standalone ────────
try:  # pragma: no cover - exercised implicitly by environment
    from log import get_logger  # type: ignore

    log = get_logger("MIRROR")
except Exception:  # noqa: BLE001
    import logging

    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("MIRROR")
    if not hasattr(log, "warn"):  # match the v3 logger surface
        log.warn = log.warning  # type: ignore[attr-defined,method-assign]


# The Architect verb vocabulary that the Mirror predicts over. Sourced from
# command_model.KNOWN_VERBS so the two stay in sync when verbs are added. Falls back to a
# hard-coded snapshot if command_model isn't importable (e.g. unit tests in isolation).
try:
    from command_model import KNOWN_VERBS as _CM_KNOWN_VERBS  # type: ignore
    from command_model import canonicalize_verb as _canonicalize_verb  # type: ignore
    _DEFAULT_VERBS = tuple(sorted(_CM_KNOWN_VERBS))
except Exception:  # noqa: BLE001
    _DEFAULT_VERBS = (
        "CITE", "CONCEIVE", "CONTINUITY", "DEBUG", "DELETE", "DISTILL", "DOCS",
        "DRAFT", "ENSHRINE", "EXECUTE_TOOL", "EXPERIMENT", "FORGE", "GOAL",
        "GREP", "HYPOTHESIZE", "INSTALL", "LINT", "PATCH", "PYTHON", "READ",
        "RECORD", "REFLECT", "RESEARCH", "RESTORE", "RUN", "SEARCH",
        "SYNTHESIZE", "TEST", "VERIFY", "VIEW", "WANT", "WHISPER", "WRITE",
    )

# Default efficacy arm vocabulary. Matches efficacy.EfficacyPolicy.default_arms() —
# imported lazily to avoid a hard dep at module load.
_DEFAULT_ARMS = (
    "PUSH_FORWARD", "BREAK_LOOP", "EXPLORE_LATERAL",
    "CONSOLIDATE", "REST", "ASK_FOR_HELP",
)

# Behavioral tendencies the self-portrait surfaces. Each is a Beta posterior over a
# binary indicator the Mirror reads off the action stream. The mapping is deliberate
# (one-line predicates), so the portrait is fully transparent.
_TENDENCY_PREDICATES = {
    # name           : (predicate over (arm, verb, reward, situation))
    "persistent":     lambda a, v, r, s: a == "PUSH_FORWARD" and s.get("is_stuck"),
    "exploratory":    lambda a, v, r, s: a in ("EXPLORE_LATERAL", "BREAK_LOOP"),
    "rigorous":       lambda a, v, r, s: v in ("VERIFY", "EXPERIMENT", "TEST"),
    "self_correcting": lambda a, v, r, s: v in ("DEBUG", "PATCH"),
    "synthesist":     lambda a, v, r, s: v in ("SYNTHESIZE", "DRAFT", "DISTILL"),
    "deferent":       lambda a, v, r, s: a == "ASK_FOR_HELP",
    "restorative":    lambda a, v, r, s: a in ("REST", "CONSOLIDATE"),
}


@dataclass(frozen=True)
class SelfModelConfig:
    """Add to AstraConfig as `mirror: SelfModelConfig` to wire into config.py."""
    state_path: str = "mirror_state.json"
    # Laplace smoothing on the count-based action posterior (per arm, per verb).
    # Higher => more uncertain on day one, harder to commit to a confident prediction.
    smoothing: float = 0.5
    # Per-cycle exponential discount on stale counts so the self-model forgets old
    # habits at the same kind of rate the bandit does (efficacy.forget_rate=0.05).
    forget_rate: float = 0.08
    # Cap on accumulated mass per category, so a long-held habit stays dislodgeable —
    # mirrors efficacy._clamp_evidence's mean-preserving rescale.
    max_evidence: float = 30.0
    # Confidence weighting on self-surprise: being CONFIDENT and wrong about oneself
    # hurts more than being unsure and wrong, matching the Oracle's discipline.
    confidence_floor: float = 0.40
    # How many recent SelfSurpriseReports to keep for regime + meta-question logic.
    history_window: int = 20
    # Persistent self-surprise: window of last-N reports must average ≥ this magnitude
    # before meta_question() will fire. Stops single noisy cycles spawning questions.
    persistent_threshold: float = 0.45
    persistent_window: int = 6
    # Settledness: self_portrait() flags trait values as "tentative" until a tendency
    # has been observed at least this many times.
    settled_samples: int = 10
    # Reward EMA alpha. Same family as oracle's baseline_alpha, applied per situation
    # bucket so reward predictions track the regime, not the lifetime average.
    reward_alpha: float = 0.20


@dataclass
class SelfPrediction:
    """The Mirror's committed forecast about what ASTRA will do this cycle."""
    cycle_id: str
    predicted_arm: str
    arm_distribution: Dict[str, float]      # post-smoothing posterior over arms
    predicted_verb: str
    verb_distribution: Dict[str, float]     # post-smoothing posterior over verbs
    predicted_reward: float                 # situation-conditional reward expectation
    confidence: float                       # ∈ [0,1]; max(arm_dist) * settled-factor
    situation_key: str                      # the bucket the prediction was drawn from
    timestamp: float = field(default_factory=time.time)


@dataclass
class SelfSurpriseReport:
    """The reconciliation outcome: how wrong the Mirror was about the SELF."""
    cycle_id: str
    arm_match: bool
    verb_match: bool
    reward_error: float                     # |predicted - actual| ∈ [0,1]
    magnitude: float                        # ∈ [0,1]; the headline number
    valence: float                          # signed: +ve when actual reward > predicted
    confidence_at_prediction: float
    actual_arm: str
    actual_verb: str
    actual_reward: float
    timestamp: float = field(default_factory=time.time)


# ───────────────────────────── persistence helpers ────────────────────────────────────
def _atomic_write_text(path: str, text: str) -> None:
    """Write `text` to `path` atomically. Mirrors state._atomic_write_json's discipline:
    tempfile in the same directory → flush+fsync → os.replace. Crashed writes leave the
    original byte-intact (NEVER NUL-padded — the Aurora-loop class of corruption)."""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(prefix=".mirror_", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass  # best-effort on platforms where fsync isn't meaningful
        _durable_replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _normalize(counts: Dict[str, float]) -> Dict[str, float]:
    total = sum(counts.values())
    if total <= 0:
        n = max(1, len(counts))
        return {k: 1.0 / n for k in counts}
    return {k: v / total for k, v in counts.items()}


def _argmax(d: Dict[str, float]) -> Tuple[str, float]:
    if not d:
        return "", 0.0
    k, v = max(d.items(), key=lambda kv: kv[1])
    return k, float(v)


# ───────────────────────────── the self-model ────────────────────────────────────────
class SelfModel:
    """Count-based, situation-conditional posterior over (arm, verb, reward) for the
    next cycle, plus a Beta-tracked self-portrait. Pure stdlib, defensive everywhere."""

    def __init__(
        self,
        *,
        cfg: Optional[SelfModelConfig] = None,
        arm_names: Optional[Iterable[str]] = None,
        verb_names: Optional[Iterable[str]] = None,
    ) -> None:
        self.cfg = cfg or SelfModelConfig()
        self.arm_names: Tuple[str, ...] = tuple(arm_names) if arm_names else _DEFAULT_ARMS
        self.verb_names: Tuple[str, ...] = tuple(verb_names) if verb_names else _DEFAULT_VERBS
        self._lock = threading.RLock()

        # Per situation bucket, accumulated soft-counts of (arm, verb). Reward = EMA.
        self._arm_counts: Dict[str, Dict[str, float]] = {}
        self._verb_counts: Dict[str, Dict[str, float]] = {}
        self._reward_ema: Dict[str, float] = {}
        self._reward_seen: Dict[str, int] = {}

        # Beta posteriors per behavioral tendency. (alpha-like, beta-like) where alpha
        # accumulates "tendency exhibited" weight and beta accumulates "did not exhibit".
        self._tendency: Dict[str, List[float]] = {
            name: [1.0, 1.0] for name in _TENDENCY_PREDICATES
        }
        self._tendency_n: Dict[str, int] = {name: 0 for name in _TENDENCY_PREDICATES}

        # Rolling history of SelfSurpriseReports for regime + persistent-surprise logic.
        self._history: List[SelfSurpriseReport] = []
        self._pending: Dict[str, SelfPrediction] = {}     # cycle_id → prediction
        self._meta_questions_emitted: List[str] = []      # idempotency (so we don't
        #                                                   repeat the same question)

        self._load()

    # ── public API ────────────────────────────────────────────────────────────────────
    def predict_self(
        self,
        cycle_id: str,
        *,
        situation: Optional[Dict[str, Any]] = None,
    ) -> SelfPrediction:
        """Commit, in writing, to what ASTRA will do this cycle. Returns a SelfPrediction
        to hand back into reconcile_self() once the action has run. Never raises into the
        cognitive loop: a failed prediction degrades to a uniform prior."""
        situation = dict(situation or {})
        key = self._situation_key(situation)

        with self._lock:
            try:
                arm_dist = self._posterior(self._arm_counts.get(key, {}), self.arm_names)
                verb_dist = self._posterior(self._verb_counts.get(key, {}), self.verb_names,
                                            prior=self._global_verb_marginal())
                arm, arm_p = _argmax(arm_dist)
                verb, verb_p = _argmax(verb_dist)
                reward = self._reward_ema.get(key, 0.5)
                # Confidence: peak posterior probability, scaled down while the
                # situation bucket is still young (Laplace + lived samples).
                n_seen = self._reward_seen.get(key, 0)
                settled = min(1.0, n_seen / max(1, self.cfg.settled_samples))
                confidence = round(max(arm_p, verb_p) * (0.5 + 0.5 * settled), 4)
            except Exception as e:  # noqa: BLE001
                log.warn(f"predict_self degraded to uniform prior: {e}")
                arm_dist = {a: 1.0 / len(self.arm_names) for a in self.arm_names}
                verb_dist = {v: 1.0 / len(self.verb_names) for v in self.verb_names}
                arm, verb = self.arm_names[0], "WRITE"
                reward, confidence = 0.5, 0.25

            pred = SelfPrediction(
                cycle_id=cycle_id,
                predicted_arm=arm,
                arm_distribution=arm_dist,
                predicted_verb=verb,
                verb_distribution=verb_dist,
                predicted_reward=round(float(reward), 4),
                confidence=confidence,
                situation_key=key,
            )
            self._pending[cycle_id] = pred
            return pred

    def reconcile_self(
        self,
        prediction: SelfPrediction,
        *,
        actual_arm: Optional[str] = None,
        actual_verb: Optional[str] = None,
        actual_reward: Optional[float] = None,
        action_log: Optional[str] = None,
        situation: Optional[Dict[str, Any]] = None,
    ) -> SelfSurpriseReport:
        """Close the loop. Pass the actual arm/verb/reward — or an action_log to parse
        the verb out of. Updates counts, EMAs and tendency posteriors as a side effect.
        Returns a SelfSurpriseReport. Never raises."""
        situation = dict(situation or {})
        try:
            # U4-1: both sides through canonicalize_verb (same enum).
            try:
                from command_model import canonicalize_verb as _cv
            except Exception:  # noqa: BLE001
                _cv = lambda x, known=None: str(x or "").strip().upper()
            _raw_actual = (actual_verb
                           or self.extract_verb(action_log or "", known=self.verb_names)
                           or "")
            actual_verb = _cv(_raw_actual, known=self.verb_names) or str(_raw_actual).upper()
            pred_verb = _cv(prediction.predicted_verb, known=self.verb_names) or str(
                prediction.predicted_verb or "").upper()
            actual_arm = (actual_arm or prediction.predicted_arm or "").upper()
            r = 0.5 if actual_reward is None else float(actual_reward)
            r = max(0.0, min(1.0, r))

            arm_match = (actual_arm == prediction.predicted_arm)
            verb_match = (actual_verb == pred_verb)
            reward_err = abs(r - prediction.predicted_reward)

            # Headline magnitude. GRADED proper-scoring blend (not a binary match):
            # surprise on each channel is 1 - P(actual), the probability mass the Mirror
            # placed on what actually happened. A binary verb-match saturates near the
            # entropy floor (~0.77 when actions spread across ~10 verbs), so it carried
            # almost no signal (audit pass-2: 93.6% top-1 mismatch pinned self-surprise at
            # the ceiling). Grading restores a continuous, honest signal: a confident-correct
            # call -> low surprise; an unanticipated action -> high surprise.
            arm_surprise  = max(0.0, min(1.0, 1.0 - float(prediction.arm_distribution.get(actual_arm, 0.0))))
            verb_surprise = max(0.0, min(1.0, 1.0 - float(prediction.verb_distribution.get(actual_verb, 0.0))))
            raw = 0.5 * arm_surprise \
                + 0.3 * verb_surprise \
                + 0.2 * reward_err

            # Confidence weighting: confident-and-wrong stings more (Oracle discipline).
            floor = self.cfg.confidence_floor
            weight = floor + (1.0 - floor) * prediction.confidence
            magnitude = round(max(0.0, min(1.0, raw * weight)), 4)

            # Valence: positive when actual reward beat the prediction; negative otherwise.
            valence = round(max(-1.0, min(1.0, r - prediction.predicted_reward)), 4)

            report = SelfSurpriseReport(
                cycle_id=prediction.cycle_id,
                arm_match=arm_match,
                verb_match=verb_match,
                reward_error=round(reward_err, 4),
                magnitude=magnitude,
                valence=valence,
                confidence_at_prediction=prediction.confidence,
                actual_arm=actual_arm,
                actual_verb=actual_verb,
                actual_reward=round(r, 4),
            )

            with self._lock:
                # Learn from this cycle.
                self._learn(prediction.situation_key, actual_arm, actual_verb, r)
                self._update_tendencies(actual_arm, actual_verb, r, situation)
                self._history.append(report)
                # Bound the rolling history.
                if len(self._history) > self.cfg.history_window:
                    self._history = self._history[-self.cfg.history_window:]
                self._pending.pop(prediction.cycle_id, None)
                self._persist()

            return report
        except Exception as e:  # noqa: BLE001
            log.warn(f"reconcile_self failed, returning sentinel: {e}")
            return SelfSurpriseReport(
                cycle_id=prediction.cycle_id,
                arm_match=False, verb_match=False, reward_error=1.0,
                magnitude=0.0, valence=0.0,
                confidence_at_prediction=prediction.confidence,
                actual_arm=(actual_arm or ""), actual_verb=(actual_verb or ""),
                actual_reward=float(actual_reward or 0.0),
            )

    # ── introspection ────────────────────────────────────────────────────────────────
    def self_portrait(self) -> Dict[str, Any]:
        """Observational self-description: what kind of agent the action stream shows me
        to be, with honest confidence. Returns a dict suitable for direct dashboard use."""
        with self._lock:
            traits: Dict[str, Dict[str, Any]] = {}
            for name, (a, b) in self._tendency.items():
                n = self._tendency_n.get(name, 0)
                mean = a / (a + b) if (a + b) > 0 else 0.5
                var = (a * b) / (((a + b) ** 2) * (a + b + 1)) if (a + b + 1) > 0 else 0.25
                traits[name] = {
                    "score": round(mean, 4),
                    "uncertainty": round(math.sqrt(var), 4),
                    "samples": n,
                    "settled": n >= self.cfg.settled_samples,
                }
            recent = self._history[-self.cfg.persistent_window:]
            avg_surprise = (sum(r.magnitude for r in recent) / len(recent)) if recent else 0.0
            avg_valence = (sum(r.valence for r in recent) / len(recent)) if recent else 0.0
            return {
                "traits": traits,
                "recent_self_surprise": round(avg_surprise, 4),
                "recent_self_valence": round(avg_valence, 4),
                "is_drifting_from_self": avg_surprise >= self.cfg.persistent_threshold,
                "history_len": len(self._history),
                "pending_predictions": len(self._pending),
                "narrative": self._narrative(traits, avg_surprise, avg_valence),
            }

    def meta_question(self, *, consume: bool = True) -> Optional[str]:
        """If self-surprise has stayed elevated over the persistent_window, surface a
        principled meta-question about *myself* — exactly the shape paper.py can accept
        as a claim about the self. Returns None if no question is warranted right now or
        the equivalent question has already been emitted recently."""
        with self._lock:
            recent = self._history[-self.cfg.persistent_window:]
            if len(recent) < self.cfg.persistent_window:
                return None
            avg = sum(r.magnitude for r in recent) / len(recent)
            if avg < self.cfg.persistent_threshold:
                return None
            # Diagnose the dominant mismatch class.
            arm_misses = sum(1 for r in recent if not r.arm_match)
            verb_misses = sum(1 for r in recent if not r.verb_match)
            reward_drift = sum(r.reward_error for r in recent) / len(recent)
            if arm_misses >= verb_misses and arm_misses * 2 > len(recent):
                most_actual = self._most_common(r.actual_arm for r in recent)
                most_pred = self._most_common(p.predicted_arm for p in self._pending.values()) \
                    or "the predicted intervention"
                q = (f"Why do I keep choosing {most_actual} when I expect myself to choose "
                     f"{most_pred}?")
            elif verb_misses * 2 > len(recent):
                most_actual = self._most_common(r.actual_verb for r in recent)
                q = (f"My self-model expects a different verb than {most_actual}. What is "
                     f"pulling my action toward {most_actual} that I am not noticing?")
            elif reward_drift > 0.25:
                direction = ("worse" if (sum(r.valence for r in recent) / len(recent)) < 0
                             else "better")
                q = (f"My cycles are turning out {direction} than I predicted of myself. "
                     f"What about my situation am I mis-modelling?")
            else:
                q = "I am surprising myself, but I cannot localise why. What invariant of my own behaviour have I lost track of?"

            # Idempotency: don't re-emit the same question back-to-back.
            if self._meta_questions_emitted and self._meta_questions_emitted[-1] == q:
                return None
            if not consume:
                return q  # A dashboard observation must leave this for the active cycle.
            self._meta_questions_emitted.append(q)
            if len(self._meta_questions_emitted) > 8:
                self._meta_questions_emitted = self._meta_questions_emitted[-8:]
            try:
                self._persist()
            except Exception as _pers_err:  # noqa: BLE001
                log.warning(f"[MIRROR] _persist() failed after introspect: {_pers_err}")
            return q

    def introspect(self) -> Dict[str, Any]:
        """Compact dashboard payload."""
        with self._lock:
            return {
                "self_portrait": self.self_portrait(),
                "recent_reports": [
                    {
                        "magnitude": r.magnitude,
                        "valence": r.valence,
                        "arm_match": r.arm_match,
                        "verb_match": r.verb_match,
                        "actual_arm": r.actual_arm,
                        "actual_verb": r.actual_verb,
                    }
                    for r in self._history[-10:]
                ],
                "config": {
                    "settled_samples": self.cfg.settled_samples,
                    "persistent_threshold": self.cfg.persistent_threshold,
                    "persistent_window": self.cfg.persistent_window,
                },
            }

    # ── verb extraction (kept public for tests / wiring helpers) ──────────────────────
    @staticmethod
    def extract_verb(action_log: str, known: Optional[Iterable[str]] = None) -> str:
        """Pull the leading Architect verb out of an action log line.

        U4-1: every token is passed through canonicalize_verb so markdown-bold
        labels (`** EXPERIMENT`) and synonyms land in the same enum the Mirror
        predicts over. When `known` is given, only vocab members are returned.
        """
        if not action_log:
            return ""
        try:
            from command_model import canonicalize_verb as _cv
        except Exception:  # noqa: BLE001
            _cv = None
        if known is not None:
            vocab = {str(v).upper() for v in known}
            for line in action_log.splitlines():
                # Prefer canonicalize on each line first (handles ** EXPERIMENT:)
                if _cv is not None:
                    c = _cv(line, known=vocab)
                    if c:
                        return c
                for tok in re.findall(r"[A-Z][A-Z0-9_]{1,30}", line):
                    if tok in vocab:
                        return tok
                    if _cv is not None:
                        c = _cv(tok, known=vocab)
                        if c:
                            return c
            return ""
        # Clean VERB: emissions (tolerate markdown + leading junk)
        for line in action_log.splitlines():
            line = line.strip()
            if _cv is not None:
                c = _cv(line)
                if c:
                    return c
            m = re.match(r"^([A-Z][A-Z0-9_]{1,30})\s*[:=]", line)
            if m:
                return m.group(1).upper()
        return ""

    # ── internals ─────────────────────────────────────────────────────────────────────
    def _situation_key(self, situation: Dict[str, Any]) -> str:
        """Bucket the situation into a small, stable string. Same logic family as the
        Situation.from_signals() Omega already uses; kept independent so the Mirror works
        in unit tests without the efficacy module loaded."""
        if not situation:
            return "default"
        stuck = "stuck" if situation.get("is_stuck") else "ok"
        errc = situation.get("error_count", 0)
        if errc >= 3:
            err = "errH"
        elif errc >= 1:
            err = "errM"
        else:
            err = "err0"
        regime = (situation.get("regime") or "nominal").lower()
        return f"{stuck}|{err}|{regime}"

    def _posterior(self, counts: Dict[str, float], names: Iterable[str],
                   prior: Optional[Dict[str, float]] = None) -> Dict[str, float]:
        """Smoothed posterior over `names` from a sparse count dict.

        When `prior` (an empirical marginal) is given, smooth TOWARD it instead of
        a flat uniform. Fixes the chronic-CITE bug: an empty/sparse bucket tied
        uniformly and _argmax broke the tie to the first name (alphabetically
        CITE), so the Mirror predicted CITE on every cold bucket. Smoothing toward
        my global base rate makes a cold bucket predict my most common verb
        instead. (audit 2026-06-28)"""
        s = float(self.cfg.smoothing)
        nm = tuple(names)
        if prior:
            smoothed = {n: counts.get(n, 0.0) + s + s * len(nm) * prior.get(n, 0.0)
                        for n in nm}
        else:
            smoothed = {n: counts.get(n, 0.0) + s for n in nm}
        return _normalize(smoothed)

    def _global_verb_marginal(self) -> Dict[str, float]:
        """Aggregate verb soft-counts across all situation buckets -> my base
        rate. Used as the smoothing prior so cold buckets predict my most common
        verb rather than alphabetically-first CITE."""
        agg: Dict[str, float] = {}
        for bucket in self._verb_counts.values():
            for v, c in bucket.items():
                agg[v] = agg.get(v, 0.0) + c
        return _normalize(agg) if agg else {}

    def _learn(self, key: str, arm: str, verb: str, reward: float) -> None:
        # discount stale mass everywhere (cheap; bounded buckets)
        f = max(0.0, min(1.0, 1.0 - self.cfg.forget_rate))
        for bucket in (self._arm_counts.get(key, {}), self._verb_counts.get(key, {})):
            for k in list(bucket.keys()):
                bucket[k] *= f
        # accumulate
        self._arm_counts.setdefault(key, {})
        self._verb_counts.setdefault(key, {})
        if arm:
            self._arm_counts[key][arm] = self._arm_counts[key].get(arm, 0.0) + 1.0
        if verb:
            self._verb_counts[key][verb] = self._verb_counts[key].get(verb, 0.0) + 1.0
        # mean-preserving cap so a frozen habit can still be dislodged
        self._clamp(self._arm_counts[key])
        self._clamp(self._verb_counts[key])
        # reward EMA per bucket
        a = self.cfg.reward_alpha
        prev = self._reward_ema.get(key, reward)
        self._reward_ema[key] = (1.0 - a) * prev + a * reward
        self._reward_seen[key] = self._reward_seen.get(key, 0) + 1

    def _clamp(self, bucket: Dict[str, float]) -> None:
        total = sum(bucket.values())
        cap = self.cfg.max_evidence
        if total > cap and total > 0:
            scale = cap / total
            for k in list(bucket.keys()):
                bucket[k] *= scale

    def _update_tendencies(self, arm: str, verb: str, reward: float,
                           situation: Dict[str, Any]) -> None:
        for name, predicate in _TENDENCY_PREDICATES.items():
            try:
                hit = bool(predicate(arm, verb, reward, situation))
            except Exception:  # noqa: BLE001
                hit = False
            ab = self._tendency.setdefault(name, [1.0, 1.0])
            if hit:
                ab[0] += 1.0
            else:
                ab[1] += 1.0
            # cap so old habits stay dislodgeable
            if ab[0] + ab[1] > self.cfg.max_evidence:
                scale = self.cfg.max_evidence / (ab[0] + ab[1])
                ab[0] *= scale
                ab[1] *= scale
            self._tendency_n[name] = self._tendency_n.get(name, 0) + 1

    @staticmethod
    def _most_common(items: Iterable[str]) -> str:
        counts: Dict[str, int] = {}
        for it in items:
            if not it:
                continue
            counts[it] = counts.get(it, 0) + 1
        if not counts:
            return ""
        return max(counts.items(), key=lambda kv: kv[1])[0]

    def _narrative(self, traits: Dict[str, Dict[str, Any]],
                   avg_surprise: float, avg_valence: float) -> str:
        """A one-line, honest description of what the trait posteriors *say* about me.
        Generated mechanically from the numbers so we never confabulate self-knowledge."""
        settled = {n: t for n, t in traits.items() if t.get("settled")}
        if not settled:
            return "I do not yet know myself; the sample is too small."
        strong = [n for n, t in settled.items() if t["score"] >= 0.55]
        weak = [n for n, t in settled.items() if t["score"] <= 0.20]
        parts: List[str] = []
        if strong:
            parts.append("I tend to be " + ", ".join(sorted(strong)))
        if weak:
            parts.append("rarely " + ", ".join(sorted(weak)))
        line = "; ".join(parts) if parts else "my tendencies are mid-range across the board"
        if avg_surprise >= self.cfg.persistent_threshold:
            line += " — but lately I have been surprising myself."
        elif avg_valence >= 0.15:
            line += " — and lately I am exceeding my own expectations."
        elif avg_valence <= -0.15:
            line += " — and lately I am falling short of them."
        else:
            line += "."
        return line

    # ── persistence ───────────────────────────────────────────────────────────────────
    def _persist(self) -> None:
        try:
            payload = {
                "version": 1,
                "arm_counts": self._arm_counts,
                "verb_counts": self._verb_counts,
                "reward_ema": self._reward_ema,
                "reward_seen": self._reward_seen,
                "tendency": self._tendency,
                "tendency_n": self._tendency_n,
                "history": [
                    {
                        "cycle_id": r.cycle_id,
                        "arm_match": r.arm_match,
                        "verb_match": r.verb_match,
                        "reward_error": r.reward_error,
                        "magnitude": r.magnitude,
                        "valence": r.valence,
                        "confidence_at_prediction": r.confidence_at_prediction,
                        "actual_arm": r.actual_arm,
                        "actual_verb": r.actual_verb,
                        "actual_reward": r.actual_reward,
                        "timestamp": r.timestamp,
                    }
                    for r in self._history
                ],
                "meta_questions_emitted": self._meta_questions_emitted,
            }
            _atomic_write_text(self.cfg.state_path,
                               json.dumps(payload, indent=2, sort_keys=True))
        except Exception as e:  # noqa: BLE001
            log.warn(f"persist failed: {e}")

    def _load(self) -> None:
        path = self.cfg.state_path
        if not os.path.exists(path):
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            self._arm_counts = {k: dict(v) for k, v in (payload.get("arm_counts") or {}).items()}
            self._verb_counts = {k: dict(v) for k, v in (payload.get("verb_counts") or {}).items()}
            # Self-healing vocabulary invariant (U-P3-7, audit 2026-07-08): persisted verb
            # mass outside the vocabulary is log-artifact pollution (E-P3-1 class) or state
            # corruption — it can only mislead the posterior and the global marginal, so it
            # is dropped, loudly, at every load. Arms are deliberately NOT filtered: the arm
            # vocabulary is caller-supplied and callers legitimately teach novel arms.
            _vocab = {str(v).upper() for v in self.verb_names}
            for _key, _bucket in self._verb_counts.items():
                _junk = [v for v in _bucket if str(v).upper() not in _vocab]
                for v in _junk:
                    _bucket.pop(v, None)
                if _junk:
                    log.warn(f"load: dropped non-vocabulary verb mass {sorted(_junk)} "
                             f"from bucket {_key!r}")
            self._reward_ema = dict(payload.get("reward_ema") or {})
            self._reward_seen = {k: int(v) for k, v in (payload.get("reward_seen") or {}).items()}
            t = payload.get("tendency") or {}
            for name in _TENDENCY_PREDICATES:
                if name in t and isinstance(t[name], list) and len(t[name]) == 2:
                    self._tendency[name] = [float(t[name][0]), float(t[name][1])]
            self._tendency_n.update({k: int(v) for k, v in (payload.get("tendency_n") or {}).items()})
            self._history = []
            for r in payload.get("history") or []:
                try:
                    self._history.append(SelfSurpriseReport(
                        cycle_id=str(r.get("cycle_id", "")),
                        arm_match=bool(r.get("arm_match")),
                        verb_match=bool(r.get("verb_match")),
                        reward_error=float(r.get("reward_error", 0.0)),
                        magnitude=float(r.get("magnitude", 0.0)),
                        valence=float(r.get("valence", 0.0)),
                        confidence_at_prediction=float(r.get("confidence_at_prediction", 0.0)),
                        actual_arm=str(r.get("actual_arm", "")),
                        actual_verb=str(r.get("actual_verb", "")),
                        actual_reward=float(r.get("actual_reward", 0.0)),
                        timestamp=float(r.get("timestamp", time.time())),
                    ))
                except Exception:  # noqa: BLE001
                    continue
            self._meta_questions_emitted = list(payload.get("meta_questions_emitted") or [])
        except Exception as e:  # noqa: BLE001
            log.warn(f"load failed, starting fresh: {e}")


__all__ = [
    "SelfModel", "SelfModelConfig",
    "SelfPrediction", "SelfSurpriseReport",
]
