"""What he told her that is still open is kept in his own words and asked back once (2026-09-30).

Of eight personal things he told her she mentioned none on a later calendar day. threads.py keeps first-person clauses of his (verbatim, from an
IDENTIFIED speaker only), and barks composes 'On Sunday 27 September at 08:14 you told me: "...". How is Rory?' at his next greeting. Isolated:
a temp store; nothing here reads her live files."""
import json
import os
import time

import pytest

import barks
import life_record as lr
import threads as th
import turn_journal

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
T0 = time.mktime((2026, 9, 27, 8, 14, 0, 0, 0, -1))           # Sunday 27 Sep 08:14, when he wrote the message
NOW = T0 + 2 * 86400 + 120                                       # Tuesday 29 Sep 08:16, when he greets her
REAL = ("its been pretty quite, im say watching some anime with my son Rory and sipping on a coffee, i fell asleep on the sofa haha, "
        "so my sleep was less then ideal . How is your shoulder and elbow? i hope they aren't sore")


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(th, '_ROOT', str(tmp_path))
    monkeypatch.setattr(lr, '_ROOT', str(tmp_path))
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    import people
    monkeypatch.setattr(people, 'kind_of', lambda n: {'Codex': 'agent', 'the easel': 'system'}.get(n, 'person'))
    return tmp_path


# --- the extractor ---------------------------------------------------------------------------------------------------

def test_his_real_message_gives_the_one_thread_and_it_is_verbatim():
    got = th.extract(REAL)
    assert [(g['kind'], g['quote'], g['anchors']) for g in got] == [('doing', 'im say watching some anime with my son Rory and sipping on a coffee', ['Rory'])]
    assert all(g['quote'] in REAL for g in got)


@pytest.mark.parametrize('text,kind,quote', [
    ("i'm going to the dentist tomorrow, wish me luck", 'plan', "i'm going to the dentist tomorrow"),
    ('im off to shoe a horse later today', 'plan', 'im off to shoe a horse later today'),
    ('im just watching some anime with my son Rory', 'doing', 'im just watching some anime with my son Rory')])
def test_doing_and_plan_are_kept_as_the_phrase_itself(text, kind, quote):
    got = th.extract(text)
    assert len(got) == 1 and got[0]['kind'] == kind and got[0]['quote'] == quote and quote in text


@pytest.mark.parametrize('text', [
    "i'm so tired today", 'i had to shoe a shire horse, so im very smelly and tired now haha',     # a state, not a thread
    'my wife is named Chrissy', 'i really like sushi', 'i love bonsai trees.', 'bonsai is the hobby i enjoy the most',          # a fact or a taste: nothing is open
    'can you tell me what im watching?', 'what are you doing tonight?', 'hello Astra', '',                                        # a question to her
    'fuck im watching shit tonight',                                                                                               # never quote profanity back
    "if im going to be weird about it the id say you need to feel the texture of it",                                             # 'going' is not a doing verb
    'Use the game tool now. Inspect the board and continue.'])                                                                    # an instruction
def test_what_is_not_an_open_thread_is_not_kept(text):
    assert th.extract(text) == []


def test_a_long_clause_is_cut_at_fourteen_words_with_no_dangling_conjunction():
    got = th.extract('im watching the whole first series of that show with my son Rory and his friends from school and then some more of it after')
    q = got[0]['quote']
    assert len(q.split()) <= th.QUOTE_WORDS and not q.lower().endswith((' and', ' but', ' so'))


# --- who it is kept for ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize('speaker,how', [(None, 'could not tell'), ('', 'unknown'), ('Jasper', 'could not tell'), ('Jasper', 'unknown'),
                                          ('Jasper', 'asked to stop'), ('Codex', 'said so'), ('the easel', 'said so')])
def test_only_an_identified_person_has_threads_kept(store, speaker, how):
    assert th.note(speaker, how, REAL, at=T0) == [] and th._rows() == []


def test_an_identified_message_is_kept_once_however_often_it_is_sent(store):
    for i in range(3):                                            # the 09-27 message was sent three times
        th.note('Jasper', 'assumed, by sight', REAL, at=T0 + i * 120)
    rows = th._rows()
    assert len(rows) == 1 and rows[0]['who'] == 'Jasper' and rows[0]['state'] == 'open' and rows[0]['anchors'] == ['Rory']


def test_a_second_mention_of_the_same_person_is_the_same_thread(store):
    th.note('Jasper', 'assumed, by sight', REAL, at=T0)
    th.note('Jasper', 'assumed, by sight', 'thats the one,  thats what me and rory are watching right now', at=T0 + 3 * 3600)
    assert len(th._rows()) == 1


def test_he_bringing_it_up_himself_closes_it_only_on_a_later_calendar_day(store):
    th.note('Jasper', 'assumed, by sight', REAL, at=T0)
    th.note('Jasper', 'assumed, by sight', 'rory loved it', at=T0 + 3 * 3600)               # the same day: still open (this is the case a naive rule kills)
    assert list(th._state().values())[0]['state'] == 'open'
    th.note('Jasper', 'assumed, by sight', 'rory finished the series', at=T0 + 86400 + 3600)   # a later day
    assert list(th._state().values())[0]['state'] == 'closed'


# --- what is asked back ----------------------------------------------------------------------------------------------

def test_the_thread_is_asked_back_at_a_return_not_straight_after(store):
    th.note('Jasper', 'assumed, by sight', REAL, at=T0)
    assert th.pick('Jasper', now=T0 + 3600, root=None) is None                                # one hour: too soon
    assert th.pick('Jasper', now=NOW)['quote'].startswith('im say watching some anime')
    assert th.pick('Jasper', now=T0 + 130 * 3600) is None                                     # five and a half days: stale
    assert th.pick('Chrissy', now=NOW) is None and th.pick(None, now=NOW) is None


def test_asked_once_and_nobody_it_names_is_asked_after_again_for_a_week(store):
    th.note('Jasper', 'assumed, by sight', REAL, at=T0)
    t = th.pick('Jasper', now=NOW)
    th.mark_asked(t['id'], now=NOW)
    assert th.pick('Jasper', now=NOW + 3600) is None
    th.note('Jasper', 'assumed, by sight', 'were watching another show tonight with Rory', at=NOW + 86400)
    assert th.pick('Jasper', now=NOW + 86400 + 4 * 3600) is None                             # Rory was asked after within a week
    assert th.pick('Jasper', now=NOW + 9 * 86400) is None                                    # and the new one is older than 120 h by then, not merely cooled


def test_a_named_person_is_preferred_and_the_words_are_exactly_his(store):
    th.note('Jasper', 'assumed, by sight', "i'm going to the dentist tomorrow", at=T0 - 3600)
    th.note('Jasper', 'assumed, by sight', REAL, at=T0)
    t = th.pick('Jasper', now=NOW)
    assert t['anchors'] == ['Rory']
    assert th.compose(t, NOW) == 'On Sunday 27 September at 08:14 you told me: "im say watching some anime with my son Rory and sipping on a coffee". How is Rory?'


def test_the_question_follows_the_kind():
    now = T0 + 2 * 86400
    assert th.compose({'at': T0, 'kind': 'plan', 'quote': "i'm going to the dentist tomorrow", 'anchors': []}, now).endswith('Did that happen?')
    assert th.compose({'at': T0, 'kind': 'doing', 'quote': 'im fixing the fence', 'anchors': []}, now).endswith('How did that go?')
    assert th.compose({'at': T0, 'kind': 'doing', 'quote': 'x y z', 'anchors': []}, T0 + 3 * 3600).startswith('Earlier today at 08:14')
    assert th.compose({'at': T0, 'kind': 'doing', 'quote': 'x y z', 'anchors': []}, T0 + 86400 + 60).startswith('Yesterday at 08:14')


def test_the_switch_turns_it_off(store, monkeypatch):
    monkeypatch.setenv('ASTRA_THREADS', '0')
    assert th.note('Jasper', 'assumed, by sight', REAL, at=T0) == [] and th.pick('Jasper', now=NOW) is None


# --- through barks -----------------------------------------------------------------------------------------------------

def test_a_greeting_gets_his_thread_asked_back_and_no_model_continuation(store):
    th.note('Jasper', 'assumed, by sight', REAL, at=T0)
    lead = barks.pick('good morning Astra! its great to see you again, how have you been?', 'Jasper', now=NOW, root=str(store))
    assert lead['id'] == 'greeting_thread' and lead['consumes_untold'] is False and lead['keys'] == [] and lead['thread_id']
    assert lead['text'] == ('Good morning, Jasper. On Sunday 27 September at 08:14 you told me: '
                            '"im say watching some anime with my son Rory and sipping on a coffee". How is Rory?')
    assert lead['initial'] == lead['text'] + '\nDONE'                                        # a question waits for his answer


def test_her_news_comes_first_then_his_thread(store):
    th.note('Jasper', 'assumed, by sight', REAL, at=T0)
    os.makedirs(store / 'astra_workspace' / 'games')
    (store / 'astra_workspace' / 'games' / 'moves.jsonl').write_text(json.dumps(
        {'game': 'mastermind', 'seed': 7, 'outcome': 'won', 'n_moves': 9, 'ts': NOW - 8 * 3600, 'state_after': '  1. red -> 1 exact'}) + '\n', encoding='utf-8')
    lead = barks.pick('good morning Astra!', 'Jasper', now=NOW, root=str(store))
    assert lead['id'] == 'greeting_untold' and lead['consumes_untold'] is True
    assert lead['text'].index('I have something to tell you. I won a game of Mastermind') < lead['text'].index('you told me:')
    assert lead['text'].endswith('How is Rory?') and lead['initial'].endswith('\nDONE')


def test_an_unnamed_or_unrelated_greeting_gets_no_thread(store):
    th.note('Jasper', 'assumed, by sight', REAL, at=T0)
    assert barks.pick('good morning Astra!', None, now=NOW, root=str(store)) is None
    assert barks.pick('good morning Astra!', 'Chrissy', now=NOW, root=str(store)) is None          # it is Jasper's thread
    assert barks.pick('what is 17 times 23?', 'Jasper', now=NOW, root=str(store)) is None


def test_asking_it_through_the_real_turn_marks_it_asked(store, monkeypatch):
    from unittest.mock import Mock, patch
    import daily_tools
    import memory_agent
    th.note('Jasper', 'assumed, by sight', REAL, at=T0)
    monkeypatch.setattr(time, 'time', lambda: NOW)
    llm = Mock(); llm.query.return_value = 'DONE'
    spoken = []
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('no profile in this test')):
        text, _ = memory_agent.run(llm, 'good morning Astra!', 'Jasper', how_known='seen', max_rounds=3,
                                   daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                                   conversation={'emit': spoken.append})
    assert text.startswith('Good morning, Jasper. On Sunday 27 September at 08:14 you told me:') and text.endswith('How is Rory?')
    assert llm.query.call_count == 0                                                        # DONE: no model call at all
    assert th.pick('Jasper', now=NOW + 60) is None and list(th._state().values())[0]['state'] == 'asked'


# --- wiring and purity ---------------------------------------------------------------------------------------------------

def test_the_writer_is_in_the_chat_persist_block_and_the_module_stays_pure():
    import ast
    src = open(os.path.join(ROOT, 'app.py'), encoding='utf-8').read()
    body = src.split('def append_chat', 1)[1].split('\ndef ', 1)[0]
    assert body.index('_person_memory.encounter') < body.index('_threads.note(speaker, how, text)') < body.index('claim_check')
    tree = ast.parse(open(os.path.join(ROOT, 'threads.py'), encoding='utf-8').read())
    imports = {n.names[0].name.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
    assert imports <= {'hashlib', 'json', 'os', 're', 'time', 'people'}                        # no model, no network
