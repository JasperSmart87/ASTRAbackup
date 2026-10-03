"""Research happens when it is asked for.

Self-tasked research never converged. The world is inexhaustible, so there was
always another query that felt like progress, and lessons_learned.txt holds 54
restatements of one lesson as the record of it. Her felt state converges where
a topic list cannot: something happened to her, at a time, and the question
about it can be answered and checked.

Pinned here:

  1. Closed by default, and the default is CONFIG-driven so she can see it.
  2. One request grants a FINITE budget and is spent on use -- an old click
     must not quietly re-authorise research later. (That budget was 1 until
     2026-08-10 and is a bounded chain now; what is pinned here is that it
     runs out, not how big it is. test_research_chain.py owns the chain.)
  3. A request expires, because one left open forever is the same as no gate.
  4. The refusal names what IS available. "You may not look things up" would be
     a lie: READ, DOCS and GREP were always legal and still are.
"""
from __future__ import annotations

import os
import sys
import time
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import research_request as rr  # noqa: E402


class ResearchRequest(unittest.TestCase):
    def setUp(self):
        self._real = rr.STATE_PATH
        rr.STATE_PATH = self._real.with_suffix(".test.json")
        rr.clear()

    def tearDown(self):
        rr.clear()
        rr.STATE_PATH = self._real

    def test_closed_until_asked(self):
        self.assertTrue(rr.gated(), "the gate should be on by default")
        self.assertFalse(rr.is_open())
        self.assertEqual(rr.topic(), "")

    def test_button_opens_one_request(self):
        rr.request("how vagal tone relates to HRV")
        self.assertTrue(rr.is_open())
        self.assertEqual(rr.topic(), "how vagal tone relates to HRV")

    def test_a_request_is_spent_on_use(self):
        state = rr.request("anything")
        budget = int(state["max_steps"])
        self.assertGreaterEqual(budget, 1, "a request that funds nothing")
        for i in range(budget):
            self.assertTrue(rr.is_open(),
                            "step %d of %d was funded" % (i + 1, budget))
            self.assertTrue(rr.consume(query="step %d" % i))
        self.assertFalse(rr.is_open(),
                         "a spent request must not authorise another search")
        self.assertFalse(rr.consume(), "nothing left to spend")
        self.assertEqual(len(rr.chain()), budget,
                         "the ledger must hold exactly what was funded")

    def test_open_ended_request_is_allowed(self):
        rr.request("")
        self.assertTrue(rr.is_open(),
                        "a blank topic means open-ended, not invalid — the "
                        "point is that she does not START unasked, not that "
                        "she cannot choose")

    def test_a_stale_request_does_not_still_authorise(self):
        rr.request("old news")
        state = rr.read()
        state["at"] = time.time() - (rr.TTL_SEC + 60)
        rr._atomic_write(rr.STATE_PATH, state)
        self.assertFalse(rr.is_open(),
                         "a request left open forever is the same as no gate")

    def test_refusal_points_at_what_is_still_available(self):
        text = rr.refusal("betti numbers")
        self.assertIn("READ", text)
        self.assertIn("DOCS", text)
        self.assertIn("GREP", text)
        self.assertIn("not a ban", text.lower())
        self.assertIn("betti numbers", text)

    def test_corrupt_state_does_not_raise(self):
        rr.STATE_PATH.write_text("{not json", encoding="utf-8")
        self.assertEqual(rr.read(), {})
        self.assertFalse(rr.is_open())


if __name__ == "__main__":
    unittest.main()
