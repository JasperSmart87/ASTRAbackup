from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from participant import Participant  # noqa: E402


class NoWakeWord(unittest.TestCase):
    def setUp(self):
        self.p = Participant()
        self.p.last_spoke_ts = 0.0

    def test_words_without_her_name_are_yes(self):
        self.assertEqual(self.p.should_respond("how are you feeling"), "YES")

    def test_echo_cooldown_is_no(self):
        self.p.last_spoke_ts = __import__("time").time()
        self.assertEqual(self.p.should_respond("how are you feeling"), "NO")

    def test_laughter_is_sound(self):
        self.assertEqual(self.p.should_respond("[laughter]"), "SOUND")
        self.assertEqual(self.p.sound_kind("haha haha"), "laughter")
