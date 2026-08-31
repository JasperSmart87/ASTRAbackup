"""Live geometric sight must reach the mind as words, not a 2 s viscera dump."""
from __future__ import annotations

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import interoception  # noqa: E402
import motor_memory  # noqa: E402


class SeesOverlay(unittest.TestCase):
    def setUp(self):
        self._prev = dict(interoception._SEES_LIVE)
        interoception._SEES_LIVE.update({
            "sees": None, "did": None, "doing": "", "change": None, "at": 0.0,
        })

    def tearDown(self):
        interoception._SEES_LIVE.clear()
        interoception._SEES_LIVE.update(self._prev)

    def test_a_named_object_is_in_the_body_report(self):
        interoception.note_sees(
            sees={"things": [{"id": "crystal0", "leftOfMe": 0, "away": 0.7}]},
            doing="walk toward crystal0",
            change={"entered": ["crystal0"], "left": [], "moved": []},
        )
        text = interoception.report(interoception.read())
        self.assertIn("crystal0", text)
        self.assertIn("I am doing: walk toward crystal0", text)
        self.assertIn("just now in front of me: arrived in view crystal0", text)

    def test_an_empty_room_is_said(self):
        interoception.note_sees(sees={"things": []}, doing="")
        text = interoception.report(interoception.read())
        self.assertIn("nothing in front of me", text)

    def test_heartbeat_does_not_wipe_the_room(self):
        interoception.note_sees(
            sees={"things": [{"id": "ball", "leftOfMe": 12, "away": 1.2}]},
            doing="looking at ball",
        )
        interoception.note_sees(heartbeat=True)
        state = interoception.read()
        self.assertEqual(state["sees"]["things"][0]["id"], "ball")
        self.assertEqual(state["doing"], "looking at ball")

    def test_the_vessel_posts_the_difference_not_every_frame(self):
        glb = os.path.join(_ROOT, "static", "js", "astra_vessel_glb.mjs")
        with open(glb, encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("SEES_PERIOD_MS", src)
        self.assertIn("SEES_HEARTBEAT_MS", src)
        self.assertIn("heartbeat: true", src)
        self.assertIn("sig === _seesSig", src)


class SeenMoves(unittest.TestCase):
    def test_shift_offers_look_at_the_id(self):
        body = {"sees": {"things": [{"id": "crystal0"}]}}
        self.assertEqual(motor_memory.seen_moves(body, "shift"),
                         ["look at crystal0"])

    def test_reach_offers_reach_the_id(self):
        body = {"sees": {"things": [{"id": "crystal0"}]}}
        self.assertEqual(motor_memory.seen_moves(body, "reach"),
                         ["reach crystal0"])

    def test_seek_only_names_who_could_look_back(self):
        body = {"sees": {"things": [
            {"id": "crystal0"},
            {"id": "viewer", "couldLookBack": True},
        ]}}
        self.assertEqual(motor_memory.seen_moves(body, "seek"),
                         ["look at viewer"])

    def test_settle_adds_nothing(self):
        body = {"sees": {"things": [{"id": "crystal0"}]}}
        self.assertEqual(motor_memory.seen_moves(body, "settle"), [])

    def test_empty_room_adds_nothing(self):
        self.assertEqual(motor_memory.seen_moves({"sees": {"things": []}}, "shift"), [])

    def test_reach_id_parses_to_a_see_verb(self):
        ops = motor_memory.parse_move_extras(["reach", "crystal0"])
        self.assertEqual(ops[0]["op"], "take")
        self.assertEqual(ops[0]["id"], "crystal0")

    def test_look_at_id_parses_to_attend(self):
        ops = motor_memory.parse_move_extras(["look", "at", "crystal0"])
        self.assertEqual(ops[0]["op"], "attend")
        self.assertEqual(ops[0]["id"], "crystal0")


if __name__ == "__main__":
    unittest.main()
