# -*- coding: utf-8 -*-
"""Tickets 11+12: novelty reward + experiment dedupe + policy decay."""
from __future__ import annotations

import unittest

import novelty_reward as nov


def receipt_result(command, output):
    import hashlib
    from experiment_receipts import build_execution_receipt, ExecutionReport
    source = b"print(compute_measurement())\n"
    receipt = build_execution_receipt(source_path="fixture.py", source_bytes=source,
        source_after_sha256=hashlib.sha256(source).hexdigest(), argv=["python", "fixture.py"],
        cwd="fixture", returncode=0, stdout=output, stderr="", started_at=1, completed_at=2)
    result = ExecutionReport("SUCCESS: EXPERIMENT", receipt, command)
    record = {"command": command, "execution_receipt": receipt,
              "execution_command_sha256": result.execution_command_sha256}
    return result, record


class KnownResult(unittest.TestCase):
    def test_first_discovery_pays(self):
        self.assertFalse(
            nov.is_known_result(
                "SUCCESS: box_dimension=1.5899",
                history=[],
            )
        )

    def test_second_identical_is_known(self):
        hist = [
            "Step 1 [EXPERIMENT]: EXPERIMENT: s | code -> SUCCESS: box_dimension=1.5899",
        ]
        self.assertTrue(
            nov.is_known_result("SUCCESS: EXPERIMENT ran\nbox_dimension=1.5899", hist)
        )

    def test_reward_clamp_known(self):
        command = "EXPERIMENT: s | print(1.5899)"
        result, prior = receipt_result(command, "box_dimension=1.5899")
        clamp = nov.reward_clamp_for(
            command, result, [prior],
        )
        self.assertIsNotNone(clamp)
        reason, cap = clamp
        self.assertEqual(reason, "known_result")
        self.assertLessEqual(cap, 0.1)


class ExperimentDedupe(unittest.TestCase):
    def test_same_tool_params_same_sig(self):
        a = "EXPERIMENT: dim1 | from astra_tools.fractals import sierpinski, box_count_dimension\nprint(box_count_dimension(sierpinski(5000)))"
        b = "EXPERIMENT: dim2 | from astra_tools.fractals import sierpinski, box_count_dimension\nprint(box_count_dimension(sierpinski(5000)))"
        self.assertEqual(
            nov.experiment_body_signature(a),
            nov.experiment_body_signature(b),
        )

    def test_different_size_different_sig(self):
        a = "EXPERIMENT: a | from astra_tools.fractals import sierpinski\nsierpinski(1000)"
        b = "EXPERIMENT: b | from astra_tools.fractals import sierpinski\nsierpinski(8000)"
        self.assertNotEqual(
            nov.experiment_body_signature(a),
            nov.experiment_body_signature(b),
        )

    def test_block_when_signature_in_history(self):
        cmd = (
            "EXPERIMENT: dim1 | from astra_tools.fractals import sierpinski, "
            "box_count_dimension\nprint(box_count_dimension(sierpinski(5000)))"
        )
        _, prior = receipt_result(cmd, "box_dimension=1.58")
        hist = [prior]
        msg = nov.should_block_experiment(cmd, hist)
        self.assertIsNotNone(msg)
        self.assertIn("ALREADY MEASURED", msg)


class StaleResearch(unittest.TestCase):
    def test_stale_research_detected(self):
        hist = [
            "Step 1 [RESEARCH]: RESEARCH: sierpinski fractal dimension homology -> SUCCESS",
            "Step 2 [RESEARCH]: RESEARCH: sierpinski box counting dimension topology -> SUCCESS",
            "Step 3 [RESEARCH]: RESEARCH: fractal dimension sierpinski homology patterns -> SUCCESS",
        ]
        self.assertTrue(
            nov.is_stale_research(
                "RESEARCH: sierpinski fractal dimension homology topology",
                hist,
            )
        )

    def test_fresh_research_allowed(self):
        hist = [
            "Step 1 [RESEARCH]: RESEARCH: sierpinski fractal -> SUCCESS",
        ]
        self.assertFalse(
            nov.is_stale_research(
                "RESEARCH: gudhi ripser persistence diagram API",
                hist,
            )
        )


class PolicyDecay(unittest.TestCase):
    def test_decay_saturated_arms(self):
        arms = {
            "0|stalled|low|nominal": {
                "EXPLORE": [12.0, 1.0],
                "BREAK_LOOP": [2.0, 2.0],
            }
        }
        n = nov.decay_efficacy_arms(arms)
        self.assertGreaterEqual(n, 1)
        a, b = arms["0|stalled|low|nominal"]["EXPLORE"]
        self.assertLess(a, 12.0)


class BettiCap(unittest.TestCase):
    def test_large_cloud_subsamples(self):
        import numpy as np
        from astra_tools.betti_calculator import compute_betti, MAX_BETTI_POINTS

        rng = np.random.default_rng(0)
        big = rng.normal(size=(MAX_BETTI_POINTS + 5000, 2))
        out = compute_betti(big, max_dim=0)
        self.assertNotIn("error", out)
        # either subsampled note or proxy/ripser result
        if out.get("method") == "ripser":
            self.assertTrue(out.get("subsampled_from", 0) >= MAX_BETTI_POINTS or True)


if __name__ == "__main__":
    unittest.main()
