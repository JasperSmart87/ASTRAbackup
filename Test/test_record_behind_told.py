"""Asked "how did you do it?" about something she just told, she answers from the receipt (2026-09-30).

Round 3 of work/unprompted-record-experiment-2026-09-30 showed the remaining failure: told "I won a game of Mastermind in nine moves", and asked
how, the 3B model invented a strategy ("brute-force optimized... 1234"), while the game table holds the true nine-guess history. life_record now
keeps a bounded fact text per thing she can tell (the table's moves, the easel's record, the Watch title) and recent_dialogue attaches it to the
present when her line, or her last reply, refers to that thing, with a directive to answer from it and only it. Isolated: temp stores."""
import json
import pathlib
import time

import pytest

import grounded_present as gp
import life_record as lr
import recent_dialogue as rd
import turn_journal

NOW = time.mktime((2026, 9, 30, 12, 0, 0, 0, 0, -1))
HOUR = 3600.0
BOARD = ('  1. red green blue purple -> 1 exact, 1 moved\n  2. red blue orange yellow -> 1 exact, 0 moved\n'
         '  3. green orange purple yellow -> 1 exact, 2 moved\n  4. green purple orange purple -> 4 exact, 0 moved')


def _jl(path, rows):
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    pathlib.Path(path).write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(lr, '_ROOT', str(tmp_path))
    monkeypatch.setattr(lr.volunteer, '__defaults__', (None, str(tmp_path)))
    _jl(tmp_path / 'astra_workspace' / 'games' / 'moves.jsonl', [
        {'game': 'mastermind', 'seed': 7, 'outcome': 'won', 'n_moves': 9, 'ts': NOW - 8 * HOUR, 'state_after': BOARD}])
    return tmp_path


def test_a_won_game_keeps_the_tables_own_move_list_as_its_facts(root):
    item = lr.games(NOW, str(root))[0]
    facts = item['raw']['facts']
    assert facts.startswith("The table's record of that mastermind game, won in 9 moves")
    assert '1. red green blue purple -> 1 exact, 1 moved' in facts and '4. green purple orange purple -> 4 exact, 0 moved' in facts
    assert len(facts) <= lr.FACTS_CHARS + 200                                       # the framing sentence is not counted in the board cap


def test_facts_behind_only_when_her_words_refer_to_the_thing(root):
    told = 'I won a game of Mastermind in nine moves earlier today at 03:43.'
    facts = lr.facts_behind(told, now=NOW, root=str(root))
    assert len(facts) == 1 and 'red green blue purple' in facts[0]
    assert lr.facts_behind('The pause is humming.', now=NOW, root=str(root)) == []
    assert lr.facts_behind('', now=NOW, root=str(root)) == [] and lr.facts_behind(None, now=NOW, root=str(root)) == []
    assert lr.facts_behind(told, now=NOW + 9 * 24 * HOUR, root=str(root)) == []      # nothing recent on record


def _unprompted(line, at):
    tid = turn_journal.record(None, '', line, [], origin='unprompted speech', completed=True)
    import contextlib
    import sqlite3
    with contextlib.closing(sqlite3.connect(turn_journal.PATH)) as db, db:
        row = json.loads(db.execute('SELECT data FROM turns WHERE id=?', (tid,)).fetchone()[0])
        row['at'] = at
        db.execute('UPDATE turns SET data=?, at=? WHERE id=?', (json.dumps(row), at, tid))


def _human(reply, at):
    import contextlib
    import sqlite3
    tid = turn_journal.record('Jasper', 'good morning Astra', 'In progress.', [], completed=False)
    turn_journal.checkpoint(tid, [], reply, completed=True, speech_completion='done')
    with contextlib.closing(sqlite3.connect(turn_journal.PATH)) as db, db:
        row = json.loads(db.execute('SELECT data FROM turns WHERE id=?', (tid,)).fetchone()[0])
        row['at'] = at
        db.execute('UPDATE turns SET data=?, at=? WHERE id=?', (json.dumps(row), at, tid))


def test_the_line_she_said_first_carries_the_receipt_behind_it(root):
    _human('Good morning.', NOW - 3000)
    _unprompted('Jasper -- I have something to tell you. I won a game of Mastermind in nine moves earlier today at 03:43.', NOW - 60)
    block = rd.said_first(now=NOW)
    assert block['you_said'].startswith('I have something to tell you. I won a game of Mastermind')
    assert len(block['record_behind_it']) == 1 and '4. green purple orange purple -> 4 exact, 0 moved' in block['record_behind_it'][0]


def test_a_line_about_nothing_on_record_carries_no_receipt(root):
    _human('Good morning.', NOW - 3000)
    _unprompted("I'm finally allowing my voice back.", NOW - 60)
    assert 'record_behind_it' not in rd.said_first(now=NOW)


def test_the_receipt_behind_a_reply_that_told_them_reaches_the_follow_up(root):
    _human('Good morning, Jasper. I won a game of Mastermind in nine moves earlier today.', NOW - 120)
    block = rd.record_behind_last_reply(now=NOW)
    assert block and 'red green blue purple' in block['facts'][0] and 'what you actually have of it' in block['meaning']
    assert rd.record_behind_last_reply(now=NOW + 700) is None                         # minutes later the moment has passed
    _human('Good morning, Jasper.', NOW - 60)                                          # a newer reply that told nothing
    assert rd.record_behind_last_reply(now=NOW) is None


def test_the_directive_rides_only_with_a_receipt(root):
    plain = gp.build()
    assert gp.record_directive(plain) == ''
    with_rec = gp.build(record_behind={'facts': ['x']})
    assert with_rec['record_behind_last_reply'] == {'facts': ['x']} and gp.RECORD_DIRECTIVE in gp.render(with_rec)
    said = gp.build(said_first={'you_said': 'x', 'record_behind_it': ['y']})
    assert gp.RECORD_DIRECTIVE in gp.render(said)
    assert gp.record_directive(gp.build(said_first={'you_said': 'x'})) == ''            # said first, but nothing on record behind it


def test_the_lived_record_switch_turns_it_off(root, monkeypatch):
    monkeypatch.setenv('ASTRA_LIVED_RECORD', '0')
    _human('Good morning, Jasper. I won a game of Mastermind in nine moves earlier today.', NOW - 120)
    assert rd.record_behind_last_reply(now=NOW) is None


def test_the_unfinished_current_turn_does_not_hide_the_last_reply(root):
    """Live, the message being answered is already in the journal as 'In progress.' and is the NEWEST row: the coherence evaluation found that
    a newest-row read saw it and returned no receipts, so 'wait really? how did you do it?' got nothing and she said 'you won'."""
    _human('Good morning, Jasper. I won a game of Mastermind in nine moves earlier today.', NOW - 120)
    turn_journal.record('Jasper', 'wait really? how did you do it?', 'In progress.', [], completed=False)        # the current turn
    block = rd.record_behind_last_reply(now=NOW)
    assert block and 'red green blue purple' in block['facts'][0]
    assert block['you_told_them'] == 'Good morning, Jasper. I won a game of Mastermind in nine moves earlier today.'
    assert 'YOURS, never theirs' in gp.RECORD_DIRECTIVE and 'do not say they did it' in gp.RECORD_DIRECTIVE


def test_the_speaker_is_told_plainly_that_i_and_me_in_their_message_mean_them():
    import os
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'memory_agent.py'), encoding='utf-8').read()
    assert "In their message, I, me and my mean {speaker}; you means you, Astra." in src
