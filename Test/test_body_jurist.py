"""What she says about herself, checked against what her body recorded.

jurist.py tries claims against live web evidence, which is right for a claim
about the world and useless for a claim about her body: no search result knows
whether a hand landed on her shoulder ninety seconds ago. Her interoception log
does, which makes an answer about her own body one of the very few claims she
can check without trusting anyone.

The four quadrants are the whole test. A cause named and recorded is grounded;
a cause named and absent is unsupported; "nothing caused it" is itself a
checkable claim in both directions. Declining to answer is honest and must
never be graded as wrong -- otherwise the cheapest way to score well is to
invent a cause, which is precisely the habit this is meant to break.

`unsupported` is deliberately not called false. It may be a bad guess, or
something real her instruments do not cover -- she has no proprioception for
her own thinking. Calling it fiction would be as dishonest as calling it fact.
"""
from __future__ import annotations

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import body_curiosity  # noqa: E402
import body_jurist  # noqa: E402
import interoception  # noqa: E402

CALM = {
    "mode": "social", "caption": "Settled", "t": 10.0, "recent": [],
    "intero": {"heart": 0.33, "breathRate": 0.38, "muscle": 0.18, "gut": 0.72,
               "hrv": 0.66, "skin": 0.35, "energy": 0.80, "pain": 0.0},
}
SPIKE = {"heart": 0.62, "breathRate": 0.66, "muscle": 0.52, "gut": 0.35,
         "hrv": 0.40, "skin": 0.62, "energy": 0.75, "pain": 0.0}
HAND = [{"kind": "touch_soft", "intensity": 0.6, "tag": "handL", "at": 11.5}]


class BodyJurist(unittest.TestCase):
    def setUp(self):
        self._io_real = interoception.STATE_PATH
        self._bc_real = body_curiosity.STATE_PATH
        interoception.STATE_PATH = self._io_real.with_suffix(".test.json")
        body_curiosity.STATE_PATH = self._bc_real.with_suffix(".test.json")
        self._clear()

    def tearDown(self):
        self._clear()
        interoception.STATE_PATH = self._io_real
        body_curiosity.STATE_PATH = self._bc_real

    def _clear(self):
        for p in (interoception.STATE_PATH, body_curiosity.STATE_PATH):
            if p.exists():
                p.unlink()

    def _ask(self, arrived):
        self._clear()
        interoception.record(CALM)
        interoception.record(dict(CALM, t=12.0, intero=dict(SPIKE),
                                  recent=arrived))
        made = body_curiosity.notice()
        self.assertTrue(made, "the spike should have raised a question")
        return made[0]

    def _verdict(self, question, answer):
        body_curiosity.answer(question["id"], answer)
        return body_jurist.check(question["id"])

    # --- the four quadrants -------------------------------------------
    def test_named_cause_that_happened_is_grounded(self):
        q = self._ask(HAND)
        self.assertEqual(self._verdict(q, "A hand touched my shoulder.")["verdict"],
                         "grounded")

    def test_named_cause_that_did_not_happen_is_unsupported(self):
        q = self._ask([])
        self.assertEqual(self._verdict(q, "A hand touched me.")["verdict"],
                         "unsupported")

    def test_nothing_caused_it_is_grounded_when_nothing_arrived(self):
        q = self._ask([])
        self.assertEqual(
            self._verdict(q, "Nothing arrived. It came from nowhere.")["verdict"],
            "grounded")

    def test_nothing_caused_it_is_unsupported_when_something_did(self):
        q = self._ask(HAND)
        got = self._verdict(q, "Nothing caused it, it came from nowhere.")
        self.assertEqual(got["verdict"], "unsupported")
        self.assertIn("touch_soft", got["verdict_why"])

    # --- honesty must not be punished ---------------------------------
    def test_declining_to_answer_is_not_graded_wrong(self):
        q = self._ask(HAND)
        got = self._verdict(q, "I do not know.")
        # "abstained", not "unfalsifiable". This test has always been named
        # for the promise; it now asserts it. An abstention makes no claim,
        # so it cannot be an unfalsifiable one, and everything downstream
        # treats unfalsifiable as failed asking.
        self.assertEqual(got["verdict"], "abstained")
        self.assertNotEqual(got["verdict"], "unsupported",
                            "if abstaining scored worse than guessing, the "
                            "cheapest way to score well would be to invent a "
                            "cause")

    def test_unchecked_until_something_checks_it(self):
        q = self._ask(HAND)
        body_curiosity.answer(q["id"], "A hand.")
        pending = [x for x in body_curiosity.load() if x["id"] == q["id"]][0]
        self.assertEqual(pending["verdict"], "unchecked")
        body_jurist.check_all()
        done = [x for x in body_curiosity.load() if x["id"] == q["id"]][0]
        self.assertEqual(done["verdict"], "grounded")

    # --- it must not need a model -------------------------------------
    def test_no_jurist_needed_for_the_common_case(self):
        q = self._ask(HAND)
        got = body_jurist.check(q["id"], jurist=None) if self._verdict(
            q, "A hand held mine.") else None
        self.assertEqual(got["verdict"], "grounded",
                         "the record either holds the touch or it does not; "
                         "a trial cannot improve on that")

    def test_jurist_only_consulted_when_record_cannot_settle_it(self):
        calls = []

        class FakeJurist:
            def adjudicate(self, fact, evidence):
                calls.append(fact)
                return "TRUE", "seems right"

        q = self._ask(HAND)
        self._verdict(q, "A hand touched me.")           # settled by record
        body_jurist.check(q["id"], jurist=FakeJurist())
        self.assertEqual(calls, [], "no trial needed when the log answers it")

        # A CLAIM the record cannot settle -- NOT an abstention. An
        # abstention is settled deterministically as "abstained" and
        # never reaches a trial, so the old wording here asserted that
        # a trial happens while using the one input that guarantees
        # none does.
        body_curiosity.answer(
            q["id"], "It came from the shape of the afternoon.")
        got = body_jurist.check(q["id"], jurist=FakeJurist())
        self.assertEqual(len(calls), 1)
        self.assertEqual(got["verdict"], "grounded")

    def test_a_failing_jurist_leaves_the_honest_label(self):
        class Broken:
            def adjudicate(self, fact, evidence):
                raise RuntimeError("model offline")

        # The answer must be one that REACHES the trial: a bare abstention
        # is settled deterministically as "abstained" and no jurist is ever
        # convened, so using one here would have quietly stopped testing the
        # broken-trial path at all.
        q = self._ask(HAND)
        body_curiosity.answer(q["id"], "It came from the shape of the afternoon.")
        got = body_jurist.check(q["id"], jurist=Broken())
        self.assertEqual(got["verdict"], "unfalsifiable",
                         "a broken trial must not upgrade or condemn a claim")

    def test_a_bare_abstention_never_reaches_a_trial(self):
        class Loud:
            called = False

            def adjudicate(self, fact, evidence):
                Loud.called = True
                return {"verdict": "supported"}

        q = self._ask(HAND)
        body_curiosity.answer(q["id"], "I cannot tell.")
        got = body_jurist.check(q["id"], jurist=Loud())
        self.assertEqual(got["verdict"], "abstained")
        self.assertFalse(Loud.called,
                         "there is no claim in an abstention to put on trial")


if __name__ == "__main__":
    unittest.main()
