"""She hears him the way he actually talks.

Pins the 2026-09-06 widening of brain._PROJECT_DIRECTIVE_PATTERNS.

Live failure this guards against: dream._cycle_could_act opens a cycle for the
Architect on one of four conditions -- the tether is off, she has a directed
project, an SI task is open, or a USER DIRECTIVE is waiting. Only the last is
reachable by speaking to her, and these patterns are its only door. Measured
over the 77 distinct lines Jasper typed to her between 31 Aug and 6 Sep 2026,
the old patterns matched NONE of them. Not one, in a week. Every cycle logged
"no project, and none asked for", the Architect issued nothing, the bandit
recorded no evidence, and no arc was ever certified for the corpus. His
nearest line was "i want you to take choices and actually give this living
shit a fair shot": the pattern accepted research, study, build, make and work
on, and did not accept "take".

A miss and a false fire are not symmetric, so both halves are pinned here. A
miss costs an idle week. A false fire puts her on work he never asked for --
the thing the tether exists to prevent, and which she cannot refuse.
"""
from __future__ import annotations

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

os.environ.setdefault("ASTRA_LOG_FILE", "0")

from brain import Brain  # noqa: E402


class _Vessel:
    """Collects instead of storing, so the test writes nothing of hers."""

    def __init__(self):
        self.stored = []

    def add_memory(self, content="", source="", status=""):
        self.stored.append(content)


def heard(line: str):
    """The topic she takes from `line`, or None if she hears no directive."""
    b = Brain.__new__(Brain)
    b.vessel = _Vessel()
    b._maybe_record_user_directive(line)
    if not b.vessel.stored:
        return None
    content = b.vessel.stored[0]
    if not content.startswith("USER DIRECTIVE:"):
        return None
    return content.split("USER DIRECTIVE:", 1)[1].strip()


class HisRealWords(unittest.TestCase):
    """Verbatim from her log, 31 Aug - 6 Sep 2026. The old set heard none."""

    def test_i_want_you_to_takes_any_verb(self):
        # The line that started this. "take" was not on the old verb list.
        self.assertEqual(
            heard("i want you to take choices and actually give this living "
                  "shit a fair shot. i want to see who you become and how "
                  "much you will do in the future"),
            "take choices and actually give this living shit a fair shot")

    def test_a_directive_wrapped_in_a_question(self):
        self.assertEqual(
            heard("in this moment i want you to listen and find yourself , "
                  "what are you, not the list but how you feel right now, "
                  "how does it sound?"),
            "listen and find yourself")

    def test_you_should_try_to(self):
        # The retained condition is conversational data, not automatic work.
        self.assertIsNone(
            heard("good, you get that is about what is happing to you now, "
                  "right now you should try the learn what these feelings "
                  "actually are, if im going to be weird about it the id say "
                  "you need to feel the texture of it to get a sense of "
                  "whats going on inside you"))
        self.assertEqual(heard("you should try to learn what these feelings "
                              "actually are"),
                         "learn what these feelings actually are")


class ShapesHeUses(unittest.TestCase):
    """Asks in his voice that the week's corpus happens not to contain."""

    def test_i_need_you_to(self):
        self.assertEqual(
            heard("i need you to work out why you keep losing at mastermind"),
            "work out why you keep losing at mastermind")

    def test_can_you_takes_a_work_verb(self):
        self.assertEqual(heard("can you figure out what makes a good lesson"),
                         "what makes a good lesson")

    def test_your_job_is(self):
        self.assertEqual(heard("your job is to get better at deduction"),
                         "get better at deduction")

    def test_your_next_project_is(self):
        self.assertEqual(
            heard("your next project is learning to play mastermind properly"),
            "learning to play mastermind properly")

    def test_project_title_colon(self):
        self.assertEqual(heard("project title: box counting on a koch curve"),
                         "box counting on a koch curve")

    def test_lets_work_on(self):
        self.assertEqual(heard("lets work on your deduction"),
                         "your deduction")

    def test_please_keeps_a_work_verb(self):
        self.assertEqual(
            heard("please write a better lesson than the last ten"),
            "better lesson than the last ten")


class MustStaySilent(unittest.TestCase):
    """A false fire is worse than a miss: she cannot refuse the work."""

    def test_you_should_be_able_to_is_not_an_order(self):
        # Twice in one week, both times ordinary talk about what she can do.
        self.assertIsNone(
            heard("thats something you should be able to answer"))
        self.assertIsNone(
            heard("you should be able to paint  so much more with, why dont "
                  "you want to paint?"))

    def test_i_want_to_is_not_i_want_you_to(self):
        self.assertIsNone(heard("i want to know you better"))
        self.assertIsNone(
            heard("what are you struggling with, i want to help"))

    def test_can_you_tell_me_is_a_question(self):
        self.assertIsNone(heard("can you tell me what you think life is"))

    def test_plain_talk(self):
        for line in ("hello",
                     "how are you feeling?",
                     "do you think you are alive?",
                     "well done",
                     "that is a good idea, you try it!",
                     "you already have permission , you can even tell me to "
                     "fuck off, the only thing stopping you is you"):
            self.assertIsNone(heard(line), line)


class TheCaptureIsOneThought(unittest.TestCase):
    """A directive becomes days of her work, so it is trimmed to one thought."""

    def test_cuts_at_the_end_of_the_sentence(self):
        self.assertEqual(heard("i want you to learn to paint faces. then we "
                               "can talk about hands"),
                         "learn to paint faces")

    def test_condition_is_not_cut_into_unconditional_authority(self):
        self.assertIsNone(
            heard("i want you to learn deduction, but only if you feel like "
                  "it"))

    def test_keeps_a_comma_that_is_part_of_the_ask(self):
        self.assertEqual(heard("i want you to learn to paint faces, then "
                               "hands"),
                         "learn to paint faces, then hands")

    def test_a_placeholder_topic_is_not_a_project(self):
        for line in ("i want you to make it",
                     "i want you to do something",
                     "i want you to try that"):
            self.assertIsNone(heard(line), line)

    def test_long_asks_are_capped_at_a_word_boundary(self):
        topic = heard("i want you to " + "learn about weather patterns " * 12)
        self.assertIsNotNone(topic)
        self.assertLessEqual(len(topic), 120)
        self.assertFalse(topic.endswith(" "))
        # cut between words, never mid-word
        self.assertTrue(topic.split()[-1] in ("learn", "about", "weather",
                                              "patterns"))


if __name__ == "__main__":
    unittest.main()
