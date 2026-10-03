"""node_affect.py — Affect (mood) nodes: load, update, display."""
from __future__ import annotations
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from astra_comfy.types import ASTRA_CONFIG, AFFECT_STATE, AFFECT_MODULE, SURPRISE_REPORT

_AFFECT_CACHE: dict = {}


class ASTRAAffectLoad:
    """
    Load ASTRA's current mood state.
    Outputs both a live AFFECT_MODULE (for updates) and a snapshot AFFECT_STATE
    dict {valence, arousal, curiosity} for downstream nodes to read.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"config": (ASTRA_CONFIG,)}}

    RETURN_TYPES = (AFFECT_MODULE, AFFECT_STATE)
    RETURN_NAMES = ("affect_module", "affect_state")
    FUNCTION = "load"
    CATEGORY = "ASTRA/Affect"

    def load(self, config):
        cfg_key = id(config)
        if cfg_key not in _AFFECT_CACHE:
            try:
                from affect import Affect
                _AFFECT_CACHE[cfg_key] = Affect(cfg=config)
            except Exception:
                # Fallback: simple dict-backed mood
                import json
                from types import SimpleNamespace
                state_path = getattr(getattr(config, "affect", None), "state_path", "affect.json")
                try:
                    with open(state_path) as f:
                        state = json.load(f)
                except Exception:
                    state = {"valence": 0.15, "arousal": 0.0, "curiosity": 0.35}
                def _nudge(valence=0, arousal=0, curiosity=0):
                    state["valence"] = max(-1, min(1, state["valence"] + valence * 0.3))
                    state["arousal"] = max(-1, min(1, state["arousal"] + arousal * 0.3))
                    state["curiosity"] = max(0, min(1, state["curiosity"] + curiosity * 0.3))
                ns = SimpleNamespace(state=state, nudge=_nudge)
                ns.register_surprise = lambda score: _nudge(valence=-score * 0.5, arousal=score * 0.3)
                _AFFECT_CACHE[cfg_key] = ns

        affect = _AFFECT_CACHE[cfg_key]
        snap = dict(affect.state) if hasattr(affect, "state") else {"valence": 0.15, "arousal": 0.0, "curiosity": 0.35}
        return (affect, snap)


class ASTRAAffectUpdate:
    """
    Nudge ASTRA's mood based on a surprise score or explicit delta values.
    A positive surprise (things went better than expected) lifts valence.
    A negative surprise (confidence was high, outcome was wrong) drops valence and raises arousal.
    Wire the SURPRISE_REPORT from OracleReconcile here for automatic mood updates.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"affect_module": (AFFECT_MODULE,)},
            "optional": {
                "surprise_report": (SURPRISE_REPORT,),
                "valence_delta": ("FLOAT", {"default": 0.0, "min": -1.0, "max": 1.0, "step": 0.05}),
                "arousal_delta": ("FLOAT", {"default": 0.0, "min": -1.0, "max": 1.0, "step": 0.05}),
                "curiosity_delta": ("FLOAT", {"default": 0.0, "min": -1.0, "max": 1.0, "step": 0.05}),
            },
        }

    RETURN_TYPES = (AFFECT_STATE,)
    RETURN_NAMES = ("updated_affect",)
    FUNCTION = "update"
    CATEGORY = "ASTRA/Affect"

    def update(self, affect_module, surprise_report=None,
               valence_delta=0.0, arousal_delta=0.0, curiosity_delta=0.0):
        try:
            # Apply oracle surprise first
            if surprise_report is not None:
                score = surprise_report.get("surprise_score", 0.0) if isinstance(surprise_report, dict) else 0.0
                signed = surprise_report.get("signed_surprise", score) if isinstance(surprise_report, dict) else score
                if hasattr(affect_module, "register_surprise"):
                    affect_module.register_surprise(signed)
                elif hasattr(affect_module, "nudge"):
                    affect_module.nudge(valence=-signed * 0.4, arousal=abs(signed) * 0.3)

            # Apply manual deltas
            if any([valence_delta, arousal_delta, curiosity_delta]):
                if hasattr(affect_module, "nudge"):
                    affect_module.nudge(
                        valence=valence_delta,
                        arousal=arousal_delta,
                        curiosity=curiosity_delta,
                    )
        except Exception:
            pass

        snap = dict(affect_module.state) if hasattr(affect_module, "state") else {}
        return (snap,)


class ASTRAAffectDisplay:
    """
    Visual mood meter — renders valence / arousal / curiosity bars in the ComfyUI canvas.
    OUTPUT_NODE so it always executes even if nothing downstream depends on it.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"affect_state": (AFFECT_STATE,)}}

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("mood_summary",)
    FUNCTION = "display"
    CATEGORY = "ASTRA/Affect"
    OUTPUT_NODE = True

    def display(self, affect_state):
        v = affect_state.get("valence", 0.0)
        a = affect_state.get("arousal", 0.0)
        c = affect_state.get("curiosity", 0.35)

        def _bar(val, lo=-1, hi=1, width=20):
            frac = (val - lo) / (hi - lo)
            filled = int(frac * width)
            return "█" * filled + "░" * (width - filled)

        mood = ("buoyant 😊" if v > 0.3 else
                "melancholic 😔" if v < -0.2 else
                "calm 😐")
        energy = "energised ⚡" if a > 0.3 else ("flat 😴" if a < -0.3 else "steady")
        inquisitiveness = "deeply curious 🔍" if c > 0.6 else "focused"

        summary = (
            f"Valence   {_bar(v):20s} {v:+.2f}  {mood}\n"
            f"Arousal   {_bar(a):20s} {a:+.2f}  {energy}\n"
            f"Curiosity {_bar(c,0,1):20s} {c:.2f}   {inquisitiveness}"
        )
        return {"ui": {"text": [summary]}, "result": (summary,)}


NODE_CLASS_MAPPINGS = {
    "ASTRAAffectLoad":    ASTRAAffectLoad,
    "ASTRAAffectUpdate":  ASTRAAffectUpdate,
    "ASTRAAffectDisplay": ASTRAAffectDisplay,
}
