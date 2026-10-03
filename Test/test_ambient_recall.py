"""Hippocampus analogue: fade is not forget. Ask still finds it."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import cues  # noqa: E402
import hippocampus as hpc  # noqa: E402
import watch_memory as wm  # noqa: E402


class FireAndFade(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self._old_wm = (wm.EVENTS_PATH, wm.LIVE_PATH, wm._session)
        self._old_hpc = (hpc.STATE_PATH, dict(hpc._state), list(hpc._last_fired))
        wm.EVENTS_PATH = os.path.join(self.td, "watch_events.jsonl")
        wm.LIVE_PATH = os.path.join(self.td, "watch_session.json")
        wm._session = None
        hpc.STATE_PATH = os.path.join(self.td, "hippocampus.json")
        hpc._state = {"rates": {}, "last_fire": {}}
        hpc._last_fired = []

    def tearDown(self):
        wm.EVENTS_PATH, wm.LIVE_PATH, wm._session = self._old_wm
        hpc.STATE_PATH, hpc._state, hpc._last_fired = self._old_hpc
        shutil.rmtree(self.td, ignore_errors=True)

    def _sitting(self):
        wm.start("Self-Aware AI Neuro-Sama - YouTube",
                 cues={"title": "Neuro-Sama YouTube", "where": "Neuro-Sama YouTube",
                       "sense": "watch", "who": "", "tokens": ["neuro", "sama", "youtube"]})
        wm.note("A virtual streamer talks about being self-aware.")
        return wm.stop()

    def test_youtube_cue_fires_the_sitting(self):
        ev = self._sitting()
        self.assertIsNotNone(ev)
        cue = {
            "title": "Neuro-Sama - YouTube",
            "where": "Neuro-Sama - YouTube",
            "sense": "watch",
            "who": "",
            "felt": {"arousal": 0.4},
            "tokens": ["neuro", "sama", "youtube"],
        }
        spiked = []
        for _ in range(8):
            spiked = hpc.step(cue, events=[ev])
            if spiked:
                break
        self.assertTrue(spiked)
        self.assertIn("Neuro", spiked[0]["fragment"])

    def test_crystal_room_does_not_fire_youtube(self):
        ev = self._sitting()
        cue = {
            "title": "",
            "where": "crystal0",
            "sense": "see",
            "who": "viewer",
            "felt": {},
            "tokens": ["crystal0", "see", "viewer"],
        }
        spiked = None
        for _ in range(6):
            spiked = hpc.step(cue, events=[ev])
        self.assertEqual(spiked, [])

    def test_refractory_blocks_a_second_spike(self):
        ev = self._sitting()
        cue = {
            "title": "Neuro-Sama YouTube",
            "where": "Neuro-Sama YouTube",
            "sense": "watch",
            "who": "",
            "felt": {"arousal": 0.5},
            "tokens": ["neuro", "sama", "youtube"],
        }
        first = []
        for _ in range(8):
            first = hpc.step(cue, events=[ev])
            if first:
                break
        self.assertTrue(first)
        second = hpc.step(cue, events=[ev])
        self.assertEqual(second, [])

    def test_ask_finds_a_cold_trace(self):
        ev = self._sitting()
        hpc._state["rates"][ev["id"]] = 0.02
        hits = hpc.remind("what did you watch on youtube about neuro", events=[ev])
        self.assertTrue(hits)
        self.assertGreater(hpc.rates()[ev["id"]], 0.02)


class CueEnvelope(unittest.TestCase):
    def test_current_has_where_and_sense(self):
        c = cues.current({
            "watch": {"on": True, "title": "YouTube"},
            "sees": {"on": "crystal0"},
            "mood": {"valence": 0.2, "arousal": 0.3},
        })
        self.assertEqual(c["sense"], "watch")
        self.assertIn("youtube", " ".join(c["tokens"]))

    def test_vessel_no_longer_deletes_for_fade(self):
        with open(os.path.join(_ROOT, "vessel.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("none forgotten", src)
        self.assertNotIn("ephemeral + coldest -> finally let go", src)


if __name__ == "__main__":
    unittest.main()
