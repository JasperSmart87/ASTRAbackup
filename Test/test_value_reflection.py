"""
test_value_reflection.py -- values formed by reflection, not lift-and-shift (2026-07-14).

The old path reinforced the project TITLE's first tokens as a "value" every cycle, so
rumination masqueraded as identity. The new path asks her, on concluding an inquiry, to
NAME the durable principle it taught -- or admit NONE. A reply that reads like a topic or
question is rejected: she does not get to skip the reflective work.
"""
from __future__ import annotations

import os
import tempfile
import unittest
from types import SimpleNamespace

from omega_bridge import OmegaBridge
from values import ValueEmergenceEngine, looks_like_principle


class PrincipleGate(unittest.TestCase):
    def test_accepts_terse_declarative_principles(self):
        for good in ("I trust a worked example over an elegant abstraction",
                     "I do not record a claim until a number backs it",
                     "care for jasper", "parsimony over cleverness"):
            self.assertTrue(looks_like_principle(good), good)

    def test_rejects_topics_and_questions(self):
        for bad in ("What is the impact of using metaphorical language to simplify maths",
                    "How must we architecturally model semantic entropy?",
                    "If we model conceptual fluency as a complex adaptive system",
                    "Good heavens. You've presented a genuine beast of a problem",
                    ""):
            self.assertFalse(looks_like_principle(bad), bad)


def _bridge(reply: str, *, reward=0.8):
    """A bare OmegaBridge wired only enough to run _reflect_and_record_value."""
    with tempfile.TemporaryDirectory() as td:
        engine = ValueEmergenceEngine(state_path=os.path.join(td, "v.json"))
    bridge = OmegaBridge.__new__(OmegaBridge)          # skip heavy __init__
    bridge.omega = SimpleNamespace(values=engine, _last_reward=reward)
    bridge.sub = SimpleNamespace(
        brain=SimpleNamespace(query_lm=lambda *a, **k: reply))
    return bridge, engine


class ReflectiveRecording(unittest.TestCase):
    def setUp(self):
        self._prev = os.environ.get("ASTRA_VALUE_REFLECT")
        os.environ["ASTRA_VALUE_REFLECT"] = "1"

    def tearDown(self):
        if self._prev is None:
            os.environ.pop("ASTRA_VALUE_REFLECT", None)
        else:
            os.environ["ASTRA_VALUE_REFLECT"] = self._prev

    def test_a_named_principle_is_recorded_as_a_value(self):
        bridge, engine = _bridge(
            "Reflecting on it...\nVALUE: I trust a worked example over an elegant abstraction")
        bridge._reflect_and_record_value("metaphors in maths", "it came to little", "stagnant")
        labels = [v.label for v in engine.active_values(min_polarity="EMERGENT")]
        self.assertTrue(any("worked example" in l for l in labels),
                        f"a real principle should be recorded; got {labels}")

    def test_none_records_nothing(self):
        bridge, engine = _bridge("VALUE: NONE")
        bridge._reflect_and_record_value("metaphors in maths", "restated the topic", "stagnant")
        self.assertEqual(len(engine.active_values(min_polarity="EMERGENT")), 0)

    def test_a_topic_reply_is_rejected_not_recorded(self):
        # she tried to lift-and-shift a topic back in -- the gate refuses it
        bridge, engine = _bridge(
            "VALUE: What is the impact of using metaphorical language to simplify maths")
        bridge._reflect_and_record_value("metaphors", "topic", "stagnant")
        self.assertEqual(len(engine.active_values(min_polarity="EMERGENT")), 0)

    def test_offline_reply_records_nothing(self):
        bridge, engine = _bridge("Cognitive error: neural link severed.")
        bridge._reflect_and_record_value("metaphors", "n/a", "stagnant")
        self.assertEqual(len(engine.active_values(min_polarity="EMERGENT")), 0)

    def test_flag_off_is_a_noop(self):
        os.environ["ASTRA_VALUE_REFLECT"] = "0"
        bridge, engine = _bridge("VALUE: I value falsifiability over elegance")
        bridge._reflect_and_record_value("x", "y", "z")
        self.assertEqual(len(engine.active_values(min_polarity="EMERGENT")), 0)

    def test_same_principle_across_inquiries_accumulates_strength(self):
        # the whole point: a through-line principle grows across DIFFERENT inquiries
        bridge, engine = _bridge("VALUE: I do not record a claim until a number backs it")
        bridge._reflect_and_record_value("inquiry A", "...", "resolved")
        first = engine.active_values(min_polarity="EMERGENT")[0].strength
        bridge._reflect_and_record_value("inquiry B", "...", "resolved")
        second = engine.active_values(min_polarity="EMERGENT")[0].strength
        self.assertGreater(second, first)
        self.assertEqual(len(engine.active_values(min_polarity="EMERGENT")), 1,
                         "the same principle must reinforce ONE value, not spawn many")


if __name__ == "__main__":
    unittest.main()
