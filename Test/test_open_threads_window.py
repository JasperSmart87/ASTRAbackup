"""Open-thread window and eligibility (Wren, 20 Oct 2026). Isolated files; nothing live."""
import json
import time
from unittest.mock import Mock, patch

import pytest

import activities
import daily_agenda
import open_threads as ot
import resources
import turn_journal
import waking_mind


@pytest.fixture(autouse=True)
def iso(tmp_path, monkeypatch):
    monkeypatch.setattr(ot, 'STORE', str(tmp_path / 'threads.json'))
    monkeypatch.setattr(ot, 'WS', str(tmp_path / 'ws'))
    monkeypatch.setattr(ot, '_last_scan', [0.0])
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(waking_mind, 'is_asleep', lambda: False)
    monkeypatch.setattr(resources, 'pressures', lambda *a, **k: [])
    for s in ('ASTRA_OPEN_THREADS', 'ASTRA_OPEN_THREADS_DAYS', 'ASTRA_OPEN_THREADS_ELIGIBLE', 'ASTRA_FREE_CHOICE_CADENCE'):
        monkeypatch.delenv(s, raising=False)
    return tmp_path


def _artifact(tmp_path, name, ts):
    d = tmp_path / 'ws' / 'paper_archive' / 'p1' / 'artifacts'
    d.mkdir(parents=True, exist_ok=True)
    (d / (name + '.json')).write_text(json.dumps({'name': name, 'status': 'failed', 'attempts': 1,
        'timestamp': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(ts)),
        'run_output': 'File "C:\\x\\exp.py", line 7, in <module>\nAttributeError: boom'}), encoding='utf-8')


def test_window_archives_old_keeps_recent_and_rescan_does_not_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_OPEN_THREADS_DAYS', '7')
    _artifact(tmp_path, 'betti', time.time() - 86400)
    _artifact(tmp_path, 'old_curio', time.time() - 30 * 86400)
    ot.scan(force=True)
    assert [t['key'] for t in ot.open_list()] == ['experiment:betti']
    assert ot.load()['experiment:old_curio']['state'] == 'archived'
    ot.scan(force=True)
    assert len(ot.open_list()) == 1 and ot.load()['experiment:old_curio']['state'] == 'archived'
    assert 'Open threads in my own work (failed runs not yet run clean or dropped by me): 1.' in ot.facts_line()


def test_existing_old_open_threads_are_archived_not_deleted(monkeypatch):
    ot.record('experiment:x', 'experiment x', 'ValueError: v', 'experiment', time.time() - 20 * 86400)
    assert len(ot.open_list()) == 1
    monkeypatch.setenv('ASTRA_OPEN_THREADS_DAYS', '7')
    ot.scan(force=True)
    assert ot.open_list() == [] and ot.load()['experiment:x']['state'] == 'archived'


def test_offer_parks_after_n_offers_without_a_new_attempt(monkeypatch):
    monkeypatch.setenv('ASTRA_ACTIVITY_PARK_AFTER', '2')
    ot.record('code:t.py', 'my test t.py', 'AssertionError', 'run_python', time.time() - 60)
    assert ot.offer() and ot.offer() and ot.offer() == []
    ot.record('code:t.py', 'my test t.py', 'AssertionError', 'run_python', time.time())
    assert ot.offer()[0]['attempts'] == 2


def test_free_choice_lists_open_threads_beside_activities(monkeypatch):
    monkeypatch.setenv('ASTRA_OPEN_THREADS', '1')
    monkeypatch.setenv('ASTRA_OPEN_THREADS_ELIGIBLE', '1')
    ot.record('experiment:betti', 'experiment betti', 'File "e.py", line 7\nAttributeError: boom', 'experiment', time.time() - 60)
    prompts = []
    with patch.object(daily_agenda.memory_agent, 'run', side_effect=lambda llm, p, **k: (prompts.append(p), ('ok', []))[1]):
        daily_agenda.step(Mock(), now=time.time() + 5, allow_discovery=True)
    assert prompts and 'open_threads_of_mine' in prompts[0] and 'AttributeError: boom' in prompts[0]
