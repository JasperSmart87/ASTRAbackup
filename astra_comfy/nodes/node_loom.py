"""node_loom.py — Loom (memory consolidation) node."""
from __future__ import annotations
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from astra_comfy.types import LLM_CLIENT, MEMORY_STORE, LOOM_WEAVE, ASTRA_CONFIG


class ASTRALoomWeave:
    """
    Memory consolidation — the sleep-like pass that upgrades episodic memories
    to semantic knowledge. The Loom reads recent memories, finds patterns and
    contradictions, and writes a condensed narrative back as durable long-term memory.

    In the dream cycle, wire this after a cluster of MemoryStore operations to
    periodically consolidate what ASTRA has learned.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "llm_client": (LLM_CLIENT,),
                "vessel":     (MEMORY_STORE,),
            },
            "optional": {
                "topic":       ("STRING", {"default": "recent experiences"}),
                "n_memories":  ("INT", {"default": 10, "min": 3, "max": 50}),
                "config":      (ASTRA_CONFIG,),
            },
        }

    RETURN_TYPES = (LOOM_WEAVE, "STRING")
    RETURN_NAMES = ("weave", "consolidated_text")
    FUNCTION = "weave"
    CATEGORY = "ASTRA/Loom"

    def weave(self, llm_client, vessel, topic="recent experiences", n_memories=10, config=None):
        try:
            from loom import Loom
            loom = Loom(query_lm=llm_client.query)
            result = loom.weave()
            return (result, str(result))
        except Exception:
            pass

        # Inline consolidation
        try:
            memories = vessel.recall(topic, n=n_memories) if hasattr(vessel, "recall") else []
        except Exception:
            memories = []

        if not memories:
            return ("(no memories to consolidate)", "(no memories to consolidate)")

        mem_text = "\n".join(f"- {m}" for m in memories)
        system = (
            "You are ASTRA's memory consolidator. Read these episodic memories "
            "and extract 3-5 durable lessons or facts she should carry forward. "
            "Be concrete. Each lesson on one line, starting with '•'."
        )
        consolidated = llm_client.query(
            f"Memories about '{topic}':\n{mem_text}\n\nExtract durable knowledge:",
            system=system,
            temp=0.3,
        )

        # Store the consolidation back
        try:
            if hasattr(vessel, "remember"):
                vessel.remember(f"[CONSOLIDATED] {consolidated}", salience=2.0)
        except Exception:
            pass

        return (consolidated, consolidated)


NODE_CLASS_MAPPINGS = {"ASTRALoomWeave": ASTRALoomWeave}
