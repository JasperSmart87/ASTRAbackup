"""
foresight.py - make the Oracle's surprise mean something.

The disease, measured across four live runs: forecasts were vague optimism
("The Architect command will successfully synthesize..."), the comparator
scored that prose against a full action log (nearly always "completely
different"), and her self-stated confidence was a flat 0.95. Since

    magnitude = mismatch * (0.40 + 0.60 * confidence)

surprise saturated at ~0.9 every cycle: the regime jittered on noise, valence
pinned at +0.98 (permanent mania), salience multipliers maxed out, and the
whole predictive-self layer learned nothing.

Three instance-level rebinds, root oracle.py untouched:

  1. FALSIFIABLE FORECASTS - _forecast now also demands "will_succeed":
     a binary commitment that reality can actually score.
  2. DIRECTIONAL SURPRISE - _compare blends the semantic mismatch (35%) with
     whether the success/failure call was RIGHT (65%). A routine predicted
     success is no longer astonishing; a confident wrong call still stings.
  3. CALIBRATED CONFIDENCE - her stated confidence is averaged with her
     empirical hit rate (Beta-smoothed, persisted via v4_state). Say 0.95
     forever while being right half the time, and the oracle hears ~0.7.
"""
from __future__ import annotations

import re
from typing import Optional

from astra_v4 import v4_state
from log import get_logger

log = get_logger("V4")

_GOOD_RE = re.compile(r"\bSUCCESS\b", re.IGNORECASE)
_BAD_RE = re.compile(
    r"\bERROR\b|\bFAILED\b|TRACEBACK|ABORTED|\[RETIRED\]|\[ARBITER\]|\[REJECTED",
    re.IGNORECASE,
)

_DIRECTIONAL_WEIGHT = 0.65   # how much "was the success call right" dominates
_HIT_MISMATCH = 0.10         # directional mismatch when the call was right
_MISS_MISMATCH = 0.90        # ... and when it was wrong


def _looks_good(actual: str) -> Optional[bool]:
    """Deterministic outcome sign from the action log. None = can't tell."""
    text = str(actual or "")
    bad = bool(_BAD_RE.search(text))
    good = bool(_GOOD_RE.search(text))
    if bad and not good:
        return False
    if good and not bad:
        return True
    if good and bad:        # e.g. "SUCCESS" quoted inside an ERROR message
        return _BAD_RE.search(text).start() > _GOOD_RE.search(text).start()
    return None


def _calibrated_accuracy(core) -> float:
    """Beta-smoothed empirical hit rate of her success/failure calls."""
    return (core.forecast_hits + 1.0) / (core.forecast_hits + core.forecast_misses + 2.0)


def wrap_oracle(core, oracle) -> None:
    if oracle is None:
        return

    # ---- 1. falsifiable forecasts -------------------------------------------
    orig_forecast = oracle._forecast
    pending_flag: dict = {"flag": None}

    def v4_forecast(situation):
        prompt_extra = situation  # the orig builds its own prompt; we replace it
        if oracle.query_lm is None:
            return orig_forecast(situation)
        prompt = (
            "You are about to take an action in your autonomous research loop. "
            "BEFORE acting, commit to a FALSIFIABLE forecast.\n\n"
            f"SITUATION:\n{prompt_extra}\n\n"
            "Reply with STRICT JSON only:\n"
            '{"will_succeed": <true if you expect the command to complete without '
            "error, false if you expect it to fail or be rejected>, "
            '"expectation": "<one concrete, checkable sentence>", '
            '"confidence": <0.0-1.0>}'
        )
        try:
            raw = oracle.query_lm(
                prompt,
                system=("You forecast the outcome of your own next action. Honesty "
                        "matters more than optimism: your accuracy is tracked."),
                temp=0.2,
            )
            import oracle as _oracle_mod
            obj = _oracle_mod._loads_lenient(raw)
            exp = str(obj.get("expectation", "(no forecast)")).strip()[:240]
            conf = _oracle_mod._clamp(float(obj.get("confidence", 0.5)), 0.0, 1.0)
            ws = obj.get("will_succeed", None)
            pending_flag["flag"] = bool(ws) if isinstance(ws, bool) else None
            return (exp or "(no forecast)"), conf
        except Exception as e:  # noqa: BLE001
            log.debug(f"v4 forecast fallback: {e}")
            pending_flag["flag"] = None
            return orig_forecast(situation)

    oracle._forecast = v4_forecast

    orig_predict = oracle.predict

    def v4_predict(context_key, situation, *, ask_llm=True):
        pending_flag["flag"] = None
        pred = orig_predict(context_key, situation, ask_llm=ask_llm)
        if pending_flag["flag"] is not None:
            pred._v4_will_succeed = pending_flag["flag"]
        return pred

    oracle.predict = v4_predict

    # ---- 2. directional surprise --------------------------------------------
    orig_compare = oracle._compare
    directional_ctx: dict = {"flag": None, "actual_good": None}

    def v4_compare(expectation, actual):
        sem_mismatch, sem_good = orig_compare(expectation, actual)
        flag = directional_ctx.get("flag")
        actual_good = directional_ctx.get("actual_good")
        if actual_good is None:
            actual_good = sem_good
        if flag is None:
            return sem_mismatch, sem_good
        directional = _HIT_MISMATCH if flag == actual_good else _MISS_MISMATCH
        blended = round((1.0 - _DIRECTIONAL_WEIGHT) * sem_mismatch
                        + _DIRECTIONAL_WEIGHT * directional, 4)
        return blended, sem_good

    oracle._compare = v4_compare

    # ---- 3. calibrated confidence + tally ------------------------------------
    orig_reconcile = oracle.reconcile

    def v4_reconcile(prediction, actual_outcome, *, outcome_is_good=None):
        flag = getattr(prediction, "_v4_will_succeed", None)
        actual_good = outcome_is_good
        if actual_good is None:
            actual_good = _looks_good(actual_outcome)
        directional_ctx["flag"] = flag
        directional_ctx["actual_good"] = actual_good

        stated = prediction.confidence
        if flag is not None:
            acc = _calibrated_accuracy(core)
            prediction.confidence = round(0.5 * stated + 0.5 * acc, 4)

        try:
            report = orig_reconcile(prediction, actual_outcome,
                                    outcome_is_good=outcome_is_good)
        finally:
            directional_ctx["flag"] = None
            directional_ctx["actual_good"] = None

        if flag is not None and actual_good is not None:
            if flag == actual_good:
                core.forecast_hits += 1
            else:
                core.forecast_misses += 1
            v4_state.save(core)
            n = core.forecast_hits + core.forecast_misses
            if n % 10 == 0:
                log.info(f"[V4] foresight calibration: {core.forecast_hits}/{n} "
                         f"calls right (acc={_calibrated_accuracy(core):.2f})")
        return report

    oracle.reconcile = v4_reconcile
    log.info("[V4] foresight wrapper active: falsifiable forecasts, directional "
             "surprise, calibrated confidence.")
