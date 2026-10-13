"""Durable shared activities and notebook revisions; no second task scheduler.

Saved notes are authored content, not automatically verified observations.
Each successful mutation and its event commit in one SQLite transaction.
"""
from contextlib import contextmanager
import json
import math
import os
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


def _review_at(minutes, now):
    if minutes is None:
        return None
    if (isinstance(minutes, bool) or not isinstance(minutes, (int, float))
            or not math.isfinite(minutes) or not 0 <= minutes <= 43200):
        raise ValueError('Review delay must be 0 to 43200 minutes; 0 clears it.')
    return now + minutes * 60 if minutes else None


def ready_for_review(item, now):
    """An invitation to reconsider, never an automatic resume."""
    due = item.get('review_at')
    if item.get('participants') or not item.get('next_step'):
        return False
    if due is not None and (isinstance(due, bool) or not isinstance(due, (int, float))
                            or not math.isfinite(due) or due > now):
        return False
    return item.get('state') == 'active' or (item.get('state') == 'paused' and due is not None)


def create(title, purpose, participant='', actor='Astra', notebook='', next_step='', review_after_minutes=None):
    title = _text(title, 'Title', 120)
    purpose = _text(purpose, 'Purpose', 1000)
    notebook = _text(notebook, 'Notebook', 50000, required=False)
    next_step = _text(next_step, 'Next step', 1000, required=False)
    participants = []
    if participant:
        import person_memory
        person = person_memory.profile(participant)
        if not person.get('person_id'):
            raise ValueError('Register this participant in People first.')
        participants = [{'id': person['person_id'], 'name': person['canonical_name']}]
    now = time.time()
    item = {'id': str(uuid.uuid4()), 'title': title, 'purpose': purpose, 'participants': participants,
            'state': 'active', 'notebook': notebook, 'next_step': next_step, 'outcome': '', 'revision': 1,
            'created_at': now, 'updated_at': now}
    item['review_at'] = _review_at(review_after_minutes, now)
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


def change(identity, revision, action, notebook=None, next_step=None, outcome='', actor='Astra', review_after_minutes=None):
    if isinstance(revision, bool) or not isinstance(revision, int):
        raise ValueError('Read the activity first and use its integer revision.')
    if action not in ('save', 'pause', 'resume', 'finish'):
        raise ValueError('Choose save, pause, resume, or finish.')
    if review_after_minutes is not None:
        _review_at(review_after_minutes, time.time())
        if action == 'finish' and review_after_minutes:
            raise ValueError('A completed activity cannot schedule a review.')
    if notebook is not None:
        notebook = _text(notebook, 'Notebook', 50000, required=False)
    if next_step is not None:
        next_step = _text(next_step, 'Next step', 1000, required=False)
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        item = _read(db, identity)
        if item['revision'] != revision:
            if os.environ.get('ASTRA_ACTIVITY_REVISION_HINT', '1') != '0':
                raise ValueError(_conflict_hint(item, revision))
            raise ValueError('The activity changed. Read the current version before saving; your edit was not applied. '
                             'For read_activity, supply identity only and omit revision to avoid reading an old snapshot.')
        if item['state'] == 'completed':
            raise ValueError('This activity is completed. Start a new activity for further work.')
        if action == 'resume' and item['state'] != 'paused':
            raise ValueError('Only a paused activity can resume.')
        if action == 'pause' and item['state'] not in ('active', 'paused'):
            raise ValueError('Only an active or paused activity can pause.')
        if (action == 'pause' and item['state'] == 'paused'
                and notebook in (None, item['notebook'])
                and next_step in (None, item['next_step'])
                and review_after_minutes in (None, 0) and item.get('review_at') is None):
            return dict(item, unchanged=True)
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
        if action in ('finish', 'pause', 'resume'):
            item['review_at'] = None
        if review_after_minutes is not None:
            item['review_at'] = _review_at(review_after_minutes, item['updated_at'])
        _store(db, item, action, actor)
    return item


def _conflict_hint(item, revision):
    """2026-10-07 tools audit (ASTRA_ACTIVITY_REVISION_HINT, default on): 53 stale-revision saves in 30
    days each cost a read round. Give the current revision and a short excerpt so one retry can work.
    No rebase: nothing is merged or saved here."""
    notebook = str(item.get('notebook') or '')
    excerpt = notebook if len(notebook) <= 400 else notebook[:120] + ' ... ' + notebook[-260:]
    return (f"The activity changed: revision {revision} is stale; current_revision is {item['revision']}. "
            f'Your edit was not applied. Current notebook ({len(notebook)} characters): "{excerpt}". '
            f"Current next_step: \"{str(item.get('next_step') or '')[:160]}\". "
            f"To save, call update_activity again with revision {item['revision']} and the full notebook text "
            'to keep (a save replaces the whole notebook).')


def history(identity):
    with database() as db:
        _read(db, identity)
        return [json.loads(row['data']) for row in db.execute(
            'SELECT data FROM events WHERE activity=? ORDER BY revision', (identity,))]


def context(participant=''):
    items = [i for i in listing(participant) if i['state'] != 'completed'][:2]
    return '\n'.join('Saved activity ' + i['id'] + ': ' + i['title'] + ' (' + i['state']
                     + '). Next saved step: ' + (i['next_step'] or 'not chosen')[:160] for i in items)


def review_context(now=None):
    """Only due personal intentions belong in an unprompted waking beat."""
    now = time.time() if now is None else now
    items = [i for i in listing() if ready_for_review(i, now)]
    items.sort(key=lambda i: (i.get('review_at') or i['updated_at'], i['id']))
    return '\n'.join(i['title'] + ': ' + i['next_step'][:160] for i in items[:2])


def tool(action='list', identity='', revision=0, title='', purpose='', participant='',
         notebook=None, next_step=None, outcome='', review_after_minutes=None):
    if action == 'list':
        return json.dumps([{k:v for k,v in i.items() if k != 'notebook'} for i in listing(participant)])
    if action == 'read':
        return json.dumps(get(identity))
    if action == 'evidence':
        import activity_evidence
        return json.dumps(activity_evidence.trace(identity))
    if action == 'create':
        return json.dumps(create(title, purpose, participant,
                                 notebook=notebook if notebook is not None else '',
                                 next_step=next_step if next_step is not None else '',
                                 review_after_minutes=review_after_minutes))
    return json.dumps(change(identity, revision, action, notebook, next_step, outcome,
                             review_after_minutes=review_after_minutes))
