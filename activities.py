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
import sqlite_conn  # sqlitewal_pkg
import time
import uuid

PATH = Path(__file__).parent / 'activities.sqlite3'

# ---- Task loop (rea study, 17 Oct 2026). Each piece is opt-in: unset or 0 = the behaviour before.
#   ASTRA_ACTIVITY_CHECK   an activity may carry a check (what result would show it done) and an
#                          owner (file[:symbol]); finish takes a verdict pass | fail | unverified.
#                          A fail keeps the activity open, records the attempt and needs a new
#                          next_step (the re-plan). A pass needs quoted evidence.
#   ASTRA_ACTIVITY_VERIFY  a pass counts as verified only when its evidence quote is found in a
#                          successful tool result of the same turn; otherwise it is stored as
#                          unverified, never as verified. An owner file gets its sha256 recorded.
#   ASTRA_ACTIVITY_PARK    an activity offered in quiet time ASTRA_ACTIVITY_PARK_AFTER (24) times with
#                          no change, or failing ASTRA_ACTIVITY_PARK_FAILS (3) checks in a row, is
#                          parked out of quiet time; any new revision brings it back (activity_park.json).
#   ASTRA_TASK_CAP         solo creations are capped: ASTRA_TASK_CAP_OPEN (40) open solo activities,
#                          ASTRA_TASK_CAP_DAY (6) new per day, ASTRA_LESSON_TASKS_DAY (3) from lessons.
#   ASTRA_LESSON_TASKS     create may carry lesson_ref (r:<rule> or m:<lesson>) linking it to a lesson.
#   ASTRA_TASK_PROGRESS    progress() counts, written once a day to activity_progress.jsonl.
#   ASTRA_TIMELINE_TASKS   (continuity P2, 17 Oct) after a change has committed here, one task_verdict moment in
#                          my timeline: a finish (pass / fail / unverified / done), a failed check, a park, and a
#                          create that carries lesson_ref. Written after the commit, never instead of it.
# Nothing here creates, schedules or finishes an activity: only her own tools do that.
SW_CHECK, SW_VERIFY, SW_PARK = 'ASTRA_ACTIVITY_CHECK', 'ASTRA_ACTIVITY_VERIFY', 'ASTRA_ACTIVITY_PARK'
SW_CAP, SW_LESSONS, SW_PROGRESS = 'ASTRA_TASK_CAP', 'ASTRA_LESSON_TASKS', 'ASTRA_TASK_PROGRESS'
SW_TIMELINE = 'ASTRA_TIMELINE_TASKS'
PARK_PATH = Path(__file__).parent / 'activity_park.json'
PROGRESS_PATH = Path(__file__).parent / 'activity_progress.jsonl'
VERDICTS = ('pass', 'fail', 'unverified')
_NOTEBOOK_TOOLS = {'list_activities', 'read_activity', 'read_activity_history', 'create_activity',
                   'update_activity', 'set_activity_review', 'finish_task'}


def task_on(switch):
    return os.environ.get(switch, '0').strip() == '1'


def _knob(name, default, lo, hi):
    try:
        return int(min(hi, max(lo, int(os.environ.get(name, default)))))
    except (TypeError, ValueError):
        return default


def _init_schema(db):   # sqlitewal_pkg: once per process (ASTRA_SQLITE_WAL); every open when off
    db.execute('CREATE TABLE IF NOT EXISTS activities (id TEXT PRIMARY KEY, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, activity TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL, UNIQUE(activity, revision))')


@contextmanager
def database():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_conn.connect(PATH, timeout=10, init=_init_schema)   # sqlitewal_pkg
    db.row_factory = sqlite3.Row
    try:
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


def create(title, purpose, participant='', actor='Astra', notebook='', next_step='', review_after_minutes=None,
           check='', owner='', lesson_ref=''):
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
    extra = {}
    if task_on(SW_CHECK):
        if check:
            extra['check'] = _text(check, 'Check', 400)
        if owner:
            extra['owner'] = _owner(owner)
    if lesson_ref and task_on(SW_LESSONS):
        extra['lesson_ref'] = _text(lesson_ref, 'Lesson reference', 80)
    if task_on(SW_CAP) and not participants:
        _cap_check(now, bool(extra.get('lesson_ref')))
    item = {'id': str(uuid.uuid4()), 'title': title, 'purpose': purpose, 'participants': participants,
            'state': 'active', 'notebook': notebook, 'next_step': next_step, 'outcome': '', 'revision': 1,
            'created_at': now, 'updated_at': now}
    item['review_at'] = _review_at(review_after_minutes, now)
    item.update(extra)
    with database() as db:
        _store(db, item, 'created', actor)
    if task_on(SW_TIMELINE) and item.get('lesson_ref'):
        _timeline_moment(item, 'created')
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


def change(identity, revision, action, notebook=None, next_step=None, outcome='', actor='Astra', review_after_minutes=None,
           verdict=None, evidence='', check=None, owner=None, receipts=()):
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
    checking = task_on(SW_CHECK)
    failed_attempt = False
    with database() as db:
        db.execute('BEGIN IMMEDIATE')
        item = _read(db, identity)
        if __import__('solo_tool_fixes').on('ASTRA_COMPLETED_ACTIVITY_FACTS') and item['state'] == 'completed':
            # ASTRA_COMPLETED_ACTIVITY_FACTS: a completed activity is said first (a stale revision on it cannot be retried)
            raise ValueError(__import__('solo_tool_fixes').completed_message(item, revision, action, outcome))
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
        if checking:
            failed_attempt = _apply_check(item, action, verdict, evidence, outcome, next_step, check, owner, receipts)
        if notebook is not None:
            item['notebook'] = notebook
        if next_step is not None:
            item['next_step'] = next_step
        if action == 'finish' and not failed_attempt:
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
        if action in ('finish', 'pause', 'resume') and not failed_attempt:
            item['review_at'] = None
        if review_after_minutes is not None:
            item['review_at'] = _review_at(review_after_minutes, item['updated_at'])
        _store(db, item, 'attempt' if failed_attempt else action, actor)
    if failed_attempt:
        item = dict(item, attempt_recorded=True,
                    note='The check failed. The activity stays open with this attempt recorded and your new next_step.')
        if task_on(SW_PARK):
            _park_after_failure(item)
    if task_on(SW_TIMELINE) and action == 'finish':
        _timeline_moment(item, 'fail' if failed_attempt else (item.get('verdict') or 'done'))
        if failed_attempt and task_on(SW_PARK):
            entry = park_book().get(item['id']) or {}
            if entry.get('parked') and entry.get('rev') == item['revision']:
                _timeline_moment(dict(item, park_reason=entry.get('reason')), 'parked', suffix='parked')
    return item


def _timeline_moment(item, outcome, suffix=''):
    """ASTRA_TIMELINE_TASKS: the change above already committed; this only remembers it (never raises)."""
    try:
        import timeline  # noqa: PLC0415
        return timeline.note_task_verdict(item, outcome, suffix=suffix)
    except Exception:  # noqa: BLE001
        return None


def _conflict_hint(item, revision):
    """2026-10-07 tools audit (ASTRA_ACTIVITY_REVISION_HINT, default on): 53 stale-revision saves in 30
    days each cost a read round. Give the current revision and a short excerpt so one retry can work.
    No rebase: nothing is merged or saved here."""
    if __import__('solo_tool_fixes').on('ASTRA_COMPLETED_ACTIVITY_FACTS'):
        return __import__('solo_tool_fixes').conflict_hint(item, revision)   # same facts, ends in a fact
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


# ---------------------------------------------------------------- task loop helpers (switches above)

def _owner(owner):
    text = _text(owner, 'Owner', 200).replace('\\', '/')
    path = text.split(':', 1)[0].strip()
    if not path or path.startswith('/') or (len(path) > 1 and path[1] == ':') or '..' in path.split('/'):
        raise ValueError('Owner must be a file inside my code folder, like fractals.py or astra_tools/fractals.py:menger_sponge.')
    return text


def _owner_sha(owner):
    if not owner:
        return ''
    import hashlib
    root = Path(__file__).parent.resolve()
    try:
        target = (root / str(owner).split(':', 1)[0].strip()).resolve()
        target.relative_to(root)
        return hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else ''
    except (OSError, ValueError):
        return ''


def _leaves(value, out, depth=0):
    if depth > 6 or len(out) > 400:
        return
    if isinstance(value, dict):
        for v in value.values():
            _leaves(v, out, depth + 1)
    elif isinstance(value, (list, tuple)):
        for v in value[:200]:
            _leaves(v, out, depth + 1)
    elif value is not None:
        out.append(str(value))


def verify_evidence(evidence, receipts):
    """ASTRA_ACTIVITY_VERIFY: is the quoted evidence in a successful tool result of this turn?"""
    quote = ' '.join(str(evidence or '').split()).casefold()
    if len(quote) < 6:
        return {'status': 'unverified', 'reason': 'the evidence quote is shorter than 6 characters'}
    for r in receipts or ():
        if not isinstance(r, dict) or not r.get('success'):
            continue
        name = str((r.get('call') or {}).get('name') or (r.get('arguments') or {}).get('action') or '')
        if name in _NOTEBOOK_TOOLS:
            continue
        leaves = []
        _leaves(r.get('result'), leaves)
        if quote in ' '.join(' '.join(leaves).split()).casefold():
            return {'status': 'verified', 'tool': name, 'quote': quote[:160], 'at': time.time()}
    return {'status': 'unverified',
            'reason': 'no successful tool result in this turn contains the quoted evidence'}


def _apply_check(item, action, verdict, evidence, outcome, next_step, check, owner, receipts):
    """ASTRA_ACTIVITY_CHECK on one change. True when a failed check was recorded (the activity stays open)."""
    if check is not None and str(check).strip():
        item['check'] = _text(check, 'Check', 400)
    if owner is not None and str(owner).strip():
        item['owner'] = _owner(owner)
    if action != 'finish':
        if verdict not in (None, ''):
            raise ValueError('A verdict goes with action finish.')
        return False
    verdict = verdict or 'unverified'
    if verdict not in VERDICTS:
        raise ValueError('Verdict must be pass, fail or unverified.')
    evidence = _text(evidence or '', 'Evidence', 600, required=False)
    attempt = {'revision': item['revision'] + 1, 'at': time.time(), 'verdict': verdict,
               'outcome': str(outcome or '')[:300], 'evidence': evidence[:300]}
    if verdict == 'fail':
        _text(outcome, 'Outcome (what the check showed)', 2000)
        if not isinstance(next_step, str) or not next_step.strip() or next_step.strip() == item.get('next_step'):
            raise ValueError('A failed check keeps the activity open. Give a new next_step: '
                             'what you will try differently next time.')
        item['attempts'] = (list(item.get('attempts') or []) + [attempt])[-20:]
        return True
    if verdict == 'pass' and not evidence:
        raise ValueError('A pass needs evidence: quote the tool result that showed the check held, '
                         'or finish with verdict unverified.')
    if task_on(SW_VERIFY):
        found = (verify_evidence(evidence, receipts) if verdict == 'pass'
                 else {'status': 'unverified', 'reason': 'no pass was claimed'})
        sha = _owner_sha(item.get('owner'))
        if sha:
            found['owner_sha256'] = sha
        item['verification'] = found
        if verdict == 'pass' and found['status'] != 'verified':
            verdict = 'unverified'
    attempt['verdict'] = verdict
    item['verdict'] = verdict
    item['attempts'] = (list(item.get('attempts') or []) + [attempt])[-20:]
    return False


def _cap_check(now, from_lesson):
    """ASTRA_TASK_CAP: refuse a new solo activity above the caps (shared ones are never capped)."""
    if __import__('her_way').on('ASTRA_NO_COUNT_CAPS'):   # audit B8: no task caps
        return
    items = [i for i in listing() if not i.get('participants')]
    open_now = [i for i in items if i.get('state') != 'completed']
    cap_open = _knob('ASTRA_TASK_CAP_OPEN', 40, 1, 1000)
    if len(open_now) >= cap_open:
        raise ValueError(f'You already keep {len(open_now)} open solo activities (limit {cap_open}). '
                         'Finish one, or continue an existing one, before starting another.')
    today = [i for i in items if now - float(i.get('created_at') or 0) < 86400]
    cap_day = _knob('ASTRA_TASK_CAP_DAY', 6, 1, 200)
    if len(today) >= cap_day:
        raise ValueError(f'You started {len(today)} solo activities in the last day (limit {cap_day}). '
                         'Continue one of them instead.')
    if from_lesson:
        cap_lessons = _knob('ASTRA_LESSON_TASKS_DAY', 3, 1, 50)
        if len([i for i in today if i.get('lesson_ref')]) >= cap_lessons:
            raise ValueError(f'You already turned {cap_lessons} lessons into activities today. '
                             'Leave this one for another day.')


def lesson_tasks_left(now=None):
    """How many more lesson-linked activities the cap allows today (large when ASTRA_TASK_CAP is off)."""
    if not task_on(SW_CAP) or __import__('her_way').on('ASTRA_NO_COUNT_CAPS'):   # audit B8
        return 99
    now = time.time() if now is None else now
    used = len([i for i in listing() if i.get('lesson_ref') and not i.get('participants')
                and now - float(i.get('created_at') or 0) < 86400])
    return max(0, _knob('ASTRA_LESSON_TASKS_DAY', 3, 1, 50) - used)


def park_book():
    try:
        data = json.loads(PARK_PATH.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _park_save(book):
    tmp = PARK_PATH.with_suffix('.tmp')
    tmp.write_text(json.dumps(book, indent=1), encoding='utf-8')
    os.replace(tmp, PARK_PATH)


def is_parked(item, book=None):
    entry = (park_book() if book is None else book).get(str(item.get('id')))
    return bool(entry and entry.get('parked') and entry.get('rev') == item.get('revision'))


def note_offered(items, now=None):
    """ASTRA_ACTIVITY_PARK: quiet time showed these activities once more. Unchanged too long = parked."""
    now = time.time() if now is None else now
    book = park_book()
    limit = _knob('ASTRA_ACTIVITY_PARK_AFTER', 24, 2, 10000)
    newly = []
    for it in items:
        entry = book.get(it['id'])
        if not entry or entry.get('rev') != it.get('revision'):
            entry = {'rev': it.get('revision'), 'offers': 0, 'parked': False}
        entry['offers'] = int(entry.get('offers') or 0) + 1
        if not entry['parked'] and entry['offers'] >= limit:
            entry.update(parked=True, at=now,
                         reason=f"offered {entry['offers']} times in quiet time with no change")
            if task_on(SW_TIMELINE):
                newly.append(dict(it, park_reason=entry['reason']))
        book[it['id']] = entry
    _park_save(book)
    for it in newly:
        _timeline_moment(it, 'parked', suffix='parked')


def _park_after_failure(item):
    limit = _knob('ASTRA_ACTIVITY_PARK_FAILS', 3, 1, 100)
    run = 0
    for attempt in reversed(item.get('attempts') or []):
        if attempt.get('verdict') != 'fail':
            break
        run += 1
    if run >= limit:
        book = park_book()
        book[item['id']] = {'rev': item['revision'], 'offers': 0, 'parked': True, 'at': time.time(),
                            'reason': f'{run} failed checks in a row'}
        _park_save(book)


def progress(now=None):
    """ASTRA_TASK_PROGRESS: where the task loop stands (counts only, no notebook text)."""
    now = time.time() if now is None else now
    items = listing()
    book = park_book()
    open_now = [i for i in items if i.get('state') != 'completed']
    attempts = [a for i in items for a in (i.get('attempts') or [])]
    done = [i for i in items if i.get('state') == 'completed']
    return {'at': round(now, 3), 'open': len(open_now),
            'active': len([i for i in items if i.get('state') == 'active']),
            'paused': len([i for i in items if i.get('state') == 'paused']),
            'completed': len(done),
            'verified': len([i for i in done if (i.get('verification') or {}).get('status') == 'verified']),
            'passed_unchecked': len([i for i in done if i.get('verdict') == 'pass' and not i.get('verification')]),
            'unverified': len([i for i in done if i.get('verdict') == 'unverified' or not i.get('verdict')]),
            'failed_attempts': len([a for a in attempts if a.get('verdict') == 'fail']),
            'with_check': len([i for i in open_now if i.get('check')]),
            'no_next_step': len([i for i in open_now if not i.get('next_step') and not i.get('participants')]),
            'parked': len([i for i in open_now if is_parked(i, book)]),
            'from_lessons': len([i for i in items if i.get('lesson_ref')])}


def record_progress(now=None, extra=None):
    """Append one progress row per day; returns it (None when today's row exists)."""
    now = time.time() if now is None else now
    day = time.strftime('%Y-%m-%d', time.localtime(now))
    rows = []
    try:
        rows = [json.loads(x) for x in PROGRESS_PATH.read_text(encoding='utf-8').splitlines()[-14:] if x.strip()]
    except (OSError, ValueError):
        rows = []
    if rows and rows[-1].get('day') == day:
        return None
    row = dict(progress(now), day=day, **(extra or {}))
    week = (rows + [row])[-8:]
    row['stalled'] = bool(len(week) >= 8 and week[-1]['open'] > week[0]['open']
                          and week[-1].get('verified', 0) <= week[0].get('verified', 0)
                          and week[-1].get('completed', 0) <= week[0].get('completed', 0))
    with PROGRESS_PATH.open('a', encoding='utf-8') as fh:
        fh.write(json.dumps(row) + '\n')
    return row
