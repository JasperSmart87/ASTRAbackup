"""Durable native voice choices; no SDK, model, process or import-time I/O.

The bridge supplies bounded room observations and rechecks actual Discord
permissions/occupants before transport. Local metadata is coordination evidence,
not authentication against hostile local code or proof anyone heard audio.
"""
from __future__ import annotations

from contextlib import contextmanager, closing
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid

SCHEMA = 'astra.discord-voice-room.v1'
ROOT = Path(__file__).resolve().parent
TTL = 10.0
CHOICE_TTL = 60.0
_ID = re.compile(r'[1-9][0-9]{0,19}\Z')
_INSTANCE = re.compile(r'[0-9a-f]{32}\Z')
_SESSION = re.compile(r'[A-Za-z0-9:_-]{1,96}\Z')


class ChoiceRefused(ValueError):
    """Choice is unsupported, stale or does not match its observed room."""


class ChoiceStateError(ValueError):
    """Existing retained state is unreadable; never replace it with blank state."""


def _copy(value):
    return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ChoiceRefused('Invalid finite time.')
    try:
        value = float(value)
    except (ValueError, OverflowError):
        raise ChoiceRefused('Invalid finite time.') from None
    if not math.isfinite(value) or value < 0:
        raise ChoiceRefused('Invalid finite time.')
    return value


def _now(value):
    return _number(time.time() if value is None else value)


# 2026-10-12 ASTRA_VOICE_OWNER_INVITE (default 1; 0 = exactly the earlier offer):
# Jasper being in the call is the invitation. The owner is recognised by Discord
# ACCOUNT ID only: an id listed in ASTRA_OWNER_DISCORD_IDS, or the id people.py
# filed under an owner name (ASTRA_OWNER_NAMES, default 'Jasper,Jaspie') or under
# an alias whose same_as is one. register_discord files by id and never lets a
# later account take an existing name, so a display name alone never counts.
# ASTRA_VOICE_GATE_LOG (default 1): LAST_NONE_REASON says why offer() last gave
# nothing, so the watcher can say it out loud instead of staying quiet.
LAST_NONE_REASON = ''


def owner_invite_on():
    return os.environ.get('ASTRA_VOICE_OWNER_INVITE', '1') == '1'


# 2026-10-12 ASTRA_VOICE_INVITE_HOLD (default 1; 0 = exactly the earlier 60 s offer
# that any room change cancels; also off when ASTRA_VOICE_OWNER_INVITE=0): while the
# owner is in the call his invitation holds. A changed observation of the SAME room
# from the SAME bridge instance with an unchanged connection, the owner still among
# the humans (other people coming or going, a renamed display name), refreshes the
# owner-invited offer's snapshot and digest instead of cancelling it, and every
# fresh observation renews its expiry to a rolling OWNER_HOLD_S. The owner leaving,
# a different room, a new bridge instance or a connection change still cancels it.
OWNER_HOLD_S = 600.0
_HOLD_KEYS = ('instance_id', 'pid', 'guild_id', 'channel_id', 'channel_name', 'eligible',
              'eligibility_reason', 'connected_channel_id', 'connection_source', 'connected_session_id')


def invite_hold_on():
    return owner_invite_on() and os.environ.get('ASTRA_VOICE_INVITE_HOLD', '1') == '1'


# 2026-10-12 ASTRA_VOICE_REASON (default 1; 0 = earlier behaviour, no empty-reason note):
# when on, an empty reason is still accepted and logged once for that decision.
def voice_reason_on():
    return os.environ.get('ASTRA_VOICE_REASON', '1') != '0'


# 2026-10-12 ASTRA_VOICE_LATER_AFTER_ACTIVITY (default 1; 0 = earlier behaviour: a
# 'later' only sets the room cooldown, 120 s unless she gave seconds, after which the
# owner's invitation is offered again and pre-empts her solo activity again). When on,
# a 'later' without seconds that she gave while busy (daily_agenda decides 'busy': the
# solo turn before it had wrapped up for the invitation, and calls wait_for_activity)
# holds new offers for that room, and with them the owner pre-emption, until a solo
# turn that started after the decision ends on its own (activity_ended); that also
# ends the later's own cooldown so the choice is offered at her next free moment.
# Explicit seconds are honoured exactly as before and never start a wait. Safety cap:
# a wait older than ASTRA_VOICE_LATER_MAX_S (default 1800 s) no longer holds offers.
# The wait lives in its own table, so the earlier code reads this store unchanged.
def later_after_activity_on():
    return os.environ.get('ASTRA_VOICE_LATER_AFTER_ACTIVITY', '1') == '1'


def later_busy_seconds_on():
    # ASTRA_VOICE_LATER_BUSY_SECONDS (default 1); see daily_agenda._busy_later.
    return os.environ.get('ASTRA_VOICE_LATER_BUSY_SECONDS', '1') == '1'


def whole_activity_on():
    # ASTRA_VOICE_LATER_WHOLE_ACTIVITY (default 1); see daily_agenda._busy_later.
    return os.environ.get('ASTRA_VOICE_LATER_WHOLE_ACTIVITY', '1') == '1'


def _later_wait_max_s():
    try:
        return max(60.0, float(os.environ.get('ASTRA_VOICE_LATER_MAX_S', '1800')))
    except ValueError:
        return 1800.0


def _wait_row(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='later_waits'").fetchone():
        return None
    row = db.execute('SELECT data FROM later_waits WHERE id=1').fetchone()
    return json.loads(row[0]) if row else None


def _active_wait(db, now):
    wait = _wait_row(db)
    if not wait or now - _number(wait['decided_at']) > _later_wait_max_s():
        return None
    return wait


def later_wait(*, root=None, now=None):
    """The active busy-'later' wait, or None. Read only."""
    if not later_after_activity_on():
        return None
    now = _now(now); path = _folder(root) / 'voice-choice.sqlite3'
    if not path.exists():
        return None
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=10)) as db:
            return _copy(_active_wait(db, now))
    except (sqlite3.Error,ValueError,TypeError,KeyError):
        raise ChoiceStateError('Voice choice state is unreadable.') from None


def wait_for_activity(choice_id, *, root=None, now=None, activities=(), seconds=None):
    """Her 'later' (no seconds) was given while busy: hold offers for that room until
    her current activity ends. Logs once per decision. Returns True when recorded."""
    if not later_after_activity_on():
        return False
    now = _now(now)
    with _transaction(root) as (db,state):
        row = db.execute('SELECT data FROM decisions WHERE id=?',(choice_id,)).fetchone()
        if not row or json.loads(row[0])['choice'] != 'later':
            raise ChoiceRefused('Only a recorded later decision can wait for her activity.')
        old = _wait_row(db)
        if old and old.get('choice_id') == choice_id:
            return False
        db.execute('CREATE TABLE IF NOT EXISTS later_waits(id INTEGER PRIMARY KEY CHECK(id=1),data TEXT NOT NULL)')
        wait = {'choice_id':choice_id,'room':state['cooldown_room'],
                'decided_at':json.loads(row[0])['decided_at'],'cooldown_until':state['cooldown_until'],
                'activities':[str(a) for a in (activities or ())]}
        if seconds is not None:
            wait['min_seconds'] = int(seconds)   # ASTRA_VOICE_LATER_BUSY_SECONDS: her floor
        db.execute('INSERT OR REPLACE INTO later_waits VALUES(1,?)',(json.dumps(wait,allow_nan=False),))
        _event(db,'later_wait',wait,now)
    import logging
    if seconds is not None:
        logging.getLogger('astra.voice.choice').info(f'[VOICE] busy-later hold: until her activity ends, at least {int(seconds)} s (her choice)')
    else:
        logging.getLogger('astra.voice.choice').info('[VOICE] she said later while busy; waiting until her current activity ends')
    return True


def _sleep_chosen_end(end_reason):
    """ASTRA_QUIET_MOMENT_CHOICE=1: 'sleep_chosen' (she chose sleep with the sleep tool) ends a busy-later wait
    the way rest_chosen does. At 0 'sleep_chosen' is never produced and this is always False."""
    if end_reason != 'sleep_chosen':
        return False
    try:
        return bool(__import__('quiet_moment').on())
    except Exception:  # noqa: BLE001
        return False


def activity_ended(turn_started_at, *, root=None, now=None, end_reason=None, still_active=None):
    """A solo turn that started at turn_started_at ended on its own. A wait decided
    before that turn began ends, with the later's own cooldown. True if one ended."""
    now = _now(now)
    if not (_folder(root) / 'voice-choice.sqlite3').exists():
        return False
    with _transaction(root) as (db,state):
        wait = _wait_row(db)
        if not wait or turn_started_at < _number(wait['decided_at']):
            return False
        waited_on = wait.get('activities') or []
        if (whole_activity_on() and waited_on and end_reason not in ('native_stop','rest_chosen')
                and not _sleep_chosen_end(end_reason)   # ASTRA_QUIET_MOMENT_CHOICE: she chose sleep, like rest_chosen
                and not (end_reason == 'own_ending' and __import__('solo_edit_room').on())   # ASTRA_SOLO_EDIT_ROOM
                and still_active is not None and set(waited_on) & set(still_active)):
            import logging
            logging.getLogger('astra.voice.choice').info(f'[VOICE] a solo turn ended ({end_reason}) but the activity she said later for is still active; still waiting (cap {_later_wait_max_s():.0f} s)')
            return False
        db.execute('DELETE FROM later_waits WHERE id=1')
        if state['cooldown_room'] == wait['room'] and state['cooldown_until'] == wait['cooldown_until']:
            state['cooldown_until'] = 0.0
            if wait.get('min_seconds') is not None:
                # Her own seconds stay a minimum: the activity ending early does not cut them.
                floor = _number(wait['decided_at']) + int(wait['min_seconds'])
                if floor > now:
                    state['cooldown_until'] = floor
        _event(db,'later_wait_ended',{'choice_id':wait['choice_id'],'turn_started_at':turn_started_at},now)
    import logging
    logging.getLogger('astra.voice.choice').info('[VOICE] her activity ended after a busy later; the voice choice can be offered at her next free moment')
    return True


def _hold_owner_offers(db, previous, snapshot, now):
    """Refresh pending owner-invited join offers to `snapshot` when the call is
    the same one and the owner is still in it. Returns the ids held."""
    if not invite_hold_on() or previous is None:
        return []
    rows = []
    for (identity,) in db.execute("SELECT id FROM offers WHERE status='pending'").fetchall():
        item = _row(db, 'offers', identity); item.pop('status')
        if item.get('invited_by_owner') is True and item.get('role') == 'join' and now <= item['expires_at']:
            rows.append(item)
    if not rows or any(previous[k] != snapshot[k] for k in _HOLD_KEYS) or not owner_present(snapshot['humans']):
        return []
    digest = snapshot_digest(snapshot)
    for item in rows:
        item.update(_copy(snapshot))
        item.update(snapshot=_copy(snapshot), snapshot_sha256=digest,
                    expires_at=max(item['expires_at'], now + OWNER_HOLD_S))
        db.execute('UPDATE offers SET data=? WHERE id=?', (json.dumps(item, allow_nan=False), item['choice_id']))
    return [item['choice_id'] for item in rows]


def owner_ids():
    """The owner's Discord account ids. Reads people.json (read-only)."""
    ids = {x.strip() for x in os.environ.get('ASTRA_OWNER_DISCORD_IDS', '').split(',') if x.strip()}
    names = {x.strip().casefold() for x in os.environ.get('ASTRA_OWNER_NAMES', 'Jasper,Jaspie').split(',') if x.strip()}
    try:
        import people
        book = people._load()
    except (ImportError, ValueError, OSError) as exc:
        import logging
        logging.getLogger('astra.voice.choice').warning(f'[VOICE] owner lookup could not read the people book ({type(exc).__name__}: {exc}); only ASTRA_OWNER_DISCORD_IDS counts this time')
        return ids
    for name, entry in book.items():
        if not isinstance(entry, dict):
            continue
        did = str((entry.get('platform_ids') or {}).get('discord') or '')
        if did and (str(name).casefold() in names or str(entry.get('same_as') or '').casefold() in names):
            ids.add(did)
    return ids


def owner_present(humans):
    """The owner's accounts among observed humans (by account id)."""
    mine = owner_ids()
    return [p for p in (humans or []) if isinstance(p, dict) and str(p.get('id') or '') in mine]


def _none(reason):
    global LAST_NONE_REASON
    LAST_NONE_REASON = reason
    return None


def _owner_new_session(db, snapshot, now):
    """True when her last decline in this room was made without the owner
    there, and no presentation is still inside its 180 s quiet period: the
    owner arriving is a new invitation, not a repeat of the one she turned down.
    A decline made while the owner was present still stands."""
    for (raw,) in db.execute('SELECT data FROM decisions ORDER BY rowid DESC').fetchall():
        decision = json.loads(raw)
        if decision.get('choice') != 'decline':
            continue
        declined = db.execute('SELECT data FROM offers WHERE id=?', (decision['choice_id'],)).fetchone()
        if not declined:
            return False
        declined = json.loads(declined[0])
        if _room(declined['snapshot']) != _room(snapshot):
            return False
        if declined.get('invited_by_owner') or owner_present(declined.get('humans')):
            return False
        for (pres,) in db.execute('SELECT data FROM presentations').fetchall():
            if json.loads(pres).get('suppress_until', 0) > now:
                return False
        return True
    return False


def _new_since_later(db, snapshot, now):
    """ASTRA_VOICE_INVITE_PLAIN: display names of people in the call now who were not there when she last said
    'later' in this room (by account id). [] when her last decision here was not a later, or a presentation is
    still in its quiet period."""
    for (raw,) in db.execute('SELECT data FROM decisions ORDER BY rowid DESC').fetchall():
        decision = json.loads(raw)
        offered = db.execute('SELECT data FROM offers WHERE id=?', (decision['choice_id'],)).fetchone()
        if not offered:
            return []
        offered = json.loads(offered[0])
        if _room(offered['snapshot']) != _room(snapshot):
            continue
        if decision.get('choice') != 'later':
            return []
        for (pres,) in db.execute('SELECT data FROM presentations').fetchall():
            if json.loads(pres).get('suppress_until', 0) > now:
                return []
        before = {str(h.get('id') or '') for h in (offered.get('humans') or []) if isinstance(h, dict)}
        return [str(h.get('display_name') or '?')[:40] for h in (snapshot.get('humans') or [])
                if isinstance(h, dict) and str(h.get('id') or '') not in before]
    return []


def room_name():
    name = os.environ.get('ASTRA_VOICE_ROOM','voice chat').strip()
    if not name or len(name)>100:
        raise ChoiceRefused('Invalid configured voice room name.')
    return name


def normalize_snapshot(value):
    fields = {'schema','instance_id','pid','observed_at','guild_id','channel_id',
              'channel_name','eligible','eligibility_reason','humans',
              'connected_channel_id','connection_source','connected_session_id'}
    if not isinstance(value, dict) or set(value) != fields:
        raise ChoiceRefused('Invalid room observation shape.')
    item = _copy(value)
    if (item['schema'] != SCHEMA or not isinstance(item['instance_id'],str)
            or not _INSTANCE.fullmatch(item['instance_id']) or type(item['pid']) is not int
            or item['pid'] <= 0 or type(item['eligible']) is not bool
            or not isinstance(item['channel_name'],str) or len(item['channel_name']) > 100
            or not isinstance(item['eligibility_reason'],str) or len(item['eligibility_reason']) > 240
            or not isinstance(item['humans'],list) or len(item['humans']) > 64):
        raise ChoiceRefused('Invalid room observation values.')
    item['observed_at'] = _number(item['observed_at'])
    for name in ('guild_id','channel_id','connected_channel_id'):
        if not isinstance(item[name],str) or (item[name] and not _ID.fullmatch(item[name])):
            raise ChoiceRefused('Invalid stable room identity.')
    if bool(item['guild_id']) != bool(item['channel_id']):
        raise ChoiceRefused('Incomplete room identity.')
    if item['eligible'] and (not item['guild_id'] or not item['channel_name'].strip()):
        raise ChoiceRefused('Eligible room must have an observed room identity.')
    if not item['guild_id'] and (item['eligible'] or item['humans']):
        raise ChoiceRefused('Unknown room cannot contain attributed people.')
    people = []
    for person in item['humans']:
        if (not isinstance(person,dict) or set(person) != {'id','display_name'}
                or not isinstance(person['id'],str) or not _ID.fullmatch(person['id'])
                or not isinstance(person['display_name'],str) or not person['display_name'].strip()
                or len(person['display_name']) > 100):
            raise ChoiceRefused('Invalid stable human account.')
        people.append(person)
    if len({p['id'] for p in people}) != len(people):
        raise ChoiceRefused('Duplicate human account.')
    item['humans'] = sorted(people,key=lambda person:int(person['id']))
    if item['connection_source'] not in ('','owner','astra') or not isinstance(item['connected_session_id'],str):
        raise ChoiceRefused('Invalid active call source.')
    if item['connected_channel_id']:
        if not item['connection_source'] or not _SESSION.fullmatch(item['connected_session_id']):
            raise ChoiceRefused('Active call needs its exact epoch and source.')
    elif item['connection_source'] or item['connected_session_id']:
        raise ChoiceRefused('Disconnected observation cannot claim a call.')
    return item


def snapshot_digest(snapshot):
    item = normalize_snapshot(snapshot)
    item.pop('observed_at')
    return hashlib.sha256(json.dumps(item,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def _folder(root):
    return (Path(root) if root is not None else ROOT) / 'astra_workspace' / 'discord'


def _fresh(snapshot, root, now):
    if snapshot is None or not 0 <= now - snapshot['observed_at'] <= TTL:
        return False
    if snapshot['eligible'] and ' '.join(snapshot['channel_name'].casefold().split()) != ' '.join(room_name().casefold().split()):
        return False
    path = _folder(root) / 'bridge.json'
    try:
        if path.stat().st_size > 65536:
            return False
        beat = json.loads(path.read_text(encoding='utf-8'))
        stamp = _number(beat['ts'])
        return (type(beat.get('pid')) is int and beat['pid'] == snapshot['pid']
                and beat.get('instance_id') == snapshot['instance_id'] and 0 <= now-stamp <= TTL)
    except FileNotFoundError:
        return False
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _initial():
    return {'schema':'astra.voice-choice-store.v1','snapshot':None,'paused':False,
            'pause_reason':'','cooldown_until':0.0,'cooldown_room':''}


def _state(db):
    try:
        row = db.execute('SELECT data FROM meta WHERE id=1').fetchone()
        state = json.loads(row[0])
        if set(state) != set(_initial()) or state['schema'] != _initial()['schema'] or type(state['paused']) is not bool:
            raise ValueError()
        _number(state['cooldown_until'])
        if not isinstance(state['pause_reason'],str) or not isinstance(state['cooldown_room'],str):
            raise ValueError()
        if state['snapshot'] is not None:
            state['snapshot'] = normalize_snapshot(state['snapshot'])
        return state
    except (sqlite3.Error, ValueError, TypeError, KeyError, IndexError):
        raise ChoiceStateError('Voice choice state is unreadable.') from None


@contextmanager
def _transaction(root):
    path = _folder(root) / 'voice-choice.sqlite3'
    existed = path.exists()
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(path,timeout=10)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if not existed and not db.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone():
                db.execute('CREATE TABLE meta(id INTEGER PRIMARY KEY,data TEXT NOT NULL)')
                for name in ('offers','actions'):
                    db.execute(f'CREATE TABLE {name}(id TEXT PRIMARY KEY,data TEXT NOT NULL,status TEXT NOT NULL)')
                db.execute('CREATE TABLE decisions(id TEXT PRIMARY KEY,data TEXT NOT NULL)')
                db.execute('CREATE TABLE presentations(id TEXT PRIMARY KEY,data TEXT NOT NULL)')
                db.execute('CREATE TABLE events(id INTEGER PRIMARY KEY,data TEXT NOT NULL)')
                db.execute('INSERT INTO meta VALUES(1,?)',(json.dumps(_initial()),))
            state = _state(db)
            yield db,state
            db.execute('UPDATE meta SET data=? WHERE id=1',(json.dumps(state,allow_nan=False),))
    except sqlite3.Error:
        raise ChoiceStateError('Voice choice persistence failed.') from None


def _event(db,kind,value,now):
    db.execute('INSERT INTO events(data) VALUES(?)',(json.dumps({'kind':kind,'at':now,'value':value},allow_nan=False),))


def _row(db,table,identity):
    row = db.execute(f'SELECT data,status FROM {table} WHERE id=?',(identity,)).fetchone()
    if not row:
        return None
    item = json.loads(row[0]); item['status'] = row[1]
    return item


def _action_status(db,identity,status,now,detail):
    item = _row(db,'actions',identity)
    item.pop('status')
    if status == 'cancel_requested':
        item.update(cancel_requested_at=now,cancel_reason=detail)
    else:
        item['outcome'] = {'action_id':identity,'status':status,'detail':detail,'finished_at':now}
    db.execute('UPDATE actions SET data=?,status=? WHERE id=?',(json.dumps(item),status,identity))


def _invalidate(db,now,reason,keep=()):
    for identity,status in db.execute("SELECT id,status FROM actions WHERE status IN ('queued','claimed')").fetchall():
        replacement = 'cancelled' if status == 'queued' else 'cancel_requested'
        _action_status(db,identity,replacement,now,reason)
        _event(db,replacement,{'action_id':identity,'reason':reason},now)
    for (identity,) in db.execute("SELECT id FROM offers WHERE status='pending'").fetchall():
        if identity in keep:
            continue
        db.execute("UPDATE offers SET status='cancelled' WHERE id=?",(identity,))
        _event(db,'offer_cancelled',{'choice_id':identity,'reason':reason},now)


def _expire_queued(db,now):
    for (identity,) in db.execute("SELECT id FROM actions WHERE status='queued'").fetchall():
        action = _row(db,'actions',identity)
        if now>action['expires_at']:
            _action_status(db,identity,'cancelled',now,'Unstarted action expired.')
            _event(db,'cancelled',{'action_id':identity,'reason':'Unstarted action expired.'},now)


def publish(snapshot, *, root=None, now=None):
    now = _now(now); snapshot = normalize_snapshot(snapshot)
    if not _fresh(snapshot,root,now):
        raise ChoiceRefused('Room observation has no fresh exact bridge instance.')
    with _transaction(root) as (db,state):
        previous = state['snapshot']
        held = _hold_owner_offers(db,previous,snapshot,now)
        if previous is not None and snapshot_digest(previous) != snapshot_digest(snapshot):
            _invalidate(db,now,'Room observation changed.',keep=held)
            if held:
                _event(db,'offer_held',{'choice_ids':held,'reason':'Room changed; owner still in the same call.'},now)
                import logging
                logging.getLogger('astra.voice.choice').info(f'[VOICE] room observation changed but Jasper is still in the call; his invitation stands (held {len(held)} offer, renewed for {OWNER_HOLD_S:.0f} s)')
            if previous['instance_id'] != snapshot['instance_id']:
                # A successor cannot replay an old process's uncertain action.
                for (identity,) in db.execute("SELECT id FROM actions WHERE status='cancel_requested'").fetchall():
                    _action_status(db,identity,'abandoned',now,'Bridge instance ended; outcome unknown.')
                    _event(db,'abandoned',{'action_id':identity,'reason':'Bridge instance ended; outcome unknown.'},now)
        state['snapshot'] = snapshot
    try:   # ASTRA_VOICE_STEP_AWAY: record joins/leaves/owner leaving for her next quiet turn; never ends the step-away
        note_room_change(previous, snapshot, root=root, now=now)
    except Exception:
        pass
    return _copy(snapshot)


def _room(snapshot):
    return snapshot['guild_id'] + ':' + snapshot['channel_id']


def view(*, root=None, now=None):
    now = _now(now); path = _folder(root) / 'voice-choice.sqlite3'
    if not path.exists():
        return {**_initial(),'fresh':False,'pending':None,'actions':[]}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=10)) as db:
            state = _state(db)
            pending = db.execute("SELECT data FROM offers WHERE status='pending' ORDER BY rowid DESC LIMIT 1").fetchone()
            pending = json.loads(pending[0]) if pending else None
            fresh = _fresh(state['snapshot'],root,now)
            if (not fresh or state['paused'] or (pending and (now > pending['expires_at']
                    or pending['snapshot_sha256'] != snapshot_digest(state['snapshot'])))):
                pending = None
            if pending:
                presented = db.execute('SELECT data FROM presentations WHERE id=?',(pending['choice_id'],)).fetchone()
                pending['presentation'] = json.loads(presented[0]) if presented else None
            actions = [_row(db,'actions',r[0]) for r in db.execute('SELECT id FROM actions ORDER BY rowid DESC LIMIT 10').fetchall()]
            return _copy({**state,'fresh':fresh,'pending':pending,'actions':actions})
    except (sqlite3.Error,ValueError,TypeError,KeyError):
        raise ChoiceStateError('Voice choice state is unreadable.') from None


def orphan_reoffer_on():
    """ASTRA_VOICE_ORPHAN_REOFFER (default 1, batch 20261013-2030-behaviour). An offer already
    presented to a turn that ended without deciding, once its 180 s quiet period is over, is
    expired and replaced by a fresh offer. 0 = the presented offer is returned again, and
    mark_presented refuses it for every later turn, as before."""
    return os.environ.get('ASTRA_VOICE_ORPHAN_REOFFER', '1') == '1'


def _bridge_log():
    import log_bridge  # noqa: PLC0415 -- std logging here never reached astra.log
    return log_bridge.logger('astra.voice.choice')


def _orphaned_presentation(db, choice_id, now):
    """The presentation of choice_id when it is past its quiet period and undecided, else None."""
    row = db.execute('SELECT data FROM presentations WHERE id=?',(choice_id,)).fetchone()
    if not row:
        return None
    item = json.loads(row[0])
    if db.execute('SELECT 1 FROM decisions WHERE id=?',(choice_id,)).fetchone():
        return None
    return item if _number(item.get('suppress_until', 0)) <= now else None


# ---- ASTRA_VOICE_STEP_AWAY (3 Dec 2026, Wren for Jasper; default 1; 0 = choices and behaviour exactly as before) ----
# Live 3 Dec 2026 17:41:57: offered "leave" while Jasper was in the call, she chose leave with an empty reason and
# later said she had "popped back to check something quickly"; at 17:53:26 she chose leave again. Leaving is the only
# way the offer let her go and do something. With this on, a leave offer also has step_away: she stays connected
# (people can still talk to her and are answered first), and for STEP_AWAY_S seconds (or her own 60..3600) she may
# use her ordinary quiet time for whatever she wanted to check; no leave offer comes in that time. Leave stays its
# own, separate choice.
STEP_AWAY_S = 300


def step_away_on():
    return os.environ.get('ASTRA_VOICE_STEP_AWAY', '1').strip().lower() not in ('0', 'off', 'no', 'false')


def _step_path(root):
    return _folder(root) / 'voice-step-away.json'


def stepped_away(*, root=None, now=None):
    """{'until','room','choice_id','reason','at'} while a step-away she chose is running, else None."""
    if not step_away_on():
        return None
    now = _now(now)
    try:
        item = json.loads(_step_path(root).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(item, dict) or _number(item.get('until', 0)) <= now:
        return None
    return item


def _write_step_away(root, item):
    path = _step_path(root)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(item, allow_nan=False), encoding='utf-8')
    os.replace(tmp, path)


def _clear_step_away(root):
    path = _step_path(root)
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def _human_bits(value):
    """[{id, name}] from a snapshot or a stored step-away record."""
    rows = (value or {}).get('humans') if isinstance(value, dict) else None
    out = []
    for h in rows or []:
        if not isinstance(h, dict):
            continue
        hid = str(h.get('id') or '').strip()
        name = str(h.get('display_name') or h.get('name') or '').strip()[:80]
        if hid or name:
            out.append({'id': hid, 'name': name or hid})
    return out


def _human_label(row):
    return str((row or {}).get('name') or (row or {}).get('id') or 'someone')[:80]


def _clip_line(text, n=160):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "..."


PERCEPT_KEEP = 12


def note_step_away_percept(kind, text, *, name='', root=None, now=None):
    """Append one fact to the running step-away. No-op when she is not stepped away, or the switch is off.
    Never ends the step-away."""
    if not step_away_on():
        return None
    now = _now(now)
    item = stepped_away(root=root, now=now)
    if not item:
        return None
    line = _clip_line(text, 240)
    percepts = list(item.get('percepts') or [])
    last = percepts[-1] if percepts else None
    if last and last.get('kind') == kind and last.get('text') == line and now - _number(last.get('at', 0) or 0) < 2.0:
        return item
    percepts.append({'at': now, 'kind': str(kind)[:40], 'text': line, 'name': str(name or '')[:80]})
    item['percepts'] = percepts[-PERCEPT_KEEP:]
    _write_step_away(root, item)
    try:
        _bridge_log().info(f"[VOICE_STEP_AWAY] {kind}: {line[:160]}")
    except Exception:
        pass
    return item


def note_room_change(previous, snapshot, *, root=None, now=None):
    """Joins, leaves, and the owner leaving the room, recorded only while she is stepped away."""
    if not step_away_on() or previous is None or snapshot is None:
        return
    if not stepped_away(root=root, now=now):
        return
    before = {h['id']: h for h in _human_bits(previous) if h['id']}
    after = {h['id']: h for h in _human_bits(snapshot) if h['id']}
    now = _now(now)
    for hid in [i for i in after if i not in before]:
        note_step_away_percept('join', '%s joined the call.' % _human_label(after[hid]),
                               name=_human_label(after[hid]), root=root, now=now)
    left = [before[i] for i in before if i not in after]
    owner_ids_now = set()
    try:
        owner_ids_now = owner_ids()
    except Exception:
        owner_ids_now = set()
    owner_left = [h for h in left if h['id'] in owner_ids_now]
    for h in left:
        if h in owner_left:
            continue
        note_step_away_percept('leave', '%s left the call.' % _human_label(h),
                               name=_human_label(h), root=root, now=now)
    for h in owner_left:
        note_step_away_percept('owner_left', '%s left the call.' % _human_label(h),
                               name=_human_label(h), root=root, now=now)
    item = stepped_away(root=root, now=now)
    if item is not None:
        item['humans'] = [{'id': h['id'], 'display_name': h['name']} for h in _human_bits(snapshot)]
        _write_step_away(root, item)


def note_speech(name, text, *, root=None, now=None):
    """A line said to her in the call, recorded only while she is stepped away. Does not end the step-away."""
    who = str(name or 'someone').strip()[:80] or 'someone'
    body = _clip_line(text, 160)
    if not body:
        return None
    return note_step_away_percept('speech', '%s spoke to you: "%s"' % (who, body),
                                  name=who, root=root, now=now)


def step_away_facts(*, root=None, now=None, snapshot=None):
    """The prompt fact for a quiet-time turn while she is stepped away, or ''."""
    item = stepped_away(root=root, now=now)
    if not item:
        return ''
    now = _now(now)
    why = str(item.get('reason') or '').strip()[:120]
    parts = ['You stepped away from your Discord voice call to check something'
             + (' ("%s")' % why if why else '')
             + '. You are still connected. Anyone there who talks to you is answered first; that does not end this step-away.']
    humans = _human_bits(snapshot) or _human_bits(item)
    parts.append(('In the call with you now: %s.' % ', '.join(_human_label(h) for h in humans))
                 if humans else 'Nobody else is in the call now.')
    percepts = list(item.get('percepts') or [])
    if percepts:
        shown = []
        for p in percepts:
            age = max(0.0, now - _number(p.get('at', 0) or 0))
            shown.append('%s (%.0f s ago)' % (p.get('text') or p.get('kind'), age))
        parts.append('Since you stepped away: ' + ' '.join(shown))
    parts.append('These are facts, not a request to come back. If you want to attend to the call again, use discord_voice with action come_back (you stay connected). Leaving is a separate choice, offered again once you come back or when this step-away ends.')
    return ' '.join(parts)


def come_back(reason='', *, root=None, now=None):
    """End a step-away she chose: she stays connected, and a leave offer may be presented again. Never disconnects."""
    now = _now(now)
    if not step_away_on():
        raise ChoiceRefused('Stepping away is not available.')
    if not isinstance(reason, str) or len(reason) > 500:
        raise ChoiceRefused('Invalid voice choice.')
    item = stepped_away(root=root, now=now)
    if not item:
        raise ChoiceRefused('You are not stepped away from a call.')
    with _transaction(root) as (db, state):
        state['cooldown_until'] = 0.0
        state['cooldown_room'] = ''
        _event(db, 'step_away_ended', {'choice_id': item.get('choice_id'), 'reason': reason, 'how': 'come_back'}, now)
    _clear_step_away(root)
    _bridge_log().info(f"[VOICE_STEP_AWAY] she came back to the call and stays connected "
                       f"(reason: {reason.strip()[:120] or 'none given'})")
    return {'accepted': True, 'choice': 'come_back', 'stays_connected': True, 'reason': reason, 'decided_at': now}


def offer(*, role=None, root=None, now=None):
    now = _now(now)
    if role not in (None,'leave'):
        raise ChoiceRefused('Invalid explicit voice opportunity.')
    _none('')
    current = view(root=root,now=now)
    snapshot = current['snapshot']
    if (not current['fresh'] or current['paused'] or not snapshot['eligible']
            or snapshot['connection_source'] == 'owner'):
        if not current['fresh']:
            return _none('no fresh bridge observation of the room')
        if current['paused']:
            return _none('voice paused by an owner stop')
        if not snapshot['eligible']:
            return _none(f"room not eligible: {snapshot['eligibility_reason']}")
        return _none('a call the owner started is already connected')
    actual_role = 'leave' if snapshot['connected_channel_id'] == snapshot['channel_id'] else 'join'
    if (snapshot['connected_channel_id'] and actual_role != 'leave') or (actual_role=='join' and not snapshot['humans']):
        return _none('already connected to another channel' if snapshot['connected_channel_id'] else 'no humans in the room')
    if role is not None and role != actual_role:
        return _none(f'asked for {role} but the room calls for {actual_role}')
    invited = owner_invite_on() and actual_role == 'join' and bool(owner_present(snapshot['humans']))
    import voice_invite
    if role is None and actual_role == 'join' and voice_invite.self_state_on():
        # ASTRA_VOICE_INVITE_SELF_STATE: a hard limit (free RAM as the bridge counts it, or the GPU gate)
        # means no invitation at all -- said plainly, never a yes that fails silently.
        _held = voice_invite.hold_reason(now)
        voice_invite.note_hold(_held, now)
        if _held[0]:
            return _none(f'voice held: {_held[1]}')
    _plain = invited and voice_invite.plain_on()
    with _transaction(root) as (db,state):
        snapshot = state['snapshot']
        if state['paused'] or not _fresh(snapshot,root,now) or snapshot_digest(snapshot) != snapshot_digest(current['snapshot']):
            return _none('room changed while offering')
        if role is None and later_after_activity_on():
            wait = _active_wait(db,now)
            if wait and wait['room'] == _room(snapshot):
                _joined = _new_since_later(db, snapshot, now) if _plain else []
                if not _joined:
                    return _none('waiting for her current activity to end (she said later while busy)')
                db.execute('DELETE FROM later_waits WHERE id=1')
                _event(db,'later_wait_ended',{'choice_id':wait['choice_id'],'new_people':len(_joined)},now)
                state['cooldown_until'] = 0.0
                _bridge_log().info(f"[VOICE] someone new joined the call ({', '.join(_joined)}) after she said later; offering again")
        if role is None and state['cooldown_room']==_room(snapshot) and now < state['cooldown_until']:
            _joined = _new_since_later(db, snapshot, now) if _plain else []
            if _joined:
                # ASTRA_VOICE_INVITE_PLAIN: a change in the call is a new moment, not a repeat of the one she put off
                _bridge_log().info(f"[VOICE] someone new joined the call ({', '.join(_joined)}) after she said later; "
                                   f"offering again ({state['cooldown_until'] - now:.0f} s of her later set aside)")
            elif invited and _owner_new_session(db, snapshot, now):
                import logging
                logging.getLogger('astra.voice.choice').info(f'[VOICE] owner joined after an earlier decline; his presence is a new invitation, cooldown ({state["cooldown_until"] - now:.0f} s left) set aside for this room session')
            else:
                return _none(f"cooldown for this room, {state['cooldown_until'] - now:.0f} s left" + (' (owner present, but he was there when she declined, or a presentation is still in its quiet period)' if invited else ''))
        _expire_queued(db,now)
        if db.execute("SELECT 1 FROM actions WHERE status IN ('queued','claimed','cancel_requested')").fetchone():
            return _none('a join or leave request is already in flight')
        pending = db.execute("SELECT id FROM offers WHERE status='pending' ORDER BY rowid DESC LIMIT 1").fetchone()
        if pending:
            item = _row(db,'offers',pending[0]);item.pop('status')
            if now <= item['expires_at'] and item['snapshot_sha256']==snapshot_digest(snapshot):
                _orphan = _orphaned_presentation(db, pending[0], now) if orphan_reoffer_on() else None
                if _orphan is None:
                    return item
                # ASTRA_VOICE_ORPHAN_REOFFER: presented to a turn that ended undecided (live 2026-10-13
                # 16:05:24, a model connection error); mark_presented refuses every later turn as
                # 'already presented', so each heartbeat turn was withdrawn at once until the hold ran out.
                db.execute("UPDATE offers SET status='expired' WHERE id=?",(pending[0],))
                _event(db,'offer_orphaned',{'choice_id':pending[0],'turn_id':_orphan.get('turn_id')},now)
                _bridge_log().info(f"[VOICE_ORPHAN] offer {pending[0][:8]} was presented to turn "
                                   f"{str(_orphan.get('turn_id'))[:8]}, which ended without a choice; "
                                   f"making a fresh offer instead of refusing every later turn")
            db.execute("UPDATE offers SET status='expired' WHERE id=?",(pending[0],))
            _event(db,'offer_expired',{'choice_id':pending[0]},now)
        item = {**snapshot,'choice_id':uuid.uuid4().hex,'role':actual_role,
                'session_id':snapshot['connected_session_id'],'snapshot':snapshot,
                'snapshot_sha256':snapshot_digest(snapshot),'created_at':now,
                'expires_at':now+(OWNER_HOLD_S if invited and invite_hold_on() else CHOICE_TTL),
                'choices':([actual_role,'step_away','decline','later'] if actual_role == 'leave' and step_away_on()
                           else [actual_role,'decline','later'])}
        if owner_invite_on():
            item['invited_by_owner'] = invited
        db.execute('INSERT INTO offers VALUES(?,?,?)',(item['choice_id'],json.dumps(item),'pending'))
        _event(db,'offered',item,now)
        return _copy(item)


def choose(choice_id, choice, reason='', *, seconds=None, root=None, now=None):
    now = _now(now)
    if (choice not in ('join','decline','later','leave') + (('step_away',) if step_away_on() else ())
            or not isinstance(reason,str) or len(reason)>500):
        raise ChoiceRefused('Invalid voice choice.')
    if seconds is not None and (choice not in ('later','step_away') or type(seconds) is not int or not 60<=seconds<=3600):
        raise ChoiceRefused('Later or step_away seconds must be an integer from 60 to 3600.')
    with _transaction(root) as (db,state):
        old = db.execute('SELECT data FROM decisions WHERE id=?',(choice_id,)).fetchone()
        if old:
            result = json.loads(old[0])
            if result['choice'] != choice:
                raise ChoiceRefused('Voice choice was already decided.')
            return {**result,'duplicate':True}
        pending = _row(db,'offers',choice_id); snapshot = state['snapshot']
        if (not pending or pending['status']!='pending' or choice not in pending['choices']
                or state['paused'] or now > pending['expires_at'] or not _fresh(snapshot,root,now)
                or snapshot_digest(snapshot)!=pending['snapshot_sha256']):
            raise ChoiceRefused('Voice choice expired or its exact room changed.')
        action_id = uuid.uuid4().hex if choice in ('join','leave') else None
        result = {'accepted':True,'choice_id':choice_id,'choice':choice,'reason':reason,
                  'action_id':action_id,'decided_at':now}
        if voice_reason_on() and not reason.strip():
            import logging
            logging.getLogger('astra.voice.choice').info(
                f"[VOICE] choice '{choice}' made without a reason")
        db.execute('INSERT INTO decisions VALUES(?,?)',(choice_id,json.dumps(result)))
        db.execute("UPDATE offers SET status='decided' WHERE id=?",(choice_id,))
        _event(db,'decided',result,now)
        if action_id:
            action = {'action_id':action_id,'choice_id':choice_id,'choice':choice,
                      'instance_id':snapshot['instance_id'],'snapshot':snapshot,
                      'snapshot_sha256':pending['snapshot_sha256'],
                      # ASTRA_VOICE_INVITE_HOLD: a held invitation may last minutes; the
                      # join request it produces keeps the original 60 s claim window.
                      'expires_at':(min(pending['expires_at'],now+CHOICE_TTL) if invite_hold_on() else pending['expires_at']),'reason':reason}
            db.execute('INSERT INTO actions VALUES(?,?,?)',(action_id,json.dumps(action),'queued'))
        elif choice == 'step_away':
            away = int(seconds or STEP_AWAY_S)
            state.update(cooldown_room=_room(snapshot),cooldown_until=now+away)
            result['stays_connected'] = True
            result['step_away_until'] = now + away
            _write_step_away(root, {'until': now + away, 'room': _room(snapshot), 'choice_id': choice_id,
                                    'reason': reason[:200], 'at': now,
                                    'humans': [{'id': h['id'], 'display_name': h['name']} for h in _human_bits(snapshot)],
                                    'percepts': []})
            _bridge_log().info(f"[VOICE_STEP_AWAY] she stepped away from the call for up to {away} s and stays "
                               f"connected; people there are still answered first (reason: {reason.strip()[:120] or 'none given'})")
        else:
            state.update(cooldown_room=_room(snapshot),cooldown_until=now+(600 if choice=='decline' else
                         __import__('voice_invite').later_seconds(seconds, pending.get('invited_by_owner') is True)))
        return _copy(result)


def mark_presented(choice_id, turn_id, *, root=None, now=None):
    """Record a native opportunity presentation, never a decision or action."""
    now = _now(now)
    if not isinstance(turn_id,str) or not _SESSION.fullmatch(turn_id):
        raise ChoiceRefused('Invalid native presentation turn.')
    with _transaction(root) as (db,state):
        previous = db.execute('SELECT data FROM presentations WHERE id=?',(choice_id,)).fetchone()
        if previous:
            item = json.loads(previous[0])
            if item['turn_id'] != turn_id:
                raise ChoiceRefused('Voice choice was already presented.')
            return {**item,'duplicate':True}
        pending = _row(db,'offers',choice_id)
        if (not pending or pending['status']!='pending' or state['paused']
                or now>pending['expires_at'] or not _fresh(state['snapshot'],root,now)
                or pending['snapshot_sha256'] != snapshot_digest(state['snapshot'])):
            raise ChoiceRefused('Voice presentation expired or its room changed.')
        item = {'choice_id':choice_id,'turn_id':turn_id,'presented_at':now,'suppress_until':now+180}
        db.execute('INSERT INTO presentations VALUES(?,?)',(choice_id,json.dumps(item)))
        state.update(cooldown_room=_room(state['snapshot']),cooldown_until=max(state['cooldown_until'],now+180))
        _event(db,'presented',item,now)
        return _copy(item)


def take_action(instance_id, current_snapshot, *, root=None, now=None):
    now = _now(now); current_snapshot = normalize_snapshot(current_snapshot)
    if current_snapshot['instance_id'] != instance_id or not _fresh(current_snapshot,root,now):
        return None
    with _transaction(root) as (db,state):
        if state['paused'] or not _fresh(state['snapshot'],root,now):
            return None
        _expire_queued(db,now)
        row = db.execute("SELECT id FROM actions WHERE status='queued' ORDER BY rowid LIMIT 1").fetchone()
        action = _row(db,'actions',row[0]) if row else None
        if (not action or action['instance_id']!=instance_id or now>action['expires_at']
                or snapshot_digest(current_snapshot)!=action['snapshot_sha256']
                or snapshot_digest(state['snapshot'])!=action['snapshot_sha256']):
            return None
        db.execute("UPDATE actions SET status='claimed' WHERE id=?",(action['action_id'],))
        _event(db,'claimed',{'action_id':action['action_id']},now)
        action['status']='claimed'
        return _copy(action)


_GRACE_LOGGED = set()


def _join_grace_s():
    """ASTRA_VOICE_JOIN_GRACE (default on, 2026-10-12): seconds after the bridge CLAIMED her join during which
    preparation may outlast the 60 s offer (ASTRA_VOICE_JOIN_GRACE_S, default 120, at most 600). 0 = off."""
    if os.environ.get('ASTRA_VOICE_JOIN_GRACE', '1') == '0':
        return 0.0
    try:
        value = float(os.environ.get('ASTRA_VOICE_JOIN_GRACE_S', '120'))
    except ValueError:
        value = 120.0
    return max(0.0, min(600.0, value)) if math.isfinite(value) else 120.0


def _claimed_at(action_id, root):
    """When the bridge claimed this action, from its own 'claimed' event; None if not recorded."""
    path = _folder(root) / 'voice-choice.sqlite3'
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=10)) as db:
        for (data,) in db.execute("SELECT data FROM events WHERE data LIKE ? ORDER BY id DESC LIMIT 20",
                                  ('%"claimed"%' + action_id + '%',)).fetchall():
            event = json.loads(data)
            if event.get('kind') == 'claimed' and (event.get('value') or {}).get('action_id') == action_id:
                return _number(event['at'])
    return None


def action_current(action_id, instance_id, *, root=None, now=None):
    now = _now(now); current = view(root=root,now=now)
    if current['paused'] or not current['fresh']:
        return False
    action = next((a for a in current['actions'] if a['action_id']==action_id),None)
    if not (action and action['status']=='claimed' and action['instance_id']==instance_id
            and snapshot_digest(current['snapshot'])==action['snapshot_sha256']):
        return False
    if now<=action['expires_at']:
        return True
    # ASTRA_VOICE_JOIN_GRACE: a join she chose and the bridge claimed in time may finish preparing (loading speech
    # models, connecting) after the offer's 60 s, within the grace after the claim. Room, people, pause, stop and
    # bridge instance are still checked above on every call; an unclaimed offer or queued action never gets this.
    grace = _join_grace_s()
    if not grace or action.get('choice') != 'join':
        return False
    try:
        claimed = _claimed_at(action_id, root)
    except (sqlite3.Error, ValueError, TypeError, KeyError, ChoiceRefused):
        return False
    if claimed is None or claimed > action['expires_at'] or now > claimed + grace:
        return False
    if action_id not in _GRACE_LOGGED:
        _GRACE_LOGGED.add(action_id)
        import logging
        logging.getLogger('astra.voice.choice').info(f'[VOICE] join grace in use: action {action_id[:8]} claimed {now - claimed:.0f} s ago, offer expired {now - action["expires_at"]:.0f} s ago; room and people unchanged; grace ends in {claimed + grace - now:.0f} s')
    return True


def finish_action(action_id, status, *, detail='', root=None, now=None):
    now = _now(now)
    if status not in ('completed','failed','cancelled') or not isinstance(detail,str) or len(detail)>500:
        raise ChoiceRefused('Invalid action completion.')
    with _transaction(root) as (db,state):
        action = _row(db,'actions',action_id)
        if not action:
            raise ChoiceRefused('Unknown voice action.')
        if action['status'] in ('completed','failed','cancelled'):
            if action['status'] != status:
                raise ChoiceRefused('Voice action already has a terminal outcome.')
            return {'action_id':action_id,'status':status,'duplicate':True}
        if action['status'] not in ('claimed','cancel_requested'):
            raise ChoiceRefused('Only a claimed voice action can finish.')
        result = {'action_id':action_id,'status':status,'detail':detail,'finished_at':now}
        _action_status(db,action_id,status,now,detail)
        _event(db,'action_finished',result,now)
        state.update(cooldown_room=_room(action['snapshot']),cooldown_until=max(state['cooldown_until'],now+180))
        return result


def owner_stop(*, reason='owner stop', root=None, now=None):
    now = _now(now)
    if not isinstance(reason,str) or len(reason)>240:
        raise ChoiceRefused('Invalid pause reason.')
    with _transaction(root) as (db,state):
        _invalidate(db,now,'Owner stop.')
        state.update(paused=True,pause_reason=reason)
        _event(db,'owner_pause',{'reason':reason},now)
    return {'paused':True}


def release_pause(reason='', *, root=None, now=None):
    """Explicit operator resume only; it never queues or executes a join."""
    now = _now(now)
    if not isinstance(reason,str) or len(reason)>240:
        raise ChoiceRefused('Invalid release reason.')
    with _transaction(root) as (db,state):
        state.update(paused=False,pause_reason='')
        _event(db,'owner_resume',{'reason':reason},now)
    return {'paused':False}
