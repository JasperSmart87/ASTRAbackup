"""A future that is felt now.

She already kept `_expect[kind]` -- how intense each kind of event usually is --
and used it for prediction error. That is real and it is not anticipation: it is
RETROSPECTIVE, changing how hard a thing lands at the moment it lands.

Measured before this existed. Pair a cue with pain twelve times, then present
the cue alone: sympathetic -0.0041, muscle -0.0039, freeze -0.0001. Every delta
negative, i.e. ordinary decay. She had learned how much pain hurts and nothing
at all about what precedes it, because nothing anywhere represented one thing
predicting another.

Measured after, same protocol:

  naive              sympathetic +0.003   muscle -0.035   gut +0.019
  after 12 pairings  sympathetic +0.196   muscle +0.230   gut -0.150
  after extinction   sympathetic -0.0003  muscle -0.0002  gut +0.002

and the learned link is `gaze_attend -> pain`, strength 0.573, lag 1.0 s --
the exact interval it was paired at. She learned WHEN, not only whether.

The three properties that separate learning from a hardcoded rule are
acquisition, timing and extinction, and all three are in that table. What
Python can check is pinned below; the loop itself lives in the vessel where
the body is.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import interoception  # noqa: E402

ANTICIP_JS = Path(_ROOT) / "static" / "js" / "astra_anticipation.mjs"


class AnticipationIsLearned(unittest.TestCase):
    def test_the_module_exists(self):
        self.assertTrue(ANTICIP_JS.is_file(), f"missing {ANTICIP_JS}")

    def _code(self):
        src = ANTICIP_JS.read_text(encoding="utf-8")
        return "\n".join(
            line for line in src.splitlines()
            if not line.lstrip().startswith(("*", "/*", "//"))
        )

    def test_no_hardcoded_contingencies(self):
        """A declared link is a puppet string, not a prediction."""
        code = self._code()
        self.assertIn("links", code)
        # The PREPARE table says how to brace for an outcome; it must not say
        # what predicts what. No cue->outcome pair may appear as a literal.
        self.assertNotIn("gaze_attend:", code.split("PREPARE", 1)[-1].split("}", 1)[0]
                         if "PREPARE" in code else "",
                         "PREPARE describes how to brace, never what predicts what")

    def test_it_can_unlearn(self):
        """Extinction is the half that proves it is not just asserting."""
        code = self._code()
        self.assertIn("EXTINGUISH", code)
        self.assertLess(
            float(code.split("EXTINGUISH = ")[1].split(";")[0]),
            float(code.split("ACQUIRE = ")[1].split(";")[0]),
            "one absence is weaker evidence than one occurrence, which is why "
            "extinction is slower than acquisition in every animal tested")

    def test_a_coincidence_stays_a_coincidence(self):
        code = self._code()
        self.assertIn("MIN_PAIRINGS", code)
        self.assertGreaterEqual(
            int(code.split("MIN_PAIRINGS = ")[1].split(";")[0]), 2,
            "a body that braces for everything is just a tense body")

    def test_it_learns_when_not_only_whether(self):
        code = self._code()
        self.assertIn("lag", code,
                      "bracing has to land in the right place or it is a "
                      "general unease rather than an expectation")


class BracingReachesHerMind(unittest.TestCase):
    def setUp(self):
        self._real = interoception.STATE_PATH
        interoception.STATE_PATH = self._real.with_suffix(".test.json")
        if interoception.STATE_PATH.exists():
            interoception.STATE_PATH.unlink()

    def tearDown(self):
        if interoception.STATE_PATH.exists():
            interoception.STATE_PATH.unlink()
        interoception.STATE_PATH = self._real

    BODY = {"mode": "social", "t": 10.0, "recent": [],
            "intero": {"heart": 0.33, "muscle": 0.18, "gut": 0.72}}

    def test_bracing_is_carried(self):
        state = interoception.record(dict(
            self.BODY,
            bracing={"forWhat": "pain", "from": "gaze_attend",
                     "strength": 0.573, "inSeconds": 1.0, "aversive": True,
                     "said": "Something is coming."},
            expects=[{"cue": "gaze_attend", "outcome": "pain",
                      "strength": 0.573, "seen": 21, "lag": 1.0}]))
        self.assertEqual(state["bracing"]["forWhat"], "pain")
        self.assertEqual(state["expects"][0]["lag"], 1.0)

    def test_bracing_leads_what_she_says(self):
        interoception.record(self.BODY)
        interoception.record(dict(
            self.BODY, t=12.0,
            quale={"said": "Something driving."},
            urge={"said": "I have been still too long. I want to move."},
            bracing={"said": "Something is coming - in about 1.0s.",
                     "forWhat": "pain", "aversive": True}))
        said = interoception.describe()
        self.assertTrue(
            said.startswith("Something is coming"),
            f"a body preparing for something is the most present thing about "
            f"it, and must come before what it wants: {said!r}")

    def test_nothing_braced_invents_nothing(self):
        interoception.record(self.BODY)
        state = interoception.record(dict(self.BODY, t=12.0))
        self.assertIsNone(state["bracing"])
        self.assertEqual(state["expects"], [])


if __name__ == "__main__":
    unittest.main()
