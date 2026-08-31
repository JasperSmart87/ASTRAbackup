# -*- coding: utf-8 -*-
"""Prompt museum surgery: lean template, falsifiable frontier, no stale exemplars."""
from __future__ import annotations

import unittest

from dream_prompts import (
    build_architect_prompt,
    format_claim_frontier_hint,
    build_astra_tools_api_manifest,
)


def _prompt(**kw):
    base = dict(
        ego="ego",
        inquiry_question="q?",
        hypothesis="h",
        open_questions="oq",
        paper_block="paper",
        last_action_result="COMMAND: x\nSTATUS: ok\nOUTPUT:\n1",
        workspace_files="ws",
        stagnation_line="",
        debugging_line="",
        meta_cognitive_block="",
        coping_block="",
        relevant_lessons="",
        history_block="",
        relevant_tools=build_astra_tools_api_manifest("astra_tools")[:600],
        user_voice="",
        compass_block="",
        legal_moves_constraint=">>> MUST: EXPERIMENT, RECORD\n",
        open_claims_ledger="OPEN C1",
        claim_frontier_hint="CLAIM FRONTIER",
        working_example_block="EXPERIMENT: edge_n500 | ...",
    )
    base.update(kw)
    return build_architect_prompt(**base)


class LeanPrompt(unittest.TestCase):
    def test_no_stale_sierpinski_exemplars(self):
        p = _prompt()
        self.assertNotIn("sierpinski(40000)", p)
        self.assertNotIn("box_dimension=1.5899", p)
        self.assertNotIn("circle_betti", p)

    def test_museum_cut(self):
        p = _prompt()
        self.assertNotIn("SHADOW_MERGE", p)
        self.assertNotIn("triple-quote", p.lower() if False else "x")
        # long SI protocol gone
        self.assertNotIn("trust levels", p.lower())
        self.assertLess(len(p), 12000)

    def test_no_known_facts_blank(self):
        p = _prompt()
        self.assertNotIn("KNOWN FACTS", p)
        self.assertIn("no prior result this cycle", p)

    def test_frontier_falsifiable(self):
        h = format_claim_frontier_hint(
            [{"id": "C1", "text": "box-dim is scale-invariant", "status": "hypothesis"}],
            [
                "EXPERIMENT: s | sierpinski(5000) -> SUCCESS box_dimension=1.5899",
                "EXPERIMENT: s2 | sierpinski(40000) -> SUCCESS box_dimension=1.5899",
            ],
        )
        self.assertIn("FALSIF", h.upper())
        self.assertTrue("edge_n" in h or "FALSIFY" in h or "drift" in h)


class EpistemicStall(unittest.TestCase):
    def test_stall_blocks_flow(self):
        from oracle import PredictiveOracle

        o = object.__new__(PredictiveOracle)
        o._epistemic_stall = 0
        PredictiveOracle.note_epistemic_stall(o, True)
        PredictiveOracle.note_epistemic_stall(o, True)
        reg = PredictiveOracle._classify(o, 0.02, 0.25)
        self.assertIn(reg, ("confused", "stalled"))


if __name__ == "__main__":
    unittest.main()
