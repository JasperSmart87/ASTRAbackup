"""Wire: Jasper's pairs command (tools/astra_ops.py pairs, ASTRA_OPS_EXTRACT_PAIRS)."""
import hashlib
import json
import sqlite3
from contextlib import closing

import pytest

from test_ops_revoke import ops


def _stores(tmp_path):
    journal, activities = tmp_path / 'turns.sqlite3', tmp_path / 'activities.sqlite3'
    snap = {'id': 'activity-1', 'revision': 1, 'title': 'Drawing', 'purpose': 'Practice drawing', 'notebook': 'note',
            'next_step': 'Continue', 'state': 'active', 'outcome': '', 'created_at': 90.0, 'updated_at': 100.0}
    with closing(sqlite3.connect(activities)) as db, db:
        db.execute('CREATE TABLE events (id TEXT PRIMARY KEY, activity TEXT, revision INTEGER, data TEXT)')
        event = {'id': 'event-1', 'activity': 'activity-1', 'revision': 1, 'action': 'created', 'at': 100.0, 'snapshot': snap}
        db.execute('INSERT INTO events VALUES (?,?,?,?)', ('event-1', 'activity-1', 1, json.dumps(event)))
    receipt = {'arguments': {'action': 'create_activity'},
               'tool_arguments': {'title': 'Drawing', 'purpose': 'Practice drawing'}, 'success': True, 'result': snap}
    turn = {'id': 'turn-1', 'at': 99.0, 'updated_at': 110.0, 'origin': 'human turn', 'completed': True,
            'request': 'Please keep working on the drawing.', 'receipts': [receipt]}
    with closing(sqlite3.connect(journal)) as db, db:
        db.execute('CREATE TABLE turns (id TEXT PRIMARY KEY, at REAL, data TEXT)')
        db.execute('INSERT INTO turns VALUES (?,?,?)', ('turn-1', 99.0, json.dumps(turn)))
    return journal, activities


def _digest(*paths):
    return [hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]


def test_pairs_print_and_never_change_her_stores(tmp_path, capsys):
    journal, activities = _stores(tmp_path)
    before = _digest(journal, activities)
    assert ops().main(['pairs', '--journal', str(journal), '--activities', str(activities)]) == 0
    captured = capsys.readouterr()
    lines = [json.loads(l) for l in captured.out.splitlines()]
    assert len(lines) == 1 and lines[0]['evidence']['event_id'] == 'event-1'
    assert json.loads(captured.err.splitlines()[0]) == {'pairs': 1}
    assert _digest(journal, activities) == before


def test_out_file_and_held_out_split(tmp_path, capsys):
    journal, activities = _stores(tmp_path)
    out = tmp_path / 'export' / 'pairs.jsonl'
    out.parent.mkdir()
    assert ops().main(['pairs', '--journal', str(journal), '--activities', str(activities),
                       '--out', str(out), '--held-out', '100']) == 0
    rows = [json.loads(l) for l in out.read_text(encoding='utf-8').splitlines()]
    assert [r['split'] for r in rows] == ['held_out']


def test_refuses_to_write_inside_the_project(tmp_path, capsys):
    journal, activities = _stores(tmp_path)
    mod = ops()
    assert mod.main(['pairs', '--journal', str(journal), '--activities', str(activities),
                     '--out', str(mod.PROJECT / 'pairs.jsonl')]) == 2


def test_switch_off_refuses(tmp_path, monkeypatch, capsys):
    journal, activities = _stores(tmp_path)
    monkeypatch.setenv('ASTRA_OPS_EXTRACT_PAIRS', '0')
    assert ops().main(['pairs', '--journal', str(journal), '--activities', str(activities)]) == 2
    assert capsys.readouterr().out == ''
