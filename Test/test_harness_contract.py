# -*- coding: utf-8 -*-
"""Harness contract: ground-truth slots in architect prompt (anti-flatten)."""
from __future__ import annotations

import unittest

from dream_prompts import (
    build_architect_prompt,
    build_astra_tools_api_manifest,
    format_last_action_ground_truth,
    format_open_claims_ledger,
    format_claim_frontier_hint,
)


class ApiManifest(unittest.TestCase):
    def test_lists_real_exports(self):
        m = build_astra_tools_api_manifest("astra_tools")
        self.assertIn("LIVE TOOL API", m)
        self.assertIn("FORGE", m)
        self.assertIn("astra_tools.fractals", m)
        self.assertIn("sierpinski", m)
        self.assertIn("box_count_dimension", m)


class LastAction(unittest.TestCase):
    def test_command_status_output(self):
        block = format_last_action_ground_truth(
            command="EXPERIMENT: dim | print(1.58)",
            status="ok",
            stdout="box_dimension=1.5899",
        )
        self.assertIn("COMMAND:", block)
        self.assertIn("STATUS: ok", block)
        # RUN9 split the single OUTPUT: slot into MEASURED OUTPUT vs
        # SYSTEM STATUS so only measured numbers may be RECORDed
        # (dream_prompts.py:324-331; Test/test_run9_measured_status.py
        # pins the new sections). The invariant here is that the stdout
        # still reaches the architect under an output label -- and, since
        # the split, that a real measurement lands on the MEASURED side
        # rather than in the system-status bucket she must never RECORD.
        self.assertRegex(block, r"-+ MEASURED OUTPUT\b")
        self.assertIn("1.5899", block)
        measured = block.split("MEASURED OUTPUT", 1)[1]
        measured = measured.split("SYSTEM STATUS", 1)[0]
        self.assertIn("1.5899", measured)


class ClaimsLedger(unittest.TestCase):
    def test_real_ids_no_fiction(self):
        text = format_open_claims_ledger([
            {"id": "C21", "text": "dim invariant", "status": "hypothesis"},
        ])
        self.assertIn("C21", text)
        self.assertIn("OPEN CLAIMS LEDGER", text)
        self.assertNotIn("C42", text)
        self.assertNotIn("C43", text)

    def test_empty_ledger_anti_example(self):
        text = format_open_claims_ledger([])
        self.assertIn("none open", text.lower())
        self.assertIn("Never invent", text)


class PromptAssembly(unittest.TestCase):
    def test_legal_verbs_before_observation(self):
        p = build_architect_prompt(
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
            relevant_tools=build_astra_tools_api_manifest("astra_tools"),
            user_voice="",
            compass_block="",
            legal_moves_constraint=">>> MUST: EXPERIMENT, RECORD\n",
            open_claims_ledger=format_open_claims_ledger([
                {"id": "C1", "text": "t", "status": "hypothesis"}
            ]),
            claim_frontier_hint=format_claim_frontier_hint([
                {"id": "C1", "text": "t", "status": "hypothesis"}
            ]),
        )
        self.assertIn("LEGAL VERBS THIS CYCLE", p)
        self.assertIn("OPEN CLAIMS LEDGER", p)
        self.assertIn("LIVE TOOL API", p)
        self.assertIn("CLAIM FRONTIER", p)
        self.assertLess(
            p.find("LEGAL VERBS THIS CYCLE"),
            p.find("OBSERVATION:"),
        )
        self.assertIn("from LEGAL VERBS only", p)
        self.assertIn("ONLY quote COMMAND/STATUS/OUTPUT", p)


if __name__ == "__main__":
    unittest.main()
