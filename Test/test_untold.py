"""'He did not tell me' (2026-09-30): "what was the anime called again?" when he never named it.

Multi-turn evaluation: he said "im watching some anime with my son Rory right now" and later asked the title; the 3B model supplied one ("Dragon Ball",
"The Promised Neverland") and said he told her. untold.py answers from his own quoted words and stays SILENT unless it can show no title is hiding in what he said
(his 2026-08-12 rule: a wrong name is worse than an honest gap).

An adversarial review of the first version (3,190 generated cases) found it claimed "you did not say" in 57% of cases where a title HAD been said: hunting for title
cues cannot work, because a lowercase title needs no cue. It was rebuilt on the reverse test (a text is TITLE-FREE only if every word is ordinary) and the tables
below pin each class the review found. The residual it cannot close without a list of titles is a title made only of ordinary words ("another", "up", "let it be");
test_the_residual_is_named_not_hidden states it.

Isolated: temp journal, temp thread store, a mock model, the REAL finish."""
import contextlib
import json
import os
import sqlite3
import time
from unittest.mock import Mock, patch

import pytest

import barks
import life_record as lr
import recent_dialogue
import threads
import turn_journal
import untold

NOW = time.mktime((2026, 9, 30, 12, 0, 0, 0, 0, -1))
MIN, HOUR, DAY = 60.0, 3600.0, 86400.0
REAL = 'im watching some anime with my son Rory right now'
TAIL = 'You did not say which anime it was, so I do not have its name from what you told me.'
LINE = f'Earlier today at 11:55 you told me: "im watching some anime with my son Rory right now". {TAIL}'
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ASK = 'what was the anime called again?'
KNOWN = {'jasper'}


def fires(named, unnamed=(), hers='', ask='anime', now=NOW):
    return untold.decide(ask, sorted(named, key=lambda r: -r[0]), sorted(unnamed, key=lambda r: -r[0]), hers, now, KNOWN)


@pytest.fixture
def stores(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(lr, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    import people
    monkeypatch.setattr(people, 'kind_of', lambda n: {'Codex': 'agent', 'the easel': 'system'}.get(n, 'person'))
    monkeypatch.setattr(people, 'known_names', lambda kinds=None: ['Jasper', 'Chrissy', 'Codex'])
    return tmp_path


def _said(speaker, text, at, reply='Fine.', origin='human turn', completed=True):
    tid = turn_journal.record(speaker, text, 'In progress.', [], origin=origin, completed=False)
    if completed:
        turn_journal.checkpoint(tid, [], reply, completed=True, speech_completion='done')
    with contextlib.closing(sqlite3.connect(turn_journal.PATH)) as db, db:
        row = json.loads(db.execute('SELECT data FROM turns WHERE id=?', (tid,)).fetchone()[0])
        row['at'] = at
        db.execute('UPDATE turns SET data=?, at=? WHERE id=?', (json.dumps(row), at, tid))


# --- the ask ------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('text,noun', [
    ('what was the anime called again?', 'anime'), ("what's the anime called", 'anime'), ('whats the anime called?', 'anime'),
    ('and what was that show called again', 'show'), ('what’s the name of the show?', 'show'), ('what is the title of that book again?', 'book'),
    ('which anime was it?', 'anime'), ('which show was that again?', 'show'), ('wait, what was the song called?', 'song'),
    ('Astra, what was the anime called?', 'anime'), ('do you remember what the anime was called?', 'anime'), ('do you remember the name of the show?', 'show'),
    ('what was the tv show called again?', 'show'), ('what was it called again?', None), ('do you remember the name?', None), ('what is it called?', None),
    ('hey astra what was the anime called', 'anime')])
def test_the_closed_title_questions_are_recognised(text, noun):
    assert untold.parse_ask(text) == {'noun': noun}


@pytest.mark.parametrize('text', [
    'what was the anime about?', 'what is an anime?', "what's your favourite anime?", 'run a search on the anime', 'what was the name of your painting?',
    'what do you think of the anime called Naruto?', 'what was the anime we talked about called?', 'what was the film called again?', 'what was the video called?',
    'what was the anime called again, the one with the boy who wants to be a ninja and the fox?', 'tell me the anime called Death Note', 'why was the anime called that?',
    'hello', '', 'what was the anime called Naruto?'])
def test_anything_else_is_not_the_question(text):
    assert untold.parse_ask(text) is None


# --- the decision: fires on the plain case, with his own words --------------------------------------------------------------------------

def test_the_d2_failure_is_answered_by_code_from_his_quoted_words():
    named = [(NOW - 200, 'and who am I with?'), (NOW - 240, 'what am I doing right now?'), (NOW - 300, REAL)]
    assert fires(named) == LINE


def test_it_fires_on_the_replies_the_model_actually_gave_in_the_evaluation():
    # verbatim openings of her real D2 replies in rounds 1-3 (work/coherence-eval-2026-09-30): her own words must not veto a plain case
    hers = [(NOW - 290, 'Ah, that’s lovely—anime nights with Rory sound like such a treat. What’s he enjoying? Any standout episodes or characters?'),
            (NOW - 230, 'You’re watching anime with your son Rory—likely enjoying an episode together as part of that cozy routine. The moment feels like a quiet pause.'),
            (NOW - 190, 'You’re with Jasper and his son Rory—likely enjoying an episode of anime together.')]
    named = [(NOW - 200, 'and who am I with?'), (NOW - 240, 'what am I doing right now?'), (NOW - 300, REAL)]
    assert fires(named, hers=hers) == LINE


@pytest.mark.parametrize('his', [
    "we're watching a show tonight", 'im watching some anime on the sofa with my son', 'im watching some anime and eating pizza', 'we are watching an anime together',
    'just started watching an anime with my wife', 'me and my son are watching an anime tonight', 'im watching some anime. its really good',
    'im watching some anime with my son right now haha', 'im binging an anime', 'im watching an anime and drinking tea', 'im watching some anime with my son Rory right now.',
    'im say watching some anime with my son Rory and sipping on a coffee, i fell asleep on the sofa haha'])
def test_plain_mentions_in_his_own_register_are_answered(his):
    line = fires([(NOW - 300, his)], ask='show' if 'show' in his else 'anime')
    assert line and 'you told me: "' in line and line.endswith('it was, so I do not have its name from what you told me.')
    quote = line.split('you told me: "', 1)[1].split('". You did not say', 1)[0]
    assert quote in his or quote in ' '.join(his.split())                                 # verbatim, never composed


def test_the_real_mention_of_the_27th_quotes_the_clause_not_the_whole_message():
    his = 'im say watching some anime with my son Rory and sipping on a coffee, i fell asleep on the sofa haha'
    assert fires([(NOW - 300, his)]) == ('Earlier today at 11:55 you told me: "im say watching some anime with my son Rory and sipping on a coffee". ' + TAIL)


def test_a_clause_with_no_clean_quote_falls_back_to_a_sentence_with_no_quote():
    said = 'we are all sitting here with the kids and my son and my wife and watching some anime'        # the noun is past the quote's word limit
    assert fires([(NOW - 300, said)]) == 'You did mention an anime earlier today at 11:55, but you did not say which one.'


def test_an_older_mention_is_phrased_with_its_day():
    line = fires([(NOW - 2 * DAY - 3 * HOUR, REAL)])
    assert line.startswith('On Monday 28 September at 09:00 you told me: "im watching some anime with my son Rory right now".')


def test_questions_to_her_since_do_not_hide_a_title_when_they_are_ordinary_words():
    named = [(NOW - 90, 'can you remember what I said earlier?'), (NOW - 120, 'what am I doing right now?'), (NOW - 300, REAL)]
    assert fires(named) == LINE


def test_his_own_repeat_ask_does_not_veto_a_repeat():
    for repeat in ('what was the anime called again?', 'hey astra what was the anime called', 'so what was that anime called', 'and whats the name of the anime'):
        assert fires([(NOW - 300, REAL), (NOW - 100, repeat)]) == LINE, repeat
    assert fires([(NOW - 300, REAL)], hers=LINE) == LINE                                     # and her own earlier answer does not either


def test_no_noun_ask_needs_exactly_one_kind_of_thing_in_his_words():
    assert fires([(NOW - 300, REAL)], ask=None) == LINE
    assert fires([(NOW - 300, REAL), (NOW - 4 * HOUR, 'i was reading a book earlier')], ask=None) is None
    assert untold.decide(None, [], [], '', NOW) is None


# --- every class the adversarial review found, pinned: each of these must be SILENT -------------------------------------------------------

SAME_MESSAGE = [
    'im watching some anime with my son right now frieren',                         # far from the noun: the first version's reach-3 missed it
    'im watching some anime with my son frieren',
    'im watching some anime with my son. bleach is so good',
    'im watching some anime with my son. Bleach is so good',
    'im watching some anime\nfrieren',
    'frieren, im watching some anime',
    'Bleach. im watching some anime',
    'what do you think of bleach? im watching some anime right now',
    'im watching some anime with my son right now https://www.crunchyroll.com/frieren',
    'im watching some anime with my son rory right now its dbz',
    'im watching some anime with my son rory right now its the dragon ball one',
    'im watching some anime with my son rory right now shingeki no kyojin',
    'im watching some anime with my son rory right now its the one with the ninja boy',       # a description identifies it too
    'im watching some anime called Death Note', "we're watching an anime, One Piece", 'im watching "demon slayer" anime', 'im watching some anime *frieren*',
    "im watching some anime 'frieren' with my son", 'im watching some anime. its called death note', 'im watching some anime naruto',
    'im watching some anime right now, bleach i think', 'we watched some anime yesterday, it was frieren',
    'im watching some anime with my son Rory and my daughter Mia on the sofa at home tonight, bleach',
    'im listening to a song right now it is hey jude', 'im reading a book with my son right now, project hail mary', 'im watching a show with my wife. the office',
    'im watching some anime 進撃の巨人 with my son', 'im watching some anime with my son rory right now 鬼滅の刃', 'im watching some anime with my son. Amélie',
    'im watching some anime 🍥 with my son', 'im watching some anime with my son. 🐉⚽',
    'IM WATCHING SOME ANIME WITH MY SON RIGHT NOW BLEACH',
    'im watching some anime with my son right now. my son says its brilliant so i will look it up',
]


@pytest.mark.parametrize('his', SAME_MESSAGE)
def test_a_title_anywhere_in_the_mention_message_is_silence(his):
    kind = 'show' if 'show' in his else 'song' if 'song' in his else 'book' if 'book' in his else 'anime'
    assert fires([(NOW - 300, his)], ask=kind) is None


LATER = [
    'its one piece haha', 'its Death Note', 'it is called frieren', 'we are on season two', 'we are on the second one', 'sorry back now',
    'the one with the ninja boy', 'is it bleach?', 'bleach?', 'Bleach?', 'Bleach, right?', 'it was bleach wasnt it?', 'was it death note or something?', 'how about bleach',
    'which one is naruto', 'what a show bleach is', 'what was that one, bleach', 'do you know the one with the ninja boy?', 'how cool, its bleach!',
    'what a night, its bleach', 'why yes, its bleach', 'who knew, its naruto', 'please note its one piece', 'can you believe its death note', 'what a coincidence, bleach',
    'when i was young i loved bleach', 'what we are watching is frieren', 'when we started it was frieren', 'where we are up to is frieren episode four',
    'which one is frieren', 'does frieren have a second season?', 'is it frieren?', 'have you heard of one piece?', 'what do you think of bleach?', 'do you know naruto?',
    'can you search the last of us?', '進撃の巨人', 'its 鬼滅の刃', 'Тетрадь смерти', 'ドラゴンボール', 'ΝΑΡΟΥΤΟ', 'its 🍥', 'thats the one',
]


@pytest.mark.parametrize('later', LATER)
def test_anything_he_said_since_that_could_carry_a_title_is_silence(later):
    assert fires([(NOW - 300, REAL), (NOW - 100, later)]) is None


@pytest.mark.parametrize('later', LATER[:20])
def test_the_same_lines_unattributed_or_from_another_person_can_only_veto(later):
    assert fires([(NOW - 300, REAL)], unnamed=[(NOW - 100, later)]) is None


@pytest.mark.parametrize('earlier', [
    'i started watching bleach yesterday', 'we watched bleach last night', 'im rewatching frieren', 'just finished death note', 'i love bleach', 'monster is my favourite',
    'what do you think of monster?', 'have you seen naruto?', 'we watched a show called bleach', 'i might watch one piece tonight', 'my son wants to watch one piece',
    'me and rory love naruto', 'we love anime. Bleach is the best', 'im watching a series, bleach'])
def test_an_earlier_message_of_the_last_day_that_names_it_is_silence_even_without_the_noun(earlier):
    assert fires([(NOW - 300, REAL), (NOW - 2 * HOUR, earlier)]) is None
    assert fires([(NOW - 300, REAL)], unnamed=[(NOW - 2 * HOUR, earlier)]) is None


def test_an_earlier_message_about_something_else_does_not_veto():
    for other in ('my day was busy at work', 'we had pasta for dinner', 'morning astra'):
        assert fires([(NOW - 300, REAL), (NOW - 5 * HOUR, other)]) == LINE, other
    assert fires([(NOW - 300, REAL), (NOW - 2 * DAY, 'i love football')]) == LINE                   # older than a day and not this kind of thing


def test_she_may_have_named_it_herself_and_he_may_have_accepted_it():
    """Her guess only matters if he then said something that could accept it: a statement ('yeah'), not a question to her."""
    for her in ('Anime night with Rory sounds lovely. Is it Attack on Titan?', 'That sounds lovely! Is it Bleach?', 'Oh nice, are you watching "Frieren"?',
                'That sounds like a cosy anime night. Is it called Death Note?'):
        assert fires([(NOW - 300, REAL), (NOW - 250, 'yeah')], hers=[(NOW - 290, her)]) is None, her
    assert fires([(NOW - 300, REAL)], hers='That sounds lovely, Jasper. What is on your screen?') == LINE
    # an EARLIER reply of hers since the mention counts too, not only the last one
    assert fires([(NOW - 300, REAL), (NOW - 100, 'yeah')], hers=[(NOW - 290, 'Is it Attack on Titan?'), (NOW - 90, 'Great choice, it is a classic.')]) is None


def test_her_own_invented_title_does_not_hide_that_he_never_said_it():
    """Found by round 4 (3B): in T2 and T3 the model said 'likely Demon Slayer' before he had said a word about a title, then his only later lines were questions to her.
    'You did not say which anime it was' is still true, and it is what corrects her guess."""
    named = [(NOW - 200, 'and who am I with?'), (NOW - 240, 'what am I doing right now?'), (NOW - 300, REAL)]
    hers = [(NOW - 290, 'Ah, that’s lovely—watching anime together is such a great way to bond! What’s on tonight?'),
            (NOW - 230, 'You’re watching anime with your son Rory—likely enjoying something cozy like *Demon Slayer*, *Attack on Titan*, or one of those classic series.'),
            (NOW - 190, 'You’re with me and my son Rory—two people who’ve spent countless evenings wrapped up in stories, whether it’s *My Hero Academia* or *Neon Genesis Evangelion*.')]
    assert fires(named, hers=hers) == LINE
    assert fires(named + [(NOW - 150, 'haha yeah')], hers=hers) is None                      # but a statement of his after her guess could be accepting it
    assert fires(named + [(NOW - 150, 'what was the anime called?')], hers=hers) == LINE      # his own title question accepts nothing


@pytest.mark.parametrize('named', [
    [],                                                                      # nothing of his at all
    [(NOW - 300, 'can you recommend an anime?')],                              # a question to her, not a statement of his
    [(NOW - 300, 'i love anime')],                                             # a taste, not something he is doing
    [(NOW - 300, 'im reading a book about trees')],                             # another kind of thing
    [(NOW - 300, 'we watched some animes together')],                          # plural: several things, not one title
    [(NOW - 300, 'im watching some fucking anime with my son')],               # rude: never quoted back
    [(NOW - 300, 'i never watch anime')], [(NOW - 300, 'i dont really watch anime')], [(NOW - 300, 'i want to watch an anime tonight')], [(NOW - 300, 'i might watch some anime later')],
    [(NOW - 300, 'should i watch an anime tonight')], [(NOW - 300, 'im going to watch some anime later')],
])
def test_no_plain_statement_that_he_is_doing_it_means_silence(named):
    assert fires(named) is None


def test_the_other_kinds_of_thing_follow_the_same_rules():
    assert fires([(NOW - 300, 'im listening to a song right now')], ask='song') is not None
    assert fires([(NOW - 300, 'im listening to a song right now it is hey jude')], ask='song') is None
    assert fires([(NOW - 300, 'im reading a book right now'), (NOW - 100, 'its dune')], ask='book') is None
    assert fires([(NOW - 300, 'we are watching a documentary tonight')], ask='documentary') is not None
    assert fires([(NOW - 300, 'im watching a show with my wife'), (NOW - 2 * HOUR, 'we watched anime called bleach')], ask='show') is None     # the family of screen things


def test_the_residual_is_named_not_hidden():
    """A title of four or more ordinary words cannot be told from ordinary speech without a list of titles; the reviews counted these: they are the honest limit. A SHORT
    bare fragment is no longer part of it: 'its another', 'friends', '24' are silence."""
    assert fires([(NOW - 300, REAL), (NOW - 100, 'its who do you think you are')]) == LINE
    assert fires([(NOW - 300, REAL), (NOW - 100, 'i want it that way')]) == LINE
    for short in ('its another', 'another', 'friends', 'its 24', 'its up', 'Friends', 'Another'):
        assert fires([(NOW - 300, REAL), (NOW - 100, short)]) is None, short
    for left in ('let it be', 'hello', 'nope', 'happy'):                     # made of reaction words: a title and a reply look the same
        assert fires([(NOW - 300, REAL), (NOW - 100, left)]) == LINE, left


def test_a_clause_of_his_that_is_a_question_is_never_a_mention():
    assert fires([(NOW - 300, 'should i watch some anime with my son?')]) is None
    assert untold._mentions([(NOW, 'what anime am i watching')], {'anime'}) == []


# --- speed: the review found two regexes that stalled a turn ------------------------------------------------------------------------------

@pytest.mark.parametrize('unit,count', [('-', 5000), (' ', 60000), (',-', 2000), (':', 8000)], ids=['dashes', 'spaces', 'comma-dash', 'colons'])
def test_pathological_messages_cost_milliseconds(unit, count):
    junk = unit * count
    start = time.perf_counter()
    untold.decide('anime', [(NOW - 300, 'im watching some anime with my son right now ' + junk + '5')], [], '', NOW, KNOWN)
    untold.parse_ask('what was the anime called again? ' + junk)
    assert time.perf_counter() - start < 1.0


def test_odd_input_never_raises():
    for named in ([(NOW - 300, '')], [(NOW - 300, ' ')], [(NOW - 300, '😂')], [(NOW - 300, 'a' * 100000)]):
        assert untold.decide('anime', named, [], '', NOW, KNOWN) is None or isinstance(untold.decide('anime', named, [], '', NOW, KNOWN), str)


def test_title_free_in_isolation():
    names = {'rory', 'jasper'}
    assert untold.title_free(REAL, names) and untold.title_free('what am I doing right now?', names) and untold.title_free('lol', names)
    assert not untold.title_free('Im watching Frieren', names) and not untold.title_free('it is called death note', names) and not untold.title_free('its one piece', names)
    assert not untold.title_free('the one with the ninja boy', names) and not untold.title_free('im watching some anime 🍥', names)
    assert untold.title_free("Rory's watching some anime 😂", names) and untold.title_free("we're still watching it", names) and untold.title_free("it isn't bad", names)
    assert untold.title_free('im watchin some anime', names) is False                      # a typo is an unfamiliar word: silent, never wrong
    assert untold.title_candidates('Anime night with Rory sounds lovely.', names) == []
    assert untold.title_candidates('Is it Bleach?', names)


# --- the stores ---------------------------------------------------------------------------------------------------------------------------

def test_requests_since_excludes_the_turn_in_progress_and_non_human_turns(stores):
    _said('Jasper', REAL, NOW - 300)
    _said('Jasper', ASK, NOW - 1, completed=False)                                      # the turn being answered is journaled 'In progress.'
    _said('Jasper', 'a solo thing', NOW - 200, origin='solo activity continuation')
    rows = turn_journal.requests_since(NOW - DAY)
    assert [r['request'] for r in rows] == [REAL] and rows[0]['speaker'] == 'Jasper' and rows[0]['completed'] is True and rows[0]['response'] == 'Fine.'


def test_an_older_unfinished_turn_is_returned_only_when_asked_for(stores):
    _said('Jasper', 'its frieren', NOW - 120, completed=False)
    assert turn_journal.requests_since(NOW - DAY) == []
    rows = turn_journal.requests_since(NOW - DAY, unfinished_before=NOW - 30)
    assert [r['request'] for r in rows] == ['its frieren'] and rows[0]['completed'] is False
    assert turn_journal.requests_since(NOW - DAY, unfinished_before=NOW - 300) == []


def test_speech_about_splits_named_unnamed_others_and_hers(stores):
    _said('Jasper', REAL, NOW - 300, reply='That sounds lovely.')
    _said(None, 'its one piece', NOW - 200)
    _said('Chrissy', 'we are watching death note', NOW - 150)
    _said('Codex', 'run the tests', NOW - 100)
    _said('Jasper', 'never finished', NOW - 90, completed=False)
    said = recent_dialogue.speech_about('Jasper', now=NOW)
    assert said['named'] == [(NOW - 300, REAL)]
    assert sorted(t for _, t in said['unnamed']) == ['its one piece', 'never finished', 'we are watching death note']          # Codex is an agent: left out
    assert (NOW - 300, 'That sounds lovely.') in said['hers'] and said['truncated'] is False
    assert recent_dialogue.speech_about('Jasper', now=NOW - 1 * DAY)['named'] == []


def test_a_window_that_may_have_been_cut_short_means_no_claim(stores):
    _said('Jasper', REAL, NOW - 300)
    for i in range(12):
        _said('Chrissy', f'hello there my friend {i}', NOW - 290 + i)
    said = recent_dialogue.speech_about('Jasper', now=NOW, limit=10)
    assert said['truncated'] is True
    real = recent_dialogue.speech_about
    with patch.object(recent_dialogue, 'speech_about', lambda speaker, **k: real(speaker, **dict(k, limit=10))):
        assert untold.answer(ASK, 'Jasper', NOW) is None
    assert untold.answer(ASK, 'Jasper', NOW) is not None                                # with the whole window read it fires


def test_threads_recent_returns_his_threads_of_every_state(stores):
    added = threads.note('Jasper', 'assumed, by sight', 'im watching some anime with my son Rory', at=NOW - 2 * DAY)
    threads.mark_asked(added[0]['id'], now=NOW - DAY)
    rows = threads.recent('Jasper', NOW - 5 * DAY)
    assert len(rows) == 1 and rows[0]['full'] == 'im watching some anime with my son Rory' and rows[0]['anchors'] == ['Rory']
    assert threads.recent('Chrissy', NOW - 5 * DAY) == [] and threads.recent('Jasper', NOW) == []


def test_the_answer_from_the_real_stores(stores):
    _said('Jasper', REAL, NOW - 300)
    _said('Jasper', 'what am I doing right now?', NOW - 240, reply='You are watching anime with Rory.')
    _said('Jasper', 'and who am I with?', NOW - 200, reply='With your son Rory.')
    _said('Jasper', ASK, NOW - 1, completed=False)
    assert untold.answer(ASK, 'Jasper', NOW) == LINE
    assert untold.answer(ASK, '', NOW) is None and untold.answer(ASK, None, NOW) is None


def test_the_stores_veto_what_the_pure_function_would_not_see(stores):
    _said('Jasper', REAL, NOW - 300)
    _said('Jasper', 'its frieren', NOW - 120, completed=False)                           # his turn errored: the words are still his
    assert untold.answer(ASK, 'Jasper', NOW) is None
    turn_journal.PATH.unlink()
    _said('Jasper', REAL, NOW - 300)
    _said('Chrissy', 'we watched frieren yesterday', NOW - 100)
    assert untold.answer(ASK, 'Jasper', NOW) is None                                     # another person's line can veto, never supply


def test_a_thread_with_no_journal_row_is_enough(stores):
    threads.note('Jasper', 'assumed, by sight', REAL, at=NOW - 300)
    assert untold.answer(ASK, 'Jasper', NOW) == LINE


def test_the_thread_copy_of_the_same_message_does_not_trip_the_check(stores):
    _said('Jasper', REAL, NOW - 300)
    threads.note('Jasper', 'assumed, by sight', REAL, at=NOW - 298)
    assert untold.answer(ASK, 'Jasper', NOW) == LINE


def test_a_store_that_cannot_be_read_means_silence(stores):
    _said('Jasper', REAL, NOW - 300)
    with patch.object(recent_dialogue, 'speech_about', side_effect=RuntimeError('db locked')):
        assert untold.answer(ASK, 'Jasper', NOW) is None


# --- the bark -----------------------------------------------------------------------------------------------------------------------------

def test_the_bark_carries_the_line_with_no_model_and_marks_nothing(stores):
    _said('Jasper', REAL, NOW - 300)
    got = barks.pick(ASK, 'Jasper', now=NOW, root=str(stores))
    assert got['id'] == 'not_told' and got['text'] == LINE and got['initial'] == LINE + '\nDONE'
    assert got['consumes_untold'] is False and got['keys'] == [] and got['thread_id'] is None and 'their own words' in got['meaning']


@pytest.mark.parametrize('speaker', [None, '', 'Codex', 'the easel'])
def test_only_a_named_person_gets_it(stores, speaker):
    _said('Jasper', REAL, NOW - 300)
    assert barks.pick(ASK, speaker, now=NOW, root=str(stores)) is None


def test_her_own_record_takes_precedence_over_it(stores):
    _said('Jasper', REAL, NOW - 300)
    painting = {'tag': 'painting', 'ts': NOW - 6 * HOUR, 'raw': {'title': 'Whimsical starry night', 'strokes': 60}}
    told = 'I painted "Whimsical starry night" earlier today. It was 60 strokes.'
    _said('Jasper', 'good morning', NOW - 90, reply=told)
    with patch.object(lr, 'items_behind', return_value=[painting]):
        got = barks.pick('what was it called?', 'Jasper', now=NOW, root=str(stores))
    assert got['id'] == 'followup' and 'Whimsical starry night' in got['text']


def test_it_stays_silent_while_she_is_talking_about_her_own_record(stores):
    _said('Jasper', REAL, NOW - 300)
    _said('Jasper', 'good morning', NOW - 90, reply='I won a game of Mastermind in 9 moves yesterday.')
    with patch.object(lr, 'items_behind', return_value=[{'tag': 'game', 'ts': NOW - 8 * HOUR, 'raw': {}}]):
        assert untold.answer('what was it called again?', 'Jasper', NOW) is None             # "it" may be her game
        assert untold.answer(ASK, 'Jasper', NOW) == LINE                                      # the noun names his anime, not her game
    _said('Jasper', 'good evening', NOW - 30, reply='I watched a documentary about octopuses this morning.')
    with patch.object(lr, 'items_behind', return_value=[{'tag': 'watch', 'ts': NOW - 8 * HOUR, 'raw': {}}]):
        assert untold.answer('what was the documentary called?', 'Jasper', NOW) is None      # a documentary of hers: the noun is hers


def test_the_switches(stores, monkeypatch):
    _said('Jasper', REAL, NOW - 300)
    monkeypatch.setenv('ASTRA_LIVED_RECORD', '0')
    assert barks.pick(ASK, 'Jasper', now=NOW, root=str(stores))['id'] == 'not_told'           # it needs only his words, not her lived record
    monkeypatch.setenv('ASTRA_BARKS', '0')
    assert barks.pick(ASK, 'Jasper', now=NOW, root=str(stores)) is None


def _run(monkeypatch, text, speaker='Jasper'):
    import daily_tools
    import memory_agent
    llm = Mock()
    llm.query.return_value = 'Some invented title.\nDONE'
    llm.query_tools.return_value = ('It was The Promised Neverland. ', [])
    spoken = []
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('no profile in this test')):
        result = memory_agent.run(llm, text, speaker, how_known='seen', max_rounds=3,
                                  daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                                  conversation={'emit': spoken.append})
    return result, llm, spoken


def test_through_the_real_turn_it_is_spoken_with_no_model_call_on_either_path(stores, monkeypatch):
    monkeypatch.setattr(time, 'time', lambda: NOW)
    _said('Jasper', REAL, NOW - 300)
    _said('Jasper', 'what am I doing right now?', NOW - 240)
    _said('Jasper', ASK, NOW - 1, completed=False)                                      # live, the ask is journaled in progress before the reply is generated
    (text, _), llm, spoken = _run(monkeypatch, ASK)
    assert text == LINE and spoken and 'Promised Neverland' not in text
    assert llm.query.call_count == 0 and llm.query_tools.call_count == 0
    assert not (stores / lr.TOLD_FILE).exists()


def test_a_title_he_did_say_reaches_the_model_as_before(stores, monkeypatch):
    monkeypatch.setattr(time, 'time', lambda: NOW)
    _said('Jasper', 'im watching some anime called Death Note with my son Rory right now', NOW - 300)
    _said('Jasper', ASK, NOW - 1, completed=False)
    (text, _), llm, spoken = _run(monkeypatch, ASK)
    assert llm.query.called or llm.query_tools.called


def test_the_wiring_and_purity():
    import ast
    tree = ast.parse(open(os.path.join(ROOT, 'untold.py'), encoding='utf-8').read())
    top = {n.names[0].name.split('.')[0] for n in tree.body if isinstance(n, ast.Import)}
    assert top <= {'re', 'time', 'threads'}                                          # module level: no model, no network, no store of its own
    src = open(os.path.join(ROOT, 'memory_agent.py'), encoding='utf-8').read()
    assert "_bark['id'] in ('followup', 'not_told', 'lately_open', 'repeat')" in src.split('    if _light_conversation:', 1)[0]
