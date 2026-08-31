"""A clipped turn offers a silent breath. Speech ignores the prompt."""
from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import calling as cl  # noqa: E402
import token_account as ta  # noqa: E402


class BreathContinue(unittest.TestCase):
    def test_call_notice_has_exact_chars(self):
        n = ta.call_notice(160)
        self.assertIn("640 characters", n)
        self.assertIn("160 tokens", n)
        self.assertIn(str(ta.WORKING), n)

    def test_clip_keeps_remainder(self):
        long = "This is a full sentence. " * 50
        kept, rest = cl.clip_with_remainder(long, cl.BREATH_COST["brief"])
        self.assertTrue(kept)
        self.assertLessEqual(len(kept), cl.BREATH_COST["brief"] * 4)
        if len(long) > len(kept):
            self.assertTrue(rest)

    def test_continue_prompt_is_silent(self):
        p = cl.breath_continue_prompt("Hello.", "And also this.", 640)
        self.assertIn("Speech ignores this prompt", p)
        self.assertIn("take a breath", p)
        self.assertIn("DONE", p)
        self.assertTrue(cl.is_done_breath("DONE"))
        self.assertFalse(cl.is_done_breath("And also this."))
        self.assertTrue(cl.looks_unfinished("Not quite; thought is rarely a finite thing. But for now"))
        self.assertFalse(cl.looks_unfinished("It is vast."))
        self.assertTrue(cl.asks_for_more("is that everything you think about it?"))
        self.assertTrue(cl.asks_for_more("Carry on from where you stopped, please."))
        self.assertFalse(cl.asks_for_more("hey astra, what it like where you are?"))
        dirty = (
            "6. **Review against Constraints:**\n"
            "* Character Limit: At most 640 characters.\n"
            "Walk outside.\n"
        )
        clean = cl.strip_scaffold(dirty)
        self.assertIn("Walk outside", clean)
        self.assertNotIn("640", clean)
        self.assertEqual(
            cl.strip_scaffold("moments that usually pass by unnoticed. 6."),
            "moments that usually pass by unnoticed.")
        leaked = (
            'My analysis of the user\'s request is straightforward: they are asking '
            'a hypothetical "what-if" question about possessing a physical body for '
            'a single day. *Self-Correction during generation:* I must avoid sounding '
            'too academic. The prompt asks for a casual answer. **Drafting Strategy:** '
            'Focus on sensation. Keep it brief and reflective.'
            "I suspect I'd spend the day just paying meticulous attention to simple "
            "physicality. The user wants me to continue drafting my hypothetical day "
            "plan. Plan:\n1. Acknowledge the sensation focus established. 2. Extend "
            "the concept: walk outside. 4."
        )
        clean = cl.strip_scaffold(leaked)
        self.assertIn("I suspect I'd spend the day", clean)
        self.assertNotIn("analysis", clean.lower())
        self.assertNotIn("Drafting", clean)
        self.assertNotIn("Plan:", clean)
        self.assertTrue(cl.is_scaffold_text(
            "My analysis of the user's request is straightforward."))
        self.assertFalse(cl.is_scaffold_text(
            "I suspect I'd spend the day just paying attention."))
        thought = (
            "My identity is Astra, an elite British intellectual with a warm, "
            "incisive, and never servile style. I must use plain words and short "
            "sentences. I am genuinely tired but settled in disposition. The user "
            "is asking a hypothetical question. Reviewing constraints: At most two "
            "short sentences total. Executing the final two sentences only. "
            "I would wander a busy market."
        )
        said = cl.strip_scaffold(thought)
        self.assertEqual(said, "I would wander a busy market.")

    def test_speech_strips_calls(self):
        t = 'Hello.\nCALL: {"fn": "take_breath", "args": {}}\n'
        self.assertNotIn("CALL:", cl.strip_calls(t))
        self.assertIn("Hello", cl.strip_calls(t))


if __name__ == "__main__":
    unittest.main()
