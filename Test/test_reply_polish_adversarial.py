"""Proposed additions to Test/test_reply_polish.py (scratch, from the r3 mutation run). Every test passes on the real code and is aimed at a mutant that the current tests let live."""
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


def _finish(first, user='tell me about yourself', **kw):
    spoken = []
    model = Mock()
    model.query.return_value = kw.pop('continuation', 'DONE')
    text, status = reply.finish(model, user, 'Test', first, emit=spoken.append, **kw)
    return text, status, spoken, model


# --- the predicate: patterns the current list never exercises ------------------------------------------------------------------------------

@pytest.mark.parametrize('sentence', [
    "Would you like to explore this further.",           # would you like (me )?to, with no question mark
    "Which sounds best?",  # which (of these |one )?(would|sounds|appeals)
    "If you’d like, I’ll explain.",            # curly ’ll in the second half
    "Should you want more, I can explain.",              # should you
    "I’m happy to help.",                           # curly I’m
    "- Let me know if you want more.", "*Feel free to ask.*", "\U0001F60A Let me know!",   # the opener is stripped of non-word characters
])
def test_more_service_desk_shapes_are_offers(sentence):
    assert rp.is_offer_sentence(sentence), sentence


@pytest.mark.parametrize('sentence', [
    "Did you want to, she wondered.",                    # the \?$ anchor of the do/did pattern
    "Shall I compare thee to a summer's day, he wrote.",  # the \?$ anchor of the shall/should pattern
])
def test_a_statement_that_only_starts_like_an_offer_is_not_one(sentence):
    assert not rp.is_offer_sentence(sentence), sentence


# --- splitting ---------------------------------------------------------------------------------------------------------------------------------

def test_an_abbreviation_inside_the_offer_does_not_split_it():
    assert rp.drop_tail_offer("Paris is lovely. Would you like to explore Dr. Smith's book?", 'hi') == ("Paris is lovely.", ["Would you like to explore Dr. Smith's book?"])


def test_an_unterminated_final_offer_is_dropped_too():
    assert rp.drop_tail_offer("Paris is lovely. Let me know if you want more", 'hi') == ("Paris is lovely.", ["Let me know if you want more"])


# --- fragments ---------------------------------------------------------------------------------------------------------------------------------

def test_a_fragment_that_starts_with_and_joins_the_run():
    assert rp.drop_tail_offer("Paris is lovely. Would you like to explore further? Or perhaps how I've felt?", 'hi') == ("Paris is lovely.", ["Would you like to explore further?", "Or perhaps how I've felt?"])


def test_a_chain_of_fragments_goes_with_the_offer_that_opened_it():
    out, gone = rp.drop_tail_offer("Paris is lovely. Would you like to explore? Or perhaps this? Or maybe that?", 'hi')
    assert out == "Paris is lovely." and len(gone) == 3


def test_a_fragment_no_offer_opened_stays():
    text = "Paris is lovely. Or perhaps Lyon?"
    assert rp.drop_tail_offer(text, 'hi') == (text, [])


def test_a_non_question_after_an_offer_is_not_a_fragment_of_it():
    text = "Paris is lovely. Would you like to explore? Or perhaps not."
    assert rp.drop_tail_offer(text, 'hi') == (text, [])


# --- the dangling-ending guard --------------------------------------------------------------------------------------------------------------------

def test_a_kept_text_may_end_in_a_closing_quote_or_bracket():
    assert rp.drop_tail_offer('He said "Stop." Let me know if you want more.', 'hi') == ('He said "Stop." Let me know if you want more.', [])      # left alone: the kept text would not end in . ! or ?
    assert rp.drop_tail_offer("It was fine (mostly.) Let me know if you want more.", 'hi')[1] == []


# --- the three switches are separate -------------------------------------------------------------------------------------------------------------

def test_the_plain_switch_leaves_offers_alone_and_the_offers_switch_leaves_dashes_alone(monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_PLAIN', '0')
    assert rp.plain('a—b') == 'a—b' and rp.drop_tail_offer("Paris. Would you like to know more?", 'hi')[0] == "Paris."
    monkeypatch.delenv('ASTRA_REPLY_PLAIN')
    monkeypatch.setenv('ASTRA_REPLY_OFFERS', '0')
    assert rp.plain('a—b') == 'a, b' and rp.drop_tail_offer("Paris. Would you like to know more?", 'hi') == ("Paris. Would you like to know more?", [])


def test_the_offers_switch_also_turns_the_streaming_hold_off(monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_OFFERS', '0')
    spoken = []
    delivery = reply.SentenceDelivery(spoken.append)
    raw = "Jasper made me. Would you like to know more?\nDONE"
    for i in range(0, len(raw), 3):
        delivery.feed(raw[i:i + 3])
    assert any('Would you like' in s for s in spoken)
    text, _ = reply.finish(Mock(), 'hello', 'Test', raw, emit=delivery.emit)
    assert text == "Jasper made me. Would you like to know more?" and spoken == ["Jasper made me.", "Would you like to know more?"]


# --- the hold goes through a whole buffer, not one sentence --------------------------------------------------------------------------------------

def test_an_offer_that_is_followed_by_content_is_released_in_order_as_soon_as_the_content_arrives():
    spoken = []
    delivery = reply.SentenceDelivery(spoken.append)
    raw = "Shall I continue? Paris is lovely. Lyon is too.\nDONE"
    for i in range(0, len(raw), 3):
        delivery.feed(raw[i:i + 3])
    assert spoken[:2] == ["Shall I continue?", "Paris is lovely."]          # not trailing once "Paris is lovely." is complete: released, in order, nothing merged
    text, _ = reply.finish(Mock(), 'hello', 'Test', raw, emit=delivery.emit)
    assert spoken == ["Shall I continue?", "Paris is lovely.", "Lyon is too."] and text == " ".join(spoken)


def test_a_trailing_offer_is_never_spoken_while_it_streams_and_is_not_spoken_at_the_end():
    spoken = []
    delivery = reply.SentenceDelivery(spoken.append)
    raw = "Paris is lovely. Lyon is too. If you'd like, I can tell you more. Would you like to explore further?\nDONE"
    for i in range(0, len(raw), 2):
        delivery.feed(raw[i:i + 2])
    assert spoken == ["Paris is lovely.", "Lyon is too."]                   # the two offers were held, not spoken
    text, status = reply.finish(Mock(), 'hello', 'Test', raw, emit=delivery.emit)
    assert spoken == ["Paris is lovely.", "Lyon is too."] and text == "Paris is lovely. Lyon is too." and status == 'done'


def test_a_held_offer_is_spoken_when_finish_keeps_it():
    spoken = []
    delivery = reply.SentenceDelivery(spoken.append)
    raw = "Would you like to explore further?\nDONE"                         # the whole reply: nothing else was said, so the one offer stays
    for i in range(0, len(raw), 2):
        delivery.feed(raw[i:i + 2])
    assert spoken == []
    text, _ = reply.finish(Mock(), 'hello', 'Test', raw, emit=delivery.emit)
    assert spoken == ["Would you like to explore further?"] and text == spoken[0]


def test_a_streamed_more_answer_is_a_control_word_and_its_offer_is_held():
    spoken = []
    delivery = reply.SentenceDelivery(spoken.append)
    delivery.reset(['Paris is lovely.'])
    raw = "MORE Lyon is too. If you'd like, I can tell you more.\nDONE"
    for i in range(0, len(raw), 2):
        delivery.feed(raw[i:i + 2])
    assert spoken == ["Lyon is too."]


# --- finish: when the chunk is the last one ------------------------------------------------------------------------------------------------------

def test_a_reply_that_is_only_an_offer_is_spoken_as_she_said_it():
    text, status, spoken, _ = _finish("Would you like to know more?\nDONE")
    assert text == "Would you like to know more?" and spoken == [text] and status == 'done'


def test_an_offer_before_a_cut_off_draft_is_not_trailing_and_stays():
    text, status, spoken, model = _finish("Paris is the capital. Would you like to know more? The Seine flows through it and the",
                                          continuation="The Seine flows through it and the city is lovely.\nDONE")
    assert text == "Paris is the capital. Would you like to know more? The Seine flows through it and the city is lovely." and status == 'done'


def test_an_offer_in_a_chunk_that_says_more_remains_stays(monkeypatch):
    text, status, spoken, model = _finish("MORE Paris is the capital. Would you like to know more?", continuation="The Seine flows through it.\nDONE")
    assert text == "Paris is the capital. Would you like to know more? The Seine flows through it." and status == 'done'


def test_with_the_status_repair_on_a_chunk_without_done_is_not_final_so_its_offer_stays(monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_STATUS_REPAIR', '1')
    text, status, spoken, model = _finish("Paris is the capital. Would you like to know more?", continuation="MORE The Seine flows through it.\nDONE")
    assert text == "Paris is the capital. Would you like to know more? The Seine flows through it." and status == 'done'


def test_with_the_status_repair_on_a_chunk_that_ends_in_done_is_final(monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_STATUS_REPAIR', '1')
    text, status, spoken, model = _finish("Paris is the capital. Would you like to know more?\nDONE")
    assert text == "Paris is the capital." and status == 'done' and model.query.call_count == 0


def test_a_more_continuation_that_ends_in_done_is_final_and_its_offer_goes(monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_STATUS_REPAIR', '1')
    text, status, spoken, model = _finish("Paris is the capital.", continuation="MORE Would you like me to go on?\nDONE")
    assert text == "Paris is the capital." and status == 'done'


def test_an_offer_only_continuation_without_done_ends_the_turn_as_complete_without_done():
    text, status, spoken, model = _finish("Paris is the capital. The Seine flows through it and the", continuation="Would you like me to go on?")
    assert text == "Paris is the capital." and status == 'complete_without_done' and spoken == ["Paris is the capital."]


# --- memory_agent: the two flags reach finish and the delivery ------------------------------------------------------------------------------------

def test_run_builds_its_delivery_with_the_hold_unless_the_person_asked_for_options(monkeypatch):
    import memory_agent
    seen = []

    def fake_run(llm, user_text, speaker, max_rounds, how_known, recent, daily, on_receipt, conversation, delivery, on_present=None):
        seen.append(delivery.hold_offers)
        return 'x', []
    monkeypatch.setattr(memory_agent, '_run', fake_run)
    for user in ('tell me about yourself', 'what should I do to relax?'):
        memory_agent.run(Mock(), user, 'Jasper', conversation={'emit': lambda s: None})
    assert seen == [True, False]


def _reply(initial, **kw):
    import memory_agent
    spoken = []
    model = Mock()
    model.query.return_value = 'DONE'
    text = memory_agent.reply(model, 'hello', {}, {}, [], conversation={'emit': spoken.append}, initial=initial, **kw)
    return text, spoken


def test_reply_polishes_model_text_handed_in_as_initial_and_leaves_a_composed_lead_alone():
    lead = "Good morning, Jasper. I have something to tell you. If you'd like, I can say more.\nDONE"
    text, _ = _reply(lead)                                                 # body_answer re-entry: model text, polished
    assert not text.endswith("say more.")
    text, _ = _reply(lead, initial_composed=True)                          # barks lead: composed, untouched
    assert text.endswith("say more.")


# --- the cap is really three (the existing cap test's "A." is an initial, so its fourth sentence is merged into the first) ---------------------------------

def test_the_run_is_capped_at_three_offer_sentences_when_there_are_four():
    text = "Paris is lovely. Let me know. Feel free to ask. Just say the word. Shall I continue?"
    out, gone = rp.drop_tail_offer(text, 'hello')
    assert out == "Paris is lovely. Let me know." and len(gone) == 3


# --- dashes: curly quotes, runs, punctuation, line breaks, openers -------------------------------------------------------------------------------

@pytest.mark.parametrize('text,out', [
    ("He said “a—b” today—really.", "He said “a—b” today, really."),       # a curly quotation is protected
    ("Well—, fine.", "Well, fine."),                                                                      # nothing to join before a comma
    ("Well—; fine.", "Well; fine."),
    ("a——b", "a, b"),                                                                                 # a doubled dash is one break
    ("First—\n\nSecond", "First,\n\nSecond"),                                                              # a line break is never eaten
    ("— a \"b\" c", "a \"b\" c"),                                                                          # an opener followed by more text in the same stretch
    ("He said \"x\" — really.", "He said \"x\", really."),                                                 # a dash after a quotation is not an opener
])
def test_more_dash_shapes(text, out):
    assert rp.plain(text) == out


def test_the_charter_idiom_words_are_found_and_lower_cased():
    assert rp.charter_hits("She sculpted it and I recalibrated. Lattice, LATTICE.") == ['sculpted', 'recalibrated', 'lattice', 'lattice']


# --- what counts as asking for options -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('ask', ['should we play chess or cards', 'I need ideas for dinner', 'any options?', 'help me choose a film', 'what can we watch?', 'what do you offer?'])
def test_more_ways_of_asking_for_options(ask):
    assert rp.user_asked_for_options(ask), ask


def test_an_offer_phrase_inside_a_sentence_is_not_an_offer():
    assert not rp.is_offer_sentence("He said to let me know if he is late.")


# --- a composed first chunk protects only the first chunk ----------------------------------------------------------------------------------------

def test_a_model_continuation_after_a_composed_lead_is_polished():
    text, status, spoken, model = _finish("MORE Good morning, Jasper.", continuation="It is a fine day. Let me know if you want more.\nDONE", composed_first=True)
    assert text == "Good morning, Jasper. It is a fine day." and status == 'done'


def test_a_dash_next_to_a_quotation_is_never_glued_to_it():
    out = rp.plain('Mixed "a" — "b" c.')
    assert out.count('"') == 4 and '"a""b"' not in out and out.startswith('Mixed "a"') and out.endswith('"b" c.')
