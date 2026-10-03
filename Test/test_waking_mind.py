"""Waking thought is assembled from the body, not from a second LLM."""
from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from waking_mind import (  # noqa: E402
    beat, env_sleep_tick, idle_line, idle_prompt, is_asleep,
    note_activity, note_light, should_idle_speak, wake,
)


class WakingBeat(unittest.TestCase):
    def test_names_what_is_there_and_what_is_next(self):
        body = {
            "sees": {"on": "crystal0",
                     "things": [{"id": "crystal0"}, {"id": "ball"}]},
            "doing": "",
            "urge": {"want": "to move", "said": "I have been still too long."},
        }
        b = beat(body)
        self.assertIn("crystal0", b["text"])
        self.assertIn("next:", b["text"])
        self.assertIn("go to", b["next"])

    def test_sleep_is_not_idle(self):
        self.assertFalse(is_asleep({"doing": "looking at viewer"}))
        self.assertTrue(is_asleep({"resting": {"reason": "exhaustion"}}))
        self.assertFalse(is_asleep({"urge": {"want": "to sleep"}}))
        self.assertTrue(is_asleep({"doing": "sleep"}))

    def test_dark_and_quiet_falls_asleep(self):
        import waking_mind as wm
        wm._env.update({"asleep": False, "dark_since": 0.0,
                        "quiet_since": 0.0, "asleep_at": 0.0})
        wm._last_sound.update({"kind": "", "at": 0.0})
        t0 = 1_000_000.0
        note_light(2.0, 4.0, now=t0)
        self.assertFalse(env_sleep_tick(now=t0 + 5.0))
        self.assertTrue(env_sleep_tick(now=t0 + 40.0))
        self.assertTrue(is_asleep({}))
        note_light(40.0, 80.0, now=t0 + 41.0)
        self.assertFalse(is_asleep({}))

    def test_sound_wakes_her(self):
        import waking_mind as wm
        wm._env.update({"asleep": True, "dark_since": 1.0, "quiet_since": 1.0,
                        "asleep_at": 1.0, "light_mean": 2.0})
        note_activity()
        self.assertFalse(is_asleep({}))

    def test_dream_cycle_runs_cls_replay(self):
        with open(os.path.join(_ROOT, "dream.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("def _cls_sleep_replay", src)
        self.assertIn("self._cls_sleep_replay()", src)
        self.assertIn("CLS consolidate", src)
        self.assertIn("CLS skills", src)

    def test_dream_watcher_skips_watch_and_wake(self):
        with open(os.path.join(_ROOT, "app.py"), encoding="utf-8") as fh:
            src = fh.read()
        dw = src.split("def dream_watcher")[1].split("def audio_capture_loop")[0]
        self.assertIn("watch_on", dw)
        self.assertIn("if watch_on or not asleep", dw)

    def test_idle_prompt_carries_the_room_and_last_line(self):
        p = idle_prompt({"text": "looking at crystal0"}, "I see a light.")
        self.assertIn("crystal0", p)
        self.assertIn("I see a light.", p)

    def test_idle_speak_waits_and_yields_to_busy(self):
        self.assertFalse(should_idle_speak(
            quiet_s=5, gap_s=100, asleep=False, busy=False))
        self.assertFalse(should_idle_speak(
            quiet_s=20, gap_s=100, asleep=False, busy=True))
        self.assertTrue(should_idle_speak(
            quiet_s=20, gap_s=50, asleep=False, busy=False))

    def test_watch_beats_room_sight(self):
        b = beat({
            "sees": {"on": "crystal0", "things": [{"id": "crystal0"}]},
            "watch": {"on": True, "title": "YouTube", "where": "right"},
        })
        self.assertIn("watching YouTube", b["see"])
        self.assertIn("motion right", b["see"])
        self.assertNotIn("crystal0", b["see"])
        self.assertIn("watching YouTube", b["text"])

    def test_idle_does_not_speak_the_tab_title(self):
        b = beat({
            "sees": {"on": "crystal0", "things": [{"id": "crystal0"}]},
            "watch": {"on": True, "title": "YouTube - DuckDuckGo", "where": "centre"},
        })
        self.assertEqual(idle_line(b), "")

    def test_idle_line_is_a_spoken_sentence(self):
        # A person is not a mesh id, so this one is still spoken.
        line = idle_line({"see": "looking at Jasper", "next": ""})
        self.assertTrue(line.endswith("."))
        self.assertIn("jasper", line.lower())

    def test_idle_does_not_announce_the_viewer(self):
        """viewer is a mesh id like crystal0 and ball, not a thing to say.

        This test used to assert the opposite -- that "looking at viewer"
        reached her mouth intact. Jasper reversed it on 2026-09-06 after
        reading 47 minutes of her console: 35 idle lines, all 35 of them
        "Looking at viewer." The rest of waking_mind already treated the id
        as furniture (beat() excludes it from the things she could walk to,
        and turns it into "I could speak" instead); only her mouth did not.
        """
        self.assertEqual(idle_line({"see": "looking at viewer",
                                    "next": ""}), "")
        self.assertEqual(idle_line({"see": "I can see viewer, crystal0",
                                    "next": ""}), "")
        # and the branch above it still wins: a real next is still spoken
        self.assertEqual(idle_line({"see": "looking at viewer",
                                    "next": "I could speak"}),
                         "I could speak.")

    def test_idle_does_not_announce_crystals(self):
        b = beat({
            "sees": {"on": "crystal0", "things": [{"id": "crystal0"}]},
            "doing": "",
        })
        self.assertEqual(idle_line(b), "")
        b2 = beat({
            "sees": {"on": "crystal2", "things": [{"id": "crystal2"}, {"id": "ball"}]},
            "doing": "",
        })
        self.assertEqual(idle_line(b2), "")
        self.assertEqual(
            idle_line({"see": "I can see crystal4, viewer, crystal3", "next": ""}),
            "",
        )


if __name__ == "__main__":
    unittest.main()
