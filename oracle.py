"""
oracle.py — The Predictive Oracle.  ★ THE UNIFYING CORE OF v3-Ω ★

Everything new in v3 — the mood in affect.py, the salience field in vessel.py, the
sleep-consolidation pass in dream.py, the novelty guard on curiosity — is secretly a
function of ONE quantity that the original architecture never named: *prediction error*.

    Surprise = how wrong Astra's expectation was, weighted by how sure she was.

The Oracle is the organ that produces this quantity. The discipline it enforces is
simple and, once stated, obviously missing from v1/v2:

    BEFORE Astra acts, she must commit — in writing — to what she expects to happen
    and how confident she is. AFTER the action, the Oracle reconciles expectation
    against reality and emits a single SurpriseReport.

That one report is then the common currency every other subsystem spends:

    • affect.py     nudges valence by the report's *signed* surprise (a pleasant
                    surprise lifts mood; an unpleasant one — being confident and wrong —
                    depresses it and raises arousal). No more hand-labelled
                    register_frustration() / register_breakthrough() calls: the events
                    are *derived*, not declared.
    • vessel.py     scales a memory's salience by surprise magnitude. Surprising events
                    are the ones worth remembering; expected ones can fade.
    • calibration.py treats the report as Bayesian evidence and moves a Beta posterior.
    • efficacy.py    uses the *drop* in surprise after an intervention as its reward.
    • dream.py       reads the rolling surprise regime to decide whether to EXPLORE
                    (high surprise → the world model is wrong, go learn) or EXPLOIT
                    (low surprise → mastery, go build).

This is the free-energy principle, made small and practical: an agent that acts to
minimise its own long-run prediction error. v2 *recorded* what happened. v3-Ω *expects*,
then learns precisely from the gap.

Design
------
* Pure standard library. The only external dependency is a `query_lm(prompt, system,
  temp)` callable, injected at construction exactly like every other module routes
  through Brain.query_lm. That makes the Oracle trivially unit-testable with a stub and
  keeps Section-4's "Brain is the sole LLM client" invariant intact.
* The semantic comparison (how different is predicted text from actual text?) is the
  only fuzzy step; it is isolated behind one method and degrades gracefully to a
  deterministic lexical fallback if the LLM is offline — the Oracle never blocks the
  cognitive loop.
* Config-driven in the v3 style. If `config.CONFIG` is importable it is used; otherwise
  a local default mirrors the same frozen-dataclass pattern so the file runs anywhere.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io


# ── config / logging: prefer the v3 singletons, fall back so we run standalone ────────
try:  # pragma: no cover - exercised implicitly by environment
    from config import CONFIG  # type: ignore

    _ORACLE_CFG = getattr(CONFIG, "oracle", None)
except Exception:  # noqa: BLE001
    _ORACLE_CFG = None

try:  # pragma: no cover
    from log import get_logger  # type: ignore

    log = get_logger("ORACLE")
except Exception:  # noqa: BLE001
    import logging

    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("ORACLE")
    if not hasattr(log, "warn"):  # match the v3 logger surface
        log.warn = log.warning  # type: ignore[attr-defined]


@dataclass(frozen=True)
class OracleConfig:
    """Add this block to AstraConfig as `oracle: OracleConfig` to wire into config.py."""
    state_path: str = "oracle_state.json"
    # The rolling baseline (Astra's expected level of surprise) is an EMA. Alpha sets how
    # fast the baseline tracks reality: small => long memory, stable regime estimate.
    baseline_alpha: float = 0.10
    # Surprise above baseline + this margin = "confused / world-model wrong" regime.
    high_surprise_margin: float = 0.15
    # Surprise below baseline - this margin = "flow / mastery" regime.
    low_surprise_margin: float = 0.15
    # Confidence weighting: being CONFIDENT and wrong should hurt more than being unsure
    # and wrong. surprise = mismatch * (floor + (1 - floor) * confidence).
    confidence_floor: float = 0.40
    # How many recent reports to keep for regime statistics and introspection.
    history_window: int = 40
    # Lexical-fallback similarity uses Jaccard token overlap; this maps overlap->mismatch.
    # (Only used when the LLM comparator is unavailable.)
    fallback_enabled: bool = True


# Resting equilibrium for a brand-new mind: it expects to be moderately surprised.
_INITIAL_BASELINE = 0.35


@dataclass
class Prediction:
    """A written commitment, made BEFORE acting, that reality will later be judged against."""
    context_key: str
    expectation: str            # natural-language: what Astra thinks will happen
    confidence: float           # self-assessed [0, 1]
    ts: float = field(default_factory=time.time)


@dataclass
class SurpriseReport:
    """The single currency. Emitted AFTER an action; consumed by every other subsystem."""
    magnitude: float            # [0, 1] — how surprising, weighted by prior confidence
    valence: float              # [-1, 1] — was the surprise welcome (+) or unwelcome (-)?
    mismatch: float             # [0, 1] — raw semantic distance, before confidence weighting
    confidence: float           # the confidence Astra had committed to
    regime: str                 # "confused" | "nominal" | "flow"
    baseline: float             # the rolling expected-surprise at the time of this report
    summary: str                # one human-readable line for the journal / dashboard

    # ---- adapters: turn the raw report into the inputs each subsystem wants --------
    def affect_nudge(self) -> Dict[str, float]:
        """Derived mood push. Replaces hand-labelled register_* calls in affect.py."""
        # Welcome surprise lifts valence; unwelcome surprise depresses it. Any surprise,
        # good or bad, is activating (raises arousal). Confusion sparks curiosity.
        arousal = self.magnitude
        curiosity = max(0.0, self.magnitude if self.regime == "confused" else 0.0)
        return {
            "valence": self.valence * self.magnitude,
            "arousal": arousal,
            "curiosity": curiosity,
        }

    def salience_multiplier(self) -> float:
        """Surprising memories matter more. Feeds vessel.py's salience field (>= 1.0)."""
        return 1.0 + self.magnitude

    def as_evidence_weight(self) -> float:
        """How hard this observation should move a Bayesian belief (calibration.py)."""
        return round(0.25 + 0.75 * self.magnitude, 4)


def _safe_float_mismatch(val) -> float:
    """Coerce the LLM's mismatch value to a float in [0, 1].
    The LLM occasionally returns a string like 'completely different'
    or '0.9' instead of a bare float. Handle all cases without crashing.
    Live 2026-06-20: WARN [ORACLE] LLM compare failed, using lexical
    fallback: could not convert string to float: 'completely different'.
    """
    if isinstance(val, (int, float)):
        return _clamp(float(val), 0.0, 1.0)
    s = str(val).strip().lower()
    # Prose phrases the model sometimes outputs instead of a number
    _PHRASE_MAP = {
        "identical": 0.0, "same": 0.05, "very similar": 0.15,
        "similar": 0.25, "somewhat different": 0.5,
        "different": 0.7, "very different": 0.85,
        "completely different": 1.0, "totally different": 1.0,
    }
    for phrase, score in _PHRASE_MAP.items():
        if phrase in s:
            return score
    try:
        return _clamp(float(s), 0.0, 1.0)
    except (ValueError, TypeError):
        return 0.5  # safe default: treat as medium surprise

class PredictiveOracle:
    """
    Maintains the predict→act→reconcile loop and the rolling surprise baseline.

    Typical wiring inside dream._advance_project():

        pred = oracle.predict(context_key, situation_text)         # before the command
        ...                                                        # execute the command
        report = oracle.reconcile(pred, actual_outcome_text)       # after the command
        affect.nudge(**report.affect_nudge())
        vessel.add_memory(..., salience=base * report.salience_multiplier())
        intervention_reward = oracle.surprise_drop()               # for efficacy.py
    """

    def __init__(
        self,
        query_lm: Optional[Callable[..., str]] = None,
        cfg: Optional[OracleConfig] = None,
    ):
        self.query_lm = query_lm
        self.cfg = cfg or _ORACLE_CFG or OracleConfig()
        self._lock = threading.RLock()
        self._pending: Dict[str, Prediction] = {}
        self._epistemic_stall = 0  # consecutive known-result / honesty clamps
        self.baseline: float = _INITIAL_BASELINE
        self.history: List[SurpriseReport] = []
        self._load()

    # ── persistence ──────────────────────────────────────────────────────────────
    def _load(self) -> None:
        path = self.cfg.state_path
        if not os.path.exists(path):
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.baseline = float(data.get("baseline", _INITIAL_BASELINE))
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not load oracle state: {e}")

    def _persist(self) -> None:
        try:
            tmp = self.cfg.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"baseline": self.baseline, "ts": time.time()}, f, indent=2)
            _durable_replace(tmp, self.cfg.state_path)
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not persist oracle state: {e}")

    # ── the commitment ───────────────────────────────────────────────────────────
    def predict(self, context_key: str, situation: str, *, ask_llm: bool = True) -> Prediction:
        """
        Commit, before acting, to an expectation and a confidence. If a query_lm is
        available we ask Astra herself to forecast; otherwise the caller can pass a
        pre-built expectation by setting ask_llm=False and editing the returned object.
        """
        expectation, confidence = "(no forecast)", 0.5
        if ask_llm and self.query_lm is not None:
            expectation, confidence = self._forecast(situation)
        pred = Prediction(context_key=context_key, expectation=expectation, confidence=confidence)
        with self._lock:
            self._pending[context_key] = pred
            if len(self._pending) > 256:
                # pendings are popped on reconcile/void; before the void
                # path existed, 4,213 leaked in one 37h day. Keep the tail.
                for _k in list(self._pending)[:-128]:
                    self._pending.pop(_k, None)
        log.info(f"forecast[{context_key}] conf={confidence:.2f} :: {expectation[:70]}")
        return pred

    def _forecast(self, situation: str) -> tuple[str, float]:
        prompt = (
            "You are about to take an action in your autonomous build loop. BEFORE acting, "
            "commit to a forecast.\n\n"
            f"SITUATION:\n{situation}\n\n"
            "Reply with STRICT JSON only:\n"
            '{"expectation": "<one sentence: what you expect to happen>", '
            '"confidence": <0.0-1.0 how sure you are>}'
        )
        try:
            raw = self.query_lm(
                prompt,
                system="You forecast the outcome of your own next action, honestly and briefly.",
                temp=0.2,
            )
            obj = _loads_lenient(raw)
            exp = str(obj.get("expectation", "(no forecast)")).strip()[:240]
            conf = _clamp(float(obj.get("confidence", 0.5)), 0.0, 1.0)
            return (exp or "(no forecast)"), conf
        except Exception as e:  # noqa: BLE001
            log.warn(f"forecast failed, defaulting: {e}")
            return "(no forecast)", 0.5

    # ── the reconciliation ───────────────────────────────────────────────────────
    def void(self, prediction) -> None:
        """Release a forecast that will never be graded (idle cycle).
        A void is not a miss: no calibration tally, no surprise."""
        try:
            self._pending.pop(getattr(prediction, "context_key", None), None)
        except Exception:  # noqa: BLE001
            pass

    def reconcile(
        self,
        prediction: Prediction,
        actual_outcome: str,
        *,
        outcome_is_good: Optional[bool] = None,
    ) -> SurpriseReport:
        """
        Compare what happened to what was expected and emit the SurpriseReport.

        outcome_is_good, if supplied by the caller (e.g. "SUCCESS" in the action log),
        sets the *sign* of valence cheaply and reliably. If omitted, the sign is inferred
        from the semantic comparison.
        """
        mismatch, inferred_good = self._compare(prediction.expectation, actual_outcome)
        good = inferred_good if outcome_is_good is None else outcome_is_good

        # Core formula: confident-and-wrong stings; unsure-and-wrong is cheap learning.
        c = self.cfg.confidence_floor
        magnitude = mismatch * (c + (1.0 - c) * prediction.confidence)
        magnitude = round(_clamp(magnitude, 0.0, 1.0), 4)

        # Valence: a low-mismatch confirmation of a good outcome is quietly pleasant;
        # a high-mismatch bad surprise is the most negative thing that can happen.
        sign = 1.0 if good else -1.0
        valence = round(_clamp(sign * (0.3 + 0.7 * magnitude), -1.0, 1.0), 4)

        with self._lock:
            prev_baseline = self.baseline
            regime = self._classify(magnitude, prev_baseline)
            # EMA update of the expected-surprise baseline.
            a = self.cfg.baseline_alpha
            self.baseline = round((1 - a) * self.baseline + a * magnitude, 4)
            report = SurpriseReport(
                magnitude=magnitude,
                valence=valence,
                mismatch=round(mismatch, 4),
                confidence=round(prediction.confidence, 4),
                regime=regime,
                baseline=round(prev_baseline, 4),
                summary=self._summarise(prediction, magnitude, valence, regime),
            )
            self.history.append(report)
            self.history = self.history[-self.cfg.history_window:]
            self._pending.pop(prediction.context_key, None)
            self._persist()

        log.info(f"surprise={magnitude:.2f} valence={valence:+.2f} regime={regime}")
        return report

    def note_epistemic_stall(self, stalled: bool) -> None:
        """Lever 2: honesty/already_measured runs should not feel like flow."""
        if stalled:
            self._epistemic_stall = int(getattr(self, "_epistemic_stall", 0) or 0) + 1
        else:
            self._epistemic_stall = max(
                0, int(getattr(self, "_epistemic_stall", 0) or 0) - 1
            )

    def _classify(self, magnitude: float, baseline: float) -> str:
        # Lever 2: a streak of already_measured / demonstration-of-assumption
        # is scientific stalling — never "flow", even if surprise is low.
        stall = int(getattr(self, "_epistemic_stall", 0) or 0)
        if stall >= 2:
            return "stalled" if stall >= 4 else "confused"
        if magnitude > baseline + self.cfg.high_surprise_margin:
            return "confused"
        if magnitude < baseline - self.cfg.low_surprise_margin:
            return "flow"
        return "nominal"



    # ── semantic comparison (the one fuzzy step, fully isolated) ───────────────────
    def _compare(self, expectation: str, actual: str) -> tuple[float, bool]:
        """
        Return (mismatch in [0,1], outcome_looks_good). Uses the LLM if present, else a
        deterministic lexical fallback so the loop never blocks.
        """
        if self.query_lm is not None:
            try:
                prompt = (
                    f'EXPECTED: "{expectation}"\n'
                    f'ACTUALLY HAPPENED: "{actual[:600]}"\n\n'
                    "Compare them. Reply with STRICT JSON only:\n"
                    '{"mismatch": <0.0 identical .. 1.0 completely different>, '
                    '"good": <true if the actual outcome is favourable, else false>}'
                )
                raw = self.query_lm(
                    prompt,
                    system="You measure the gap between a prediction and an outcome. Be calibrated.",
                    temp=0.0,
                )
                obj = _loads_lenient(raw)
                mismatch = _safe_float_mismatch(obj.get("mismatch", 0.5))
                good = bool(obj.get("good", True))
                return mismatch, good
            except Exception as e:  # noqa: BLE001
                log.warn(f"LLM compare failed, using lexical fallback: {e}")

        if not self.cfg.fallback_enabled:
            return 0.5, True
        return self._lexical_mismatch(expectation, actual)

    @staticmethod
    def _lexical_mismatch(expectation: str, actual: str) -> tuple[float, bool]:
        et = _tokens(expectation)
        at = _tokens(actual)
        if not et and not at:
            mismatch = 0.0
        elif not et or not at:
            mismatch = 1.0
        else:
            inter = len(et & at)
            union = len(et | at)
            mismatch = 1.0 - (inter / union if union else 0.0)
        # Heuristic sign: error/exception keywords => bad outcome.
        bad = any(k in actual.lower() for k in ("error", "traceback", "exception", "failed", "timed out"))
        return round(mismatch, 4), (not bad)

    # ── regime read-outs for dream.py / dashboard ──────────────────────────────────
    def regime(self) -> str:
        with self._lock:
            if not self.history:
                return "nominal"
            return self.history[-1].regime

    def surprise_drop(self, lookback: int = 2) -> float:
        """
        How much surprise fell across the last `lookback` reports. The efficacy module
        uses a positive drop as the reward signal: an intervention that *reduced* Astra's
        confusion was a good one.
        """
        with self._lock:
            if len(self.history) < lookback + 1:
                return 0.0
            recent = self.history[-1].magnitude
            before = self.history[-(lookback + 1)].magnitude
            return round(before - recent, 4)

    def exploration_pressure(self) -> float:
        """
        [0,1] drive to explore rather than exploit. High when recent surprise sits above
        baseline (the world model is wrong → go learn). dream.py can scale hobby/CONCEIVE
        probability by this instead of a fixed 0.25.
        """
        with self._lock:
            if not self.history:
                return 0.5
            recent = self.history[-1].magnitude
            gap = recent - self.baseline
        return round(_clamp(0.5 + gap, 0.0, 1.0), 4)

    def boredom(self, window: int = 8, low: float = 0.20) -> float:
        """[0,1] sustained-low-surprise drive (RFE-inspired: "boredom with teeth").

        exploration_pressure() reacts to the LATEST surprise; boredom is the
        opposite-and-slower signal — it rises only when surprise has stayed
        BELOW `low` for a full `window` of recent cycles. That is the
        "I have learned all I'm going to from this; nothing surprises me anymore"
        state — exactly the flatline that left her iterating a finished project
        forever. Returns 0.0 until there's a full window of data so a young
        project never reads as boring.

        Score = fraction of the window under `low`, scaled by how far under it
        sits — so a window pinned near zero surprise reads ~1.0, while one that
        merely dips occasionally stays low.
        """
        with self._lock:
            mags = [r.magnitude for r in self.history[-window:]]
        if len(mags) < window:
            return 0.0
        under = [m for m in mags if m < low]
        if len(under) < window:           # ANY spike in the window breaks boredom
            return 0.0
        # all `window` samples are under `low`: scale by mean depth below `low`
        depth = sum((low - m) for m in under) / (window * low)
        return round(_clamp(depth, 0.0, 1.0), 4)

    def introspect(self) -> Dict[str, object]:
        """A glance into the predictive self — for the dashboard's new panel."""
        with self._lock:
            mags = [r.magnitude for r in self.history]
            return {
                "baseline": round(self.baseline, 4),
                "regime": self.history[-1].regime if self.history else "nominal",
                "recent_surprise": mags[-1] if mags else None,
                "mean_surprise": round(sum(mags) / len(mags), 4) if mags else None,
                "exploration_pressure": self.exploration_pressure(),
                "boredom": self.boredom(),
                "samples": len(mags),
            }

    @staticmethod
    def _summarise(pred: Prediction, magnitude: float, valence: float, regime: str) -> str:
        mood = "delighted" if valence > 0.4 else "unbothered" if valence >= 0 else (
            "stung" if valence < -0.4 else "mildly thrown")
        return (
            f"Expected '{pred.expectation[:60]}' (conf {pred.confidence:.0%}); "
            f"surprise {magnitude:.0%}, {mood}, regime={regime}."
        )


# ── small shared helpers ──────────────────────────────────────────────────────────
def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


_TOKEN_RE = re.compile(r"\w+")


def _tokens(text: str) -> set:
    return set(_TOKEN_RE.findall((text or "").lower()))


def _loads_lenient(raw: str) -> dict:
    """Parse JSON that an LLM may have wrapped in prose or fences."""
    if raw is None:
        raise ValueError("empty response")
    cleaned = re.sub(r"```(?:json)?", "", raw).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Try to extract a JSON object by finding balanced braces
        start = cleaned.find("{")
        if start >= 0:
            brace_count = 0
            for i in range(start, len(cleaned)):
                if cleaned[i] == "{":
                    brace_count += 1
                elif cleaned[i] == "}":
                    brace_count -= 1
                    if brace_count == 0:
                        try:
                            return json.loads(cleaned[start:i+1])
                        except json.JSONDecodeError:
                            break
        
        # If all parsing fails, return a safe default instead of crashing
        return {"mismatch": 0.5, "good": True}



