"""Part 2 of the conversation-integration repair (2026-09-16): every continuation needs a reason and a whole-turn budget.
Substitute model; nothing spoken; delivered text is asserted verbatim."""
from unittest.mock import Mock

import pytest

import conversation_reply as cr


@pytest.fixture(autouse=True)
def enable_status_repair_for_legacy_cases(monkeypatch):
    # These cases specifically exercise the opt-in status-repair path.
    monkeypatch.setenv('ASTRA_REPLY_STATUS_REPAIR', '1')


def run(replies, first, budget=None, emit=True):
    llm = Mock(); llm.query.side_effect = list(replies) + ['DONE'] * 10
    spoken = []
    text, status = cr.finish(llm, 'a question', 'SYSTEM', first, emit=(spoken.append if emit else None), max_rounds=budget)
    return text, status, llm.query.call_count, spoken


def test_done_ends_the_turn_at_once_with_no_further_generation():
    text, status, calls, spoken = run([], 'I am here. DONE')
    assert (text, status, calls) == ('I am here.', 'done', 0) and spoken == ['I am here.']


def test_a_complete_answer_without_done_gets_exactly_one_repair_then_stands():
    # first content complete, no DONE -> one repair round; the model again answers completely without DONE -> the turn ends
    text, status, calls, spoken = run(['And that is all I wanted to say.'], 'I am here and well.')
    assert calls == 1 and status == 'complete_without_done'
    assert text == 'I am here and well. And that is all I wanted to say.' and spoken == ['I am here and well.', 'And that is all I wanted to say.']


def test_the_repair_round_may_end_natively_with_done():
    text, status, calls, spoken = run(['DONE'], 'I am here and well.')
    assert (text, status, calls) == ('I am here and well.', 'done', 1)


def test_cut_off_output_continues_within_the_budget_and_keeps_the_draft_apart():
    first = 'I am here. The reason I was slow is that the'                     # unfinished sentence: a held draft
    text, status, calls, spoken = run(['The reason I was slow is that the room was cold. DONE'], first)
    assert status == 'done' and calls == 1
    assert text == 'I am here. The reason I was slow is that the room was cold.'
    assert spoken == ['I am here.', 'The reason I was slow is that the room was cold.']         # the draft was never spoken on its own


def test_a_model_that_never_stops_ends_at_the_budget_with_a_controller_label_and_all_text_kept():
    replies = [f'Sentence number {i} keeps going and stays' for i in range(1, 20)]      # each cut mid-sentence: a new draft every round
    text, status, calls, spoken = run(replies, 'It begins and does not end because the', budget=3)
    assert status == 'limit' and calls == 3
    assert text == ''                                                             # only drafts ever arrived: nothing complete to keep
    assert spoken == []


def test_a_genuinely_multi_round_answer_finishes_natively_inside_the_budget():
    # a long answer continues while its output is cut mid-sentence (the token cap), and ends natively with DONE
    replies = ['First, the record shows a clean stop. Second, the body reading was fresh and the',
               'Second, the body reading was fresh and the effort was low. Third, nothing was requested. DONE']
    text, status, calls, spoken = run(replies, 'First, the record shows a')
    assert status == 'done' and calls == 2
    assert text == 'First, the record shows a clean stop. Second, the body reading was fresh and the effort was low. Third, nothing was requested.'
    # complete sentences with no DONE and no MORE, round after round, is the pattern being bounded: the status is asked once, then the answer stands
    replies = ['Second, the body reading was fresh.', 'Third, nothing was requested.', 'Fourth, and so on.']
    text, status, calls, spoken = run(replies, 'First, the record shows a clean stop.')
    assert status == 'complete_without_done' and calls == 1
    assert text == 'First, the record shows a clean stop. Second, the body reading was fresh.'


def test_a_longer_answer_whose_generations_end_in_complete_sentences_continues_with_more_inside_the_budget():
    # the model answers the status question with MORE: work remains; each generation ends at a sentence boundary
    replies = ['MORE Second, the uncertainty is the missing fatigue channel.', 'MORE Third, the conclusion is that nothing was requested.', 'DONE']
    text, status, calls, spoken = run(replies, 'First, the observation was a clean stop.')
    assert status == 'done' and calls == 3
    assert text == 'First, the observation was a clean stop. Second, the uncertainty is the missing fatigue channel. Third, the conclusion is that nothing was requested.'
    assert spoken == ['First, the observation was a clean stop.', 'Second, the uncertainty is the missing fatigue channel.', 'Third, the conclusion is that nothing was requested.']
    # MORE never resets the budget: with a budget of 2, the third continuation is not made
    replies = ['MORE Second sentence here.', 'MORE Third sentence here.', 'MORE Fourth sentence here.', 'DONE']
    text, status, calls, spoken = run(replies, 'First sentence here.', budget=2)
    assert status == 'limit' and calls == 2 and text == 'First sentence here. Second sentence here. Third sentence here.'


def test_the_default_budget_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv('ASTRA_CONTINUATION_ROUNDS', '1')
    assert cr.continuation_budget() == 1
    replies = ['Still going and the', 'and more and the', 'more']
    text, status, calls, spoken = run(replies, 'Cut mid way at the')
    assert status == 'limit' and calls == 1
    monkeypatch.setenv('ASTRA_CONTINUATION_ROUNDS', 'x')
    assert cr.continuation_budget() == 3


def test_the_completion_record_carries_rounds_reasons_and_whether_completion_was_native(monkeypatch):
    seen = {}
    monkeypatch.setattr(cr, 'record', lambda name, elapsed, **k: seen.update(k))
    run(['DONE'], 'Hello there.')
    assert seen['completion'] == 'done' and seen['rounds'] == 1 and seen['reasons'] == 'status_repair'
    assert seen['native_completion'] is True and seen['budget'] == cr.continuation_budget()
    run(['And a bit more.'], 'Hello there.')
    assert seen['completion'] == 'complete_without_done' and seen['rounds'] == 1 and seen['native_completion'] is False
    run([f'keeps going number {i} and the' for i in range(5)], 'Cut at the', budget=2)   # distinct drafts, never a verbatim repeat
    assert seen['completion'] == 'limit' and seen['native_completion'] is False and seen['rounds'] == 2 and seen['reasons'] == 'possible_cut_off,possible_cut_off'
    run(['MORE And then more.', 'DONE'], 'Hello there.')
    assert seen['completion'] == 'done' and seen['reasons'] == 'status_repair,more_remains' and seen['native_completion'] is True


# 2026-10-03 14:30: a reply whose last sentence ended '...demand?) DONE' was not seen as finished; DONE became an "unfinished draft", the next prompt said
# "Unfinished draft (not spoken): 'DONE' ... Write this sentence in full, from its beginning", and the model restarted the whole answer (3651 characters).
def test_done_after_a_closing_bracket_quote_or_emphasis_mark_ends_the_turn_with_no_further_generation():
    for tail in ('?) DONE', '?"* DONE', '.) DONE', '!* DONE', '."\u201d DONE', '?)* DONE.'):
        text, status, calls, spoken = run([], 'Here is my answer. What does this act really demand' + tail)
        assert status == 'done' and calls == 0, tail
        assert 'DONE' not in text and text.startswith('Here is my answer.'), (tail, text)


def test_a_remainder_that_is_only_the_control_word_is_never_an_unfinished_draft():
    text, status, calls, spoken = run([], 'All done. [DONE]')              # a shape the pattern does not know: the controller still must not ask the model to rewrite it
    assert (text, status, calls) == ('All done.', 'done', 0), (text, status, calls)


def test_a_sentence_ending_in_an_emphasis_mark_is_complete_prose_not_a_draft():
    visible, draft = cr._complete_prose('First sentence. What does it mean to be precise in this context?*')
    assert draft == '' and visible.endswith('context?*')
    visible, draft = cr._complete_prose('First sentence. Then a second that stops mid')
    assert visible == 'First sentence.' and draft == 'Then a second that stops mid'      # a real cut-off is still a draft


def test_done_still_needs_to_stand_apart_and_ordinary_speech_is_untouched():
    assert cr._DONE.search('She said it was done. DONE')
    assert not cr._DONE.search('The word DONE inside speech stays: I was DONE with it')
    assert not cr._DONE.search('Nothing here.')
