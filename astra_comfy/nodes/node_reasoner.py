"""node_reasoner.py — Reasoner (meta-cognition) node."""
from __future__ import annotations
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from astra_comfy.types import ASTRA_CONFIG, LLM_CLIENT, MEMORY_STORE, AFFECT_STATE, REASONING


class ASTRAReasonerDirective:
    """
    Meta-cognitive self-assessment. ASTRA examines her own recent behaviour and
    produces a DIRECTIVE — an instruction to her future self about what to change.

    This is the 'thinking about thinking' layer: not what to do next,
    but how to approach the next thing differently based on what just happened.
    Directives can be BREAK_LOOP, CHANGE_STRATEGY, PERSIST, EXPLORE, etc.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "llm_client":      (LLM_CLIENT,),
                "recent_outcomes": ("STRING", {"multiline": True, "forceInput": True}),
            },
            "optional": {
                "affect_state": (AFFECT_STATE,),
                "memory_store": (MEMORY_STORE,),
                "config":       (ASTRA_CONFIG,),
                "n_history":    ("INT", {"default": 5, "min": 1, "max": 20}),
            },
        }

    RETURN_TYPES = (REASONING, "STRING")
    RETURN_NAMES = ("directive", "directive_text")
    FUNCTION = "reason"
    CATEGORY = "ASTRA/Reasoner"

    def reason(self, llm_client, recent_outcomes, affect_state=None,
               memory_store=None, config=None, n_history=5):
        try:
            from reasoner import Reasoner
            r = Reasoner(llm=llm_client, cfg=config)
            directive = r.generate_directive(recent_outcomes)
            return (directive, directive)
        except Exception:
            pass

        mood = ""
        if affect_state:
            v = affect_state.get("valence", 0.15)
            a = affect_state.get("arousal", 0.0)
            mood = f"Current mood: valence={v:.2f}, arousal={a:.2f}."

        system = (
            "You are ASTRA's meta-cognitive reasoner. Analyse the recent outcomes and produce "
            "exactly ONE directive for the next cycle. Choose from: BREAK_LOOP | CHANGE_STRATEGY | "
            "PERSIST | EXPLORE | CONSOLIDATE | REDUCE_SCOPE. "
            "Reply with: DIRECTIVE: <type> — <one sentence reason>."
        )
        prompt = f"Recent outcomes (last {n_history}):\n{recent_outcomes}\n\n{mood}\n\nWhat should ASTRA do differently?"

        directive = llm_client.query(prompt, system=system, temp=0.35)
        return (directive, directive)


NODE_CLASS_MAPPINGS = {"ASTRAReasonerDirective": ASTRAReasonerDirective}
