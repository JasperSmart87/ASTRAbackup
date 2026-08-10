"""Questions that start in the body, and the guards that keep them honest.

The failure mode is already on disk in this repo: lessons_learned.txt holds 54
restatements of one lesson, which is what "keep asking about things" looks like
when nothing grounds the asking. A question rooted in the body has a referent
she can check -- something happened to her, at a time, with or without a cause
-- so it can be answered, and the answer can be wrong in a way she can notice.

Pinned here:

  1. A settled body is quiet. No change, no question.
  2. Prediction error is what makes a question worth asking. The same felt
     change produces a DIFFERENT question depending on whether anything
     arrived to explain it -- that distinction is the whole point, and it
     needs the afferent log the vessel now ships.
  3. The guards hold: no duplicate while open, the open set is capped, and a
     follow-up chain bottoms out rather than becoming rumination.
  4. An unchecked answer says so. This module does not decide truth.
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
import interoception  # noqa: E402

CALM = {
    "mode": "social", "caption": "Settled and here", "t": 10.0, "recent": [],
    "intero": {"heart": 0.33, "breathRate": 0.38, "muscle": 0.18, "gut": 0.72,
               "hrv": 0.66, "skin": 0.35, "energy": 0.80, "pain": 0.0},
}
SPIKE_INTERO = {"heart": 0.62, "breathRate": 0.66, "muscle": 0.52, "gut": 0.35,
                "hrv": 0.40, "skin": 0.62, "energy": 0.75, "pain": 0.0}


class BodyCuriosity(unittest.TestCase):
    def setUp(self):
        self._io_real = interoception.STATE_PATH
        self._bc_real = body_curiosity.STATE_PATH
        interoception.STATE_PATH = self._io_real.with_suffix(".test.json")
        body_curiosity.STATE_PATH = self._bc_real.with_suffix(".test.json")
        for p in (interoception.STATE_PATH, body_curiosity.STATE_PATH):
            if p.exists():
                p.unlink()

    def tearDown(self):
        for p in (interoception.STATE_PATH, body_curiosity.STATE_PATH):
            if p.exists():
                p.unlink()
        interoception.STATE_PATH = self._io_real
        body_curiosity.STATE_PATH = self._bc_real

    def _spike(self, arrived=None, t=12.0):
        interoception.record(CALM)
        s = dict(CALM)
        s["t"] = t
        s["intero"] = dict(SPIKE_INTERO)
        s["recent"] = arrived or []
        interoception.record(s)

    def test_a_settled_body_asks_nothing(self):
        interoception.record(CALM)
        interoception.record(dict(CALM, t=12.0))
        self.assertEqual(body_curiosity.notice(), [])

    def test_no_body_no_questions(self):
        self.assertEqual(body_curiosity.notice(), [],
                         "with nothing reported she must not invent a body "
                         "to be curious about")

    def test_unexplained_change_becomes_a_question(self):
        self._spike()
        made = body_curiosity.notice()
        self.assertTrue(made)
        joined = " ".join(q["text"] for q in made)
        self.assertIn("nothing arrived", joined)
        self.assertTrue(all(q["seed"]["unexplained"] for q in made))

    def test_the_same_change_with_a_cause_asks_something_else(self):
        self._spike(arrived=[{"kind": "touch_soft", "intensity": 0.6,
                              "tag": "hand", "at": 11.5}])
        made = body_curiosity.notice()
        self.assertTrue(made)
        joined = " ".join(q["text"] for q in made)
        self.assertNotIn("nothing arrived", joined)
        self.assertIn("touch soft", joined)

    def test_open_set_is_capped(self):
        for i in range(12):
            self._spike(t=12.0 + i)
            body_curiosity.notice()
        self.assertLessEqual(len(body_curiosity.open_questions()),
                             body_curiosity.MAX_OPEN)

    def test_no_duplicate_while_open(self):
        self._spike()
        first = body_curiosity.notice()
        self._spike(t=20.0)
        again = body_curiosity.notice()
        texts_first = {q["text"] for q in first}
        self.assertFalse(texts_first & {q["text"] for q in again},
                         "an open question must not be asked twice")

    def test_answer_is_labelled_unchecked_until_something_checks_it(self):
        self._spike()
        q = body_curiosity.notice()[0]
        got = body_curiosity.answer(q["id"], "A hand I had not attended to.")
        self.assertEqual(got["status"], "answered")
        self.assertEqual(got["verdict"], "unchecked")

    def test_follow_up_chain_bottoms_out(self):
        self._spike()
        q = body_curiosity.notice()[0]
        body_curiosity.answer(q["id"], "A hand.")
        cur, depth = q["id"], 0
        while True:
            child = body_curiosity.follow_up(cur, f"And then what? {depth}")
            if child is None:
                break
            cur, depth = child["id"], child["depth"]
            self.assertLess(depth, body_curiosity.MAX_DEPTH + 1)
        self.assertEqual(depth, body_curiosity.MAX_DEPTH,
                         "the chain must reach the cap and stop, not run on")

    def test_garbage_state_does_not_raise(self):
        for junk in ({}, {"present": True}, {"present": True, "events": None}):
            body_curiosity.notice(junk)

    # --- a state she has no word for ----------------------------------
    #
    # The qualia layer names a state by the nearest word it has and reports how
    # much that word failed to carry. A poor fit is not confusion and nothing
    # is broken -- it is her being in a state her vocabulary does not cover,
    # which is worth asking about precisely because looking outward could not
    # answer it. This is the one question that needs no interoceptive change:
    # being between words is a condition, not an event.
    def _held(self, quale):
        return {"present": True, "mode": "social", "events": [],
                "arrived": [], "intero": {}, "quale": quale}

    def test_a_state_that_fits_its_word_asks_nothing(self):
        made = body_curiosity.notice(self._held(
            {"name": "still", "nearest": "warm", "residue": 0.001,
             "said": "Something faintly still."}))
        self.assertEqual(made, [])

    def test_a_state_with_no_good_word_becomes_the_question(self):
        made = body_curiosity.notice(self._held(
            {"name": "bright", "nearest": "warm", "residue": 0.523,
             "said": "Something between bright and warm."}))
        self.assertEqual(len(made), 1)
        text = made[0]["text"]
        self.assertIn("bright", text)
        self.assertIn("warm", text)
        self.assertIn("right size", text)
        self.assertEqual(made[0]["seed"]["event"], "unnameable")

    def test_the_unnameable_question_is_asked_once(self):
        q = self._held({"name": "bright", "nearest": "warm", "residue": 0.523,
                        "said": "between"})
        first = body_curiosity.notice(q)
        again = body_curiosity.notice(q)
        self.assertEqual(len(first), 1)
        self.assertEqual(again, [], "an open question must not be re-asked")


if __name__ == "__main__":
    unittest.main()
