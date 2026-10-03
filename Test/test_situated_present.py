"""She knows where and when she is (2026-09-30): the machine's clock, the age of this run, and the last completed
person-turn reach the conversation's grounded present from records only, and a rare kind of journal row is no longer
lost behind hundreds of newer ones (her saved paintings read as "none on record").
Isolated: a temp turn journal, a mock model, fixed clocks."""
import contextlib
import json
import sqlite3
import time
from unittest.mock import Mock, patch

import pytest

import brush_journal
import grounded_present as gp
import memory_agent
import turn_journal


def _put(path, origin, at, speaker=None, completed=True, receipts=(), request='x'):
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
        item = {'id': f'{origin}-{at}', 'at': at, 'speaker': speaker, 'request': request, 'response': 'r', 'receipts': list(receipts),
                'origin': origin, 'completed': completed}
        db.execute('INSERT INTO turns VALUES (?,?,?)', (item['id'], at, json.dumps(item)))


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    return turn_journal.PATH


# --- the pure formatting -------------------------------------------------------------------------------------------

@pytest.mark.parametrize('seconds,expected', [(5, '5 s'), (89, '89 s'), (90, '1 min'), (100 * 60, '100 min'), (36 * 3600 + 9 * 60, '36 h 9 min'),
                                              (3 * 86400 + 3 * 3600, '3 days 3 h'), (-4, '0 s')])
def test_a_duration_is_said_as_fine_as_it_is_worth(seconds, expected):
    assert gp._span(seconds) == expected


def test_the_clock_is_the_machines_and_says_so():
    now = 1_790_000_000.0
    s = gp.situation(now=now)
    assert s['now'].startswith(time.strftime('%A %d %B %Y, %H:%M', time.localtime(now)))
    assert 'not checked' in s['clock']
    assert s['last_exchange'] == 'none on record' and 'this_run_began' not in s and 'waking' not in s


def test_the_last_exchange_is_an_age_between_two_recorded_times_with_its_speaker_as_recorded():
    now = 1_790_000_000.0
    s = gp.situation(now=now, boot_at=now - 600, last_exchange={'at': now - (36 * 3600 + 9 * 60), 'speaker': None})
    assert s['last_exchange']['ago'] == '36 h 9 min'
    assert s['last_exchange']['speaker_as_recorded'] == 'not identified'
    assert 'nothing about what happened since' in s['last_exchange']['meaning'] or 'says nothing about what happened since' in s['last_exchange']['meaning']
    assert s['this_run_began'].startswith('10 min ago')
    named = gp.situation(now=now, last_exchange={'at': now - 30, 'speaker': 'Jasper'})
    assert named['last_exchange']['speaker_as_recorded'] == 'Jasper'


def test_a_time_from_the_future_is_not_carried_as_an_age():
    now = 1_790_000_000.0
    s = gp.situation(now=now, boot_at=now + 5, last_exchange={'at': now + 60, 'speaker': 'Jasper'})
    assert 'this_run_began' not in s and s['last_exchange'] == 'none on record'


# --- the present ---------------------------------------------------------------------------------------------------

def _build(**kw):
    return gp.build(body=None, receipts=[], speaker='Jasper', how_known='seen', now=1_790_000_000.0, **kw)


def test_without_a_situation_the_present_is_exactly_what_it_was():
    plain, explicit = _build(), _build(situated=None)
    assert plain == explicit and 'situated' not in plain
    assert gp.render(plain) == gp.render(explicit)


def test_a_situation_rides_in_the_present_and_the_gap_unknown_is_dropped_only_when_the_boot_record_is_carried():
    with_boot = _build(situated=gp.situation(now=1_790_000_000.0, waking='I was shut down cleanly; I was away for about 2.0 hours. I did not observe anything in between.'))
    assert with_boot['situated']['waking'].startswith('I was shut down cleanly')
    assert not any('how this boot began' in u for u in with_boot['unknowns'])
    without_boot = _build(situated=gp.situation(now=1_790_000_000.0))
    assert any('how this boot began' in u for u in without_boot['unknowns'])          # the boot record was not read: still unknown


def test_a_wake_state_receipt_and_a_situation_together_do_not_disturb_the_gap_unknowns():
    receipt = {'arguments': {'action': 'wake_state'}, 'success': True,
               'result': {'orientation_at_boot': {'available': True, 'shutdown_type': 'clean', 'unobserved_interval_or_bounds': {'seconds': None, 'upper_s': 7200}}}}
    present = gp.build(body=None, receipts=[receipt], speaker='Jasper', now=1_790_000_000.0,
                       situated=gp.situation(now=1_790_000_000.0, waking='I was shut down cleanly.'))
    assert any('only an upper bound' in u for u in present['unknowns'])


# --- the journal readers -------------------------------------------------------------------------------------------

def test_the_last_exchange_is_the_newest_completed_person_turn_before_now(journal):
    t = 1_790_000_000.0
    _put(journal, 'human turn', t - 500, speaker='Jasper')
    _put(journal, 'human turn', t - 300, speaker=None)
    _put(journal, 'self-directed quiet choice', t - 100, speaker='the easel')          # not a person's turn
    _put(journal, 'human turn', t - 50, speaker='Jasper', completed=False)             # the message being answered now
    got = turn_journal.last_human_exchange(before=t)
    assert got == {'at': t - 300, 'speaker': None}
    assert turn_journal.last_human_exchange(before=t - 400) == {'at': t - 500, 'speaker': 'Jasper'}
    assert turn_journal.last_human_exchange(before=t - 600) is None


def test_no_journal_means_no_last_exchange_and_no_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'absent.sqlite3')
    assert turn_journal.last_human_exchange() is None and turn_journal.recent_by_origin('brush session') == []


def test_a_rare_kind_of_row_is_found_behind_hundreds_of_newer_ones(journal):
    t = 1_790_000_000.0
    _put(journal, 'brush session', t)
    for i in range(1, 251):
        _put(journal, 'solo activity continuation', t + i)
    assert turn_journal.recent(100) and not any(r['origin'] == 'brush session' for r in turn_journal.recent(100))     # the old reader could not see it
    found = turn_journal.recent_by_origin('brush session', 5)
    assert [r['origin'] for r in found] == ['brush session']


def test_the_origin_prefix_is_literal_not_a_pattern(journal):
    t = 1_790_000_000.0
    _put(journal, 'brush session', t)
    _put(journal, 'brush session (retrospective)', t + 1)
    _put(journal, 'brushXsession', t + 2)
    assert {r['origin'] for r in turn_journal.recent_by_origin('brush session')} == {'brush session', 'brush session (retrospective)'}
    assert turn_journal.recent_by_origin('brush%') == []


def test_a_saved_painting_buried_under_solo_turns_is_on_her_record(journal, tmp_path):
    canvas = tmp_path / 'p.png'
    canvas.write_bytes(b'x')
    save = {'arguments': {'action': 'brush', 'event': 'save'}, 'success': True,
            'result': {'title': 'Blue Hour', 'saved_at': 1_789_999_000.0, 'strokes': 12, 'file': str(canvas), 'actor': 'native model in the sitting'}}
    _put(journal, 'brush session', 1_789_999_000.0, receipts=[save])
    for i in range(150):
        _put(journal, 'solo activity continuation', 1_790_000_000.0 + i)
    works = brush_journal.recent_artworks(2)
    assert len(works) == 1 and works[0]['title'] == 'Blue Hour' and works[0]['exists'] is True and works[0]['strokes'] == 12


# --- through the conversation ---------------------------------------------------------------------------------------

def _loop(prompt, speaker='Jasper'):
    import daily_tools
    llm = Mock(); llm.query_tools.return_value = ('I am here. ', []); llm.query.return_value = 'I am here.'
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('no profile in this test')), \
         patch.object(memory_agent, 'finish', lambda l, u, ctx, c, **k: ('spoken', 'done')):
        memory_agent.run(llm, prompt, speaker, how_known='seen', max_rounds=3,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                         conversation={'emit': lambda s: None})
    call = llm.query_tools.call_args or llm.query.call_args        # a greeting takes the light route (query), a task the tool route
    return call.kwargs['system']


def _present_in(system):
    """The frozen present the model was shown: a task turn carries it under its own header, a light reply inside Evidence."""
    lines = system.split('\n')
    header = next((l for l in lines if l.startswith(gp.HEADER)), None)
    if header:
        return json.loads(header[len(gp.HEADER):])
    return json.loads(next(l for l in lines if l.startswith('Evidence: '))[len('Evidence: '):])['present']


def test_the_model_is_shown_when_it_is_and_how_long_since_the_last_person_turn(journal):
    _put(journal, 'human turn', time.time() - 3 * 3600 - 120, speaker='Jasper')
    present = _present_in(_loop('how have you been?'))
    s = present['situated']
    assert s['last_exchange']['ago'] == '3 h 2 min' and s['last_exchange']['speaker_as_recorded'] == 'Jasper'
    assert s['now'] and 'this_run_began' in s


def test_the_switch_removes_it_and_leaves_the_present_as_it_was(journal, monkeypatch):
    monkeypatch.setenv('ASTRA_SITUATED', '0')
    _put(journal, 'human turn', time.time() - 3600, speaker='Jasper')
    assert 'situated' not in _present_in(_loop('how have you been?'))


def test_a_broken_journal_costs_the_situation_not_the_turn(journal, monkeypatch):
    monkeypatch.setattr(turn_journal, 'last_human_exchange', Mock(side_effect=sqlite3.OperationalError('locked')))
    system = _loop('how have you been?')
    assert 'situated' not in _present_in(system)
