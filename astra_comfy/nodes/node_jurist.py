"""node_jurist.py — Jurist (adversarial fact court) node."""
from __future__ import annotations
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from astra_comfy.types import ASTRA_CONFIG, LLM_CLIENT, MEMORY_STORE, CLAIM, VERDICT


class ASTRAJuristTrial:
    """
    Run an adversarial 3-stage fact trial on a claim:
      1. Prosecutor — builds the strongest case against the claim
      2. Defense    — argues for the claim's validity
      3. Judge      — weighs both and delivers a verdict with confidence

    Wire to MEMORY_STORE so the verdict is stored back into long-term memory.
    The claim enters; a VERDICT string and a MEMORY_STORE-ready summary exit.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "llm_client": (LLM_CLIENT,),
                "claim":      ("STRING", {"multiline": True, "forceInput": True}),
            },
            "optional": {
                "evidence": ("STRING", {"multiline": True, "default": ""}),
                "config":   (ASTRA_CONFIG,),
            },
        }

    RETURN_TYPES = (VERDICT, "STRING", "STRING")
    RETURN_NAMES = ("verdict", "prosecutor_case", "defense_case")
    FUNCTION = "trial"
    CATEGORY = "ASTRA/Jurist"
    OUTPUT_NODE = True

    def trial(self, llm_client, claim, evidence="", config=None):
        try:
            from jurist import Jurist
            j = Jurist(llm=llm_client, cfg=config)
            verdict_text = j.adjudicate(claim, evidence or claim)
            return (verdict_text, "", "", )
        except Exception:
            pass

        # Inline mini-trial if Jurist module unavailable
        def _query(role_prompt, temp=0.1):
            return llm_client.query(role_prompt, temp=temp)

        prosecutor = _query(
            f"You are a rigorous fact-checker. Argue AGAINST this claim with evidence and logic:\n\nClaim: {claim}\nEvidence: {evidence}\n\nMake the strongest case for why this might be false or misleading."
        )
        defense = _query(
            f"You are a defense advocate. Argue FOR this claim:\n\nClaim: {claim}\nEvidence: {evidence}\nProsecution argued: {prosecutor[:300]}\n\nMake the strongest case for why this is valid."
        )
        verdict = _query(
            f"You are an impartial judge. Given:\nClaim: {claim}\nProsecution: {prosecutor[:400]}\nDefense: {defense[:400]}\n\nDeliver a verdict: CONFIRMED, REFUTED, or INCONCLUSIVE, followed by a one-sentence reason and confidence percentage.",
            temp=0.0,
        )
        return (verdict, prosecutor, defense)


NODE_CLASS_MAPPINGS = {"ASTRAJuristTrial": ASTRAJuristTrial}
