# -*- coding: utf-8 -*-
"""SI limit-cycle FIX 1–3: Signal B filter, grounded mode, ungrounded actor SI."""
from __future__ import annotations

import unittest

from continuity import (
    _active_self_improve,
    _si_desc_is_vague,
    si_obligation_is_grounded,
)


class SignalB(unittest.TestCase):
    def test_excludes_self_improve_mode_blocks(self):
        si_only = [
            (
                f"Step {i} [EXPERIMENT]: EXPERIMENT: x | y -> "
                "[ARBITER] EXPERIMENT is illegal this cycle (mode=self_improve)"
            )
            for i in range(1, 6)
        ]
        self.assertIsNone(_active_self_improve(si_only))

    def test_counts_other_mode_blocks(self):
        rec = [
            (
                f"Step {i} [EXPERIMENT]: EXPERIMENT: x | y -> "
                "[ARBITER] EXPERIMENT is illegal this cycle (mode=record_experiment)"
            )
            for i in range(1, 6)
        ]
        ob = _active_self_improve(rec)
        self.assertIsNotNone(ob)
        self.assertIn("record_experiment", ob["error_type"])


class GroundedSI(unittest.TestCase):
    def test_vague_descriptions(self):
        self.assertTrue(
            _si_desc_is_vague("Improve the efficiency of Betti number computation")
        )
        self.assertTrue(_si_desc_is_vague("Improve claim ID fallback"))
        self.assertFalse(
            _si_desc_is_vague("fix recurring TypeError in dream_exec pipeline")
        )

    def test_post_without_snapshot_ungrounded(self):
        ob = {
            "mode": "self_improve",
            "required_next_move": "SELF_IMPROVE: --post",
        }
        self.assertFalse(si_obligation_is_grounded(ob, workspace="."))

    def test_vague_seed_ungrounded(self):
        ob = {
            "mode": "self_improve",
            "required_next_move": (
                "SELF_IMPROVE: astra_tools/betti_calculator.py | "
                "Improve the efficiency of Betti number computation"
            ),
        }
        self.assertFalse(si_obligation_is_grounded(ob, workspace="."))

    def test_concrete_bug_grounded(self):
        ob = {
            "mode": "self_improve",
            "required_next_move": (
                "SELF_IMPROVE: dream_exec.py | "
                "fix recurring TypeError on consecutive cycles"
            ),
        }
        self.assertTrue(si_obligation_is_grounded(ob, workspace="."))


class ActorSIFilter(unittest.TestCase):
    def test_actor_drops_vague_self_improve(self):
        from types import SimpleNamespace
        from dream import Subconscious
        from critic import CriticPrediction

        class FC:
            last_context_key = "0|steady|low|nominal"

            def predict(self, ctx, verb, quiet=False):
                table = {"SELF_IMPROVE": 0.9, "EXPERIMENT": 0.4}
                return CriticPrediction(
                    ctx or "?", verb, table.get(verb, 0.5), 1.0
                )

        mono = """OBSERVATION: stuck.
CANDIDATE ACTIONS:
1. SELF_IMPROVE: astra_tools/betti_calculator.py | Improve the efficiency of Betti number computation
2. EXPERIMENT: circle | import numpy as np; print(1)
EXPECTED OUTCOME: progress
FINAL COMMAND: EXPERIMENT: circle | import numpy as np; print(1)
"""
        import os
        os.environ["ASTRA_ACTOR_COUPLING"] = "1"
        stub = SimpleNamespace(
            brain=SimpleNamespace(omega=SimpleNamespace(critic=FC()))
        )
        out = Subconscious._actor_select_command(
            stub,
            mono,
            "EXPERIMENT: circle | import numpy as np; print(1)",
        )
        self.assertTrue(out.upper().startswith("EXPERIMENT"), out)
        self.assertNotIn("Improve the efficiency", out)


if __name__ == "__main__":
    unittest.main()
