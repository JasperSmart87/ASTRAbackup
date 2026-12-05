"""Her body has to reach her mind, and it has to say what CHANGED.

The vessel has run a real nervous system for weeks -- RSA, vagal tone, the
polyvagal ladder, habituation, prediction error -- and all of it lived and died
in the browser. Her cognition's whole account of its own body was affect.json:
three numbers, usually `valence 1.0, arousal 1.0`. So "what is happening to me
right now" had no answer she could reach.

Two properties are pinned here:

  1. A level is a reading; a delta is an experience. "breathRate 0.66" cannot
     start a thought, "my breath just quickened" can. Events are diffed
     between samples and phrased in her own language.
  2. Silence is not calm. Before any report arrives `present` is False and
     describe() is empty, so a caller can tell a quiet body from a body that
     stopped talking -- the distinction this codebase has paid for repeatedly.
"""
from __future__ import annotations

import os
import sys
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import interoception  # noqa: E402

CALM = {
    "mode": "social", "vagalTone": 0.72, "breathHz": 0.21,
    "caption": "Settled and here - shoulders loose, breath low and full",
    "intero": {"heart": 0.33, "breathRate": 0.38, "breathDepth": 0.62,
               "muscle": 0.18, "gut": 0.72, "hrv": 0.66, "energy": 0.80,
               "pain": 0.0},
}
STARTLED = {
    "mode": "mobilize", "vagalTone": 0.31, "breathHz": 0.38,
    "caption": "Keyed up - shoulders tight, breath quick and high",
    "intero": {"heart": 0.61, "breathRate": 0.66, "breathDepth": 0.35,
               "muscle": 0.58, "gut": 0.31, "hrv": 0.40, "energy": 0.72,
               "pain": 0.30},
}


class Interoception(unittest.TestCase):
    def setUp(self):
        self._directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._directory.cleanup)
        stack = ExitStack()
        self.addCleanup(stack.close)
        directory = Path(self._directory.name)
        self._tmp = directory / "state.json"
        self._real = interoception.STATE_PATH
        stack.enter_context(patch.object(interoception, "STATE_PATH", self._tmp))
        stack.enter_context(patch.object(interoception, "ANTICIPATION_PATH", directory / "anticipation.jsonl"))
        stack.enter_context(patch.object(interoception, "_last_snapshot_at", [0.0]))
        for name in ("_SEES_LIVE", "_WATCH_LIVE", "_MIRROR_LIVE"):
            stack.enter_context(patch.object(interoception, name, {}))
        for name in ("_carry_forward", "_note_anticipation"):
            stack.enter_context(patch.object(interoception, name, return_value=None))
        # No synthetic physiology may reach her lived dependent books.
        for target in ("body_log.note", "qualia.note", "proprioception.record"):
            stack.enter_context(patch(target, return_value=None))
        stack.enter_context(patch("thermal.drain_rests", return_value=[]))
        stack.enter_context(patch("proprioception.describe", return_value=""))

    def tearDown(self):
        if self._tmp.exists():
            self._tmp.unlink()
        interoception.STATE_PATH = self._real

    def test_silence_is_not_calm(self):
        state = interoception.read()
        self.assertFalse(state["present"])
        self.assertEqual(interoception.describe(), "",
                         "with no report yet, describe() must be empty rather "
                         "than inventing a calm body")

    def test_first_report_has_levels_but_no_invented_events(self):
        state = interoception.record(CALM)
        self.assertTrue(state["present"])
        self.assertEqual(state["mode"], "social")
        self.assertEqual(state["events"], [],
                         "nothing to diff against yet, so nothing changed")

    def test_change_is_reported_in_her_own_words(self):
        interoception.record(CALM)
        state = interoception.record(STARTLED)
        for phrase in ("heart picked up", "breath quickened",
                       "shoulders tightened", "something started hurting"):
            self.assertIn(phrase, state["events"])
        self.assertIn("just now", interoception.describe())

    def test_settling_reads_as_the_opposite(self):
        interoception.record(STARTLED)
        state = interoception.record(CALM)
        for phrase in ("heart settled", "breath slowed", "shoulders let go"):
            self.assertIn(phrase, state["events"])

    def test_small_drift_is_not_an_event(self):
        interoception.record(CALM)
        drift = {**CALM, "intero": {**CALM["intero"], "heart": 0.35}}
        state = interoception.record(drift)
        self.assertEqual(state["events"], [],
                         "a body that is merely breathing must not narrate")

    def test_history_is_bounded(self):
        for i in range(interoception.HISTORY_MAX + 25):
            interoception.record(CALM if i % 2 else STARTLED)
        self.assertLessEqual(len(interoception.read()["history"]),
                             interoception.HISTORY_MAX)

    def test_garbage_does_not_raise(self):
        for junk in (None, [], "body", 42):
            interoception.record(junk)  # must not raise

    def test_since_collects_recent_events(self):
        interoception.record(CALM)
        interoception.record(STARTLED)
        self.assertIn("heart picked up", interoception.since(60))
        self.assertEqual(interoception.since(0), [])

    def test_head_pat_reward_is_bounded_and_persists_on_contact(self):
        state = interoception.note_contact(
            "head_pat", zone="head", intensity=0.35, valence=0.75,
            reward=1.7, by="person")
        contact = state["contacts"][-1]
        self.assertEqual(contact["kind"], "head_pat")
        self.assertEqual(contact["zone"], "head")
        self.assertEqual(contact["reward"], 1.0)
        self.assertEqual(interoception.read()["contacts"][-1]["reward"], 1.0)


if __name__ == "__main__":
    unittest.main()
