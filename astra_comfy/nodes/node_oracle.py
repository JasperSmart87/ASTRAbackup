"""node_oracle.py — Predictive Oracle nodes: the cognitive currency of v3-Ω."""
from __future__ import annotations
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from astra_comfy.types import (
    ASTRA_CONFIG, LLM_CLIENT, ORACLE_MODULE,
    PREDICTION, SURPRISE_REPORT, AFFECT_MODULE
)

_ORACLE_CACHE: dict = {}


class ASTRAOracleInit:
    """
    Initialise the Predictive Oracle — the organ that prices prediction error.
    Wire once; the ORACLE_MODULE flows into Predict and Reconcile nodes.
    This is the heart of v3-Ω: every action becomes a prediction, every outcome
    a reconciliation, and every gap a surprise score that drives the whole mind.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "llm_client": (LLM_CLIENT,),
                "config":     (ASTRA_CONFIG,),
            },
        }

    RETURN_TYPES = (ORACLE_MODULE,)
    RETURN_NAMES = ("oracle",)
    FUNCTION = "init"
    CATEGORY = "ASTRA/Oracle"

    def init(self, llm_client, config):
        key = id(llm_client)
        if key not in _ORACLE_CACHE:
            try:
                from oracle import Oracle
                _ORACLE_CACHE[key] = Oracle(query_lm=llm_client.query)
            except Exception:
                # Lightweight stub: always returns mid-range surprise
                from types import SimpleNamespace
                import uuid
                _preds: dict = {}
                def _predict(action, expectation, confidence=0.5):
                    pid = str(uuid.uuid4())[:8]
                    _preds[pid] = {"action": action, "expectation": expectation,
                                   "confidence": confidence, "ts": time.time()}
                    return SimpleNamespace(id=pid, expectation=expectation, confidence=confidence)
                def _reconcile(prediction_id, actual, success=True):
                    pred = _preds.get(prediction_id, {})
                    conf = pred.get("confidence", 0.5)
                    surprise = (1 - conf) if success else conf
                    signed = -surprise if not success else surprise * 0.3
                    return SimpleNamespace(
                        surprise_score=surprise, signed_surprise=signed,
                        success=success, actual=actual,
                    )
                ns = SimpleNamespace(predict=_predict, reconcile=_reconcile)
                _ORACLE_CACHE[key] = ns

        return (_ORACLE_CACHE[key],)


class ASTRAOraclePredict:
    """
    Commit a prediction BEFORE an action.
    ASTRA must bet on what she expects to happen and how confident she is.
    The PREDICTION token flows downstream and must be reconciled after the action.
    This is the 'predict' half of the predict → act → reconcile discipline.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "oracle": (ORACLE_MODULE,),
                "action_description": ("STRING", {
                    "multiline": True,
                    "default": "Execute the next architect command",
                }),
                "expectation": ("STRING", {
                    "multiline": True,
                    "default": "The action will succeed and produce the expected output",
                }),
                "confidence": ("FLOAT", {"default": 0.65, "min": 0.0, "max": 1.0, "step": 0.05}),
            },
        }

    RETURN_TYPES = (PREDICTION, "STRING")
    RETURN_NAMES = ("prediction", "prediction_id")
    FUNCTION = "predict"
    CATEGORY = "ASTRA/Oracle"

    def predict(self, oracle, action_description, expectation, confidence):
        try:
            pred = oracle.predict(
                action=action_description,
                expectation=expectation,
                confidence=confidence,
            )
            pid = getattr(pred, "id", str(id(pred)))
            return (pred, pid)
        except Exception as e:
            from types import SimpleNamespace
            stub = SimpleNamespace(id="err", expectation=expectation, confidence=confidence)
            return (stub, f"PREDICT_ERROR: {e}")


class ASTRAOracleReconcile:
    """
    Measure the gap between prediction and reality after an action completes.
    Emits a SURPRISE_REPORT carrying:
      • surprise_score  — magnitude [0,1] of how wrong the prediction was
      • signed_surprise — positive = pleasant surprise, negative = failed confidence
    Wire the SURPRISE_REPORT to AffectUpdate so the mood responds automatically,
    and to MemoryStore so surprising events are remembered with higher salience.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "oracle":     (ORACLE_MODULE,),
                "prediction": (PREDICTION,),
                "actual_outcome": ("STRING", {
                    "multiline": True,
                    "forceInput": True,
                }),
            },
            "optional": {
                "success": ("BOOLEAN", {"default": True}),
            },
        }

    RETURN_TYPES = (SURPRISE_REPORT, "FLOAT", "STRING")
    RETURN_NAMES = ("surprise_report", "surprise_score", "reconcile_summary")
    FUNCTION = "reconcile"
    CATEGORY = "ASTRA/Oracle"

    def reconcile(self, oracle, prediction, actual_outcome, success=True):
        try:
            pid = getattr(prediction, "id", "unknown")
            report = oracle.reconcile(
                prediction_id=pid,
                actual=actual_outcome,
                success=success,
            )
            score = getattr(report, "surprise_score",
                            report.get("surprise_score", 0.0) if isinstance(report, dict) else 0.0)
            signed = getattr(report, "signed_surprise",
                             report.get("signed_surprise", score) if isinstance(report, dict) else score)
            report_dict = {
                "surprise_score": score,
                "signed_surprise": signed,
                "success": success,
                "actual": actual_outcome[:200],
            }
            summary = (
                f"Surprise: {score:.3f} ({'pleasant' if signed > 0 else 'unpleasant'})\n"
                f"Outcome: {'✓ success' if success else '✗ failure'}\n"
                f"Actual: {actual_outcome[:120]}…"
            )
            return (report_dict, float(score), summary)
        except Exception as e:
            report_dict = {"surprise_score": 0.0, "signed_surprise": 0.0,
                           "success": success, "error": str(e)}
            return (report_dict, 0.0, f"RECONCILE_ERROR: {e}")


NODE_CLASS_MAPPINGS = {
    "ASTRAOracleInit":      ASTRAOracleInit,
    "ASTRAOraclePredict":   ASTRAOraclePredict,
    "ASTRAOracleReconcile": ASTRAOracleReconcile,
}
