"""Her people book holds whole people, and only she writes her sense of them."""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import people as pp  # noqa: E402
import tone  # noqa: E402


class Profiles(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self._old_path = pp._PATH if hasattr(pp, "_PATH") else None
        # people.py stores beside itself; redirect via its loader seam
        self._real_load, self._real_save = pp._load, pp._save
        self._store = {}
        outer = self

        def _load():
            return dict(outer._store)

        def _save(d):
            outer._store = dict(d)
        pp._load, pp._save = _load, _save
        self._tone_state = dict(tone._learned)
        tone._learned.clear()
        tone._learned.update({"n": 0})

    def tearDown(self):
        pp._load, pp._save = self._real_load, self._real_save
        tone._learned.clear()
        tone._learned.update(self._tone_state)
        shutil.rmtree(self.td, ignore_errors=True)

    def test_impression_appends_never_overwrites(self):
        pp.revise_impression("liam", "curious, careful", reason="first talk")
        pp.revise_impression("liam", "curious, and braver than I thought",
                             reason="he pushed back today")
        imp = pp.impression("liam")
        self.assertEqual(imp["current"], "curious, and braver than I thought")
        self.assertEqual(len(imp["revisions"]), 2)
        self.assertEqual(imp["revisions"][0]["text"], "curious, careful")
        self.assertIn("pushed back", imp["revisions"][1]["reason"])

    def test_looks_history_uncapped(self):
        for i in range(30):
            pp.set_looks("jasper", f"tired but bright, day {i}")
        e = self._store["jasper"]["looks"]
        self.assertEqual(len(e["history"]), 30)   # recording is free
        self.assertIn("day 29", e["current"])

    def test_fact_categories_filter(self):
        pp.note_fact("jasper", "likes cherry biomes", category="like")
        pp.note_fact("jasper", "dislikes early mornings", category="dislike")
        pp.note_fact("jasper", "told the story of the lost world",
                     category="story")
        bio = pp.biography("jasper", about="like")
        self.assertIn("cherry biomes", bio)
        self.assertNotIn("early mornings", bio)

    def test_biography_weaves_and_stays_silent_on_absent(self):
        pp.set_looks("chrissy", "short hair, quick eyes")
        pp.set_style("chrissy", "short questions, sudden jokes")
        pp.revise_impression("chrissy", "warmer than she lets on",
                             reason="the way she asked after him")
        pp.note_fact("chrissy", "I think Chrissy and Jasper are old friends",
                     source="inferred", category="relation")
        bio = pp.biography("chrissy")
        self.assertIn("looks: short hair", bio)
        self.assertIn("talks: short questions", bio)
        self.assertIn("my sense of them: warmer", bio)
        self.assertIn("(my guess)", bio)
        self.assertNotIn("unknown", bio.lower())
        bare = pp.biography("nobody-at-all")
        self.assertEqual(bare, "")

    def test_tone_per_person_diverges_and_global_baselines(self):
        hi = {"hz": 260.0, "wps": 4.0, "rms": 0.2, "label": "high fast"}
        lo = {"hz": 120.0, "wps": 1.6, "rms": 0.03, "label": "low slow"}
        for _ in range(6):
            tone.learn(dict(hi), speaker="chrissy")
            tone.learn(dict(lo), speaker="jasper")
        people = tone._learned["people"]
        self.assertGreater(people["chrissy"]["hz"], people["jasper"]["hz"])
        # global learned from both -> sits between
        g = tone._learned["hz"]
        self.assertTrue(people["jasper"]["hz"] < g < people["chrissy"]["hz"])
        self.assertIn("high", tone.describe("chrissy"))
        self.assertIn("low", tone.describe("jasper"))
        self.assertEqual(tone.describe("stranger"), "")


if __name__ == "__main__":
    unittest.main()
