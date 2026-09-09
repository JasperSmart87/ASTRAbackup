"""Durable evidence for actual model turns, actions, and outcomes."""
import json
from pathlib import Path
import sqlite3
import time
import uuid
import os
from contextlib import closing

PATH = Path(__file__).with_name('turn_journal.sqlite3')


def record(speaker, request, response, receipts, origin='human turn', completed=True):
    item = {'id': str(uuid.uuid4()), 'at': time.time(), 'speaker': speaker or None,
            'request': request, 'response': response, 'receipts': receipts,
            'source': 'Astra live tool turn', 'origin': origin, 'completed': completed, 'process_id': os.getpid()}
    PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(PATH, timeout=10)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
        db.execute('INSERT INTO turns VALUES (?,?,?)', (item['id'], item['at'], json.dumps(item)))
    return item['id']


def checkpoint(identity, receipts, response=None, completed=False, speech_completion=None):
    with closing(sqlite3.connect(PATH, timeout=10)) as db, db:
        row = db.execute('SELECT data FROM turns WHERE id=?', (identity,)).fetchone()
        if not row:
            raise ValueError('Turn journal entry was not found.')
        item = json.loads(row[0])
        item.update(receipts=receipts, completed=completed, updated_at=time.time())
        if speech_completion is not None:
            item['speech_completion'] = speech_completion
        if response is not None:
            item['response'] = response
        db.execute('UPDATE turns SET data=? WHERE id=?', (json.dumps(item), identity))


def recover_interrupted():
    """Close receipts left by an earlier process. Never replay the actions."""
    if not PATH.exists():
        return 0
    recovered = 0
    with closing(sqlite3.connect(PATH, timeout=10)) as db, db:
        for identity, payload in db.execute('SELECT id,data FROM turns').fetchall():
            item = json.loads(payload)
            if item.get('completed', True) or item.get('process_id') == os.getpid():
                continue
            item.update(completed=True, interrupted=True, updated_at=time.time(),
                        response='The process stopped before this turn finished. Recorded actions are retained.')
            db.execute('UPDATE turns SET data=? WHERE id=?', (json.dumps(item), identity))
            recovered += 1
    return recovered


def recent(limit=20):
    if not PATH.exists():
        return []
    with closing(sqlite3.connect(PATH, timeout=10)) as db:
        return [json.loads(row[0]) for row in db.execute(
            'SELECT data FROM turns ORDER BY at DESC LIMIT ?', (min(100, max(1, int(limit))),))]


def replay(limit=12):
    """Index executed-action episodes once. This does not award learning credit."""
    if not PATH.exists():
        return {'indexed': 0, 'failures': 0}
    import memory_catalog
    indexed = failures = 0
    with closing(sqlite3.connect(PATH, timeout=10)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS replayed (turn_id TEXT PRIMARY KEY, memory_id TEXT, at REAL)')
        rows = db.execute('SELECT t.data FROM turns t LEFT JOIN replayed r ON r.turn_id=t.id '
                          'WHERE r.turn_id IS NULL ORDER BY t.at LIMIT ?', (limit,)).fetchall()
        for row in rows:
            event = json.loads(row[0])
            if not event.get('completed', True):
                continue
            actions = []
            for receipt in event['receipts']:
                name = receipt.get('arguments', {}).get('action') or receipt.get('call', {}).get('name')
                if name in ('use_other_tools', None):
                    continue
                result = receipt.get('result', {})
                action = {'tool': name, 'success': receipt.get('success') is True,
                          'arguments': receipt.get('tool_arguments', receipt.get('arguments', {}))}
                if action['success']:
                    action['result'] = result
                else:
                    action['error'] = receipt.get('error', 'Unspecified failure')
                    failures += 1
                actions.append(action)
            identity = None
            if actions:
                payload = {'at': event['at'], 'episode_id': event['id'], 'speaker': event['speaker'],
                           'request': event['request'], 'actions': actions,
                           'kind': 'recorded tool outcomes', 'confidence': 'execution receipts',
                           'learning_credit': 'not evaluated'}
                # A stable locator makes a retry after an interrupted replay idempotent.
                identity = memory_catalog.capture('daily_actions', event['id'], payload,
                    'Recorded Astra action episode. ' + json.dumps(payload, ensure_ascii=False))
                indexed += 1
            db.execute('INSERT INTO replayed VALUES (?,?,?)', (event['id'], identity, time.time()))
    return {'indexed': indexed, 'failures': failures}
