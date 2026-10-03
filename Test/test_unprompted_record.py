"""What she says FIRST is remembered (2026-09-30).

Her unprompted speech -- a wanting said aloud, something she volunteers, a line of her body -- was pushed to the room
by app._record_utterance, which does not store it. It reached no chat log, no turn journal and no recent dialogue, so when
Jasper answered one ("i love to hear it, i like you having your own voice", 88 s later) the model that answered him
could not see that it had spoken. Now app._record_unprompted writes the conversation log and a journal row (origin
'unprompted speech') before speaking, and recent_dialogue.view shows her newest few of those beside the human turns.
Isolated: a temp turn journal, mock model, monkeypatched app hooks."""
import contextlib
import json
import os
import sqlite3
import time
from unittest.mock import Mock, patch

import pytest

import memory_agent
import recent_dialogue as rd
import turn_journal

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    import people
    monkeypatch.setattr(people, 'kind_of', lambda name: 'system' if name in ('the easel',) else 'person')
    base = time.time() - 600

    def _pin(tid, at):
        with contextlib.closing(sqlite3.connect(turn_journal.PATH)) as db, db:
            row = json.loads(db.execute('SELECT data FROM turns WHERE id=?', (tid,)).fetchone()[0])
            row['at'] = at
            db.execute('UPDATE turns SET data=?, at=? WHERE id=?', (json.dumps(row), at, tid))

    def turn(speaker, request, response, at, completed=True):
        tid = turn_journal.record(speaker, request, 'In progress.', [], completed=False)
        if completed:
            turn_journal.checkpoint(tid, [], response, completed=True, speech_completion='done')
        _pin(tid, at)
        return tid

    def unprompted(line, at):
        tid = turn_journal.record(None, '', line, [], origin='unprompted speech', completed=True)
        _pin(tid, at)
        return tid
    return turn, unprompted, base


def _loop(monkeypatch, prompt, speaker='Jasper'):
    import daily_tools
    llm = Mock()
    llm.query_tools.return_value = ('I am here. ', [])
    llm.query.return_value = 'I am here. '
    monkeypatch.setattr(memory_agent, 'finish', lambda l, u, ctx, c, **k: ('spoken', 'done'))
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('no profile in this test')):
        memory_agent.run(llm, prompt, speaker, how_known='seen', max_rounds=3,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                         conversation={'emit': lambda s: None})
    call = llm.query_tools.call_args or llm.query.call_args        # a plain remark takes the light path, a question the tool path
    system = call.kwargs['system']
    if 'Application context (data): ' in system:
        return json.loads(system.split('Application context (data): ', 1)[1].split('\n', 1)[0]), system
    raw = system.split('\nEvidence: ', 1)[1].split('\n', 1)[0]      # the light path puts the evidence in one JSON line
    return {'recent_dialogue': json.loads(raw)['recent_dialogue']}, system


def test_her_unprompted_line_is_in_the_dialogue_in_time_order(journal):
    turn, unprompted, base = journal
    turn('Jasper', 'hello', 'Hello, Jasper.', base)
    said = unprompted("I'm finally allowing my voice back.", base + 60)
    turn('Jasper', 'what was that?', 'In progress.', base + 120, completed=False)
    d = rd.view(limit=4)
    ex = d['exchanges']
    assert [e['astra_replied'] for e in ex] == ['Hello, Jasper.', "I'm finally allowing my voice back."]
    mine = ex[1]
    assert mine['turn'] == said[:8] and mine['from'] == 'Astra' and mine['said'] == ''
    assert mine['origin'] == rd.UNPROMPTED_ORIGIN and 'Astra spoke first' in mine['origin']
    assert 'said first, on her own' in d['meaning']
    assert d['partial'] is False and d['earlier_turns_not_shown'] == 0     # her own lines are not counted as missing turns


def test_without_an_unprompted_line_the_view_is_exactly_what_it_was(journal):
    turn, unprompted, base = journal
    turn('Jasper', 'hello', 'Hello, Jasper.', base)
    d = rd.view(limit=4)
    assert [e['from'] for e in d['exchanges']] == ['Jasper']
    assert 'said first' not in d['meaning'] and d['scope'].startswith('the last 1 completed turns')


def test_only_her_newest_few_and_only_since_the_oldest_turn_shown(journal):
    turn, unprompted, base = journal
    unprompted('too old, before any turn shown', base - 500)
    turn('Jasper', 'hello', 'Hello.', base)
    for i in range(5):
        unprompted(f'line {i}', base + 10 + i)
    d = rd.view(limit=4)
    lines = [e['astra_replied'] for e in d['exchanges']]
    assert lines == ['Hello.', 'line 2', 'line 3', 'line 4']              # newest three, none from before the oldest turn


def test_with_no_turn_shown_the_last_six_hours_of_her_own_voice_is_shown(journal):
    turn, unprompted, base = journal
    unprompted('seven hours ago', time.time() - 7 * 3600)
    unprompted('an hour ago', time.time() - 3600)
    d = rd.view(limit=4)
    assert [e['astra_replied'] for e in d['exchanges']] == ['an hour ago']


def test_her_own_voice_is_never_a_visitor(journal):
    turn, unprompted, base = journal
    turn('Jasper', 'hello', 'Hello.', base)
    unprompted('a thought aloud to the room', base + 30)
    last = turn_journal.last_human_exchange()
    assert last['at'] == pytest.approx(base) and last['speaker'] == 'Jasper'
    rows, total = turn_journal.dialogue_page(limit=10)
    assert total == 1 and [r['request'] for r in rows] == ['hello']
    import life_record
    assert life_record._replies_after(base - 1000) == [(pytest.approx(base), 'Hello.')]


def test_the_line_reaches_the_answering_input_and_the_budget_holds(journal, monkeypatch):
    import token_account
    turn, unprompted, base = journal
    for i in range(4):
        turn('Jasper', f'question {i} ' + 'x' * 300, f'answer {i} ' + 'y' * 300, base + i)
    for i in range(3):
        unprompted(f'unprompted {i} ' + 'z' * 900, base + 10 + i)
    turn('Jasper', 'i love to hear it', 'In progress.', base + 30, completed=False)
    ctx, system = _loop(monkeypatch, 'i love to hear it')
    d = ctx['recent_dialogue']
    heard = [e for e in d['exchanges'] if e['said'] == '']
    assert len(heard) == 3 and all(len(e['astra_replied']) == rd.UNPROMPTED_CHARS for e in heard)
    assert token_account.estimate(json.dumps(d)) < 2300          # worst case: three 600-char lines beside four full turns


def _app():
    import app
    return app


def test_record_unprompted_writes_the_record_before_the_room_and_never_silences_her(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    calls = []
    monkeypatch.setattr(app, 'append_chat', lambda *a, **k: calls.append(('chat', a, k)))
    monkeypatch.setattr(app, '_record_utterance', lambda text, **k: calls.append(('room', (text,), k)))
    app._record_unprompted('  I won at Mastermind and told no one.  ')
    assert [c[0] for c in calls] == ['chat', 'room']                               # written first, then spoken
    assert calls[0][1] == ('astra', 'I won at Mastermind and told no one.', None, 'unprompted')
    assert calls[1][2] == {'as_chat': True, 'lipsync': True}
    rows = turn_journal.recent_by_origin('unprompted speech', 5)
    assert len(rows) == 1 and rows[0]['response'] == 'I won at Mastermind and told no one.' and rows[0]['completed'] is True
    assert rows[0]['request'] == '' and rows[0]['speaker'] is None

    calls.clear()
    monkeypatch.setattr(app, 'append_chat', Mock(side_effect=RuntimeError('disk full')))
    monkeypatch.setattr(turn_journal, 'record', Mock(side_effect=OSError('locked')))
    app._record_unprompted('still said aloud')
    assert [c[0] for c in calls] == ['room']                                        # a failed write never silences her

    calls.clear()
    app._record_unprompted('   ')
    assert calls == []


def test_every_place_she_speaks_first_uses_it():
    src = open(os.path.join(ROOT, 'dream.py'), encoding='utf-8').read()
    assert '_record_utterance' not in src                                            # none left that only push to the room
    assert src.count('from app import _record_unprompted as') == 5
    app_src = open(os.path.join(ROOT, 'app.py'), encoding='utf-8').read()
    body = app_src.split('def _record_unprompted', 1)[1].split('\ndef ', 1)[0]
    assert body.index('append_chat(') < body.index("origin=\"unprompted speech\"") < body.index('_record_utterance(')


def test_said_first_carries_her_exact_words_only_when_a_reaction_is_likely(journal):
    turn, unprompted, base = journal
    now = time.time()
    turn('Jasper', 'hello', 'Hello, Jasper.', now - 900)
    assert rd.said_first(now=now) is None                                   # nothing said first
    unprompted('an old line', now - 800)                                    # before the last person turn's window: too old (>600 s)
    assert rd.said_first(now=now) is None
    unprompted("I'm finally allowing my voice back.", now - 88)
    block = rd.said_first(now=now)
    assert block['you_said'] == "I'm finally allowing my voice back."
    assert 'seconds before this message' in block['when'] and 'YOUR OWN words' in block['meaning']
    turn('Jasper', 'i love that', 'Thank you.', now - 30)                    # a person spoke since: the moment has passed
    assert rd.said_first(now=now) is None


def test_the_directive_rides_with_the_block_and_only_then(journal, monkeypatch):
    import grounded_present as gp
    turn, unprompted, base = journal
    now = time.time()
    turn('Jasper', 'hello', 'Hello, Jasper.', now - 900)
    unprompted('I won a game of Mastermind in nine moves.', now - 60)
    ctx, system = _loop(monkeypatch, 'wow, that sounds great')
    assert gp.SAID_FIRST_DIRECTIVE in system and '"said_first"' in system and 'I won a game of Mastermind in nine moves.' in system
    snap = gp.build(said_first={'you_said': 'x'})
    assert snap['said_first'] == {'you_said': 'x'} and gp.SAID_FIRST_DIRECTIVE in gp.render(snap)
    assert 'said_first' not in gp.build() and gp.said_first_directive(gp.build()) == ''
    monkeypatch.setenv('ASTRA_SAID_FIRST', '0')
    ctx0, system0 = _loop(monkeypatch, 'wow, that sounds great')
    assert gp.SAID_FIRST_DIRECTIVE not in system0 and '"said_first"' not in system0


def test_an_ordinary_turn_is_byte_identical_with_or_without_the_feature(journal, monkeypatch):
    turn, unprompted, base = journal
    now = time.time()
    turn('Jasper', 'hello', 'Hello, Jasper.', now - 900)
    monkeypatch.setenv('ASTRA_SAID_FIRST', '1')
    _, on = _loop(monkeypatch, 'what is 17 times 23?')
    monkeypatch.setenv('ASTRA_SAID_FIRST', '0')
    _, off = _loop(monkeypatch, 'what is 17 times 23?')
    import re
    strip = lambda s: re.sub(r'"at":[0-9.]+', '"at":0', re.sub(r'\d\d:\d\d', 'HH:MM', s))          # the clock differs between two calls
    assert strip(on) == strip(off)


def test_a_leading_address_is_not_part_of_the_words_she_said_first(journal):
    turn, unprompted, base = journal
    now = time.time()
    turn('Jasper', 'hello', 'Hello, Jasper.', now - 900)
    unprompted('Jasper -- I won a game of Mastermind in nine moves at 03:43, and I have not told anyone.', now - 60)
    assert rd.said_first(now=now)['you_said'] == 'I won a game of Mastermind in nine moves at 03:43, and I have not told anyone.'
    for i, kept in enumerate(('Hello, Jasper. I am here.', 'This silence is the weight of a held breath.', "I'm finally allowing my voice back.")):
        unprompted(kept, now - 30 + i)                                       # each newer than the last, so it is the one shown
        assert rd.said_first(now=now)['you_said'] == kept
