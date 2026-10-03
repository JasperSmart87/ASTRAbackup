"""reply_polish at the delivery seam (2026-09-30, after two independent review rounds): what the stream speaks is what the final text says, only a TRAILING offer is ever held, a request is
answered with what she can do, a code-composed lead keeps its own words, and the dash rewrite leaves ranges, quotations and code alone (also while they are still streaming)."""
from unittest.mock import Mock

import pytest

import conversation_reply as reply
import reply_polish as rp


@pytest.fixture(autouse=True)
def _polish_on(monkeypatch):
    # since 2026-10-01 the dash half is on by default and the offers half is off by default; these tests are about the offers half too, so both are set explicitly.
    monkeypatch.setenv('ASTRA_REPLY_POLISH', '1')
    monkeypatch.setenv('ASTRA_REPLY_OFFERS', '1')

EM, EN = '—', '–'


def _stream(raw, user='tell me about yourself', **kw):
    """Feed `raw` one character at a time, then finish; return (what was spoken while it streamed, final text, status, everything spoken)."""
    spoken = []
    delivery = reply.SentenceDelivery(spoken.append, hold_offers=not rp.user_asked_for_options(user))
    for ch in raw:
        delivery.feed(ch)
    while_streaming = list(spoken)
    text, status = reply.finish(Mock(), user, 'Test', raw, emit=delivery.emit, **kw)
    return while_streaming, text, status, spoken


# --- a request is answered with what she can do: the offer IS the answer ---------------------------------------------------------------------------

@pytest.mark.parametrize('user', ['can you set a timer?', 'Could you help me with this', 'would you open the canvas', 'hey astra, will you check it', 'Astra can you look into that'])
def test_a_request_stands_the_offer_removal_down(user):
    assert rp.user_asked_for_options(user)
    assert rp.drop_tail_offer("Yes. I can set up a timer.", user) == ("Yes. I can set up a timer.", [])


@pytest.mark.parametrize('user', ['how are you?', 'the cat can you know be loud', 'i wonder if you can', 'what did you do today'])
def test_ordinary_talk_is_not_a_request(user):
    assert not rp.user_asked_for_options(user)


# --- first_held: the trailing run only ---------------------------------------------------------------------------------------------------------------

def test_first_held_is_the_start_of_the_trailing_run_of_offers():
    a, o1, o2 = "Paris is lovely.", "If you'd like, I can tell you more.", "Would you like to explore further?"
    assert rp.first_held([a, o1, o2]) == 1
    assert rp.first_held([a, o1, a, o2]) == 3
    assert rp.first_held([o1, a]) == 2                                   # content after it: no longer trailing, released
    assert rp.first_held([a]) == 1 and rp.first_held([]) == 0
    assert rp.first_held([a, o1, "Or perhaps the weather?"]) == 1        # a chain fragment rides with the offer that opened it
    assert rp.first_held([a, "Or perhaps the weather?"]) == 2            # ... but never opens a run
    assert rp.first_held([o1, o2]) == 0


# --- spoken while it streams == the final text (prefix stability) --------------------------------------------------------------------------------

@pytest.mark.parametrize('raw', [
    f'Before the fence{EM}done.\n```\ncode{EM}here\n```\nAfter the fence{EM}done.',
    f'The tea{EM}still warm{EM}was perfect. He said "a{EM}b" and left.',
    f'Open Monday{EM}Friday, 9am{EM}5pm. It cost 3{EN}5 pounds.',
    f'Well{EM} yes. Done {EN} finally. Next.',
    f'A quote: "it{EM}was{EM}fine". Then silence.',
    f'Paris is lovely{EM}truly. If you\'d like, I can tell you more about it.',
])
def test_what_was_spoken_while_streaming_is_a_prefix_of_the_final_text(raw):
    while_streaming, text, status, spoken = _stream(raw + '\nDONE')
    assert status == 'done'
    joined = ' '.join(while_streaming)
    assert text.startswith(joined), (joined, text)
    assert ' '.join(spoken) == text


def test_dashes_before_a_code_fence_are_rewritten_and_inside_it_are_not():
    text = f'Before{EM}this.\n```\nx {EM} y\n```\nAfter{EM}that.'
    out = rp.plain(text)
    assert out.startswith('Before, this.') and f'x {EM} y' in out and 'After, that.' in out
    assert rp.plain(f'Before{EM}this.\n```\nx {EM} y') == f'Before, this.\n```\nx {EM} y'       # still open: untouched, and stable when it closes


# --- ranges, quotations, spacing ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('text', [f'Open Monday{EM}Friday.', f'9am{EM}5pm daily.', f'Monday {EN} Friday is fine.', f'June {EM} August is fine', f'It cost 3{EN}5 pounds', f'5 - 3 = 2'])
def test_ranges_and_sums_are_left_as_they_are(text):
    assert rp.plain(text) == text


def test_a_word_that_merely_ends_like_a_day_is_not_a_range():
    assert rp.plain(f'the common{EM}Friday thing') == 'the common, Friday thing'
    assert rp.plain(f'It was late{EM}Friday came') == 'It was late, Friday came'


def test_a_non_breaking_space_counts_as_a_space_around_a_dash():
    assert rp.plain(f'Well {EM} yes.') == 'Well, yes.'


def test_an_open_quotation_keeps_its_dashes_until_it_closes():
    assert rp.plain(f'He said "a{EM}b') == f'He said "a{EM}b'
    assert rp.plain(f'He said "a{EM}b" and{EM}left.') == f'He said "a{EM}b" and, left.'


def test_a_reply_that_is_only_a_dash_is_left_as_it_was():
    assert rp.plain(EM) == EM


# --- drop_tail_offer guards --------------------------------------------------------------------------------------------------------------------

def test_a_numbered_list_is_never_left_with_a_bare_marker_or_trimmed():
    text = "Here is the plan:\n1. Wake up.\n2. Let me know if you want more."
    assert rp.drop_tail_offer(text, 'hi') == (text, [])


# --- finish ------------------------------------------------------------------------------------------------------------------------------------------

def test_a_code_composed_first_chunk_keeps_its_dashes_and_the_model_text_does_not():
    lead = f"Good morning{EM}Jasper. I have something to tell you.\nDONE"
    text, _ = reply.finish(Mock(), 'hello', 'Test', lead, composed_first=True)
    assert EM in text
    text2, _ = reply.finish(Mock(), 'hello', 'Test', lead)
    assert EM not in text2 and text2.startswith('Good morning, Jasper.')


def test_a_continuation_that_is_only_an_offer_is_dropped_whole_and_the_turn_ends_done(monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_STATUS_REPAIR', '1')
    model = Mock()
    model.query.return_value = "MORE If you'd like, I can tell you more.\nDONE"
    spoken = []
    text, status = reply.finish(model, 'tell me about Paris', 'Test', 'Paris is lovely.', emit=spoken.append)
    assert text == 'Paris is lovely.' and status == 'done' and spoken == ['Paris is lovely.']


def test_a_continuation_that_restates_the_earlier_reply_before_its_offer_does_not_repeat_it(monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_STATUS_REPAIR', '1')
    model = Mock()
    model.query.return_value = "MORE Paris is lovely. If you'd like, I can tell you more.\nDONE"
    text, status = reply.finish(model, 'tell me about Paris', 'Test', 'Paris is lovely.')
    assert text == 'Paris is lovely.' and status == 'done'


def test_the_first_chunk_of_a_reply_that_is_only_an_offer_keeps_one_sentence():
    text, status = reply.finish(Mock(), 'hello', 'Test', "If you'd like, I can tell you more.\nDONE")
    assert text == "If you'd like, I can tell you more." and status == 'done'


def test_a_tool_path_reply_without_done_is_polished_too():
    text, status = reply.finish(Mock(), 'how was your day', 'Test', "It was quiet. Would you like to explore how I felt about it?")
    assert text == 'It was quiet.' and status == 'complete_without_done'


# --- provenance: the persona anchor hashes what is DELIVERED -----------------------------------------------------------------------------------------

def test_the_persona_anchor_hashes_the_delivered_reply_and_still_recognises_the_historical_one():
    import hashlib
    import persona_context_capture as capture
    content = f"It was a quiet day{EM}mostly. If you'd like, I can tell you more.\nDONE"
    delivered, status = reply.finish(Mock(), 'how was your day', 'Test', content)
    historical, _ = reply.finish(Mock(), 'how was your day', 'Test', content, polish=False)
    assert status == 'done' and delivered == 'It was a quiet day, mostly.' and historical == f"It was a quiet day{EM}mostly. If you'd like, I can tell you more."
    sha = lambda s: hashlib.sha256(s.encode('utf-8')).hexdigest()
    assert capture._output_hashes(content, 'how was your day')[1] == sha(delivered)
    assert capture.visible_shas(content, 'how was your day') == {sha(delivered), sha(historical)}
    assert capture.visible_shas('no done here', 'hi') is None


def test_when_the_person_asked_for_options_the_anchor_keeps_the_offer():
    import hashlib
    import persona_context_capture as capture
    content = "I can set up a canvas. If you'd like, I can also draft a note.\nDONE"
    delivered, _ = reply.finish(Mock(), 'what can you do?', 'Test', content)
    assert delivered == "I can set up a canvas. If you'd like, I can also draft a note."
    assert capture._output_hashes(content, 'what can you do?')[1] == hashlib.sha256(delivered.encode('utf-8')).hexdigest()


# --- quotation scan: strictly left to right, so a prefix and the whole text agree (the replay of every stored generation found two texts where they did not) ------------------------------

def test_a_stray_quote_mark_protects_what_follows_even_when_later_quotation_marks_pair_up():
    text = f'Here is a puzzle:\n*"Three people{EM}A, B and C{EM}wear hats.\nThey said “one” and “two”. Next{EM}done.'
    out = rp.plain(text)
    assert f'people{EM}A' in out and f'C{EM}wear' in out and f'Next{EM}done' in out          # the stray straight quote opens a region nothing in which is touched
    for k in range(len(text) + 1):                                                               # and every prefix agrees with the whole (a dash still pending at its end is left for the next delta)
        assert out.startswith(rp.plain(text[:k]).rstrip(EM + EN + ' \t')), (k, rp.plain(text[:k]))


def test_the_protected_scan_matches_pairs_fences_and_code_and_reports_the_open_one():
    spans, open_from = rp._protected('a "b" c `d` e ```f``` g')
    assert [(s, e) for s, e in spans] == [(2, 5), (8, 11), (14, 21)] and open_from is None
    spans, open_from = rp._protected('a "b" c "d')
    assert spans == [(2, 5)] and open_from == 8
    assert rp._protected('say “hello\nworld”')[1] == 4                                     # a quotation does not run across a line


# --- the defaults (PREDECLARATION_7 part A passed; the offers half did not reach its bar in rounds 5 and 6) --------------------------------------------------------------------------

def test_by_default_the_dashes_are_rewritten_and_the_offers_are_left_in(monkeypatch):
    for name in ('ASTRA_REPLY_POLISH', 'ASTRA_REPLY_PLAIN', 'ASTRA_REPLY_OFFERS'):
        monkeypatch.delenv(name, raising=False)
    assert rp.plain_enabled() and not rp.offers_enabled()
    assert rp.plain(f'It was quiet{EM}mostly.') == 'It was quiet, mostly.'
    text = "It was a quiet day. If you'd like, I can tell you more."
    assert rp.drop_tail_offer(text, 'how was your day') == (text, [])
    final, _ = reply.finish(Mock(), 'how was your day', 'Test', f"It was quiet{EM}mostly. Would you like to explore how I felt about it?\nDONE")
    assert final == "It was quiet, mostly. Would you like to explore how I felt about it?"


def test_each_half_can_be_switched_off_and_the_offers_half_on(monkeypatch):
    monkeypatch.delenv('ASTRA_REPLY_OFFERS')
    monkeypatch.setenv('ASTRA_REPLY_POLISH', '0')
    assert not rp.plain_enabled() and not rp.offers_enabled()
    monkeypatch.setenv('ASTRA_REPLY_POLISH', '1')
    monkeypatch.setenv('ASTRA_REPLY_PLAIN', '0')
    assert not rp.plain_enabled() and not rp.offers_enabled()
    monkeypatch.setenv('ASTRA_REPLY_OFFERS', '1')
    assert rp.offers_enabled()
