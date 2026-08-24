"""First sentence of a stream is speakable; tool calls are not."""
from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from speech_early import plan_delivery,  EarlySpeech, first_sentence  # noqa: E402


class FirstSentence(unittest.TestCase):
    def test_a_full_stop_is_enough(self):
        self.assertEqual(
            first_sentence("Hello there Jasper. The rest can wait."),
            "Hello there Jasper.",
        )

    def test_a_call_line_is_not_spoken(self):
        self.assertEqual(first_sentence('CALL: {"fn": "look_up"}'), "")

    def test_move_tag_is_stripped(self):
        self.assertEqual(
            first_sentence("[[MOVE: wave]] I see you. More later."),
            "I see you.",
        )

    def test_incomplete_tag_waits(self):
        self.assertEqual(first_sentence("[[MOVE: wa"), "")

    def test_emit_once(self):
        got = []
        e = EarlySpeech(got.append)
        e.feed("Hello th")
        e.feed("ere friend. And more.")
        e.feed(" Still going.")
        self.assertEqual(got, ["Hello there friend."])

    def test_breath_tag_is_not_spoken(self):
        self.assertEqual(
            first_sentence("BREATH: ordinary\nHello there Jasper. More later."),
            "Hello there Jasper.",
        )

    def test_a_comma_is_enough_to_start_talking(self):
        self.assertEqual(
            first_sentence("I hear you, and the rest is still arriving."),
            "I hear you,",
        )

    def test_constraint_recitation_is_not_spoken(self):
        buf = (
            "My identity is Astra, an elite British intellectual with a warm, "
            "incisive, and never servile style. I would wander a busy market."
        )
        self.assertEqual(first_sentence(buf), "I would wander a busy market.")

    def test_analysis_is_not_spoken(self):
        buf = (
            "My analysis of the user's request is straightforward: they are "
            "asking a hypothetical question. I suspect I'd spend the day "
            "outside."
        )
        self.assertEqual(
            first_sentence(buf),
            "I suspect I'd spend the day outside.",
        )


if __name__ == "__main__":
    unittest.main()


class DeliveryPlan(unittest.TestCase):
    """One ledger: the mouth never re-reads what the stream said."""

    def test_exact_prefix_leaves_only_the_tail(self):
        tp, se, chat, note = plan_delivery(
            "One two. Three four. Five", "One two. Three four.", "", True)
        self.assertEqual(tp, "Five")

    def test_divergence_is_silence_never_the_full_text(self):
        tp, se, chat, note = plan_delivery(
            "The CLIPPED final text.", "The raw streamed words", "", True)
        self.assertEqual(tp, "")
        self.assertIn("diverged", note)

    def test_overhang_lands_in_the_chat_log(self):
        tp, se, chat, note = plan_delivery(
            "She said a", "She said a lot more than the clip kept", "", True)
        self.assertEqual(tp, "")
        self.assertIn("lot more than the clip kept", chat)

    def test_streamed_continue_heard_once(self):
        _, se, _, _ = plan_delivery(
            "Main.", "Main. And the continue", "And the continue", True)
        self.assertFalse(se)

    def test_novel_continue_still_spoken(self):
        _, se, _, _ = plan_delivery("Main.", "Main.", "Fresh continue", True)
        self.assertTrue(se)

    def test_streaming_off_is_the_old_world(self):
        tp, se, chat, note = plan_delivery("Full reply.", "", "x", False)
        self.assertEqual((tp, se, note), ("Full reply.", True, "no-stream"))
