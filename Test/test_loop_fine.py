"""
test_loop_fine.py -- escalating fine for repeating behaviour (Jasper, 2026-07-14).

Concept-level detection (reworded repeats count), productive retries spared and reset,
kill-switch OFF by default, escalation past a free threshold.
"""
from __future__ import annotations

import os
import unittest

import loop_fine


def _repo_root():
    """Repo root, regardless of where this test file lives.

    The suite moved from the repo root into Test/ on 2026-08-03, so
    dirname(__file__) is no longer the root. pytest.ini marks it.
    """
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


class LoopFinePure(unittest.TestCase):
    def setUp(self):
        self._prev = os.environ.get("ASTRA_LOOP_FINE")
        os.environ["ASTRA_LOOP_FINE"] = "1"

    def tearDown(self):
        if self._prev is None:
            os.environ.pop("ASTRA_LOOP_FINE", None)
        else:
            os.environ["ASTRA_LOOP_FINE"] = self._prev

    def test_two_free_then_escalates(self):
        t = loop_fine.LoopTracker()
        q = "RESEARCH: directed graphs and causal inference in narratives"
        levels = [t.observe(q, False) for _ in range(5)]
        self.assertEqual(levels, [0, 0, 1, 2, 3])        # threshold=3: two free
        fines = [loop_fine.fine_for_level(l) for l in levels]
        self.assertEqual([round(f, 2) for f in fines], [0.0, 0.0, 0.2, 0.4, 0.6])

    def test_reworded_counts_as_same_concept(self):
        t = loop_fine.LoopTracker()
        a = "RESEARCH: directed graphs causal inference narratives"
        b = "RESEARCH: causal inference in narratives using directed graphs"  # reworded
        self.assertEqual(t.observe(a, False), 0)
        self.assertEqual(t.observe(b, False), 0)
        self.assertGreater(t.observe(a, False), 0)       # 3rd same-concept -> fined

    def test_productive_repeat_spared_and_resets_streak(self):
        t = loop_fine.LoopTracker()
        q = "RESEARCH: alpha beta gamma delta"
        t.observe(q, False); t.observe(q, False)         # two free
        self.assertEqual(t.observe(q, True), 0)          # productive: spared
        # streak reset -> two more free again
        self.assertEqual(t.observe(q, False), 0)
        self.assertEqual(t.observe(q, False), 0)

    def test_distinct_concepts_never_fined(self):
        t = loop_fine.LoopTracker()
        for w in ("alpha beta", "gamma delta", "epsilon zeta", "eta theta"):
            self.assertEqual(t.observe(f"RESEARCH: {w} fractal entropy", False), 0)

    def test_off_by_default(self):
        os.environ.pop("ASTRA_LOOP_FINE", None)
        t = loop_fine.LoopTracker()
        q = "RESEARCH: same concept over and over again forever"
        self.assertTrue(all(t.observe(q, False) == 0 for _ in range(8)))

    def test_config_values_are_read(self):
        from config import CONFIG
        self.assertEqual(loop_fine._cfg("threshold", 999), CONFIG.loop_fine.threshold)
        self.assertEqual(loop_fine._cfg("step", 999), CONFIG.loop_fine.step)


if __name__ == "__main__":
    unittest.main()


class ResearchRewardReshape(unittest.TestCase):
    """Run 64 (Jasper: "reshape RESEARCH reward"): RESEARCH/SEARCH always
    return LITERATURE_FOUND ('SUCCESS'), which used to mark every reworded
    repeat 'productive' and reset its own loop-fine streak, so the fine never
    accrued. The activate wiring now excludes gather verbs from 'productive'
    so a circling gather concept is fined like any other loop."""

    def test_wiring_excludes_gather_verbs_from_productive(self):
        import os as _os
        here = _repo_root()
        src = open(_os.path.join(here, "astra_v4", "activate.py"),
                   encoding="utf-8").read()
        i = src.index("_productive = ((")
        block = src[i - 200:i + 200]
        self.assertIn('_gverb not in ("RESEARCH", "SEARCH")', block)

    def test_repeated_research_concept_still_fined_when_not_productive(self):
        # the behavioural consequence: a repeated gather concept accrues the
        # escalating fine (productive=False, as the wiring now passes).
        t = loop_fine.LoopTracker()
        q = "RESEARCH: persistent homology fractal patterns measurable quantity"
        levels = [t.observe(q, False) for _ in range(4)]
        self.assertEqual(levels[:2], [0, 0])       # two free
        self.assertGreater(levels[2], 0)           # third repeat bites
