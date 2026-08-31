"""The world declares the verbs; the server refuses with reasons (P1)."""
from __future__ import annotations

import os
import sys
import time
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import action_registry as ar  # noqa: E402

ACTIONS = [
    {"name": "look_at", "aliases": ["look"], "op": "attend", "hold": 2.5,
     "params": {"id": {"type": "thing_id"}}},
    {"name": "go_to", "aliases": ["go"], "op": "approach", "hold": 6.0,
     "params": {"id": {"type": "thing_id"}}},
    {"name": "reach", "op": "reach", "hold": 3.0,
     "params": {"side": {"type": "enum", "values": ["left", "right"]},
                "x": {"type": "number", "min": -1.2, "max": 1.2},
                "y": {"type": "number", "min": -0.5, "max": 1.9},
                "z": {"type": "number", "min": -1.2, "max": 1.2}}},
]
THINGS = [{"id": "crystal0", "couldLookBack": False},
          {"id": "jasper", "couldLookBack": True}]


class Registry(unittest.TestCase):
    def setUp(self):
        os.environ.pop("ASTRA_ACTION_REGISTRY", None)
        ar._STATE.update({"actions": [], "at": 0.0, "thing_ids": [],
                          "things": [], "things_at": 0.0})

    def tearDown(self):
        # a lit registry must not leak into other suites in-process
        os.environ.pop("ASTRA_ACTION_REGISTRY", None)
        ar._STATE.update({"actions": [], "at": 0.0, "thing_ids": [],
                          "things": [], "things_at": 0.0})

    def test_dark_registry_is_legacy(self):
        self.assertFalse(ar.live())
        self.assertEqual(ar.dispatch(["look", "at", "crystal0"]), (None, None))
        self.assertIsNone(ar.dream_options("shift"))

    def test_kill_switch(self):
        ar.note(actions=ACTIONS, things=THINGS)
        os.environ["ASTRA_ACTION_REGISTRY"] = "0"
        self.assertFalse(ar.live())

    def test_dispatch_validates_and_reasons(self):
        ar.note(actions=ACTIONS, things=THINGS)
        op, err = ar.dispatch(["look", "at", "crystal0"])
        self.assertIsNone(err)
        self.assertEqual(op["op"], "attend")
        self.assertEqual(op["id"], "crystal0")
        # positive knowledge refuses with the reason and the inventory
        op, err = ar.dispatch(["go", "to", "crystal9"])
        self.assertIsNone(op)
        self.assertIn("cannot see 'crystal9'", err)
        self.assertIn("crystal0", err)
        # stale sight passes the id through -- the body decides
        ar._STATE["things_at"] = time.time() - 999
        op, err = ar.dispatch(["go", "to", "crystal9"])
        self.assertIsNone(err)
        self.assertEqual(op["id"], "crystal9")

    def test_reach_schema(self):
        ar.note(actions=ACTIONS, things=THINGS)
        op, err = ar.dispatch(["reach", "left", "0.3", "1.1", "0.4"])
        self.assertIsNone(err)
        self.assertEqual(op["op"], "reach")
        self.assertEqual(op["side"], "left")
        self.assertAlmostEqual(op["y"], 1.1)
        # clamped, not refused, on range -- a wild number is a short reach
        op, err = ar.dispatch(["reach", "left", "9", "9", "9"])
        self.assertIsNone(err)
        self.assertAlmostEqual(op["x"], 1.2)
        # a wrong enum refuses with the reason
        op, err = ar.dispatch(["reach", "up", "0", "1", "0"])
        self.assertIsNone(op)
        self.assertIn("side must be one of", err)
        # wrong arity is not ours -- legacy chain decides
        self.assertEqual(ar.dispatch(["reach", "left"]), (None, None))

    def test_dream_options_from_declaration(self):
        ar.note(actions=ACTIONS, things=THINGS)
        self.assertEqual(ar.dream_options("settle"), [])
        self.assertEqual(ar.dream_options("seek"), ["look at jasper"])
        opts = ar.dream_options("shift")
        self.assertIn("look at crystal0", opts)
        # no 'take' declared -> reach urge instantiates nothing
        self.assertEqual(ar.dream_options("reach"), [])

    def test_offer_line(self):
        ar.note(actions=ACTIONS, things=THINGS)
        line = ar.offer_line()
        self.assertIn("look_at <id>", line)
        self.assertIn("reach <side> <x> <y> <z>", line)


if __name__ == "__main__":
    unittest.main()
