"""
test_themes.py -- the abandoned-inquiry ledger carries a deduped REASON (2026-07-14).

On project rotation the bridge records the abandoned theme AND why it was concluded.
The synthesiser is shown that deduped 'already tried, here's why it died' list so she
stops relitigating the same dead end -- a nudge to a free chooser, not a topic cage.
"""
from __future__ import annotations

import tempfile
import unittest

import themes


class ReasonLedger(unittest.TestCase):
    def setUp(self):
        self.ws = tempfile.mkdtemp()

    def test_reason_is_stored_and_surfaced(self):
        themes.record_abandoned(self.ws, "Fractal Aesthetics: to find beauty",
                                "no computable numeric target")
        detail = themes.recent_abandoned_detail(self.ws)
        self.assertEqual(len(detail), 1)
        self.assertEqual(detail[0]["theme"], "Fractal Aesthetics")
        self.assertIn("computable", detail[0]["reason"])

    def test_dedup_keeps_newest_reason(self):
        themes.record_abandoned(self.ws, "Fractal Aesthetics: v1", "no number yet")
        themes.record_abandoned(self.ws, "Narrative Causality: DAGs", "no step progress")
        themes.record_abandoned(self.ws, "Fractal Aesthetics: v2", "still no number; human-subjects")
        detail = themes.recent_abandoned_detail(self.ws)
        frac = [d for d in detail if d["theme"] == "Fractal Aesthetics"]
        self.assertEqual(len(frac), 1, "theme must appear once (deduped)")
        self.assertIn("human-subjects", frac[0]["reason"], "newest reason wins")

    def test_newest_first_order(self):
        themes.record_abandoned(self.ws, "Alpha", "a")
        themes.record_abandoned(self.ws, "Beta", "b")
        detail = themes.recent_abandoned_detail(self.ws)
        self.assertEqual([d["theme"] for d in detail], ["Beta", "Alpha"])

    def test_string_api_backward_compatible(self):
        themes.record_abandoned(self.ws, "Gamma: goal", "some reason")
        # the older string API (used by the similarity gate) must be unchanged
        self.assertEqual(themes.recent_abandoned(self.ws), ["Gamma"])

    def test_reason_whitespace_collapsed_and_capped(self):
        themes.record_abandoned(self.ws, "Delta", "  many\n\n  spaces\there  " + "x" * 400)
        r = themes.recent_abandoned_detail(self.ws)[0]["reason"]
        self.assertNotIn("\n", r)
        self.assertNotIn("  ", r)
        self.assertLessEqual(len(r), 160)

    def test_missing_reason_is_tolerated(self):
        themes.record_abandoned(self.ws, "Epsilon: no reason given")   # reason omitted
        d = themes.recent_abandoned_detail(self.ws)[0]
        self.assertEqual(d["theme"], "Epsilon")
        self.assertEqual(d["reason"], "")


class ContentSimilarity(unittest.TestCase):
    """The rotation-loop bug (live 2026-07-22): six verbose rewordings of ONE
    fractal-efficiency question all sat in the ring, but raw-word Jaccard dipped
    under 0.6 so the synthesiser re-created the theme every rotation. Content-word
    containment must recognise them as the same attractor."""

    RING = [
        "What is the computational efficiency of using NumPy to generate synthetic "
        "fractal-like structures and how does it compare to traditional rendering "
        "methods in digital art?",
        "What is the computational efficiency of generating synthetic fractal-like "
        "structures using Python's NumPy library for digital art applications?",
    ]

    def test_reworded_same_topic_is_caught(self):
        cand = ("What is the computational efficiency of using NumPy to generate "
                "synthetic fractal-like structures that mimic natural phenomena in "
                "digital art, and how does this method compare to traditional "
                "rendering techniques?")
        self.assertTrue(themes.is_too_similar(cand, self.RING))

    def test_shorter_variant_contained_is_caught(self):
        self.assertTrue(themes.is_too_similar(
            "Computational efficiency of NumPy fractal generation", self.RING))

    def test_genuinely_different_subject_passes(self):
        self.assertFalse(themes.is_too_similar(
            "What is the relationship between sleep quality and memory consolidation?",
            self.RING))

    def test_different_efficiency_topic_passes(self):
        # shares "computational efficiency" scaffolding but a different subject
        self.assertFalse(themes.is_too_similar(
            "What is the computational efficiency of quicksort versus mergesort on "
            "nearly-sorted integer arrays?", self.RING))

    def test_empty_and_stopword_only_pass(self):
        self.assertFalse(themes.is_too_similar("the of and how", self.RING))
        self.assertFalse(themes.is_too_similar("", self.RING))

if __name__ == "__main__":
    unittest.main()
