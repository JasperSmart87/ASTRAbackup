"""She must be able to tell "nothing is wrong" from "I cannot see".

Those two states look identical from the inside and demand opposite responses:
the first means carry on, the second means stop and fix your instruments.
Conflating them is what produced 54 restatements of one lesson in
lessons_learned.txt — every cycle the pipeline reported "(none found / journal
empty)" with ValueError recurring 45 times in runs/*.log, and the only action
available was to write the lesson down again.

Two properties are pinned here:

  1. aggregate() carries sensor health next to the readings, and sets `blind`
     when no source is readable.
  2. A recurring failure that cannot be LOCATED does not become a guessed
     SELF_IMPROVE against dream_exec.py. It becomes an instruction to go and
     capture a traceback. A guess dressed as a finding burns a
     self-modification arc on a file the traceback never mentioned, fails, and
     enshrines another lesson about it.
"""
from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, os.path.join(_ROOT, "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pattern_aggregator as pa  # noqa: E402
import continuity  # noqa: E402


class BlindnessIsReported(unittest.TestCase):
    def test_aggregate_carries_sensor_health(self):
        data = pa.aggregate(top_n=3)
        self.assertIn("evidence_sources", data)
        self.assertIn("blind", data)
        for name in ("journal", "introspection", "run_logs"):
            self.assertIn(name, data["evidence_sources"])
            self.assertIn("present", data["evidence_sources"][name])

    def test_blind_flag_set_when_every_source_dead(self):
        dead = {
            "journal": {"present": False},
            "introspection": {"present": False},
            "run_logs": {"present": False},
        }
        with mock.patch.object(pa, "evidence_health", return_value=dead):
            data = pa.aggregate(top_n=3)
        self.assertTrue(
            data["blind"],
            "with every evidence source dead, aggregate() must say so rather "
            "than reporting a calm empty result",
        )

    def test_report_refuses_to_say_none_found_while_blind(self):
        rendered = pa._render_text({
            "journal_exceptions": [],
            "lesson_exceptions": [],
            "lesson_themes": [],
            "self_mod_history": [],
            "self_improve_signals": [],
            "evidence_sources": {"journal": {"present": False, "path": "x"}},
            "blind": True,
        })
        self.assertIn("BLIND", rendered)
        self.assertNotIn("none recurring", rendered)


class UnlocatedFailureAsksForEvidence(unittest.TestCase):
    """A failure she cannot place must not be aimed at a guessed file."""

    def _agg_with(self, signals, live):
        def fake(top_n=5):
            return {
                "journal_exceptions": live,
                "lesson_exceptions": [],
                "lesson_themes": [],
                "self_mod_history": [],
                "self_improve_signals": signals,
                "evidence_sources": {},
                "blind": False,
            }
        return fake

    def test_unlocatable_recurrence_requests_a_traceback(self):
        signals = [
            "ImportError is a recurring exception (combined signal score=28). "
            "Suggested: SELF_IMPROVE: <whitelisted_file> | add defensive guard"
        ]
        with mock.patch.object(
            sys.modules["pattern_aggregator"], "aggregate",
            self._agg_with(signals, [("ImportError", 9)])
        ):
            out = continuity._si_from_patterns()
        self.assertIsNotNone(out)
        self.assertEqual(out["mode"], "gather_evidence")
        self.assertEqual(out["required_next_move"], "GENERATE_SI_CANDIDATES")
        self.assertNotIn(
            "dream_exec.py", out.get("filename") or "",
            "an unlocatable failure must not be blamed on dream_exec.py",
        )

    def test_locatable_recurrence_still_elevates_to_that_file(self):
        signals = [
            "ValueError is a recurring exception (combined signal score=90). "
            "Suggested: SELF_IMPROVE: astra_tools/fractals.py | add guard"
        ]
        with mock.patch.object(
            sys.modules["pattern_aggregator"], "aggregate",
            self._agg_with(signals, [("ValueError", 45)])
        ):
            out = continuity._si_from_patterns()
        self.assertIsNotNone(out)
        self.assertEqual(out["mode"], "self_improve")
        self.assertEqual(out["filename"], "astra_tools/fractals.py")


if __name__ == "__main__":
    unittest.main()
