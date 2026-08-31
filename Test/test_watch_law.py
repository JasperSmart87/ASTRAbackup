"""Watch law: a sense writes only its own field."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import watch_law as law  # noqa: E402
import watch_memory as wm  # noqa: E402


class WatchLaw(unittest.TestCase):
    def test_each_sense_writes_only_its_field(self):
        self.assertTrue(law.writes("hear", "heard"))
        self.assertFalse(law.writes("hear", "mouth"))
        self.assertFalse(law.writes("hear", "picture"))
        self.assertTrue(law.writes("vision", "picture"))
        self.assertFalse(law.writes("vision", "mouth"))
        self.assertFalse(law.writes("vision", "heard"))
        self.assertTrue(law.writes("follow", "fps"))
        self.assertFalse(law.writes("follow", "mouth"))
        self.assertTrue(law.writes("jasper", "qa"))
        self.assertTrue(law.writes("jasper", "mouth"))
        self.assertEqual(law.MOUTH_OWNER, "jasper")

    def test_vision_may_not_speak(self):
        why = law.may_mouth(
            "vision", "A massive mechanical network",
            watch_on=True, now=100.0,
        )
        self.assertEqual(why, "owner")

    def test_hear_does_not_copy_soundtrack_to_mouth(self):
        why = law.may_mouth(
            "hear",
            "Hello everyone and welcome back to my Minecraft weekly",
            watch_on=True, now=100.0,
        )
        self.assertEqual(why, "owner")

    def test_loopback_hz_is_converted_before_whisper(self):
        x = np.zeros(48000, dtype=np.float32)
        y, r = law.to_whisper_pcm(x, 48000)
        self.assertEqual(r, law.WHISPER_HZ)
        self.assertEqual(int(y.size), law.WHISPER_HZ)

    def test_app_mouth_goes_through_the_law(self):
        with open(os.path.join(_ROOT, "app.py"), encoding="utf-8") as fh:
            app = fh.read()
        heard = app.split("def _watch_heard_talk")[1].split(
            "def _maybe_idle_speak")[0]
        self.assertNotIn("_deliver_reply", heard)
        self.assertIn("[WATCH] heard:", heard)
        vl = app.split("def _watch_vl_job")[1].split("def watch_watcher")[0]
        self.assertNotIn("_deliver_reply", vl)
        self.assertIn("watch_law.py", vl)

    def test_hear_does_not_write_picture(self):
        td = tempfile.mkdtemp()
        old = (wm.EVENTS_PATH, wm.LIVE_PATH, wm._session)
        wm.EVENTS_PATH = os.path.join(td, "watch_events.jsonl")
        wm.LIVE_PATH = os.path.join(td, "watch_session.json")
        wm._session = None
        try:
            wm.start("YouTube")
            wm.set_picture("A spinner wheel on a dark stage.")
            wm.note_heard("They put fuel in the tank")
            self.assertIn("spinner", wm.picture().lower())
            self.assertFalse(law.writes("hear", "picture"))
        finally:
            wm.EVENTS_PATH, wm.LIVE_PATH, wm._session = old
            shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
