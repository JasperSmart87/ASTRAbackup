"""Durable shared activities and notebook revisions; no second task scheduler.

Saved notes are authored content, not automatically verified observations.
Each successful mutation and its event commit in one SQLite transaction.
"""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import time
import uuid

PATH = Path(__file__).parent / 'activities.sqlite3'


@contextmanager
def database():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(PATH), timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute('CREATE TABLE IF NOT EXISTS activities (id TEXT PRIMARY KEY, data TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, activity TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL, UNIQUE(activity, revision))')
        with db:
            yield db
    finally:
        db.close()


def _text(value, label, maximum, required=True):
    if not isinstance(value, str) or len(value) > maximum or (required and not value.strip()):
        raise ValueError(f'{label} must be text of 1 to {maximum} characters.' if required
                         else f'{label} must be text of at most {maximum} characters.')
    return value.strip()


def _read(db, identity):
    row = db.execute('SELECT data FROM activities WHERE id=?', (str(identity),)).fetchone()
    if row is None:
        raise ValueError('Activity not found. List activities and choose its ID.')
    return json.loads(row['data'])


def _store(db, item, action, actor):
    event = {'id': str(uuid.uuid4()), 'activity': item['id'], 'revision': item['revision'],
             'at': time.time(), 'action': action, 'actor': actor, 'snapshot': item}
    db.execute('INSERT INTO events VALUES (?,?,?,?)',
               (event['id'], item['id'], item['revision'], json.dumps(event)))
    db.execute('INSERT INTO activities VALUES (?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',
               (item['id'], json.dumps(item)))


def create(title, purpose, participant='', actor='Astra'):
    title = _text(title, 'Title', 120)
    purpose = _text(purpose, 'Purpose', 1000)
    participants = []
    if participant:
        import person_memory
        person = person_memory.profile(participant)
        if not person.get('person_id'):
            raise ValueError('Register this participant in People first.')
        participants = [{'id': person['person_id'], 'name': person['canonical_name']}]
    now = time.time()
    item = {'id': str(uuid.uuid4()), 'title': title, 'purpose': purpose, 'participants': participants,
            'state': 'active', 'notebook': '', 'next_step': '', 'outcome': '', 'revision': 1,
            'created_at': now, 'updated_at': now}
    with database() as db:
        _store(db, item, 'created', actor)
    return item


def get(identity):
    with database() as db:
        return _read(db, identity)


def listing(participant=''):
    # Do not create a state file merely because the idle prompt asks for context.
    if not PATH.exists():
        return []
    with database() as db:
        items = [json.loads(row['data']) for row in db.execute('SELECT data FROM activities')]
    if participant:
        import person_memory
        identity = person_memory.profile(participant).get('person_id')
        items = [i for i in items if any(p['id'] == identity for p in i['participants'])]
    return sorted(items, key=lambda i: i['updated_at'], reverse=True)


def change(identity, revision, action, notebook=None, next_step=None, outcome='', actor='Astra'):
    if isinstance(revision, bool) or not isinstance(revision, int):
        raise ValueError('Read the activity first and use its integer revision.')
    if action not in ('save', 'pause', 'resume', 'finish'):
        raise ValueError('Choose save, pause, resume, or finish.')
    if notebook is not None:
        notebook = _text(notebook, 'Notebook', 50000, required=False)
    if next_step is not None:
        next_step = _text(next_step, 'Next step', 1000, required=False)
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        item = _read(db, identity)
        if item['revision'] != revision:
            raise ValueError('The activity changed. Read the current version before saving; your edit was not applied. '
                             'For read_activity, supply identity only and omit revision to avoid reading an old snapshot.')
        if item['state'] == 'completed':
            raise ValueError('This activity is completed. Start a new activity for further work.')
        if action == 'resume' and item['state'] != 'paused':
            raise ValueError('Only a paused activity can resume.')
        if action == 'pause' and item['state'] != 'active':
            raise ValueError('Only an active activity can pause.')
        if notebook is not None:
            item['notebook'] = notebook
        if next_step is not None:
            item['next_step'] = next_step
        if action == 'finish':
            item['outcome'] = _text(outcome, 'Outcome', 2000)
            if not item['notebook']:
                raise ValueError('Save a notebook artifact before finishing.')
            item['state'] = 'completed'
            item['next_step'] = ''
        elif action == 'pause':
            item['state'] = 'paused'
        elif action == 'resume':
            item['state'] = 'active'
        item['revision'] += 1
        item['updated_at'] = time.time()
        _store(db, item, action, actor)
    return item


def history(identity):
    with database() as db:
        _read(db, identity)
        return [json.loads(row['data']) for row in db.execute(
            'SELECT data FROM events WHERE activity=? ORDER BY revision', (identity,))]


def context(participant=''):
    items = [i for i in listing(participant) if i['state'] != 'completed'][:2]
    return '\n'.join('Saved activity ' + i['id'] + ': ' + i['title'] + ' (' + i['state']
                     + '). Next saved step: ' + (i['next_step'] or 'not chosen')[:160] for i in items)


def tool(action='list', identity='', revision=0, title='', purpose='', participant='',
         notebook=None, next_step=None, outcome=''):
    if action == 'list':
        return json.dumps([{k:v for k,v in i.items() if k != 'notebook'} for i in listing(participant)])
    if action == 'read':
        return json.dumps(get(identity))
    if action == 'create':
        return json.dumps(create(title, purpose, participant))
    return json.dumps(change(identity, revision, action, notebook, next_step, outcome))
