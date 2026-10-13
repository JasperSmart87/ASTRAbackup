"""Skills: error, reward, fade, still found when asked."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import skills as sk  # noqa: E402


class SkillLearning(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self._old = sk.PATH
        sk.PATH = os.path.join(self.td, "skills.json")

    def tearDown(self):
        sk.PATH = self._old
        shutil.rmtree(self.td, ignore_errors=True)

    def test_three_ok_watch_sittings_raise_n_ok(self):
        cue = {"title": "YouTube", "where": "YouTube", "sense": "watch",
               "tokens": ["youtube"]}
        for _ in range(3):
            sk.try_skill("watch_window", cue=cue)
            rec = sk.score("watch_window", ok=True)
        self.assertEqual(rec["n_ok"], 3)
        self.assertEqual(rec["stage"], "associative")

    def test_no_looks_is_error(self):
        sk.try_skill("watch_window")
        rec = sk.score("watch_window", ok=False, error="no looks")
        self.assertEqual(rec["n_ok"], 0)
        self.assertEqual(rec["last_error"], "no looks")

    def test_fade_does_not_forget(self):
        sk.try_skill("watch_window", cue={"title": "YouTube", "tokens": ["youtube"]})
        sk.score("watch_window", ok=True)
        for _ in range(40):
            sk.fade(0.2)
        rec = sk.get("watch_window")
        self.assertGreaterEqual(float(rec["salience"]), sk.FLOOR)
        self.assertIn(rec["residency"], ("WARM", "COLD", "ACTIVE"))
        hits = sk.remind("can you watch youtube")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["name"], "watch_window")
        self.assertEqual(hits[0]["residency"], "ACTIVE")

    def test_speak_short_scores_length(self):
        sk.score("speak_short", ok=True)
        rec = sk.score("speak_short", ok=False, error="ramble")
        self.assertEqual(rec["last_error"], "ramble")

    def test_app_wires_watch_skill(self):
        with open(os.path.join(_ROOT, "app.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('try_skill("watch_window"', src)
        self.assertIn('score("watch_window"', src)
        # Actual completion reaches the shared receipt validator; emission and
        # cancelled playback must not score an ordinary reply as practice.
        self.assertIn('def _completed_local_speech(', src)
        self.assertIn('observe_completed_speech(text, receipt,', src)
        self.assertIn('attempted=receipt.get("attempted_skill") == "speak_short"', src)
        self.assertIn('mouth.on_playback = _completed_local_speech', src)


class MentalTransfer(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self._old = sk.PATH
        sk.PATH = os.path.join(self.td, "skills.json")

    def tearDown(self):
        sk.PATH = self._old
        shutil.rmtree(self.td, ignore_errors=True)

    def test_two_titles_is_transfer(self):
        sk.observe_method("check_before_speak", "neuro-video", ok=True)
        rec = sk.observe_method("check_before_speak", "chess-stream", ok=True)
        self.assertGreaterEqual(len(set(rec.get("contents") or [])), 2)
        self.assertEqual(rec["stage"], "associative")

    def test_same_title_twice_is_not_transfer(self):
        sk.observe_method("check_before_speak", "neuro-video", ok=True)
        rec = sk.observe_method("check_before_speak", "neuro-video", ok=True)
        self.assertEqual(len(set(rec.get("contents") or [])), 1)
        self.assertEqual(rec["stage"], "cognitive")

    def test_any_watch_births_a_domain(self):
        piano = sk.observe_how("two hands on the piano keys", title="Piano lesson")
        self.assertEqual(piano["domain"], "piano")
        self.assertEqual(piano["missing"], "keys")
        chess = sk.observe_how("a pawn takes a queen", title="Chess speedrun")
        self.assertEqual(chess["domain"], "chess")
        stream = sk.observe_how("she answers chat then looks at the camera",
                                title="Neuro-sama live")
        self.assertEqual(stream["how"], "wait_then_speak")
        d = sk._load()
        self.assertIn("piano", d.get("domains") or {})
        self.assertIn("chess", d.get("domains") or {})


if __name__ == "__main__":
    unittest.main()
