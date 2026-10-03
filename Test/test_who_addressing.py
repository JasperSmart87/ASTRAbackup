from __future__ import annotations

import os
import sys
import time
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from voices import who_is_addressing_me  # noqa: E402


class Addressee(unittest.TestCase):
    def test_one_person_looking_is_talking_to_her(self):
        face = {"names": ["Jasper"], "looking": True,
                "looking_names": ["Jasper"], "at": time.time()}
        who, how = who_is_addressing_me(face)
        self.assertEqual(who, "Jasper")
        self.assertEqual(how, "looking at me")

    def test_people_in_room_not_looking_are_not_talking_to_her(self):
        face = {"names": ["Jasper", "Liam"], "looking": False,
                "looking_names": [], "at": time.time()}
        who, how = who_is_addressing_me(face)
        self.assertIsNone(who)
        self.assertEqual(how, "in the room, not looking at me")

    def test_looking_person_among_two_is_the_speaker_to_learn(self):
        face = {"names": ["Jasper", "Liam"], "looking": True,
                "looking_names": ["Liam"], "at": time.time()}
        who, how = who_is_addressing_me(face)
        self.assertEqual(who, "Liam")
