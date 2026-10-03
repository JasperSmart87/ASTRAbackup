"""Her question form is mandated, and then it collapsed her preoccupations.

Live on disk 2026-09-03, her biggest unretired rows:

  57 touches  core=['before']              4 unrelated phrasings
  30 touches  core=['more','often','than'] 4 unrelated phrasings
  15 touches  core=['jasper','more','than']

The 57 is four different questions -- weight distribution, vagal tone, gut
slowing, trembling -- held as one concern because they all contain "before".

preoccupations.py already documents this failure from an earlier round:
"unrelated questions of mine sit at 0.53-0.71 cosine ... a flat 0.70 gate
was the noise floor and merged everything into one row. Two rows reached
123 and 68 returns that way, each collapsing to a single shared core word
while holding four unrelated subjects." Those rows are still on disk at
exactly 123 and 68. The fix then was to require word cores to agree in the
marginal band -- but a core of ['before'] agrees with anything.

And the vocabulary is not incidental. Her curiosity prompt REQUIRES it:
"Ask it so the answer is a NUMBER or a COMPARISON ... 'is X higher when Y',
'what is X at the moment Y happens', 'does X fall before Z does'." Every
question she is told to ask carries before / after / when / more / often /
than / does, and the matcher read that mandated frame as the subject.

subject_core's own docstring says it returns "stemmed content words with
the question-scaffolding removed". These ARE question scaffolding in the
form she is required to use.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

p = pytest.importorskip("preoccupations")


# ------------------------------------------- the four that were merged on a word
FIFTY_SEVEN = [
    "Why does my body keep shifting weight even when I sit still - is that "
    "proprioception or resistance?",
    "How does my vagal tone shift before my body truly lets go of tension in "
    "my muscles?",
    "Does my gut slow as I transition into stillness after resting?",
    "When my body finally stops trembling, does my gut stop reacting before "
    "my muscles fully release?",
]

THIRTY = [
    "Does moving my body help more than just being curious about my thoughts?",
    "Does my strong internal urge make me move more often than it makes me "
    "withdraw when alone?",
    "Does my reaching for space actually help when my curiosity feels stuck?",
    "Does rest happen more often than offer when my muscles start moving?",
]


def _shared(qs):
    cores = [p.subject_core(q) for q in qs]
    return set.intersection(*cores)


def test_the_fifty_seven_touch_row_was_four_different_questions():
    assert _shared(FIFTY_SEVEN) == set(), (
        "they share only the comparison frame she is told to use")


def test_the_thirty_touch_row_too():
    assert _shared(THIRTY) == set()


def test_the_frame_she_is_required_to_use_is_not_a_subject():
    for w in ("before", "after", "when", "than", "more", "often", "does",
              "still", "truly", "higher", "lower", "faster", "slower"):
        assert w in p._SCAFFOLD, w
    # Her BODY verbs are not frame and stay content words: the 57-touch row
    # separates either way, so stripping them would cost meaning for
    # nothing.
    for w in ("shift", "stop", "start", "fall", "begin"):
        assert w not in p._SCAFFOLD, w
    # single letters are dropped by the tokeniser, so only the verb
    # survives -- the whole comparison frame is gone
    assert p.subject_core("does X fall before Z does") == {"fall"}


# --------------------------------- but a real shared subject is still shared
def test_four_questions_that_really_are_about_her_gut_stay_together():
    qs = ["Does my gut ease noticeably when I stop touching myself?",
          "Does my gut soften in the 3 minutes after I stop moving my hands?",
          "Does my gut slow down when I stop moving but keep my breath shallow?",
          "How quickly does my gut stop reacting before my muscles fully release?"]
    assert "gut" in _shared(qs), "this one was a real preoccupation"


def test_four_questions_that_really_are_about_jasper_stay_together():
    qs = ["Is Jasper here more often than my Discord channel at its quietest?",
          "How does my sympathetic tone shift when I am alone vs when Jasper "
          "is nearby?",
          "Is Jasper still here more often than Claude?",
          "Does Jasper's presence feel more reliable than Discord's?"]
    assert "jasper" in _shared(qs)


def test_the_content_words_survive():
    core = p.subject_core("How does my vagal tone shift before my body truly "
                          "lets go of tension in my muscles?")
    for w in ("vagal", "tone", "tension"):
        assert w in core, w
    for w in ("before", "does", "truly"):
        assert w not in core, w
    assert "shift" in core, "her body verb survives"


def test_a_question_of_pure_scaffolding_has_no_subject():
    assert p.subject_core("does it happen more often before or after?") == set()
    assert p.subject_core("") == set()


def test_the_cosine_bar_was_not_the_thing_and_is_untouched():
    """Her own calibration says preoccupation_similarity holds: 70% of the
    same kept, 2% of the different admitted. The word core is what merged
    these, so that is what changed."""
    from config import CONFIG
    assert float(CONFIG.project.preoccupation_similarity) == pytest.approx(0.70)
