"""Regression tests for the SECOND adversarial review of untold.py (2026-09-30): about 6,000 fresh generated cases, a replay of the evaluation-harness flow and a mutation run
(63 mutants of untold, barks, recent_dialogue, turn_journal, memory_agent; the ones no test killed are pinned here). Each table is a class of false claim ("you did not say
which anime it was" when he, or she, had said it) that the first rebuilt version still made. Every case in a SILENT table must give no answer."""
import contextlib
import json
import sqlite3
import time
from unittest.mock import patch

import pytest

import life_record as lr
import recent_dialogue
import threads
import turn_journal
import untold

NOW = time.mktime((2026, 9, 30, 12, 0, 0, 0, 0, -1))
MIN, HOUR, DAY = 60.0, 3600.0, 86400.0
REAL = 'im watching some anime with my son Rory right now'
LINE = ('Earlier today at 11:55 you told me: "im watching some anime with my son Rory right now". '
        'You did not say which anime it was, so I do not have its name from what you told me.')
ASK = 'what was the anime called again?'


def dec(named, unnamed=(), hers=(), ask='anime', now=NOW):
    return untold.decide(ask, sorted(named, key=lambda r: -r[0]), sorted(unnamed, key=lambda r: -r[0]), list(hers), now, {'jasper'})


@pytest.fixture
def stores(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(lr, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    import people
    monkeypatch.setattr(people, 'kind_of', lambda n: {'Codex': 'agent', 'the easel': 'system'}.get(n, 'person'))
    monkeypatch.setattr(people, 'known_names', lambda kinds=None: ['Jasper', 'Chrissy'])
    return tmp_path


def _said(speaker, text, at, reply='Fine.', origin='human turn', completed=True):
    tid = turn_journal.record(speaker, text, 'In progress.', [], origin=origin, completed=False)
    if completed:
        turn_journal.checkpoint(tid, [], reply, completed=True, speech_completion='done')
    with contextlib.closing(sqlite3.connect(turn_journal.PATH)) as db, db:
        row = json.loads(db.execute('SELECT data FROM turns WHERE id=?', (tid,)).fetchone()[0])
        row['at'] = at
        db.execute('UPDATE turns SET data=?, at=? WHERE id=?', (json.dumps(row), at, tid))


# --- which messages are checked -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('between', ['Bleach', 'bleach', 'its one piece', 'yeah naruto lol', 'Bleach!!', 'death note'])
def test_a_bare_title_said_between_two_statements_of_the_mention_is_checked(between):
    named = [(NOW - 3 * HOUR, REAL), (NOW - 3 * HOUR + 60, between), (NOW - 20 * MIN, 'still watching some anime with my son')]
    assert dec(named) is None


def test_her_guess_then_his_yes_then_his_restatement_is_checked():
    named = [(NOW - 3 * HOUR, REAL), (NOW - 3 * HOUR + 60, 'yeah'), (NOW - 20 * MIN, 'still watching some anime with my son')]
    assert dec(named, hers=[(NOW - 3 * HOUR + 5, 'Oh nice! Is it Naruto?')]) is None
    assert dec(named, hers=[(NOW - 3 * HOUR + 5, 'Oh nice! What is on?')]) is not None                  # without a guess of hers it fires


@pytest.mark.parametrize('earlier', ['tonight its bleach', 'rory keeps asking for bleach', 'we are on episode 9 of bleach', 'the kids begged for One Piece', 'rory wants bleach on again',
                                     'bleach season 2 is out', 'going to put one piece on later'])
def test_a_same_day_earlier_line_is_checked_whatever_it_is_about(earlier):
    assert dec([(NOW - 5 * MIN, REAL), (NOW - 2 * HOUR, earlier)]) is None
    assert dec([(NOW - 5 * MIN, REAL), (NOW - 23 * HOUR, earlier)]) is None


@pytest.mark.parametrize('ago', [24 * HOUR + 60, 2 * DAY, 4 * DAY])
@pytest.mark.parametrize('earlier', ['we watched bleach last night', 'started bleach with rory', 'im binging naruto', 'just finished death note'])
def test_a_doing_line_is_checked_over_the_whole_window_not_only_the_last_day(ago, earlier):
    assert dec([(NOW - 5 * MIN, REAL), (NOW - ago, earlier)]) is None


def test_old_chatter_about_other_things_does_not_veto():
    assert dec([(NOW - 5 * MIN, REAL), (NOW - 3 * DAY, 'i love football')]) == LINE
    assert dec([(NOW - 5 * MIN, REAL), (NOW - 3 * DAY, 'my day was busy at work')]) == LINE


def test_a_line_said_in_the_same_instant_is_checked():
    assert dec([(NOW - 300, REAL), (NOW - 300, 'bleach')]) is None
    assert dec([(NOW - 300, REAL)], unnamed=[(NOW - 300, 'bleach')]) is None


def test_a_message_longer_than_a_chat_message_is_refused_not_truncated():
    assert dec([(NOW - 300, REAL), (NOW - 100, 'ok ' * 500 + 'its bleach')]) is None
    assert dec([(NOW - 300, REAL)], unnamed=[(NOW - 100, 'ok ' * 500 + 'its bleach')]) is None
    assert dec([(NOW - 300, REAL)], hers=[(NOW - 290, 'That sounds lovely. ' + 'ok ' * 500 + 'Is it Bleach?')]) is None
    assert dec([(NOW - 300, 'im watching some anime with my son Rory right now ' + 'ok ' * 500 + 'bleach')]) is None


# --- what counts as a title --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('later', ['“Another”', '‘up’', '«her»', '[up]', '#friends', '<up>', '|up|', '~up~', '「ドラゴンボール」', '@up', 'its “up”', 'is it ‘friends’?'])
def test_a_quotation_of_any_style_is_a_title_candidate(later):
    assert dec([(NOW - 300, REAL), (NOW - 100, later)]) is None


@pytest.mark.parametrize('later,kind', [('its 24', 'album'), ('25', 'album'), ('86', 'show'), ('Wednesday', 'show'), ('Mastermind', 'show'), ('Friday', 'show'), ('August', 'album'),
                                        ('Discord', 'show'), ('Twitch', 'show'), ('its Netflix', 'show')])
def test_a_numeral_or_a_title_shaped_name_standing_alone_is_not_ordinary(later, kind):
    mention = 'im listening to an album right now' if kind == 'album' else 'im watching a show right now'
    assert dec([(NOW - 300, mention), (NOW - 100, later)], ask=kind) is None


def test_the_same_words_inside_a_longer_sentence_are_ordinary():
    assert dec([(NOW - 300, 'im watching a show right now'), (NOW - 100, 'we watched it on Wednesday night with the kids')], ask='show') is not None
    assert dec([(NOW - 300, REAL), (NOW - 100, 'we are on episode 24 of the season')]) is not None


@pytest.mark.parametrize('ask_line', ['what was the anime called 🍥', 'what was the anime called again 🔥🔥', '🐉 what was the anime called', '🐉🐉 hey what was the anime called?'])
def test_a_pictogram_on_a_title_question_is_not_ignored(ask_line):
    assert dec([(NOW - 300, REAL), (NOW - 100, ask_line)]) is None


def test_ordinary_word_titles_behind_a_quotation_or_called_are_still_vetoed():
    """Mutants that dropped the quotation and 'called' vetoes survived: every old example also failed the unfamiliar-word veto."""
    for later in ('we watched a show called friends', '"friends"', 'it is called another', "its 'up'", 'its *friends*'):
        assert dec([(NOW - 300, REAL), (NOW - 100, later)]) is None, later
    assert dec([(NOW - 300, 'im watching a show with my son. Friends')], ask='show') is None
    assert dec([(NOW - 300, 'im watching a show with my son, Up')], ask='show') is None               # the capitalised-non-name veto, with an ordinary word


def test_a_name_from_someone_elses_line_is_not_trusted_for_his_title():
    assert dec([(NOW - 300, REAL), (NOW - 100, 'Naruto')], unnamed=[(NOW - 200, 'my son Naruto is coming home')]) is None
    assert dec([(NOW - 300, 'im watching some anime with my son Emma'), (NOW - 100, 'Emma')]) is None               # a bare one-word line is a fragment whatever the word
    assert dec([(NOW - 300, 'My son Rory and I are watching some anime')]) is not None                   # a capitalised "My" is still a kin phrase


# --- her words -----------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('hers', ['That might be bleach.', 'How about naruto next?', 'I bet you picked bleach again.', 'Sounds like frieren.', 'Maybe one piece?', "It's death note, isn't it?",
                                  'Jasper -- are you watching Bleach tonight?'])
def test_her_lowercase_guess_or_her_question_vetoes_when_he_could_have_accepted_it(hers):
    assert dec([(NOW - 300, REAL), (NOW - 250, 'yeah')], hers=[(NOW - 290, hers)]) is None                 # a statement of his after her line could accept it
    assert dec([(NOW - 300, 'yeah im watching some anime with my son right now')], hers=[(NOW - 320, hers)]) is None              # the mention itself may be answering it
    assert dec([(NOW - 300, REAL), (NOW - 250, 'what am I doing right now?')], hers=[(NOW - 290, hers)]) == LINE                  # a question to her accepts nothing


def test_her_ordinary_prose_does_not_veto():
    for hers in ('Anime night with Rory sounds lovely.', 'That sounds lovely, Jasper. What is on your screen?', 'Enjoy your evening!', 'I hope Rory enjoys it.',
                 'Ah, that’s lovely—anime nights with Rory sound like such a treat. What’s he enjoying?'):
        assert dec([(NOW - 300, REAL)], hers=[(NOW - 290, hers)]) == LINE, hers


# --- the quote is his words --------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('his', ['im watching some anime,,, with my son Rory right now', 'im  watching some  anime with my son Rory right now', 'im watching some anime\twith my son Rory right now',
                                 'im watching some anime with my son Rory right now', 'im watching some anime with my son Rory right now!!!!!'])
def test_a_quote_that_is_not_a_substring_of_what_he_typed_is_never_printed(his):
    line = dec([(NOW - 300, his)])
    assert line and ('you told me: "' not in line or line.split('you told me: "', 1)[1].split('". You did not', 1)[0] in his)


# --- who said it and what counts as doing ---------------------------------------------------------------------------------------------------

def test_a_third_person_or_subjectless_non_doing_is_not_a_mention():
    assert dec([(NOW - 300, 'my son is watching some anime')]) is None
    assert dec([(NOW - 300, 'the kids are watching some anime')]) is None
    assert dec([(NOW - 300, 'am i watching some anime with my son?')]) is None
    assert dec([(NOW - 300, 'i love watching anime')]) is None
    assert dec([(NOW - 300, 'we used to watch anime')]) is None


def test_a_subjectless_doing_in_his_register_is_a_mention():
    line = dec([(NOW - 300, 'just started watching an anime with my wife')])
    assert line == 'Earlier today at 11:55 you told me: "just started watching an anime with my wife". You did not say which anime it was, so I do not have its name from what you told me.'
    assert dec([(NOW - 300, 'watching some anime with my son, i think he likes it')]) is not None


def test_no_noun_ask_needs_a_recent_single_kind_mention():
    assert untold.decide(None, [(NOW - 300, REAL)], [], [], NOW, {'jasper'}) == LINE
    assert untold.decide(None, [(NOW - 4 * DAY, REAL)], [], [], NOW, {'jasper'}) is None                 # "it" is not a four-day-old mention
    assert untold.decide(None, [(NOW - 300, 'im watching a show and reading a book')], [], [], NOW, {'jasper'}) is None       # two kinds of thing


# --- the stores ----------------------------------------------------------------------------------------------------------------------------

def test_the_thread_copy_noted_after_a_slow_reply_does_not_hide_her_reply_to_the_mention(stores):
    """run.py (before its fix) noted the thread AFTER the reply, so the newest copy of the mention is later than her reply's row: her reply must still be checked, and the
    late copy of the mention must not count as something he said AFTER her guess."""
    _said('Jasper', REAL, NOW - 300, reply='Ah lovely! Is it Bleach?')
    _said('Jasper', 'yeah', NOW - 250)
    threads.note('Jasper', 'assumed, by sight', REAL, at=NOW - 280)
    assert untold.answer(ASK, 'Jasper', NOW) is None                                   # he said yeah after her guess
    turn_journal.PATH.unlink()
    (stores / threads.FILE).unlink()
    _said('Jasper', REAL, NOW - 300, reply='Ah lovely! Is it Bleach?')
    threads.note('Jasper', 'assumed, by sight', REAL, at=NOW - 280)
    assert untold.answer(ASK, 'Jasper', NOW) == LINE                                   # he said nothing that could accept it: the late copy of the mention is not that


def test_her_replies_and_her_unprompted_lines_veto_through_the_real_stores(stores):
    _said('Jasper', REAL, NOW - 300, reply='Ah lovely! Is it Bleach?')
    _said('Jasper', 'yeah', NOW - 250)
    assert untold.answer(ASK, 'Jasper', NOW) is None
    turn_journal.PATH.unlink()
    _said('Jasper', REAL, NOW - 300, reply='Ah lovely!')
    _said(None, '(spoke first)', NOW - 200, reply='I was thinking about Naruto.', origin='unprompted speech')
    _said('Jasper', 'haha', NOW - 150)
    assert untold.answer(ASK, 'Jasper', NOW) is None
    turn_journal.PATH.unlink()
    _said('Jasper', REAL, NOW - 300, reply='Ah lovely!')
    _said(None, '(spoke first)', NOW - 200, reply='I was thinking about Naruto.', origin='unprompted speech')
    assert untold.answer(ASK, 'Jasper', NOW) == LINE                                    # he has said nothing since that could accept it


def test_more_than_twenty_unprompted_lines_since_means_no_claim(stores):
    _said('Jasper', REAL, NOW - 4 * HOUR)
    _said(None, '(spoke first)', NOW - 4 * HOUR + 10, reply='Is it Bleach you are watching?', origin='unprompted speech')
    for i in range(24):
        _said(None, '(spoke first)', NOW - 3 * HOUR + i, reply=f'A quiet thought {i}.', origin='unprompted speech')
    said = recent_dialogue.speech_about('Jasper', now=NOW)
    assert said['truncated'] is True and len(said['hers']) <= 21
    assert untold.answer(ASK, 'Jasper', NOW) is None


def test_the_truncation_guard_is_what_stops_a_cut_short_window(stores):
    """The cut-off line is OLDER than the mention: without the guard the plain case would fire."""
    _said('Jasper', 'we watched a show called bleach last night', NOW - 3 * HOUR)
    for i in range(10):
        _said('Chrissy', f'hello there my friend {i}', NOW - 2 * HOUR + i)
    _said('Jasper', REAL, NOW - 300)
    real = recent_dialogue.speech_about
    cut = real('Jasper', now=NOW, limit=11)
    assert cut['truncated'] is True
    assert untold.decide('anime', sorted(cut['named'], key=lambda r: -r[0]), cut['unnamed'], cut['hers'], NOW, {'jasper'}) is not None     # the lines it kept are innocent
    with patch.object(recent_dialogue, 'speech_about', lambda speaker, **k: real(speaker, **dict(k, limit=11))):
        assert untold.answer(ASK, 'Jasper', NOW) is None
    assert untold.answer(ASK, 'Jasper', NOW) is None                                                   # read in full, the older line vetoes it


def test_a_mention_older_than_the_window_is_not_used(stores):
    _said('Jasper', REAL, NOW - 9 * DAY)
    assert untold.answer(ASK, 'Jasper', NOW) is None
    assert turn_journal.requests_since(NOW - 5 * DAY) == []
    assert recent_dialogue.speech_about('Jasper', now=NOW)['named'] == []


def test_the_bark_carries_its_own_meaning_into_the_journaled_lead(stores):
    import barks
    _said('Jasper', REAL, NOW - 300)
    got = barks.pick(ASK, 'Jasper', now=NOW, root=str(stores))
    assert 'their own words' in got['meaning'] and 'record' not in got['meaning']
    src = open(__import__('memory_agent').__file__, encoding='utf-8').read()
    assert "'meaning': _bark.get('meaning') or" in src
