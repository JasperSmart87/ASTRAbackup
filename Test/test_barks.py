"""The first sentence, composed by code (2026-09-30): a greeting when she has something she has told no one, and a goodnight.

barks.pick composes her OPENING from receipts (life_record.spoken_sentence, so every number, time and title is the receipt's); memory_agent hands it
to conversation_reply.finish as 'MORE <lead>', which speaks it at once and lets the model add at most a little, or DONE. Isolated: temp stores, a mock
model, the REAL finish. Nothing here reads her live files."""
import json
import os
import pathlib
import time
from unittest.mock import Mock, patch

import pytest

import barks
import grounded_present as gp
import life_record as lr
import memory_agent
import threads
import turn_journal

NOW = time.mktime((2026, 9, 30, 12, 0, 0, 0, 0, -1))
HOUR = 3600.0
BOARD = '  1. red green blue purple -> 1 exact, 1 moved\n  2. green purple orange purple -> 4 exact, 0 moved'
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _jl(path, rows):
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(path).write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(lr, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))                          # never her live threads.jsonl
    import people
    monkeypatch.setattr(people, 'kind_of', lambda n: {'Codex': 'agent', 'the easel': 'system'}.get(n, 'person'))
    _jl(tmp_path / 'astra_workspace' / 'games' / 'moves.jsonl', [
        {'game': 'mastermind', 'seed': 7, 'outcome': 'won', 'n_moves': 9, 'ts': NOW - 8 * HOUR, 'state_after': BOARD}])
    return tmp_path


# --- the rules ------------------------------------------------------------------------------------------------------

def test_a_greeting_with_something_untold_gets_a_code_composed_lead(root):
    lead = barks.pick('good morning Astra! its great to see you again, how have you been?', 'Jasper', now=NOW, root=str(root))
    assert lead['id'] == 'greeting_untold' and lead['consumes_untold'] is True and lead['initial'] == 'MORE ' + lead['text']
    assert lead['text'] == ("Good morning, Jasper. I have something to tell you. "
                            "I won a game of Mastermind in 9 moves earlier today at 04:00.")
    assert lead['keys'] == [lr.key_of(lr.pick_untold(NOW, str(root)))]
    assert 'you won' not in lead['text'].lower() and 'UTC' not in lead['text']          # the errors the model made in rounds 5 and 5b


def test_a_plain_hello_uses_hello_and_the_greeting_word_only_when_it_was_said(root):
    assert barks.pick('hello Astra', 'Jasper', now=NOW, root=str(root))['text'].startswith('Hello, Jasper. ')
    assert barks.pick('good evening', 'Jasper', now=NOW, root=str(root))['text'].startswith('Good evening, Jasper. ')


def test_nothing_untold_means_no_lead_and_the_turn_runs_as_before(root):
    lr.mark_told([lr.key_of(lr.pick_untold(NOW, str(root)))], 'volunteered', str(root), NOW)
    assert barks.pick('hello Astra', 'Jasper', now=NOW, root=str(root)) is None


@pytest.mark.parametrize('speaker', [None, '', 'Codex', 'the easel'])
def test_only_a_named_person_gets_a_lead(root, speaker):
    assert barks.pick('hello Astra', speaker, now=NOW, root=str(root)) is None
    assert barks.pick('goodnight Astra', speaker, now=NOW, root=str(root)) is None


@pytest.mark.parametrize('text', ['What is 17 times 23?', 'why?', 'what did you paint today?', 'tell me your thoughts Astra', 'run a search on the anime',
                                  'All roses are flowers. Some flowers fade quickly. Does it follow that some roses fade quickly?', ''])
def test_a_question_a_task_and_a_puzzle_get_no_lead(root, text):
    assert barks.pick(text, 'Jasper', now=NOW, root=str(root)) is None


@pytest.mark.parametrize('text,line', [('goodnight Astra, sweet dreams', 'Goodnight, Jasper.'), ('good night astra', 'Goodnight, Jasper.'),
                                       ('brb', 'Okay, Jasper.'), ('bye for now', 'See you, Jasper.'), ('see you tomorrow', 'See you, Jasper.'),
                                       ('night night', 'Goodnight, Jasper.')])
def test_a_farewell_is_a_short_reply_from_code_with_no_model(root, text, line):
    lead = barks.pick(text, 'Jasper', now=NOW, root=str(root))
    assert lead['id'] == 'farewell' and lead['text'] == line and lead['initial'] == line + '\nDONE'
    assert lead['keys'] == [] and lead['consumes_untold'] is False
    assert not lr.wants_greeting(text, 'Jasper')                                        # goodnight is no longer a greeting that tells news


def test_a_long_message_that_merely_starts_with_bye_is_not_a_farewell(root):
    assert barks.pick('bye the way, can you tell me what the capital of France is and why it matters to me today', 'Jasper', now=NOW, root=str(root)) is None


def test_the_switch_turns_it_off(root, monkeypatch):
    monkeypatch.setenv('ASTRA_BARKS', '0')
    assert barks.pick('hello Astra', 'Jasper', now=NOW, root=str(root)) is None and barks.pick('goodnight', 'Jasper', now=NOW, root=str(root)) is None


# --- through the real turn loop and the real finish -------------------------------------------------------------------------

def _run(monkeypatch, text, continuation='DONE', speaker='Jasper'):
    import daily_tools
    llm = Mock()
    llm.query.return_value = continuation
    llm.query_tools.return_value = ('I am here. ', [])
    spoken = []
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('no profile in this test')):
        result = memory_agent.run(llm, text, speaker, how_known='seen', max_rounds=3,
                                  daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                                  conversation={'emit': spoken.append})
    return result, llm, spoken


def test_the_lead_is_spoken_at_once_marked_told_and_the_model_only_continues(root, monkeypatch):
    monkeypatch.setattr(time, 'time', lambda: NOW)
    (text, receipts), llm, spoken = _run(monkeypatch, 'good morning Astra!', continuation='DONE')
    lead = "Good morning, Jasper. I have something to tell you. I won a game of Mastermind in 9 moves earlier today at 04:00."
    assert spoken == ['Good morning, Jasper.', 'I have something to tell you.', 'I won a game of Mastermind in 9 moves earlier today at 04:00.']
    assert text == lead                                                              # exactly her receipt, no invention, no continuation
    told = json.loads((root / lr.TOLD_FILE).read_text(encoding='utf-8'))
    assert list(told.values())[0]['how'] == 'lead'                                    # the conversation path now really records that she told
    call = llm.query.call_args
    assert 'ALREADY said' in call.kwargs['system'] and '"lead"' in call.kwargs['system'] and 'present.lately' not in call.kwargs['system']
    assert call.kwargs['history'][-1] == {'role': 'assistant', 'content': lead}     # the continuation sees the lead as her own words
    assert lr.pick_untold(NOW, str(root)) is None                                    # told: not again


def test_the_model_may_add_a_little_after_the_lead(root, monkeypatch):
    monkeypatch.setattr(time, 'time', lambda: NOW)
    (text, _), llm, spoken = _run(monkeypatch, 'hello Astra', continuation='MORE How are you today?\nDONE')
    assert text.startswith('Hello, Jasper. I have something to tell you. I won a game of Mastermind') and text.endswith('How are you today?')


def test_goodnight_is_answered_with_no_model_call(root, monkeypatch):
    (text, _), llm, spoken = _run(monkeypatch, 'goodnight Astra')
    assert text == 'Goodnight, Jasper.' and spoken == ['Goodnight, Jasper.']
    assert llm.query.call_count == 0 and not (root / lr.TOLD_FILE).exists()


def test_an_ordinary_turn_is_untouched(root, monkeypatch):
    (text, _), llm, spoken = _run(monkeypatch, 'what is 17 times 23?', continuation='391\nDONE')
    assert llm.query.called and 'ALREADY said' not in llm.query.call_args.kwargs['system'] and not (root / lr.TOLD_FILE).exists()


def test_an_unnamed_speaker_runs_as_before(root, monkeypatch):
    (text, _), llm, spoken = _run(monkeypatch, 'hello Astra', continuation='Hello.\nDONE', speaker='')
    assert llm.query.called and 'ALREADY said' not in llm.query.call_args.kwargs['system'] and not (root / lr.TOLD_FILE).exists()


# --- the directive and the wiring -----------------------------------------------------------------------------------------

def test_the_directive_rides_only_with_a_lead():
    assert gp.lead_directive(gp.build()) == ''
    snap = gp.build(lead={'said_aloud': 'Hello, Jasper.'})
    assert snap['lead'] == {'said_aloud': 'Hello, Jasper.'} and gp.LEAD_DIRECTIVE in gp.render(snap)
    assert 'DONE' in gp.LEAD_DIRECTIVE and 'ALREADY said' in gp.LEAD_DIRECTIVE


def test_barks_stays_pure_and_the_wiring_is_in_the_light_path():
    import ast
    tree = ast.parse(open(os.path.join(ROOT, 'barks.py'), encoding='utf-8').read())
    imports = {n.names[0].name.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.Import)} | \
              {(n.module or '').split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imports <= {'os', 're', 'time', 'life_record', 'people', 'threads', 'recent_dialogue', 'untold', 'conversation_reply'}     # no model, no network, no store of its own (conversation_reply only for the pure _visible_reply/_DONE, to refuse a lead the reply pipeline would alter)
    src = open(os.path.join(ROOT, 'memory_agent.py'), encoding='utf-8').read()
    light = src.split('    if _light_conversation:', 1)[1].split('daily_names =', 1)[0]
    before = src.split('    if _light_conversation:', 1)[0]
    assert '_barks.pick(user_text, speaker)' in before and "_bark['id'] in ('followup', 'not_told', 'lately_open', 'repeat')" in before               # picked before routing: a follow-up takes the light path
    assert "initial=(_bark['initial'] if _bark else None)" in light and 'mark_told' in light


def test_the_greeting_tells_the_arc_with_the_win_in_the_same_code_composed_sentence(root):
    t = lambda d, h, m=0, s=0: time.mktime((2026, 9, d, h, m, s, 0, 0, -1))
    rows = [{'game': 'mastermind', 'seed': i, 'outcome': o, 'n_moves': 10, 'ts': t(3, 20 + i % 3, 10 * i), 'state_after': '  1. red -> 1 exact'}
            for i, o in ((1, 'resigned'), (2, 'lost'), (3, 'lost'))]
    rows += [{'game': 'mastermind', 'seed': 9, 'outcome': 'paused', 'n_moves': 0, 'ts': t(27, 14, 57), 'state_after': ''},
             {'game': 'mastermind', 'seed': 9, 'outcome': 'won', 'n_moves': 9, 'ts': t(29, 3, 43, 36), 'state_after': '  1. red -> 4 exact'}]
    _jl(root / 'astra_workspace' / 'games' / 'moves.jsonl', rows)
    lead = barks.pick('good morning Astra!', 'Jasper', now=t(29, 12), root=str(root))
    assert lead['text'] == ("Good morning, Jasper. I have something to tell you. I won a game of Mastermind in 9 moves earlier today at 03:43. "
                            "It was the board I put down on Sunday 27 September at 14:57 and came back to. "
                            "It was my first win at Mastermind after 3 games I did not win.")


# --- closed follow-ups about what she just told them: composed by code from the receipt (2026-09-30) -------------------------------------

def _said(reply, at, asked='good morning Astra!'):
    import contextlib
    import sqlite3
    tid = turn_journal.record('Jasper', asked, 'In progress.', [], completed=False)
    turn_journal.checkpoint(tid, [], reply, completed=True, speech_completion='done')
    with contextlib.closing(sqlite3.connect(turn_journal.PATH)) as db, db:
        row = json.loads(db.execute('SELECT data FROM turns WHERE id=?', (tid,)).fetchone()[0])
        row['at'] = at
        db.execute('UPDATE turns SET data=?, at=? WHERE id=?', (json.dumps(row), at, tid))


TOLD = 'Good morning, Jasper. I have something to tell you. I won a game of Mastermind in 9 moves yesterday at 03:43.'


@pytest.mark.parametrize('ask,line', [
    ('wait really? how did you do it?', "I can only tell you what my table recorded. My first guess was red green blue purple; I was told 1 exact, 1 moved. "
                                        "I finished on green purple orange purple, on move 2: 4 exact, 0 moved. It does not record how I chose them."),
    ('what was your first guess?', 'My first guess was red green blue purple; I was told 1 exact, 1 moved.'),
    ('and what did you finish on?', 'I finished on green purple orange purple, on move 2: 4 exact, 0 moved.'),
    ('how many moves did it take?', 'It took me 9 moves.'),
    ('when was that?', 'That was earlier today at 04:00.')])
def test_a_closed_follow_up_about_what_she_just_told_is_answered_by_code(root, ask, line):
    _said(TOLD, NOW - 90)
    got = barks.pick(ask, 'Jasper', now=NOW, root=str(root))
    assert got['id'] == 'followup' and got['text'] == line and got['initial'] == line + '\nDONE'
    assert 'you won' not in line.lower() and 'your win' not in line.lower()


def test_a_follow_up_needs_her_words_to_refer_to_something_on_record_and_to_be_recent(root):
    _said('Hello, Jasper. The pause is humming.', NOW - 90)
    assert barks.pick('how did you do it?', 'Jasper', now=NOW, root=str(root)) is None                      # she told nothing on record
    _say = root / 'x'
    turn_journal.PATH.unlink()
    _said(TOLD, NOW - 2000)
    assert barks.pick('how did you do it?', 'Jasper', now=NOW, root=str(root)) is None                      # more than ten minutes ago
    turn_journal.PATH.unlink()
    _said(TOLD, NOW - 90)
    assert barks.pick('wait really? how did you do it, tell me everything you remember about that game and the week before it', 'Jasper', now=NOW,
                      root=str(root)) is None                                                                   # not a short closed question
    assert barks.pick('how did you do it?', 'Codex', now=NOW, root=str(root)) is None
    assert barks.pick('what is the capital of France?', 'Jasper', now=NOW, root=str(root)) is None


def test_the_painting_and_video_answers_say_what_the_record_holds_and_nothing_about_how_it_looks():
    t0 = NOW - 6 * HOUR
    paint = {'tag': 'painting', 'ts': t0, 'raw': {'title': 'Whimsical starry night', 'strokes': 60}}
    assert barks.compose_followup('subject', paint, NOW) == ("The subject I gave the easel was 'Whimsical starry night'. "
                                                           "I have not looked at it since, so I cannot tell you how it looks.")
    assert barks.compose_followup('strokes', paint, NOW) == '60 brush strokes.'
    assert barks.compose_followup('show', paint, NOW) == ("I gave the easel the subject 'Whimsical starry night'. It laid 60 strokes. "
                                                        "I have not looked at it since, so I cannot describe it or show it from here.")
    assert barks.compose_followup('first', paint, NOW) is None
    video = {'tag': 'watch', 'ts': t0, 'raw': {'title': 'Ara has something to say'}}
    assert barks.compose_followup('subject', video, NOW) == "All I have of that video is its title, 'Ara has something to say'."
    nostrokes = {'tag': 'painting', 'ts': t0, 'raw': {'title': 'X', 'strokes': None}}
    assert barks.compose_followup('strokes', nostrokes, NOW) is None


def test_through_the_real_turn_the_follow_up_is_spoken_with_no_model_call_whatever_route_it_would_have_taken(root, monkeypatch):
    monkeypatch.setattr(time, 'time', lambda: NOW)
    _said(TOLD, NOW - 90)
    (text, _), llm, spoken = _run(monkeypatch, 'wait really? how did you do it?')
    assert text.startswith('I can only tell you what my table recorded. My first guess was red green blue purple;') and 'you won' not in text.lower()
    assert llm.query.call_count == 0 and llm.query_tools.call_count == 0 and spoken                              # no model, neither path
    assert not (root / lr.TOLD_FILE).exists()                                                                   # a follow-up tells nothing new


def test_the_follow_up_rule_is_off_with_the_switch(root, monkeypatch):
    _said(TOLD, NOW - 90)
    monkeypatch.setenv('ASTRA_BARKS', '0')
    assert barks.pick('how did you do it?', 'Jasper', now=NOW, root=str(root)) is None
