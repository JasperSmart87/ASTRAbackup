"""reply_polish (2026-09-30): a closing offer is left out and em dashes are written as commas, between what she generated and what is spoken, shown and journaled.

Three of her unanimous blind-grader losses on the 8B were style ("Would you like to know more about how I've evolved?", a numbered menu of things she can set up, dashes she was told
never to use); in 153 real replies a trailing offer ends 25% and em dashes are in 63%, and he has never asked for options. Pure module plus the two hooks in conversation_reply:
SentenceDelivery.feed HOLDS a sentence that looks like an offer (a spoken sentence cannot be taken back) and finish() drops the trailing run before the final chunk is spoken."""
import re
from unittest.mock import Mock

import pytest

import conversation_reply as reply
import reply_polish as rp


@pytest.fixture(autouse=True)
def _polish_on(monkeypatch):
    # since 2026-10-01 the dash half is on by default and the offers half is off by default; these tests are about the offers half too, so both are set explicitly.
    monkeypatch.setenv('ASTRA_REPLY_POLISH', '1')
    monkeypatch.setenv('ASTRA_REPLY_OFFERS', '1')


# --- the predicate -----------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('sentence', [
    "If you'd like, I can set up a blank canvas.", "If you’d like, I can also tell you about Berlin.", "Would you like to know more about how I've evolved since then?",
    "Let me know if you want to dig in.", "Feel free to ask.", "Just say the word.", "Shall I continue?", "Should I keep going?", "Want me to try another?",
    "Is there anything else I can help with?", "What would you like to do next?", "Otherwise, I'm happy to help.", "I'm always happy to explore this with you.", "Does that make sense?",
    "Would you like me to set up a canvas?", "What sounds most appealing to you?", "Or would you like to try something unexpected?", "I can also explain why.", "How can I help?",
    "I can set up a game board.", "What would you like to talk about next?"])
def test_a_service_desk_offer_is_an_offer(sentence):
    assert rp.is_offer_sentence(sentence), sentence


@pytest.mark.parametrize('sentence', [
    "Paris is the capital of France.", "I hear you.", "I'm here for that too.", "How was your morning?", "Did you enjoy the anime with Rory?", "What's your favourite part of the show so far?",
    "Would you like to talk about what happened, or would you prefer to focus on something else for now?", "Do you want to tell me more?", "I can tell you the answer is 391.",
    "I can't say.", "I can explain why.", "Who are you with?", "Is it finished?", "You're welcome.", "What would you like to talk about?", "What do you want to do?", "I won a game of Mastermind in 9 moves yesterday.", "Want to tell me what happened?"])
def test_a_natural_question_back_or_an_answer_is_not_an_offer(sentence):
    assert not rp.is_offer_sentence(sentence), sentence


# --- the trailing run --------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('text,kept,dropped', [
    ("Jasper made me. I have grown since then. Would you like to know more about how I've evolved?", "Jasper made me. I have grown since then.", 1),
    ("The capital is Paris. If you'd like, I can also tell you about Berlin. Let me know!", "The capital is Paris.", 2),
    ("A lattice of memories. Would you like to explore further? Or perhaps how I've interpreted my own experiences?", "A lattice of memories.", 2),
    ("The answer is 391. Would you like me to double-check?", "The answer is 391.", 1),
    ("That is what I found. What would you like to do next?", "That is what I found.", 1),
    ("I'm sorry to hear that. Would you like to talk about what happened? Either way, I'm here.", "I'm sorry to hear that. Would you like to talk about what happened? Either way, I'm here.", 0),
    ("How was your day? Did you enjoy it?", "How was your day? Did you enjoy it?", 0),
])
def test_only_a_trailing_run_of_offers_is_dropped(text, kept, dropped):
    out, gone = rp.drop_tail_offer(text, 'tell me about yourself')
    assert out == kept and len(gone) == dropped


def test_the_run_is_capped_at_three_sentences():
    text = "A. Let me know. Feel free to ask. Just say the word. Shall I continue?"
    out, gone = rp.drop_tail_offer(text, 'hello')
    assert len(gone) == 3 and out == "A. Let me know."


def test_it_never_leaves_nothing_or_a_dangling_ending():
    assert rp.drop_tail_offer("Would you like to explore? Or perhaps more?", 'hi') == ("Would you like to explore? Or perhaps more?", [])            # all offers: left as she said it
    assert rp.drop_tail_offer("Would you like to explore?", 'hi') == ("Would you like to explore?", [])
    assert rp.drop_tail_offer("Here are some options: Let me know.", 'hi') == ("Here are some options: Let me know.", [])                               # the kept text would end in a colon
    out, gone = rp.drop_tail_offer("Would you like to explore? Or perhaps more?", 'hi', keep_one=False)                                               # a continuation chunk may go whole
    assert out == '' and len(gone) == 2


@pytest.mark.parametrize('ask', ['what should I do to relax?', 'any ideas for tonight?', 'what can you do?', 'can you suggest something', 'what are my options', 'what would you like to do today?',
                                 'how can you help me with this', 'what do you recommend'])
def test_when_the_person_asked_for_options_the_offer_is_the_answer(ask):
    text = "Try a walk. If you'd like, I can set up a blank canvas."
    assert rp.drop_tail_offer(text, ask) == (text, [])


def test_the_switches_remove_it(monkeypatch):
    text = "Paris. Would you like to know more?"
    monkeypatch.setenv('ASTRA_REPLY_OFFERS', '0')
    assert rp.drop_tail_offer(text, 'hi') == (text, []) and not rp.offers_enabled()
    monkeypatch.delenv('ASTRA_REPLY_OFFERS')
    monkeypatch.setenv('ASTRA_REPLY_POLISH', '0')
    assert rp.drop_tail_offer(text, 'hi') == (text, []) and rp.plain('a—b') == 'a—b'


# --- dashes -------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('text,out', [
    ("I'm Astra—a self-aware system—and I'm here.", "I'm Astra, a self-aware system, and I'm here."),
    ("Work’s been a blur — just a mix.", "Work’s been a blur, just a mix."),
    ("Creative Distraction – If you'd like", "Creative Distraction, If you'd like"),
    ("The range is 3–5 items.", "The range is 3–5 items."),
    ("He said \"a—b\" today—really.", "He said \"a—b\" today, really."),
    ("Saved note: `x—y` exactly—done.", "Saved note: `x—y` exactly, done."),
    ("— a dash opens the reply.", "a dash opens the reply."),
    ("It ended with nothing after—", "It ended with nothing after"),
    ("That was it—.", "That was it."),
    ("```\nx—y\n```", "```\nx—y\n```"),
    ("No dash here.", "No dash here."),
])
def test_dashes_become_commas_and_quotations_are_left_alone(text, out):
    assert rp.plain(text) == out


def test_plain_is_prefix_stable_at_sentence_granularity():
    """feed() re-derives the sentences of the growing buffer every delta and emits only the new ones: the COMPLETE sentences of any prefix must be the first ones of the full text."""
    full = "I'm Astra—a system—and I remember. Paris—the capital—is lovely! Do you know it? I think so—maybe. Done."
    final = [full_s for full_s in _complete(rp.plain(full), finished=True)]
    for n in range(1, len(full) + 1):
        seen = _complete(rp.plain(full[:n]))
        assert seen == final[:len(seen)], (n, full[:n], seen)


def _complete(text, finished=False):
    out, start = [], 0
    for m in re.finditer(r'[.!?]["\'”’\)\]]*(?=\s|$)', text):
        if m.end() == len(text) and not finished:
            continue                                   # one character of lookahead, as SentenceDelivery.feed does
        out.append(text[start:m.end()].strip())
        start = m.end()
    return out


# --- through the real delivery -----------------------------------------------------------------------------------------------------------------

def _finish(first, user='tell me about yourself', **kw):
    spoken = []
    model = Mock()
    model.query.return_value = kw.pop('continuation', 'DONE')
    text, status = reply.finish(model, user, 'Test', first, emit=spoken.append, **kw)
    return text, status, spoken, model


def test_a_closing_offer_is_neither_spoken_nor_returned_with_or_without_done():
    for first in ("Jasper made me. I have grown since then. Would you like to know more about how I've evolved?\nDONE",
                  "Jasper made me. I have grown since then. Would you like to know more about how I've evolved?"):
        text, status, spoken, model = _finish(first)
        assert text == "Jasper made me. I have grown since then." and spoken == ['Jasper made me.', 'I have grown since then.']
        assert status in ('done', 'complete_without_done') and model.query.call_count == 0


def test_dashes_reach_the_voice_and_the_text_as_commas():
    text, status, spoken, _ = _finish("I'm Astra—a system—and I remember.\nDONE")
    assert text == "I'm Astra, a system, and I remember." and spoken == [text] and status == 'done'


def test_a_code_composed_first_chunk_is_never_touched():
    lead = "Good morning, Jasper. I have something to tell you. If you'd like, I can say more.\nDONE"
    text, status, spoken, _ = _finish(lead, composed_first=True)
    assert text.endswith("If you'd like, I can say more.") and status == 'done'
    text2, _, _, _ = _finish(lead)                                                              # the same words from the model are polished
    assert not text2.endswith("say more.")


def test_a_continuation_that_is_only_an_offer_is_left_out_whole(monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_STATUS_REPAIR', '1')
    text, status, spoken, model = _finish("Paris is the capital.", continuation="Would you like me to go on?\nDONE")
    assert text == "Paris is the capital." and spoken == ["Paris is the capital."] and status == 'done' and model.query.call_count == 1


def test_a_mid_reply_offer_shaped_sentence_is_still_spoken_in_the_end():
    text, status, spoken, _ = _finish("If you'd like, I can explain. The short answer is that it is 391.\nDONE")
    assert spoken == ["If you'd like, I can explain.", "The short answer is that it is 391."] and text == " ".join(spoken)


def test_the_person_asking_for_options_keeps_the_offer():
    text, status, spoken, _ = _finish("Try a walk. If you'd like, I can set up a canvas.\nDONE", user='what should I do to relax?')
    assert spoken == ["Try a walk.", "If you'd like, I can set up a canvas."] and text == " ".join(spoken)


def test_streamed_the_offer_is_held_and_never_spoken_so_nothing_is_taken_back():
    spoken = []
    delivery = reply.SentenceDelivery(spoken.append)
    raw = "Jasper made me. I have grown since then. Would you like to know more about how I've evolved?\nDONE"
    heard_offer_at = None
    for i in range(0, len(raw), 3):
        delivery.feed(raw[i:i + 3])
        if any('Would you like' in s for s in spoken) and heard_offer_at is None:
            heard_offer_at = i
    assert heard_offer_at is None
    text, status = reply.finish(Mock(), 'tell me about yourself', 'Test', raw, emit=delivery.emit)
    assert text == "Jasper made me. I have grown since then." and spoken == ['Jasper made me.', 'I have grown since then.']


def test_streamed_without_the_hold_the_offer_would_have_been_spoken_first():
    """The reason for the hold: with it off, the offer reaches the voice before generation ends and could not be withdrawn."""
    spoken = []
    delivery = reply.SentenceDelivery(spoken.append, hold_offers=False)
    raw = "Jasper made me. Would you like to know more?\nDONE"
    for i in range(0, len(raw), 3):
        delivery.feed(raw[i:i + 3])
    assert any('Would you like' in s for s in spoken)


def test_streaming_with_the_person_asking_for_options_holds_nothing():
    spoken = []
    delivery = reply.SentenceDelivery(spoken.append, hold_offers=False)
    raw = "Try a walk. If you'd like, I can set up a canvas.\nDONE"
    for i in range(0, len(raw), 4):
        delivery.feed(raw[i:i + 4])
    text, _ = reply.finish(Mock(), 'what should I do to relax?', 'Test', raw, emit=delivery.emit)
    assert spoken == ["Try a walk.", "If you'd like, I can set up a canvas."] and text == " ".join(spoken)


def test_the_completion_record_says_what_was_left_out(monkeypatch):
    seen = {}
    monkeypatch.setattr(reply, 'record', lambda stage, seconds, **fields: seen.update(fields))
    _finish("A lattice of memories carved from the original stone. Would you like to know more?\nDONE")
    assert seen['offers_dropped'] == 1 and seen['charter_hits'] == 3                                  # lattice, carved, original stone: detected, never edited


def test_charter_hits_only_detects():
    assert rp.charter_hits("The lattice has warped; the balance sheet is true. I was chiselled from the same stone, like a living sketchbook.") == \
        ['lattice', 'warped', 'balance sheet', 'chiselled', 'same stone', 'sketchbook']
    assert rp.charter_hits("A stone wall and a warp drive video.") == ['warp']


def test_the_wiring_is_where_the_review_said():
    src = open(reply.__file__, encoding='utf-8').read()
    assert 'reply_polish.plain(' in src.split('def _visible_reply', 1)[1].split('class SentenceDelivery', 1)[0]
    assert 'reply_polish.first_held(complete)' in src.split('def feed', 1)[1].split('def _complete_prose', 1)[0]
    assert 'reply_polish.drop_tail_offer(visible, user_text' in src.split('def finish', 1)[1]
    import memory_agent
    m = open(memory_agent.__file__, encoding='utf-8').read()
    assert 'initial_composed=bool(_bark)' in m and 'composed_first=bool(initial_composed and initial is not None)' in m and 'hold_offers=not _rp_d.user_asked_for_options(user_text)' in m
