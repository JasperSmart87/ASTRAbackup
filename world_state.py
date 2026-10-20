"""Durable room entities and events. Body observations are temporary evidence."""
import json
import math
from pathlib import Path
import sqlite3
import threading
import time
from contextlib import contextmanager

PATH = Path(__file__).with_name('world.sqlite3')
LOCK = threading.RLock()
_BODY = {}
# ---- ASTRA_ROOM_REAL (batch 20261013-2310-bodyroom) ----
# Her room is drawn in astra_room.mjs (bed, desk, lamps, windows, French doors, garden, sky) and her sight
# already ranks it, but this module knew two objects. With the switch on, the renderer's world body report
# carries `room` (astra_vessel_glb.roomReport): which of her things are in sight, where each is, the daylight,
# lamps and openings. It is temporary evidence like the rest of _BODY -- nothing is written to world.sqlite3,
# and nothing here names a position: every position comes from the live scene. 0 = the room is ignored.
import os
ROOM_ACTIONS = {'look_out_window': 'attend', 'sit_on_bed': 'sit', 'go_to_desk': 'approach'}
_ROOM_ZONES = ('bedroom', 'garden', 'doorway')   # doorway: ASTRA_ROOM_ZONE_FIX renderer (sent only with that switch on)


# ASTRA_WORLD_REFUSAL_WARN (batch 20261013-2345-animroom, default 1): app.py calls this when observe() refuses the
# renderer's world report. A warning at most once a minute, with the error type and this module's own message
# only (never the report itself). 0 = debug only, as before.
_REFUSAL = {'at': 0.0, 'suppressed': 0}


def refusal_warn(error, now=None):
    if os.environ.get('ASTRA_WORLD_REFUSAL_WARN', '1') == '0':
        return False
    import log_bridge  # noqa: PLC0415
    now = time.time() if now is None else now
    if now - _REFUSAL['at'] < 60:
        _REFUSAL['suppressed'] += 1
        return False
    extra = f" ({_REFUSAL['suppressed']} more since the last warning)" if _REFUSAL['suppressed'] else ''
    _REFUSAL.update(at=now, suppressed=0)
    log_bridge.logger('WORLD').warning(f'[WORLD] renderer world report refused: {type(error).__name__}: {str(error)[:120]}{extra}')
    return True


def room_view_fresh_s():
    """ASTRA_ROOM_VIEW_FRESH_10S (default 1): a room report counts as live for 10 s, the body reading's own
    freshness window (the page reports every 4-5 s, so 5 s left gaps). 0 = the old 5 s."""
    return 10.0 if os.environ.get('ASTRA_ROOM_VIEW_FRESH_10S', '1') != '0' else 5.0


def eyes_wording_on():
    """ASTRA_ROOM_ROUTING (default 1): her own space is what she sees with her own eyes; the camera is the real
    world. Same switch as memory_agent's camera/own-room split. 0 = the room view without this wording."""
    return os.environ.get('ASTRA_ROOM_ROUTING', '1') != '0'


def _own_eyes():
    return {'seen_with': 'my own eyes (my own space)',
            'meaning': ('My own space, as I see it with my own eyes right now. Only these things are known to be '
                        'there. This is not my camera: my camera shows the real world.')}


def zone_fix_on():
    """ASTRA_ROOM_ZONE_FIX (batch 20261013-2345-animroom, default 1): the doorway is named as the doorway, and in
    the garden the bedroom's furniture is said to be back inside rather than 'across the room'. 0 = as before."""
    return os.environ.get('ASTRA_ROOM_ZONE_FIX', '1') != '0'


def room_on():
    return os.environ.get('ASTRA_ROOM_REAL', '1') != '0'


def _finite(n, limit):
    return not isinstance(n, bool) and isinstance(n, (int, float)) and math.isfinite(n) and abs(n) <= limit


def _clean_room(room):
    """Validate the renderer's room report; raise ValueError on anything malformed (nothing is stored then)."""
    if not isinstance(room, dict):
        raise ValueError('Invalid room report.')
    ident = lambda v: isinstance(v, str) and 1 <= len(v) <= 40
    zone = room.get('zone')
    if zone not in _ROOM_ZONES:
        raise ValueError('Invalid room zone.')
    things = room.get('things', [])
    if not isinstance(things, list) or len(things) > 40:
        raise ValueError('Invalid room things.')
    clean_things = []
    for t in things:
        if (not isinstance(t, dict) or not ident(t.get('id')) or not isinstance(t.get('position'), list)
                or len(t['position']) != 3 or not all(_finite(n, 100) for n in t['position'])
                or not _finite(t.get('distance_m'), 200)):
            raise ValueError('Invalid room thing.')
        uses = t.get('uses', [])
        if not isinstance(uses, list) or not all(ident(u) for u in uses):
            raise ValueError('Invalid room thing uses.')
        clean_things.append({'id': t['id'], 'kind': str(t.get('kind') or 'thing')[:20],
                             'position': [float(n) for n in t['position']], 'distance_m': float(t['distance_m']),
                             'uses': uses[:6]})
    visible = room.get('visible', [])
    if not isinstance(visible, list) or len(visible) > 12 or not all(ident(v) for v in visible):
        raise ValueError('Invalid room visibility.')
    gaze = room.get('gaze_error_degrees', {})
    if not isinstance(gaze, dict) or any(not ident(k) or not _finite(v, 180) or v < 0 for k, v in gaze.items()):
        raise ValueError('Invalid room gaze.')
    daylight = room.get('daylight')
    if daylight is not None and not (_finite(daylight, 1) and daylight >= 0):
        raise ValueError('Invalid daylight.')
    flags = {}
    for key in ('openings', 'lamps'):
        value = room.get(key, {})
        if not isinstance(value, dict) or any(not ident(k) or type(v) is not bool for k, v in value.items()):
            raise ValueError(f'Invalid room {key}.')
        flags[key] = dict(value)
    return {'zone': zone, 'things': clean_things, 'visible': list(visible), 'gaze_error_degrees': dict(gaze),
            'daylight': daylight, 'sky_clock': room.get('sky_clock') if room.get('sky_clock') in ('real', 'pinned') else None,
            'on_bed': room.get('on_bed') is True, **flags}


def _daylight_words(day):
    if day is None: return None
    if day < .05: return 'night: dark outside'
    if day < .35: return 'dusk or dawn: low light outside'
    if day < .8: return 'daylight, softening'
    return 'full daylight outside'


def _name(identity):
    return identity.replace('_', ' ')


def room_view():
    """Where she is and what is around her, in words, from the live room report. Not live -> says so."""
    if not room_on():
        return None
    import body_telemetry
    with LOCK:
        body = dict(_BODY)
    room = body.get('room')
    age = time.time() - body.get('at', 0)
    live = bool(room) and 0 <= age < room_view_fresh_s() and (not body.get('publisher_id') or body['publisher_id'] == body_telemetry.owner())
    if not live:
        return {'status': 'not live: where she is is unknown'}
    things = sorted(room['things'], key=lambda t: t['distance_m'])
    inside = [t for t in things if t['kind'] not in ('sky', 'tree', 'plants', 'ground', 'place')]
    nearest = inside[0] if inside else None
    where = 'in the garden' if room['zone'] == 'garden' else 'in her bedroom'
    if zone_fix_on() and room['zone'] == 'doorway':
        where = 'in the doorway between her bedroom and the garden'
    if room['on_bed']:
        where += ', on the bed'
    elif nearest and nearest['distance_m'] <= 1.2:
        where += f", by the {_name(nearest['id'])}"
    if zone_fix_on() and room['zone'] == 'garden':
        outdoors = [t for t in things if t['kind'] in ('tree', 'plants')]
        near = ([f"the {_name(t['id'])} ({'within reach' if t['distance_m'] <= .8 else 'a few steps away' if t['distance_m'] <= 2.5 else 'further out'})"
                 for t in outdoors[:3]]
                + [f"the {_name(t['id'])} (back inside the bedroom, about {round(t['distance_m'])} m away)" for t in inside[:2]])
    else:
        near = [f"the {_name(t['id'])} ({'within reach' if t['distance_m'] <= .8 else 'a few steps away' if t['distance_m'] <= 2.5 else 'across the room'})"
                for t in inside[:4]]
    return {'status': 'live', 'source': 'renderer room report (astra_room.mjs scene), age %.1f s' % age,
            'where': where, 'near': near,
            'in_sight': [_name(v) for v in room['visible']],
            'outside': _daylight_words(room['daylight']),
            'lamps_on': [_name(k) for k, v in room['lamps'].items() if v],
            'open': [_name(k) for k, v in room['openings'].items() if v],
            'meaning': 'Her simulated room as the renderer draws it now. Only these things are known to be there.',
            **(_own_eyes() if eyes_wording_on() else {})}


def _room_thing(identity):
    with LOCK:
        room = (_BODY.get('room') or {})
    return next((t for t in room.get('things', []) if t['id'] == identity), None)


COLOURS = {'blue': '#356cce', 'green': '#27845c', 'red': '#c44949',
           'yellow': '#dfbc42', 'brown': '#b07a4a', 'white': '#eeeeee'}


@contextmanager
def database():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS entities (id TEXT PRIMARY KEY, state TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, at REAL, entity TEXT, kind TEXT, data TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS body_actions (event_id TEXT PRIMARY KEY, at REAL, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS body_commands (command_id TEXT PRIMARY KEY, requested_at REAL, data TEXT NOT NULL)')
    for identity, kind, position, extra in [
            ('ball', 'editable object', [1.15, 1.15, .75], {'colour': 'brown', 'actions': ['colour']}),
            ('palette', 'colour tool', [.85, 1.08, .75], {'colours': COLOURS, 'actions': ['inspect']})]:
        state = {'id': identity, 'kind': kind, 'position': position, 'revision': 0, **extra}
        db.execute('INSERT OR IGNORE INTO entities VALUES (?,?)', (identity, json.dumps(state)))
    db.commit()
    try:
        with db:
            yield db
    finally:
        db.close()


def entities():
    with LOCK, database() as db:
        return [json.loads(r['state']) for r in db.execute('SELECT state FROM entities ORDER BY id')]


def observe(data):
    """Called by the local renderer, never by the model's action tools."""
    import body_telemetry
    publisher=body_telemetry.publisher_id(data)
    position = data.get('position')
    # ASTRA_WORLD_GARDEN_REACH (default 1): the garden runs to z = -16 m (astra_room.mjs makeGround,
    # ROOM 6: z0 = -(3 + 13)), so the old 10 m limit refused every report once she walked out past
    # z = -10. The limit is 25 m (still a sanity bound) and a refusal says what was sent.
    # 0 = 10 m and the bare message, exactly as before.
    _reach = 25 if os.environ.get('ASTRA_WORLD_GARDEN_REACH', '1') != '0' else 10
    if not isinstance(position, list) or len(position) != 2 or any(
            isinstance(n, bool) or not isinstance(n, (float, int)) or not math.isfinite(n) or abs(n) > _reach for n in position):
        if _reach == 10:
            raise ValueError('Invalid body position.')
        raise ValueError(f'Invalid body position: {str(position)[:60]} (each coordinate must be a finite number within {_reach} m).')
    visible = data.get('visible', [])
    if not isinstance(visible, list) or any(n not in ('ball', 'palette') for n in visible):
        raise ValueError('Invalid visible objects.')
    gaze = data.get('gaze_error_degrees', {})
    if not isinstance(gaze,dict) or any(k not in ('ball','palette') or type(v) not in (int,float)
            or not math.isfinite(v) or not 0 <= v <= 180 for k,v in gaze.items()):
        raise ValueError('Invalid measured gaze error.')
    rendered = data.get('rendered', {})
    if not isinstance(rendered, dict) or any(k not in ('ball', 'palette') or type(v) is not int or v < 0
                                             for k, v in rendered.items()):
        raise ValueError('Invalid rendered revisions.')
    with LOCK:
        actions = data.get('action_sources', [])
        if not isinstance(actions, list) or len(actions) > 40:
            raise ValueError('Invalid body action records.')
        clean = []
        for event in actions:
            if not isinstance(event, dict) or not isinstance(event.get('event_id'), str) or not 1 <= len(event['event_id']) <= 100:
                raise ValueError('Invalid body action ID.')
            at = event.get('at')
            if type(at) not in (int, float) or not math.isfinite(at) or at > time.time() + 5:
                raise ValueError('Invalid body action time.')
            source = event.get('source', 'unknown')
            if source not in ('astra_choice', 'body_automatic', 'external_command', 'unknown'):
                source = 'unknown'
            if publisher and not event['event_id'].startswith(publisher+':'):
                raise ValueError('Action event belongs to a different publisher.')
            clean.append({'event_id': event['event_id'], 'at': at, 'source': source,'publisher_id':publisher,
                          **{key: str(event.get(key) or '')[:180] for key in
                             ('action', 'reason', 'target', 'command_id', 'outcome')}})
        if clean:
            with database() as db:
                db.executemany('INSERT OR IGNORE INTO body_actions VALUES (?,?,?)',
                               [(e['event_id'], e['at'], json.dumps(e)) for e in clean])
        room = _clean_room(data['room']) if room_on() and 'room' in data else None
        _BODY.clear()
        _BODY.update(at=time.time(), publisher_id=publisher, position=position, visible=visible,
                     gaze_error_degrees=gaze,
                     attention=data.get('attention'), rendered=rendered,
                     did=data.get('did'), **({'room': room} if room is not None else {}))


def body_history(limit=8, command_id=None, since=0, publisher_id=None):
    with LOCK, database() as db:
        where = ' WHERE at >= ?' + (' AND json_extract(data, \'$.command_id\') = ?' if command_id else '')
        args = (since, command_id) if command_id else (since,)
        if publisher_id:
            where += ' AND json_extract(data, \'$.publisher_id\') = ?'
            args += (publisher_id,)
        return [json.loads(r['data']) for r in db.execute(
            'SELECT data FROM body_actions' + where + ' ORDER BY at DESC, rowid DESC LIMIT ?',
            args + (max(1, min(40, limit)),))]


def snapshot():
    import body_telemetry
    with LOCK:
        body = dict(_BODY)
        age = time.time() - body.get('at', 0)
        live = 0 <= age < 5
        if body.get('publisher_id'):
            live = live and body['publisher_id']==body_telemetry.owner()
        objects = entities()
        for item in objects:
            identity = item['id']
            item['visible'] = live and identity in body.get('visible', [])
            item['gaze_error_degrees'] = body.get('gaze_error_degrees',{}).get(identity) if item['visible'] else None
            item['focused'] = bool(item['visible'] and body.get('attention')==identity
                and item['gaze_error_degrees'] is not None and item['gaze_error_degrees'] <= 10)
            item['distance_m'] = round(math.hypot(item['position'][0] - body['position'][0],
                                                 item['position'][2] - body['position'][1]), 2) if live else None
            item['rendered_revision'] = body.get('rendered', {}).get(identity) if live else None
        return {'objects': objects, 'body_live': live, 'body_age_s': round(age, 2) if body else None,
                'publisher_id':body.get('publisher_id'),
                'attention': body.get('attention') if live else None,
                'last_body_action': body.get('did') if live else None,
                **({'room': room_view()} if room_on() else {}),
                'source': 'Saved room state; visibility and distance come from the live renderer.'}


def apply_colour(identity, colour, revision):
    with LOCK, database() as db:
        row = db.execute('SELECT state FROM entities WHERE id=?', (identity,)).fetchone()
        if not row:
            raise ValueError('Unknown world object.')
        item = json.loads(row['state'])
        if 'colour' not in item.get('actions', []):
            raise ValueError('This object cannot be coloured.')
        if colour not in COLOURS:
            raise ValueError('The palette does not contain that colour.')
        if type(revision) is not int:
            raise ValueError('Supply the integer revision returned by inspect. No edit was made.')
        if revision != item['revision']:
            raise ValueError('The object changed. Inspect its current revision before editing.')
        world = snapshot()
        observed = next(o for o in world['objects'] if o['id'] == identity)
        if not world['body_live']:
            raise ValueError('The body is not live. The object was not changed.')
        if not observed['visible'] or world['attention'] != identity:
            raise ValueError('Look at the object before colouring it.')
        distance = math.hypot(item['position'][0] - _BODY['position'][0], item['position'][2] - _BODY['position'][1])
        if distance > .8:
            raise ValueError('The object is out of reach. Approach it first.')
        palette = next(o for o in world['objects'] if o['id'] == 'palette')
        if palette['distance_m'] > .8:
            raise ValueError('The palette is out of reach. Move closer to the colour tool.')
        item['colour'] = colour
        item['revision'] += 1
        db.execute('UPDATE entities SET state=? WHERE id=?', (json.dumps(item), identity))
        event = {'before': json.loads(row['state']), 'after': item, 'actor': 'Astra world tool',
                 'body_evidence': dict(_BODY), 'tool': 'palette'}
        db.execute('INSERT INTO events(at,entity,kind,data) VALUES (?,?,?,?)',
                   (time.time(), identity, 'colour', json.dumps(event)))
        return {'object': item, 'saved': True, 'rendered': False,
                'text': f"Saved {colour} on {identity}, revision {item['revision']}. Waiting for the renderer to confirm."}


def command_outcome(command, current=None):
    """Resolve an exact command from durable outcomes, even after did changes."""
    current = snapshot() if current is None else current
    identity, action = command['target'], command['action']
    publisher=command.get('publisher_id')
    records = body_history(limit=40, command_id=command.get('command_id'), since=command['requested_at'],publisher_id=publisher) if command.get('command_id') else []
    did = current.get('last_body_action') or {}
    if not isinstance(did,dict): did={}
    if (command.get('command_id') and did.get('command_id') == command['command_id'] and did.get('at',0) >= command['requested_at']
            and (not publisher or current.get('publisher_id')==publisher)):
        records.insert(0, {**did, 'action':did.get('verb'), 'target':did.get('id')})
    records.sort(key=lambda row:row.get('at',0),reverse=True)
    matching=[row for row in records if row.get('action')==action and row.get('target')==identity]
    dispatches=[row['at'] for row in matching if row.get('outcome')=='dispatched']
    dispatched_at=min(dispatches) if dispatches else None
    terminal = next((row for row in records if row.get('action') == action and row.get('target') == identity
                     and row.get('outcome') not in (None,'','requested','dispatched')), None)
    if terminal is None:
        return {'movement_completed':False,'outcome':None,'completion_status':'pending','dispatched_at':dispatched_at}
    outcome = terminal['outcome']
    obj = next((o for o in current.get('objects',[]) if o['id'] == identity), {})
    current_confirms = bool(current.get('body_live') and (not publisher or current.get('publisher_id')==publisher) and (
        (action == 'attend' and outcome == 'looked' and obj.get('focused') is True) or
        (action == 'approach' and outcome == 'arrived' and obj.get('distance_m') is not None and obj['distance_m'] <= .8)))
    # A later change in position or attention cannot undo a recorded completion.
    complete = (action,outcome) in (('attend','looked'),('approach','arrived')) or (
        room_on() and (action, outcome) == ('sit', 'done'))
    return {'movement_completed':complete,'outcome':outcome,'body_result':terminal,
            'current_state_confirms':current_confirms,
            'dispatched_at':dispatched_at,
            'completion_status':'completed' if complete else ('unconfirmed' if outcome in ('looked','arrived') else 'rejected')}


def read_command(command_id=None):
    """Read a stored attempt without issuing, retrying, or adopting it this turn."""
    if command_id is not None and (not isinstance(command_id,str) or not 1 <= len(command_id) <= 100):
        raise ValueError('command_id must be a nonempty string of at most 100 characters.')
    with LOCK, database() as db:
        row = db.execute('SELECT data FROM body_commands WHERE command_id=?', (command_id,)).fetchone() if command_id else db.execute(
            'SELECT data FROM body_commands ORDER BY requested_at DESC, rowid DESC LIMIT 1').fetchone()
        stored = json.loads(row['data']) if row else None
        if not stored and command_id is None:
            row = db.execute("""SELECT json_extract(data,'$.command_id') AS id
                FROM body_actions WHERE json_extract(data,'$.source')='astra_choice'
                AND json_extract(data,'$.action') IN ('attend','approach')
                AND json_extract(data,'$.target') IN ('ball','palette')
                AND json_extract(data,'$.command_id') NOT IN ('','null')
                GROUP BY json_extract(data,'$.command_id') ORDER BY MIN(at) DESC LIMIT 1""").fetchone()
            command_id = row['id'] if row else None
        rows = [] if stored or command_id is None else [json.loads(row['data']) for row in db.execute(
            "SELECT data FROM body_actions WHERE json_extract(data,'$.command_id')=? ORDER BY at",(command_id,))]
    origin = 'saved_request'
    if not stored:
        # Older versions stored renderer events but not the request. Retain that
        # distinction: an observed dispatch time is not a known request time.
        rows = [r for r in rows if r.get('action') in ('attend','approach') and r.get('target') in ('ball','palette')]
        identities = {(r.get('action'),r.get('target'),r.get('publisher_id'),r.get('source')) for r in rows}
        if len(identities) != 1:
            candidates = []
            if command_id and not identities:
                with LOCK, database() as db:
                    candidates = [row['id'] for row in db.execute("""SELECT id, MAX(at) AS last_at FROM (
                        SELECT command_id AS id, requested_at AS at FROM body_commands
                        UNION ALL SELECT json_extract(data,'$.command_id') AS id, at FROM body_actions
                        WHERE json_extract(data,'$.action') IN ('attend','approach')
                        AND json_extract(data,'$.source')='astra_choice'
                    ) WHERE instr(id,?)=1 GROUP BY id ORDER BY last_at DESC LIMIT 4""",(command_id,))]
            return {'read_only':True,'found':False,'command_id':command_id,
                    'reason':'ambiguous_command_records' if identities else 'no_saved_command',
                    'completion_status':'unknown','movement_completed':None,
                    'candidate_command_ids':candidates,
                    'candidate_records':[read_command(candidate) for candidate in candidates],
                    'movement_requested_now':False,
                    'interpretation':'No exact record was resolved. This does not prove that an action failed or never happened. Candidates are not selected; read the full requested ID to check.'}
        action,target,publisher,source = next(iter(identities))
        stored = {'command_id':command_id,'action':action,'target':target,'publisher_id':publisher,
                  'source':source,'requested_at':None}
        origin = 'renderer_events_only'
    current = snapshot()
    result = command_outcome({**stored,'requested_at':stored.get('requested_at') or 0},current)
    if result['completion_status']=='pending' and (not current.get('body_live') or
            (stored.get('publisher_id') and stored['publisher_id'] != current.get('publisher_id'))):
        result = {**result,'completion_status':'unconfirmed',
                  'observation_limit':'No fresh matching publisher. Missing completion evidence does not prove failure.'}
    return {'read_only':True,'found':True,'historical_command':stored,'record_source':origin,
            **result,'movement_requested_now':False,
            'current_observation':{'body_live':current.get('body_live',False),
                'publisher_id':current.get('publisher_id'),
                'same_publisher':bool(stored.get('publisher_id') and stored['publisher_id']==current.get('publisher_id')),
                'attention':current.get('attention'),
                'recorded_action_state_observed_now':result.get('current_state_confirms',False)},
            'interpretation':'This reads a saved attempt. Historical completion does not establish current attention or posture. No new action was requested.'}


def command(action, identity):
    """Deliver an existing body intent. Delivery is not completion."""
    import urllib.request
    room_thing = None
    if room_on() and identity not in ('ball', 'palette') and action in ('attend', 'approach', 'sit'):
        room_thing = _room_thing(identity)
        if room_thing is None:
            raise ValueError(f'{identity} is not in the live room report. Inspect the world for what is there.')
        if action == 'sit' and 'sit' not in room_thing['uses']:
            raise ValueError(f'{identity} is not something to sit on.')
    elif action not in ('attend', 'approach') or identity not in ('ball', 'palette'):
        raise ValueError('Unknown world movement.')
    world = snapshot()
    if not world['body_live']:
        raise ValueError('The body is not live. No movement was requested.')
    obj = room_thing or next(o for o in world['objects'] if o['id'] == identity)
    if action == 'approach' and obj['distance_m'] <= .8:
        return {'queued': False, 'completed': False, 'already_in_reach': True, 'world': world,
                'text': f'{identity} is already within reach at {obj["distance_m"]} m. No movement was requested.'}
    # W05: the request is durable before it is sent, preconditions are checked
    # at dispatch, and the send is bracketed so a crash on either side of it
    # leaves an honest row (queued, or unconfirmed with candidates), never a
    # blind re-send under a new id.
    import action_outbox
    import body_telemetry
    started = time.time()
    req = action_outbox.request(action, identity, source='astra_choice', authorisation='native_choice',
                                publisher_id=world.get('publisher_id'), ownership_epoch=body_telemetry.epoch(),
                                expiry_s=30, reason='Astra selected the native world tool', now=started)
    delivery = {}
    def _send(op):
        nonlocal delivery
        payload = {**op, 'hold': 15 if action == 'attend' else 8}
        req_http = urllib.request.Request('http://127.0.0.1:5000/vessel/command',
            data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req_http, timeout=5) as response:
            delivery = json.load(response)
        return (delivery.get('intents') or [{}])[0]
    row = action_outbox.dispatch(req['request_id'], _send, live=world, epoch=body_telemetry.epoch(), now=started)
    if row['status'] != 'dispatched':
        raise ValueError(f"No movement was requested: {row.get('reason_last') or row['status']}.")
    delivered = {'id': row.get('command_id'), 'recipient_publisher': row.get('recipient_publisher')}
    command = {'command_id': delivered.get('id'), 'action': action, 'target': identity,
               'publisher_id':delivered.get('recipient_publisher'),
               'source': 'astra_choice', 'deliberate_model_choice': True,
               'requested_at': started, 'request_id': req['request_id'],
               'reason': 'Astra selected the native world tool in this turn.'}
    if command['command_id']:
        with LOCK, database() as db:
            db.execute('INSERT OR IGNORE INTO body_commands VALUES (?,?,?)',
                       (command['command_id'],started,json.dumps(command)))
    deadline = time.monotonic() + 10
    result = {'movement_completed':False,'outcome':None,'completion_status':'pending','dispatched_at':None}
    while time.monotonic() < deadline:
        current = snapshot()
        result = command_outcome(command, current)
        if result['completion_status'] != 'pending':
            try:
                action_outbox.reconcile(req['request_id'])
            except Exception:  # noqa: BLE001
                pass
            return {'queued':True, 'completed':result['movement_completed'], 'command':command,
                    **result, 'world':current,
                    'text':f"The body reported {result['outcome']}; completion status: {result['completion_status']}."}
        time.sleep(.2)
    return {'queued': True, 'completed': False, 'command': command, 'delivery': delivery, **result,
            'text': f'Requested {action} {identity}. Inspect the live world to check the result.'}


def _nearest_window():
    with LOCK:
        room = (_BODY.get('room') or {})
    openings = [t for t in room.get('things', []) if t['id'] in ('window_left', 'window_right', 'door')]
    if not openings:
        raise ValueError('No window is in the live room report.')
    return min(openings, key=lambda t: t['distance_m'])['id']


def tool(action, identity='ball', colour=None, revision=None):
    if action == 'inspect':
        return snapshot()
    if room_on() and action in ROOM_ACTIONS:
        # ASTRA_ROOM_REAL: the three room actions are the body verbs the vessel already has (VESSEL_ACTIONS).
        target = {'look_out_window': _nearest_window, 'sit_on_bed': lambda: 'bed', 'go_to_desk': lambda: 'desk'}[action]()
        result = command(ROOM_ACTIONS[action], target)
        result['room_action'] = {'asked': action, 'sent': ROOM_ACTIONS[action], 'target': target}
        return result
    if action == 'colour':
        return apply_colour(identity, colour, revision)
    return command(action, identity)
