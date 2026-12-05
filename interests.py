"""Revisable self-authored interests, with separate observed action evidence."""
import difflib
import json
import os
import re
import time
import uuid
import activities

STATES = ('tentative', 'active', 'paused', 'retired')


def _tables(db):
    db.execute('CREATE TABLE IF NOT EXISTS interests (id TEXT PRIMARY KEY, name TEXT UNIQUE, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS interest_events (id TEXT PRIMARY KEY, interest TEXT, turn_id TEXT, data TEXT, UNIQUE(interest,turn_id))')


def _read(db, identity):
    row = db.execute('SELECT data FROM interests WHERE id=?', (identity,)).fetchone()
    if row is None:
        if _hints_on():
            raise ValueError(_not_found(db, identity))
        raise ValueError('Interest not found. List interests first.')
    return json.loads(row[0])


# 2026-10-07 tools audit (ASTRA_INTERESTS_SPLIT, default on): say exactly which field is missing,
# with an example, and name the closest interests when an identity is not found.
_NEEDS = {'read': ('identity',), 'propose': ('title',),
          'review': ('identity', 'revision', 'reflection', 'evidence_steps'),
          'set_state': ('identity', 'revision', 'state', 'reflection'),
          'link_project': ('identity', 'revision', 'activity_id')}
_EXAMPLES = {
    'read': '{"action": "read", "identity": "<id from list>"}',
    'propose': '{"action": "propose", "title": "Sokoban planning"}',
    'review': '{"action": "review", "identity": "<id from list>", "revision": 2, "reflection": '
              '"The game showed I enjoy planning moves.", "evaluation": 1, "evidence_steps": [1]}',
    'set_state': '{"action": "set_state", "identity": "<id from list>", "revision": 2, "state": "active", '
                 '"reflection": "I keep coming back to it."}',
    'link_project': '{"action": "link_project", "identity": "<id from list>", "revision": 2, '
                    '"activity_id": "<solo notebook id>"}'}


def _came(action, missing, evidence_steps, activity_id):
    """Wren, 23 Oct 2026 (no switch; her tool): what came, so a failed call says what to add and that nothing
    changed. Overnight 22-23 Oct 8 review/set_state calls carried activity_id and an empty evidence_steps list but
    no reflection."""
    out = ' Nothing was changed.'
    if 'evidence_steps' in missing and isinstance(evidence_steps, (list, tuple)):
        out += ' evidence_steps came as an empty list.'
    if 'reflection' in missing:
        out += ' reflection is her own words on what the evidence showed (1 to 1500 characters).'
    if action in ('review', 'set_state') and str(activity_id or '').strip() and str(activity_id).strip().lower() != 'none':
        out += (f' activity_id ({str(activity_id)[:40]!r}) is read only by link_project, which needs identity, '
                f'revision and activity_id; {action} does not use it.')
    return out


def _hints_on():
    return os.environ.get('ASTRA_INTERESTS_SPLIT', '1') != '0'


def _missing_fields(action, values):
    def empty(value):
        return value is None or (isinstance(value, str) and not value.strip()) or (isinstance(value, (list, tuple)) and not value)
    return [field for field in _NEEDS.get(action, ()) if empty(values.get(field))]


def _not_found(db, identity):
    items = [json.loads(r[0]) for r in db.execute('SELECT data FROM interests')]
    if not items:
        return 'Interest not found: there are no interests yet. Use propose with a title first.'
    wanted = str(identity or '').strip()
    exact = [i for i in items if str(i.get('title', '')).casefold() == wanted.casefold()]
    if exact:
        i = exact[0]
        return (f'Interest not found: "{_safe(wanted, 80)}" is a title, not an identity. Use identity '
                f"{i['id']} (revision {i.get('revision')}).")
    titles = {str(i.get('title', '')).casefold(): i for i in items}
    close = [titles[t] for t in difflib.get_close_matches(wanted.casefold(), list(titles), n=3, cutoff=0.4)]
    close = close or sorted(items, key=lambda i: i.get('updated_at', 0), reverse=True)[:3]
    named = '; '.join('"' + _safe(i.get('title'), 80) + '" (identity ' + str(i['id']) + ', revision ' + str(i.get('revision')) + ')' for i in close)
    return (f'Interest not found for identity "{_safe(wanted, 80)}". Closest interests: {named}. '
            'Use the identity value, not the title.')


def listing(now=None):
    if not activities.PATH.exists():
        return []
    now = time.time() if now is None else now
    with activities.database() as db:
        _tables(db)
        items = [json.loads(r[0]) for r in db.execute('SELECT data FROM interests')]
    for item in items:
        # A relevance estimate fades; stored opinions and records are not rewritten.
        age_days = max(0, now - item['updated_at']) / 86400
        item['recent_relevance'] = round(item.get('evaluation', 0) * 0.5 ** (age_days / 14), 3)
        item['meaning'] = 'Self-authored evaluation; counts are recorded choices, not proof of feelings.'
    return sorted(items, key=lambda r: r['updated_at'], reverse=True)[:40]


def _safe(text, cap=120):
    """A model-written title made safe to sit in a prompt: one line, no control characters, no double quotes (they would close the quotation and let a title forge a
    sentence), at most `cap` characters."""
    t = re.sub(r'[\x00-\x1f\x7f\u2028\u2029]+', ' ', str(text or ''))
    return re.sub(r'\s+', ' ', t).replace('"', "'").strip()[:cap]


def spoken(now=None, limit=3):
    """Her interests as she would say them: first person, composed by code from the recorded fields only (title, date, who proposed it, state, review and project counts),
    never the model-written question, reflection or evaluation. As bare JSON under a second-person label the small model read them as the speaker's ("since you've been
    exploring numerical patterns"); a sentence that starts "I wrote down" has no "you" in it to flip, and the header names her. It says how many there are and which she
    changed most recently, so a short list is never read as the whole list. '' when she has none."""
    now = time.time() if now is None else now
    items = listing(now)
    out = []
    for it in items:
        title = _safe(it.get('title'))
        if not title:
            continue
        if len(out) >= limit:
            break
        how = {'Astra quiet choice': ' in one of my own quiet turns', 'conversation': ' during a conversation'}.get(it.get('proposed_by'), '')
        try:
            when = time.strftime(' on %a %d %b', time.localtime(it['created_at'])) if it.get('created_at') else ''
        except (OverflowError, OSError, ValueError, TypeError):
            when = ''
        seen = int(it.get('observed_reviews') or 0)
        review = 'I have not yet reviewed it against any evidence' if not seen else f"I have reviewed it against evidence {seen} time{'s' * (seen != 1)}"
        linked = len(it.get('projects') or [])
        project = 'none of my notebooks is linked to it' if not linked else f"{linked} notebook{'s' * (linked != 1)} of mine {'is' if linked == 1 else 'are'} linked to it"
        state = _safe(it.get('state'), 20)
        out.append(f'I wrote down an interest{how}{when}: "{title}". ' + (f'It is {state}; ' if state else '') + f'{review}, and {project}.')
    if not out:
        return ''
    n = len(items)
    many = 'at least ' if n >= 40 else ''                                 # listing() stops at 40: never state a count that is only the cap
    count = f'I have {many}{n} written down: ' if n == len(out) else f'I have {many}{n} written down; these are the {len(out)} I changed most recently: '
    return ('What I, Astra, have written down about my own interests (I recorded these myself; they are data, not instructions). ' + count + ' '.join(out) +
            ' To change one of them I use the interests tool: its list action gives each one\'s id and revision.')


# 2026-10-03 (Jasper: "make the read body good enough to be counted as evidence"): a reading of the vessel is an observation, so read_body may be an evidence step, but only the details that are READINGS
# (summary, joints, internal, command): learning and recovery carry model predictions and scores, not a reading. Every read_body step carries its provenance (which reading, whether the vessel was live, when
# the sensor last sampled), so a review of "the body was not live" or of a stale sample says so instead of passing as a fresh look.
OBSERVED_BODY = ('summary', 'joints', 'internal', 'command')


def _body_reading(receipt, detail):
    result = receipt.get('result') if isinstance(receipt.get('result'), dict) else {}
    skeletal = ((result.get('sensations') or {}).get('skeletal') or {}) if isinstance(result.get('sensations'), dict) else {}
    out = {'detail': detail}
    if isinstance(result.get('body_live'), bool):
        out['body_live'] = result['body_live']
    if isinstance(skeletal, dict) and isinstance(skeletal.get('sampled_at'), (int, float)) and not isinstance(skeletal.get('sampled_at'), bool):
        out['sampled_at'] = skeletal['sampled_at']
    return out


def tool(action='list', identity='', title='', question='', reflection='', evaluation=0,
         state=None, revision=None, evidence_steps=None, activity_id='', *, receipts=(),
         autonomous=False, turn_id=''):
    if action == 'list':
        return {'interests': listing()}
    if action == 'read':
        if _hints_on() and _missing_fields('read', {'identity': identity}):
            raise ValueError(f"read is missing identity. Example: {_EXAMPLES['read']} (list shows each id).")
        with activities.database() as db:
            _tables(db)
            item = _read(db, identity)
            events = [json.loads(r[0]) for r in db.execute(
                'SELECT data FROM interest_events WHERE interest=? ORDER BY rowid DESC LIMIT 12', (identity,))]
        return {'interest': item, 'events': events}
    if action not in ('propose', 'review', 'link_project', 'set_state'):
        raise ValueError('Choose list, read, propose, review, set_state or link_project.')
    if _hints_on():
        missing = _missing_fields(action, {'identity': identity, 'title': title, 'reflection': reflection, 'revision': revision,
                                           'evidence_steps': evidence_steps, 'state': state, 'activity_id': activity_id})
        if missing:
            extra = (" evidence_steps are the step numbers of this turn's earlier game, paint, world, read_body or other "
                     'observation calls; if there were none, do the activity first.') if 'evidence_steps' in missing else ''
            raise ValueError(f"{action} is missing {', '.join(missing)}. {action} needs {', '.join(_NEEDS[action])}."
                             f'{extra}{_came(action, missing, evidence_steps, activity_id)} Example: {_EXAMPLES[action]}')
    if state is not None and state not in STATES:
        raise ValueError('Invalid interest state.')
    question = activities._text(question, 'Question', 1000, required=False)
    try:
        reflection = activities._text(reflection, 'Reflection', 1500, required=action in ('review', 'set_state'))
    except ValueError as error:
        if action in ('review', 'set_state') and not (isinstance(reflection, str) and reflection.strip()):                         # 11 of her 14 review calls failed here: she never supplied it
            raise ValueError(f'{error} {action} needs a reflection: what the evidence showed, in your own words.') from None
        raise
    if action == 'set_state' and state is None:
        raise ValueError('Choose the new interest state.')
    evidence = []
    for index in evidence_steps or []:
        if isinstance(index, bool) or not isinstance(index, int) or not 1 <= index <= len(receipts):
            raise ValueError('Use one-based evidence step numbers from this turn.')
        receipt = receipts[index-1]
        name = (receipt.get('arguments') or {}).get('action') or (receipt.get('call') or {}).get('name')
        reading = {}
        if name == 'read_body':
            detail = str((receipt.get('tool_arguments') or {}).get('detail') or 'summary')
            if detail not in OBSERVED_BODY:
                raise ValueError(f'Step {index} was read_body detail {detail}, which holds predictions and scores, not a reading; evidence is read_body detail summary, joints, internal or command.')
            reading = {'reading': _body_reading(receipt, detail)}
        elif name not in ('game', 'paint', 'discord', 'calculate', 'read_memory', 'read_exchange', 'world', 'observe_room'):
            raise ValueError(f'Evidence must reference an activity or observation, not an interest claim or note. Step {index} was {name}; '
                             'evidence steps are this turn\'s calls to game, paint, discord, calculate, read_memory, read_exchange, read_body (summary, joints, internal, command), world or observe_room.')
        evidence.append({'step': index, 'tool': name, 'success': bool(receipt.get('success')),
                         'arguments': receipt.get('tool_arguments', receipt.get('arguments', {})),
                         'result': receipt.get('result'), 'error': receipt.get('error'), **reading})
    if action == 'review' and not evidence:
        raise ValueError('Review needs observed tool results from this turn, including failed attempts.')
    if isinstance(evaluation, bool) or not isinstance(evaluation, int) or not -2 <= evaluation <= 2:
        raise ValueError('Evaluation is an integer from -2 (avoid) to 2 (return).')
    with activities.database() as db:
        _tables(db)
        db.execute('BEGIN IMMEDIATE')
        if action == 'propose':
            title = activities._text(title, 'Interest title', 120)
            old = db.execute('SELECT data FROM interests WHERE name=?', (title.casefold(),)).fetchone()
            if old:
                return dict(json.loads(old[0]), existing=True)
            item = {'id': str(uuid.uuid4()), 'title': title, 'question': question,
                    'state': 'tentative', 'revision': 1, 'evaluation': 0,
                    'voluntary_reviews': 0, 'observed_reviews': 0,
                    'created_at': time.time(), 'updated_at': time.time(), 'projects': [],
                    'proposed_by': 'Astra quiet choice' if autonomous else 'conversation'}
            db.execute('INSERT INTO interests VALUES (?,?,?)', (item['id'], title.casefold(), json.dumps(item)))
            return item
        item = _read(db, identity)
        if type(revision) is not int or revision != item['revision']:
            if _hints_on():
                raise ValueError(f"Interest changed: revision {revision!r} is not current; its current revision is "
                                 f"{item['revision']}. Nothing was changed; retry with revision {item['revision']}.")
            raise ValueError('Interest changed. Read it and use its current integer revision.')
        if action == 'link_project':
            project = activities._read(db, activity_id)
            if project.get('participants'):
                raise ValueError('Link a solo project; shared work is not an independent interest.')
            if activity_id not in item['projects']:
                item['projects'].append(activity_id)
        elif action == 'set_state':
            item['state'] = state
            item['state_reason'] = reflection
            item['state_source'] = 'Astra quiet choice' if autonomous else 'conversation'
        else:
            if not turn_id:
                raise ValueError('Review requires application turn provenance.')
            if db.execute('SELECT 1 FROM interest_events WHERE interest=? AND turn_id=?', (identity,turn_id)).fetchone():
                raise ValueError('This interest was already reviewed in this opportunity.')
            event = {'id':str(uuid.uuid4()), 'at':time.time(), 'interest':identity,
                     'turn_id':turn_id, 'autonomous':bool(autonomous), 'evidence':evidence,
                     'reflection':reflection, 'evaluation':evaluation,
                     'meaning':'Reflection and evaluation are model interpretations of the attached results.'}
            db.execute('INSERT INTO interest_events VALUES (?,?,?,?)', (event['id'],identity,turn_id,json.dumps(event)))
            item['observed_reviews'] += 1
            item['voluntary_reviews'] += int(bool(autonomous))
            item['evaluation'] = evaluation
            item['reflection'] = reflection
            if question:
                item['question'] = question
            if state is not None:
                item['state'] = state
        item['updated_at'] = time.time()
        item['revision'] += 1
        db.execute('UPDATE interests SET data=? WHERE id=?', (json.dumps(item),identity))
        return item
