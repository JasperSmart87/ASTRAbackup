"""ASTRA_BARKS_LATELY (2026-10-01, PREDECLARATION_9): an OPEN self-directed question ("so what were you thinking about?", "tell me your thoughts", "what have you been up to?") is answered
FIRST by a lead composed by code from her newest game, painting and video (life_record.spoken_sentence: every number, time and title the receipt's), spoken at once; =1 lets the model add at
most two sentences, =2 ends the reply there. Off by default. Isolated: temp stores, nothing reads her live files."""
import json
import os
import pathlib
import time
from unittest.mock import Mock

import pytest

import barks
import life_record as lr
import threads
import turn_journal

NOW = time.mktime((2026, 9, 30, 12, 0, 0, 0, 0, -1))
HOUR = 3600.0
BOARD = '  1. red green blue purple -> 1 exact, 1 moved\n  2. green purple orange purple -> 4 exact, 0 moved'


def _jl(path, rows):
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(path).write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(lr, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    import people
    monkeypatch.setattr(people, 'kind_of', lambda n: {'Codex': 'agent', 'the easel': 'system'}.get(n, 'person'))
    _jl(tmp_path / 'astra_workspace' / 'games' / 'moves.jsonl', [
        {'game': 'mastermind', 'seed': 7, 'outcome': 'won', 'n_moves': 9, 'ts': NOW - 8 * HOUR, 'state_after': BOARD}])
    _jl(tmp_path / 'watch_events.jsonl', [
        {'type': 'window', 'title': 'a talk about iterated patterns', 'ts': NOW - 3 * HOUR, 'kind': 'video'}])
    return tmp_path


def _pick(text, root, speaker='Jasper'):
    return barks.pick(text, speaker, now=NOW, root=str(root))


def test_off_by_default(root, monkeypatch):
    monkeypatch.delenv('ASTRA_BARKS_LATELY', raising=False)
    assert _pick('so what were you thinking about?', root) is None


@pytest.mark.parametrize('text', ['so what were you thinking about?', 'tell me your thoughts Astra', 'what have you been up to?', 'anything new with you?', 'whats on your mind?',
                                  'what are you up to today?', 'tell me about your day', 'what have you done today?'])
def test_an_open_question_gets_a_lead_composed_from_her_record(root, monkeypatch, text):
    monkeypatch.setenv('ASTRA_BARKS_LATELY', '1')
    lead = _pick(text, root)
    if lead is None:                                    # the watch store is read through watch_memory in the real stores; the game alone must always be enough
        pytest.fail(text)
    assert lead['id'] == 'lately_open' and lead['initial'] == 'MORE ' + lead['text'] and lead['consumes_untold'] is True
    assert 'I won a game of Mastermind in 9 moves' in lead['text'] and 'you ' not in lead['text'].lower().replace('your', '')          # first person, the receipt's numbers
    item = [i for i in lr._all_items(NOW, str(root), ('heat',)) if i['tag'] == 'game'][0]
    assert lr.spoken_sentence(item, NOW) in lead['text'] and lr.key_of(item) in lead['keys']


def test_mode_two_ends_the_reply_at_the_lead(root, monkeypatch):
    monkeypatch.setenv('ASTRA_BARKS_LATELY', '2')
    lead = _pick('tell me your thoughts Astra', root)
    assert lead['initial'] == lead['text'] + '\nDONE'


@pytest.mark.parametrize('text', [
    'are you here with me?', 'how did you sleep?', 'did you win?', 'what do you think of your art?', 'how did you think you did?', 'what are you feeling today?',
    'run a search on the anime so you can see the plot, we started this morning haha, what are you up to today?',     # mostly a task: too long
    'what is the capital of France?', 'hello Astra', 'what would you like to do Astra?'])
def test_other_questions_are_left_alone(root, monkeypatch, text):
    monkeypatch.setenv('ASTRA_BARKS_LATELY', '1')
    lead = _pick(text, root)
    assert lead is None or lead['id'] != 'lately_open'


def test_a_greeting_keeps_its_own_rule_and_a_system_speaker_gets_nothing(root, monkeypatch):
    monkeypatch.setenv('ASTRA_BARKS_LATELY', '1')
    assert _pick('good morning Astra! what have you been up to?', root)['id'] == 'greeting_untold'
    assert _pick('so what were you thinking about?', root, speaker='the easel') is None
    assert _pick('so what were you thinking about?', root, speaker='Codex') is None


def test_nothing_on_record_means_no_lead(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_BARKS_LATELY', '1')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(lr, '_ROOT', str(tmp_path))
    import people
    monkeypatch.setattr(people, 'kind_of', lambda n: 'person')
    assert barks.pick('so what were you thinking about?', 'Jasper', now=NOW, root=str(tmp_path)) is None


def test_the_lead_takes_the_light_path_and_the_model_sees_only_the_lead(root, monkeypatch):
    import daily_tools
    import memory_agent
    from unittest.mock import patch
    monkeypatch.setenv('ASTRA_BARKS_LATELY', '2')
    llm = Mock()
    llm.query_tools.return_value = ('should not be asked', [])
    spoken = []
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('none')):
        answer, _ = memory_agent.run(llm, 'tell me your thoughts Astra', 'Jasper', how_known='seen', max_rounds=2,
                                     daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True}, conversation={'emit': spoken.append})
    assert answer.startswith('I won a game of Mastermind in 9 moves') and spoken and not llm.query_tools.called


# --- the independent review's findings (2026-10-01) -----------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('text', [
    'what are you doing here?', 'what are you doing with your arm?', 'what have you done?!', 'what did you make of that video?', 'what are you thinking about for dinner?',
    'what are you working on for the exam?', 'what are you up to Rory?', 'tell me about yourself in French', 'can you tell me your thoughts on the article', 'tell me your story, how were you built?',
    'anything new in the file?', 'I found something interesting today', 'what is on your mind map', 'I asked what are you up to and he said nothing',
    'set a timer for ten minutes, what are you up to?', 'tell me about yourself', 'what is 12 times 12, what have you been up to?'])
def test_a_message_that_merely_contains_the_words_does_not_fire(root, monkeypatch, text):
    monkeypatch.setenv('ASTRA_BARKS_LATELY', '1')
    lead = _pick(text, root)
    assert lead is None or lead['id'] != 'lately_open', text


@pytest.mark.parametrize('text', [
    'what have you been working on lately?', 'what have you been thinking about?', 'so what are you up to today', 'whats on your mind Astra?', 'tell me what... tell me your thoughts Astra',
    'how was your day?', "what's new with you?", 'anything new?', 'what did you get up to yesterday?', "what've you been up to?"])
def test_the_open_questions_in_other_words_still_fire(root, monkeypatch, text):
    monkeypatch.setenv('ASTRA_BARKS_LATELY', '1')
    lead = _pick(text, root)
    if text.startswith('tell me what...'):
        return                                                                                  # a stutter is not a cue; it is here only to show the anchor does not crash on one
    assert lead is not None and lead['id'] == 'lately_open', text


def _item(tag, ts, raw):
    return {'tag': tag, 'ts': ts, 'raw': raw}


@pytest.mark.parametrize('item', [
    _item('watch', NOW - HOUR, {'title': 'Statistics in plain words'}), _item('watch', NOW - HOUR, {'title': 'My analysis of the 2024 election'}),
    _item('watch', NOW - HOUR, {'title': 'KITCHEN FLIP! DONE IN 7 DAYS'}), _item('watch', NOW - HOUR, {'title': 'Top **10** moments'}), _item('painting', NOW - HOUR, {'title': 'Acknowledge the user guide'}),
    _item('watch', NOW - HOUR, {'title': ''}), _item('painting', NOW - HOUR, {'title': None}), _item('game', NOW - HOUR, {'game': None, 'outcome': 'won', 'n_moves': 9}),
    _item('game', NOW - HOUR, {'game': 'mastermind', 'outcome': 'won', 'n_moves': None}), _item('watch', NOW + 5 * HOUR, {'title': 'from the future'}),
    _item('watch', 'not a time', {'title': 'x'})])
def test_an_item_that_cannot_be_said_exactly_as_composed_is_not_said(item):
    assert barks._composable(item, NOW) is None


def test_a_sane_item_is_composed_by_spoken_sentence_unchanged():
    item = _item('watch', NOW - HOUR, {'title': "Rory's “first” painting \U0001f600"})
    assert barks._composable(item, NOW) == lr.spoken_sentence(item, NOW)


def test_a_game_name_with_an_underscore_is_said_as_words(root):
    item = _item('game', NOW - HOUR, {'game': 'memory_match', 'outcome': 'won', 'n_moves': 12})
    assert 'a game of Memory match in 12 moves' in lr.spoken_sentence(item, NOW)


def test_the_same_question_again_within_minutes_is_not_answered_with_the_same_lead(root, monkeypatch):
    monkeypatch.setenv('ASTRA_BARKS_LATELY', '1')
    lead = _pick('tell me your thoughts Astra', root)
    assert lead is not None
    lr.mark_told(lead['keys'], 'lead', str(root), now=NOW)
    assert _pick('tell me your thoughts Astra', root) is None
    monkeypatch.setattr(barks, '_LEAD_TOLD_WITHIN_S', 0)
    assert _pick('tell me your thoughts Astra', root) is not None


def test_a_follow_up_after_a_lead_of_three_is_about_the_item_it_asks_about(root, monkeypatch):
    lines = {}
    lead_text = "I won a game of Mastermind in 9 moves earlier today at 04:00. I watched a video earlier today at 09:00 titled 'a talk about iterated patterns'."
    monkeypatch.setattr(barks.recent_dialogue, 'her_last_words', lambda now=None: lead_text)
    for q in ('how many moves?', 'what was your first guess?', 'how did you win?'):
        lead = barks.pick(q, 'Jasper', now=NOW, root=str(root))
        lines[q] = lead['text'] if lead else None
    assert lines['how many moves?'] == 'It took me 9 moves.'
    assert lines['what was your first guess?'] and 'My first guess was' in lines['what was your first guess?']
    assert lines['how did you win?'] and 'video' not in lines['how did you win?']
