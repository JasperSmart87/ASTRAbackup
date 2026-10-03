"""A control word printed into the reply (2026-10-01, round 6 Q6 M54: "... cling to blades. MORE"). In a continuation the model puts MORE at the END of its text instead of the start;
_visible_reply stripped a MORE alone on its line and a MORE at the start, not one after a sentence stop."""
from unittest.mock import Mock

import pytest

import conversation_reply as reply


@pytest.mark.parametrize('raw, shown', [
    ("Dew forms a fine film. MORE", "Dew forms a fine film."),
    ("Dew forms a fine film. MORE.", "Dew forms a fine film."),
    ("Dew forms a fine film.\n\nMORE", "Dew forms a fine film."),
    ("Is it dew? MORE", "Is it dew?"),
])
def test_a_trailing_more_is_not_shown(raw, shown):
    assert reply._visible_reply(raw) == shown


@pytest.mark.parametrize('raw', ["I want MORE", "There is MORE to say about it.", "She asked for more.", "MOREOVER it works."])
def test_the_word_in_speech_is_left_alone(raw):
    assert reply._visible_reply(raw) == raw


def test_finish_does_not_deliver_the_control_word(monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_STATUS_REPAIR', '1')
    model = Mock()
    model.query.return_value = "Or perhaps we could sketch it out. For example, dew forms a fine film. MORE\n\nDONE"
    text, status = reply.finish(model, 'is the grass wet from dew', 'Test', "Dew is one cause of wet grass and rain is another, and the time of day matters, so no.")
    assert "MORE" not in text and status == 'done'


# --- the reviewers' findings on the first strip (2026-10-01) ---------------------------------------------------------------------------------------------------

def _streamed(raw):
    spoken = []
    delivery = reply.SentenceDelivery(spoken.append, hold_offers=False)
    for ch in raw:
        delivery.feed(ch)
    final, status = reply.finish(Mock(), 'tell me', 'Test', raw, emit=delivery.emit)
    return spoken, final, status


@pytest.mark.parametrize('ending', ['MORE\n\nDONE', 'MORE.\nDONE', 'MORE. DONE', '\n\nMORE.\n\nDONE', 'MORE\nDONE'])
def test_the_control_word_is_never_spoken_while_it_streams_and_is_not_in_the_final_text(ending):
    spoken, final, _ = _streamed(f"The old lighthouse stands on a rocky point. Waves break over the stones. {ending}")
    assert 'MORE' not in ' '.join(spoken) and 'MORE' not in final
    assert ' '.join(spoken) == final == "The old lighthouse stands on a rocky point. Waves break over the stones."


@pytest.mark.parametrize('text', ["More coffee would help.", "More than anything, I enjoy the rain.", "more of the same today.", "More often than not, I wake before you do."])
def test_a_reply_that_begins_with_the_word_more_keeps_it(text):
    final, status = reply.finish(Mock(), 'how are you', 'Test', text + "\nDONE")
    assert final == text and status == 'done'


def test_the_protocol_token_at_the_start_of_a_continuation_is_still_a_control_word():
    model = Mock()
    model.query.return_value = "MORE Lyon is lovely too.\nDONE"
    import os
    os.environ['ASTRA_REPLY_STATUS_REPAIR'] = '1'
    try:
        final, status = reply.finish(model, 'tell me about France', 'Test', "Paris is lovely.")
    finally:
        os.environ.pop('ASTRA_REPLY_STATUS_REPAIR', None)
    assert final == "Paris is lovely. Lyon is lovely too." and status == 'done'
