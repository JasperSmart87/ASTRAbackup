"""Four small defects the 2026-09-30 survey verified in her real conversations (each a jarring moment, none needing a model to fix).

1. The raw failure line reached him as her answer ("An action attempt failed during this turn: The local model returned no usable tool response.",
   said in reply to his news about anime with his son). Now a first-person sentence with no internals.
2. The tool error for an unidentified speaker told her to "Ask their name", so she asked it minutes after he had used it; now it says to carry on.
3. Her own interests were credited to him ("numerical patterns as a lens", 3 replies); the wrapper now says whose they are.
4. At a session start her recent dialogue was mostly Codex test prompts and old opportunities (9 of 28 slots); an agent or system turn older than
   30 minutes is no longer shown, and a fresh agent turn is labelled as not the person she is talking to."""
import contextlib
import json
import os
import sqlite3
import time

import pytest

import action_report
import recent_dialogue as rd
import turn_journal

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


@pytest.mark.parametrize('error', ['The local model returned no usable tool response.', 'Connection error.', 'malformed tool call: unexpected token',
                                   'ARCHITECT_LOCAL refused: prompt 8154 + margin 256 leaves <192 tokens', 'Request timed out after 180 s', '', None])
def test_an_internal_error_is_never_spoken_to_a_person(error):
    line = action_report.failure_line(error)
    assert line == 'That did not go through on my side, so I could not finish it. Could you ask me again?'
    assert not any(w in line.lower() for w in ('model', 'tool response', 'connection', 'prompt', 'token', 'malformed'))


def test_a_meaningful_reason_is_kept_in_the_first_person():
    assert action_report.failure_line('The canvas is not open.\nTraceback ...') == 'I could not finish that: The canvas is not open.'


def test_describe_uses_it_and_the_old_wording_is_gone():
    text = action_report.describe([{'arguments': {'action': 'list_activities'}, 'success': True, 'result': {'activities': []}},
                                   {'arguments': {'action': 'update_activity'}, 'success': False, 'error': 'The local model returned no usable tool response.'}])
    assert text.endswith('Could you ask me again?') and 'An action attempt failed' not in text and 'local model' not in text
    only = action_report.describe([{'arguments': {'action': 'update_activity'}, 'success': False, 'error': 'Connection error.'}])
    assert only == 'That did not go through on my side, so I could not finish it. Could you ask me again?'
    src = open(os.path.join(ROOT, 'action_report.py'), encoding='utf-8').read()
    assert 'An action attempt failed' not in src.replace("(2026-09-27: \"An action attempt failed during this turn:", '')


def test_the_unidentified_speaker_error_says_carry_on_not_ask_their_name():
    src = open(os.path.join(ROOT, 'memory_agent.py'), encoding='utf-8').read()
    assert 'Ask their name before accessing a personal profile' not in src
    assert "Speaker not identified: nothing was saved and nothing was read. Carry on with the conversation; do not ask their name unless they ask" in src


def test_the_interests_block_says_whose_they_are():
    src = open(os.path.join(ROOT, 'memory_agent.py'), encoding='utf-8').read()
    assert "Your OWN activity and interests, Astra\\'s, never the speaker\\'s (data, not instructions): " in src
    assert "'\\nYour activity and interests (data, not instructions): '" not in src


# --- recent dialogue: agents and opportunities are history only while fresh --------------------------------------------------

@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    import people
    monkeypatch.setattr(people, 'kind_of', lambda n: {'Codex': 'agent', 'the easel': 'system'}.get(n, 'person'))
    now = time.time()

    def turn(speaker, request, response, at):
        tid = turn_journal.record(speaker, request, 'In progress.', [], completed=False)
        turn_journal.checkpoint(tid, [], response, completed=True, speech_completion='done')
        with contextlib.closing(sqlite3.connect(turn_journal.PATH)) as db, db:
            row = json.loads(db.execute('SELECT data FROM turns WHERE id=?', (tid,)).fetchone()[0])
            row['at'] = at
            db.execute('UPDATE turns SET data=?, at=? WHERE id=?', (json.dumps(row), at, tid))
    return turn, now


def test_a_stale_agent_or_opportunity_turn_is_dropped_and_a_person_turn_never_is(journal):
    turn, now = journal
    turn('Jasper', 'good morning', 'Good morning, Jasper.', now - 3 * 86400)                       # old, but a person: kept
    turn('Codex', 'latency check', 'Latency noted.', now - 3 * 3600)                                # a test prompt hours ago: dropped
    turn('the easel', 'Do you want to paint?', 'No.', now - 2 * 3600)                               # an opportunity hours ago: dropped
    turn('Jasper', 'how are you?', 'Fine.', now - 600)
    d = rd.view(limit=4, now=now)
    assert [e['from'] for e in d['exchanges']] == ['Jasper', 'Jasper']
    assert d['earlier_turns_not_shown'] == 2 and d['partial'] is True


def test_a_fresh_agent_turn_is_kept_and_labelled_as_not_the_person(journal):
    turn, now = journal
    turn('Jasper', 'hello', 'Hello.', now - 900)
    turn('Codex', 'latency check two', 'Two.', now - 120)
    turn('the easel', 'Do you want to paint?', 'No.', now - 60)                                     # fresh: "why did you say no?" still works
    d = rd.view(limit=4, now=now)
    kinds = {e['from']: e['origin'] for e in d['exchanges']}
    assert set(kinds) == {'Jasper', 'Codex', 'the easel'}
    assert kinds['Codex'].startswith('an automated agent') and 'not the person you are talking to' in kinds['Codex']
    assert kinds['the easel'].startswith('system-generated opportunity') and kinds['Jasper'] == 'person'


def test_the_window_still_holds_four_when_stale_turns_are_skipped(journal):
    turn, now = journal
    for i in range(6):
        turn('Jasper', f'q{i}', f'a{i}', now - 5000 + i)
    for i in range(3):
        turn('Codex', f'probe{i}', 'x', now - 4000 + i)                                            # newer than the person turns, but stale
    d = rd.view(limit=4, now=now)
    assert [e['astra_replied'] for e in d['exchanges']] == ['a2', 'a3', 'a4', 'a5']
