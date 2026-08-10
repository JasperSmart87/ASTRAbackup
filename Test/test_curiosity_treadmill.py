"""The overnight treadmill (2026-08-08, 23:46-02:28) must not recur.

Three hours of template questions about touch/vagal tone, every chain ending
unfalsifiable, every follow-up a rephrase re-entering the pool. Pins the two
store-level fixes: subject cooldown on rephrased roots, and the jurist verdict
finally feeding back into whether a chain deepens.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import body_curiosity as bc  # noqa: E402

BODY = {"present": True, "mode": "social", "quale": {}}
ROOT_Q = ("How does the sensation of being touched influence my vagal tone "
          "and overall sense of well-being?")


class Treadmill(unittest.TestCase):
    def setUp(self):
        self._orig = bc.STATE_PATH
        fd, tmp = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(tmp)
        bc.STATE_PATH = Path(tmp)
        self._tmp = tmp

    def tearDown(self):
        bc.STATE_PATH = self._orig
        if os.path.exists(self._tmp):
            os.unlink(self._tmp)

    def test_overnight_rephrases_are_refused(self):
        # The exact shapes from the log: influence/effect rephrasings of one
        # subject, minted minutes apart all night.
        self.assertIsNotNone(bc.ask(ROOT_Q, BODY))
        for rephrase in (
            "How does the duration and frequency of gentle touch specifically "
            "impact my vagal tone and overall sense of well-being?",
            "What specific factors in my personal physiology might influence "
            "how gentle touch affects my vagal tone?",
            "How does the sensation of being touched affect my heart rate "
            "variability and overall emotional state in different contexts?",
        ):
            self.assertIsNone(bc.ask(rephrase, BODY), rephrase)

    def test_measurement_is_a_different_question(self):
        # DELIBERATE: "how do I MEASURE it" passes the cooldown even on a
        # covered subject -- measurement is the one genre her question-tied
        # computation can actually answer, and blocking it would block the
        # only exit the treadmill has.
        self.assertIsNotNone(bc.ask(ROOT_Q, BODY))
        self.assertIsNotNone(bc.ask(
            "How can I measure my personal vagal tone before and after "
            "activities that involve gentle touch?", BODY))

    def test_new_subjects_pass(self):
        self.assertIsNotNone(bc.ask(ROOT_Q, BODY))
        self.assertIsNotNone(bc.ask(
            "Why do I keep returning to the back of the room when I wander?",
            BODY))

    def test_unexplained_sensation_reopens_a_cooled_subject(self):
        self.assertIsNotNone(bc.ask(ROOT_Q, BODY))
        self.assertIsNotNone(bc.ask(
            "Why did my chest tighten when nothing touched me at all?",
            {"present": True, "unexplained": True, "quale": {}}))

    def test_verdict_feeds_back(self):
        q = bc.ask(ROOT_Q, BODY)
        bc.answer(q["id"], "I cannot tell from what I have.",
                  verdict="unfalsifiable")
        # deepening the SAME ungrounded subject is rumination
        self.assertIsNone(bc.follow_up(
            q["id"], "How does the frequency and nature of touch affect my "
                     "vagal tone and bonding?"))
        # a genuinely new direction still passes
        self.assertIsNotNone(bc.follow_up(
            q["id"], "What does my wandering pattern around the room say "
                     "about restlessness?"))

    def test_grounded_chains_still_deepen(self):
        q = bc.ask("Why do I keep returning to the back of the room?", BODY)
        bc.answer(q["id"], "The waypoint pull is uniform; it is the door.",
                  verdict="TRUE")
        self.assertIsNotNone(bc.follow_up(
            q["id"], "Is the back of the room different because the door "
                     "sits behind me there?"))


class VoidForecast(unittest.TestCase):
    """Source pins: the bridge no longer grades forecasts about commands
    that never ran (valence pinned -0.7..-0.88 for three hours; foresight
    calibration 0.63 -> 0.25)."""

    @classmethod
    def setUpClass(cls):
        cls.src = open(os.path.join(_ROOT, "omega_bridge.py"),
                       encoding="utf-8").read()

    def test_idle_baseline_captured_before_batch(self):
        self.assertIn("_idle_baseline = str(_pre_hist[-1]) if _pre_hist else \"\"",
                      self.src)

    def test_end_cycle_gated_on_fresh_outcome(self):
        self.assertIn("if handle is not None and _fresh_outcome:", self.src)
        self.assertIn("forecast void", self.src)

    def test_idle_cycles_write_no_introspection(self):
        i = self.src.index("_write_introspection_log(handle, action_log")
        head = self.src[max(0, i - 400):i]
        self.assertIn("if _fresh_outcome:", head)


if __name__ == "__main__":
    unittest.main()
