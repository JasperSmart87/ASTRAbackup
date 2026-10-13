"""Broken spoken lines get one silent complete-the-rest call."""
from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import sentence_watch as sw  # noqa: E402


class SentenceWatch(unittest.TestCase):
    def test_detects_broken_line(self):
        self.assertTrue(sw.is_broken(
            "Not quite; thought is rarely a finite thing. But for now"))
        self.assertTrue(sw.is_broken("I think we should"))
        self.assertFalse(sw.is_broken("It is vast."))
        self.assertFalse(sw.is_broken("I lost that thought. Say it again?"))
        self.assertFalse(sw.is_broken("Really!"))

    def test_a_closing_quote_bracket_or_emphasis_mark_does_not_make_a_finished_sentence_broken(self):
        # 2026-10-03 14:25: "...if 'good' didn't exist at all?*" was sent for completion; a model-written tail was spoken that she had not said
        for text in ("How would you describe this moment if 'good' didn't exist at all?*", 'She said "it is done."', "(a fresh take.)", "It is vast.**",
                     'Is it \u201cdone?\u201d', "A quiet end.)_"):
            self.assertFalse(sw.is_broken(text), text)
        for text in ('He said "hello', "I think we should (maybe", "what I mean is *", "just a few words*"):
            self.assertTrue(sw.is_broken(text), text)                  # an open quote or bracket, or no sentence end before the closers, is still broken
        self.assertFalse(sw.is_broken("   "))
        self.assertFalse(sw.is_broken("*"))                           # nothing but a mark: not a sentence at all

    def test_complete_asks_to_finish(self):
        def ask(system, user):
            self.assertIn("broken", user.lower())
            self.assertIn("Speech ignores", system)
            return "it is still unfolding."

        more = sw.complete(ask, "Thought is rarely a finite thing. But for now")
        self.assertIn("unfolding", more)

    def test_done_is_silence(self):
        self.assertEqual(sw.complete(lambda s, u: "DONE", "Hello there we"), "")

    def test_wired_into_brain_and_mouth(self):
        with open(os.path.join(_ROOT, "brain.py"), encoding="utf-8") as fh:
            self.assertIn("sentence_watch", fh.read())
        with open(os.path.join(_ROOT, "app.py"), encoding="utf-8") as fh:
            self.assertIn("sentence_watch", fh.read())


if __name__ == "__main__":
    unittest.main()


class CompletionRestarts(unittest.TestCase):
    """A completion that says again what was already said is a restart, not
    a completion. Live 2026-09-03 18:08-18:37 seven replies in a row were
    shown and spoken twice."""

    def test_a_restart_with_a_variation_is_dropped(self):
        said = ("*Laughs, lighter but sharper*-alright. Let me run it like this: "
                "But first-what's *weighted* here? Now: Name it. Not my part, but")
        raw = ("*Laughs, lighter but sharper*-alright, let me run this instead:\n\n---\n"
               "Now: \"What if I told you 'The Brick' isn't a metaphor?\"")
        self.assertTrue(sw._restarted(said, raw))
        self.assertEqual(sw.complete(lambda s, u: raw, said), "")

    def test_a_restart_from_a_middle_sentence_is_dropped(self):
        said = ("A *correctness*-like a map without borders. I'll go first: if I'm *weird*, "
                "I'm trying to remember that I'm not *right*. Like the kind of person who still asks -")
        raw = ("If I'm *weird*, I'm trying to remember that I'm not *right*. "
               "Like the kind of person who still asks, because it's funnier")
        self.assertTrue(sw._restarted(said, raw))
        self.assertEqual(sw.complete(lambda s, u: raw, said), "")

    def test_a_genuine_completion_is_kept(self):
        said = "So? Want to try again? Or you want to ask how it looks when I fail? *(Either way,"
        raw = "the quiet frustration of a tool left unfinished."
        self.assertFalse(sw._restarted(said, raw))
        self.assertIn("unfinished", sw.complete(lambda s, u: raw, said))

    def test_too_short_to_judge_is_not_called_a_restart(self):
        self.assertFalse(sw._restarted("I think we should", "go."))

