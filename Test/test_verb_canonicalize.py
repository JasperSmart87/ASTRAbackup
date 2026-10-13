# -*- coding: utf-8 -*-
"""U4-1 — canonicalize verb labels (PLAN_BEYOND_AASI_2026-07-30).

Acceptance:
  - markdown bold verbs collapse (`** EXPERIMENT` -> EXPERIMENT)
  - predicted and actual sides share one enum after canonicalize
  - parse_command / arbiter / mirror extract_verb all agree
"""
from __future__ import annotations

import unittest

from command_model import (
    KNOWN_VERBS,
    canonicalize_verb,
    parse_command,
    verbs_share_enum,
)
from astra_v4.arbiter import _verb_of
import behavior_guards as bg
from mirror import SelfModel


class CanonicalizeVerb(unittest.TestCase):
    def test_markdown_bold_experiment(self):
        """Smoking gun from the Beyond plan: `** EXPERIMENT` accuracy 0.000."""
        self.assertEqual(canonicalize_verb("** EXPERIMENT"), "EXPERIMENT")
        self.assertEqual(canonicalize_verb("**EXPERIMENT**"), "EXPERIMENT")
        self.assertEqual(
            canonicalize_verb("** EXPERIMENT: foo | print(1)"), "EXPERIMENT"
        )

    def test_markdown_and_noise(self):
        self.assertEqual(canonicalize_verb("***WRITE***"), "WRITE")
        self.assertEqual(canonicalize_verb("`READ`"), "READ")
        self.assertEqual(canonicalize_verb("  patch: file | a | b"), "PATCH")

    def test_synonyms(self):
        self.assertEqual(canonicalize_verb("HYPOTHESIS: x"), "HYPOTHESIZE")
        self.assertEqual(canonicalize_verb("SYNTHESISE: y"), "SYNTHESIZE")

    def test_step_bracket(self):
        self.assertEqual(
            canonicalize_verb("Step 1 [EXPERIMENT]: ran"), "EXPERIMENT"
        )
        self.assertEqual(canonicalize_verb("Step 3 [READ]: ok"), "READ")

    def test_slash_compound(self):
        self.assertEqual(canonicalize_verb("FORGE/EXECUTE_TOOL: x"), "FORGE")

    def test_unknown_empty(self):
        self.assertEqual(canonicalize_verb("notaverb"), "")
        self.assertEqual(canonicalize_verb("** FINAL COMMAND"), "")
        self.assertEqual(canonicalize_verb(""), "")

    def test_result_in_known_enum(self):
        for raw in (
            "** EXPERIMENT",
            "HYPOTHESIS",
            "READ: x",
            "SELF_IMPROVE: dream_exec.py | fix",
            "EXECUTE_TOOL: x",
        ):
            c = canonicalize_verb(raw)
            self.assertIn(c, KNOWN_VERBS, msg=f"{raw!r} -> {c!r}")

    def test_predicted_actual_share_enum(self):
        """Both sides of a comparison land in the same vocabulary."""
        self.assertTrue(
            verbs_share_enum("** EXPERIMENT", "EXPERIMENT: print(1)")
        )
        self.assertTrue(verbs_share_enum("HYPOTHESIS", "HYPOTHESIZE: claim"))
        # Outcome labels are NOT verbs — must not share the command enum
        self.assertFalse(verbs_share_enum("FILE_READ", "EXPERIMENT"))
        self.assertFalse(verbs_share_enum("LITERATURE_FOUND", "RESEARCH"))


class WireSitesAgree(unittest.TestCase):
    def test_parse_command(self):
        c = parse_command("** EXPERIMENT: foo | print(1)")
        self.assertIsNotNone(c)
        self.assertEqual(c.verb, "EXPERIMENT")

    def test_arbiter_verb_of(self):
        self.assertEqual(_verb_of("** EXPERIMENT: x"), "EXPERIMENT")
        self.assertEqual(_verb_of("HYPOTHESIS: y"), "HYPOTHESIZE")

    def test_behavior_guards_verb_of(self):
        self.assertEqual(bg._verb_of("** EXPERIMENT: x"), "EXPERIMENT")
        self.assertEqual(bg._verb_of("**EXPERIMENT**: body"), "EXPERIMENT")

    def test_mirror_extract_verb(self):
        log = "** EXPERIMENT: foo\nSTDOUT: 1\n"
        self.assertEqual(
            SelfModel.extract_verb(log, known=KNOWN_VERBS), "EXPERIMENT"
        )
        self.assertEqual(
            SelfModel.extract_verb("Step 3 [READ]: done", known=KNOWN_VERBS),
            "READ",
        )

    def test_mirror_reconcile_matches_markdown_actual(self):
        """Predicted EXPERIMENT + actual `** EXPERIMENT` must verb_match."""
        import os
        import tempfile
        from mirror import SelfModelConfig
        _td = tempfile.TemporaryDirectory()                  # SelfModel() alone persists to ./mirror_state.json: her real Mirror
        self.addCleanup(_td.cleanup)
        m = SelfModel(cfg=SelfModelConfig(state_path=os.path.join(_td.name, "mirror_state.json")))
        pred = m.predict_self("cycle-u4-1", situation={"is_stuck": False, "error_count": 0})
        from dataclasses import replace
        pred = replace(
            pred,
            predicted_verb="EXPERIMENT",
            verb_distribution={**dict(pred.verb_distribution), "EXPERIMENT": 0.9},
        )
        report = m.reconcile_self(
            pred,
            actual_verb="** EXPERIMENT",
            actual_reward=0.5,
        )
        self.assertTrue(report.verb_match)
        self.assertEqual(report.actual_verb, "EXPERIMENT")


if __name__ == "__main__":
    unittest.main()
