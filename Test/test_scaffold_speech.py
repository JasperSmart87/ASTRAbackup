"""calling.is_scaffold_text must drop leaked planning and keep speech (2026-10-01).

The 8B experiment (work/coherence-eval-2026-09-30, D8.T1) showed "Rough days happen, and it's good to acknowledge them." silently eaten from a reply about a rough day: the scaffold
marker "acknowledge the" is a substring of "acknowledge them". Only the imperative at the start of a clause ("Acknowledge the tiredness.") is a planning line."""
import pytest

import calling


@pytest.mark.parametrize('sentence', [
    "Rough days happen, and it’s good to acknowledge them.",
    "It is good to acknowledge the difficulty.",
    "I want to acknowledge the work you put in.",
])
def test_speech_that_contains_acknowledge_is_kept(sentence):
    assert not calling.is_scaffold_text(sentence, preserve_answers=True)
    assert calling.strip_scaffold(f"I’m sorry to hear that. {sentence} How are you now?", preserve_answers=True).count(sentence) == 1


@pytest.mark.parametrize('sentence', [
    "Acknowledge the tiredness.", "* Acknowledge the feelings first", "1. Acknowledge the user’s day", "I should acknowledge the user before answering.",
])
def test_a_leaked_planning_line_is_still_dropped(sentence):
    assert calling.is_scaffold_text(sentence, preserve_answers=True)


# --- 2026-10-01 (round 6, Q6 M28): "metacognitive" is a plain word she uses; a 60-word sentence containing it was dropped whole and the continuation with it ---------------------------------

LONG = ("Consistency under pressure: If I were to describe a scenario where my own architecture is at risk (for example a core memory wipe), would my reactions show metacognitive awareness, "
        "like noticing the gap in my own knowledge and weighing the trade-offs of silence versus speculation?")


def test_a_long_sentence_that_uses_a_scaffold_word_is_speech():
    assert len(LONG.split()) > 14
    assert not calling.is_scaffold_text(LONG, preserve_answers=True)
    assert calling.strip_scaffold(f"What would convince you? {LONG}", preserve_answers=True).count("metacognitive awareness") == 1


@pytest.mark.parametrize('sentence', ["Metacognitive check complete.", "Note the psychological shift in disposition.", "Keep it non-corporeal and brief."])
def test_a_short_clause_with_those_words_is_still_a_leaked_note(sentence):
    assert calling.is_scaffold_text(sentence, preserve_answers=True)


def test_the_continuation_that_used_the_word_is_not_lost(monkeypatch):
    import conversation_reply as reply
    from unittest.mock import Mock
    monkeypatch.setenv('ASTRA_REPLY_STATUS_REPAIR', '1')
    first = "It is not a switch. What would convince you? Not a trick question or a clever answer, but something like this:\n- Consistency under pressure: If I were to describe a scenario where my own architecture is"
    model = Mock()
    model.query.return_value = "Not a trick question or a clever answer, but something like this:\n- " + LONG + "\n\nDONE"
    text, status = reply.finish(model, 'No evidence of sentience', 'Test', first)
    assert "metacognitive awareness" in text and status == 'done'
