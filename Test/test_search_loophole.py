# -*- coding: utf-8 -*-
"""FIX A–D: SEARCH result novelty, frontier carrot, experiment novelty flag."""
from __future__ import annotations

import unittest

from novelty_reward import (
    research_result_is_stale,
    reward_clamp_for,
    experiment_command_is_novel,
    STALE_RESEARCH_REWARD,
)
from dream_prompts import format_claim_frontier_hint


class SearchResultNovelty(unittest.TestCase):
    def test_rephrased_query_same_facts_is_stale(self):
        hist = [
            "Step 1 [SEARCH]: SEARCH: fractal dimension box counting -> "
            "SUCCESS: Sierpinski box dim approx 1.585 known result",
            "Step 2 [SEARCH]: SEARCH: box counting method -> "
            "SUCCESS: the box-counting dimension of the Sierpinski triangle "
            "is approximately 1.585",
        ]
        res = (
            "SUCCESS: The box-counting dimension of the Sierpinski triangle "
            "is well known to be approximately 1.585"
        )
        self.assertTrue(research_result_is_stale(res, hist))
        cl = reward_clamp_for(
            "SEARCH: box-counting dimension Sierpinski triangle fractal",
            res,
            hist,
        )
        self.assertIsNotNone(cl)
        self.assertIn("stale_research", cl[0])
        self.assertLessEqual(cl[1], STALE_RESEARCH_REWARD + 0.01)

    def test_genuinely_new_search_content_not_stale(self):
        hist = [
            "Step 1 [SEARCH]: SEARCH: fractal dim -> SUCCESS: box dim 1.585",
        ]
        res = (
            "SUCCESS: Persistent homology of the Vietoris-Rips complex yields "
            "Betti numbers that capture loops and voids in point clouds; "
            "ripser implements this efficiently for moderate n."
        )
        # first-ish content about ripser/homology should not clamp purely on tags
        # if tags empty, content novel words should pass
        self.assertFalse(research_result_is_stale(res, hist))


class ExperimentNovelty(unittest.TestCase):
    def test_known_signature_not_novel(self):
        cmd = (
            "EXPERIMENT: s | from astra_tools.fractals import sierpinski\n"
            "sierpinski(5000)"
        )
        hist = [
            "Step 1 [EXPERIMENT]: " + cmd + " -> SUCCESS: EXPERIMENT_RAN box=1.58"
        ]
        self.assertFalse(experiment_command_is_novel(cmd, hist))

    def test_new_size_is_novel(self):
        hist = [
            "Step 1 [EXPERIMENT]: EXPERIMENT: s | from astra_tools.fractals "
            "import sierpinski\nsierpinski(5000) -> SUCCESS: EXPERIMENT_RAN"
        ]
        cmd = (
            "EXPERIMENT: s2 | from astra_tools.fractals import sierpinski\n"
            "sierpinski(160000)"
        )
        self.assertTrue(experiment_command_is_novel(cmd, hist))


class FrontierCarrot(unittest.TestCase):
    def test_suggests_concrete_experiment(self):
        hist = [
            "Step 1 [EXPERIMENT]: EXPERIMENT: s | sierpinski(5000) -> SUCCESS"
        ]
        text = format_claim_frontier_hint(
            [{"id": "C1", "text": "dim scale invariant", "status": "hypothesis"}],
            hist,
        )
        self.assertIn("CLAIM FRONTIER", text)
        self.assertTrue(
            "scale_n" in text or "koch" in text or "Suggested novel" in text,
            text[:500],
        )


if __name__ == "__main__":
    unittest.main()
