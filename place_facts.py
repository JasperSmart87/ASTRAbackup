"""place_facts.py -- where the body is, as plain facts, for her awake solo turns (place_facts_pkg, 29 Oct 2026).

Wren for Jasper, 29 Oct 2026 (Jasper: "i was hoping the controller would give her more autonomy and independence" /
"What is stopping her?" / "yes please"). Every switch is ON only when exactly "1"; unset or anything else = off, and
off = nothing in this module runs (every caller checks the switch first) and her prompts are byte-identical.

ASTRA_PLACE_FACTS
  * prompt_block(): a short facts block added to every awake solo / free-time turn prompt (daily_agenda.step):
      1. the place line: where the body is (room report zone, "at the X" within 1.2 m, "on the bed"), the settled
         posture and how long it has been held (proprioception), metres to the main places (nearest window, bed, desk,
         mirror, garden door) and what is within arm's reach (<= 0.8 m). No live room report -> said plainly.
      2. beyond reach: changes since the last solo turn's snapshot (a lamp / opening switched, moon up or set,
         daylight band, an object id that was never in a room report before), each with its distance; when the
         mirror was last looked into (the /vessel/mirror reflection, kept here from install on); when the body was
         last by a window (room reports from install on; before that, the newest window body action in world.sqlite3).
      3. the body code's idle beat ("I could go to X", until now log-only) as one labelled fact with its distance.
         Not a check-in; nothing acts on it; it is not an answer anybody waits for.
  * the facts are from her own eyes in her own simulated room (the renderer's room report), never the camera.
  * nothing here writes a want or a feeling; nothing blocks, delays or reorders anything she chooses.
State: data/place_facts.json (ASTRA_PLACE_FACTS_FILE overrides), written only while the switch is on.
"""
from __future__ import annotations

import json
import os
import threading
import time

REACH_M = 0.8          # world_state.room_view's "within reach"
BY_M = 1.2             # world_state.room_view's "by the X"
MAIN = (('bed', 'bed'), ('desk', 'desk'), ('mirror', 'mirror'), ('door', 'garden door'))
WINDOWS = ('window_left', 'window_right')
NOT_HELD = ('sky', 'ground', 'place')                     # sun/moon, path, the garden itself: no "within reach"
OUTDOOR = ('tree', 'plants', 'sky', 'ground', 'place')
# Ids the scene always has (astra_room.mjs + the vessel's crystals and ball). Anything else in a room report is new.
FIXED = {'bed', 'diary', 'bedside_lamp', 'far_lamp', 'desk', 'chair', 'desk_lamp', 'bookshelf', 'wardrobe', 'mirror',
         'door', 'window_left', 'window_right', 'vase', 'water_butt', 'path', 'garden', 'hedge', 'sun', 'moon', 'ball',
         'palette', 'viewer'}
BEAT_SHOWN_S = 3600.0  # an idle beat older than an hour is not shown
SAVE_EVERY_S = 60.0

_LOCK = threading.Lock()
_S = {'loaded': False, 'records_since': 0.0, 'by': {}, 'mirror_at': 0.0, 'shown': None, 'seen': [], 'new': {},
      'seeded': False, 'beat': None, 'saved_at': 0.0, 'dirty': False}


def on() -> bool:
    return os.environ.get('ASTRA_PLACE_FACTS', '0') == '1'


def _path() -> str:
    return os.environ.get('ASTRA_PLACE_FACTS_FILE') or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'data', 'place_facts.json')


def _clock(ts) -> str:
    return time.strftime('%H:%M', time.localtime(ts))


def _when(ts, now) -> str:
    """'21:49' today, '28 Oct 00:30' otherwise."""
    if time.strftime('%Y%m%d', time.localtime(ts)) == time.strftime('%Y%m%d', time.localtime(now)):
        return _clock(ts)
    return time.strftime('%d %b %H:%M', time.localtime(ts)).lstrip('0')


def _dur(s) -> str:
    s = max(0, int(s))
    if s < 60:
        return 'under a minute'
    m = s // 60
    return f'{m} min' if m < 90 else f'{m // 60} h {m % 60} min'


def _name(identity) -> str:
    return str(identity).replace('_', ' ')


def _m(d) -> str:
    return f'{float(d):.1f} m'


def _load(now=None) -> None:
    """Under _LOCK. Once per process."""
    if _S['loaded']:
        return
    _S['loaded'] = True
    try:
        with open(_path(), encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, dict):
            for k in ('records_since', 'mirror_at'):
                if isinstance(data.get(k), (int, float)):
                    _S[k] = float(data[k])
            for k in ('by', 'new'):
                if isinstance(data.get(k), dict):
                    _S[k] = data[k]
            if isinstance(data.get('shown'), dict):
                _S['shown'] = data['shown']
            if isinstance(data.get('seen'), list):
                _S['seen'] = [str(x) for x in data['seen']][:400]
            _S['seeded'] = data.get('seeded') is True
    except (OSError, ValueError):
        pass
    if not _S['records_since']:
        _S['records_since'] = time.time() if now is None else now
        _S['dirty'] = True


def _save(now, force=False) -> None:
    """Under _LOCK."""
    if not (_S['dirty'] or force) or (not force and now - _S['saved_at'] < SAVE_EVERY_S):
        return
    path = _path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({k: _S[k] for k in ('records_since', 'by', 'mirror_at', 'shown', 'seen', 'new', 'seeded')}, f)
        os.replace(tmp, path)
        _S['saved_at'] = now
        _S['dirty'] = False
    except OSError:
        pass


def _mirror_live() -> float:
    try:
        import interoception  # noqa: PLC0415
        return float(interoception._MIRROR_LIVE.get('at') or 0.0)
    except Exception:  # noqa: BLE001
        return 0.0


def _things(room) -> dict:
    return {t['id']: t for t in (room or {}).get('things') or [] if isinstance(t, dict) and t.get('id')}


# --------------------------------------------------------------------------- hooks (callers check on() first)
def note_room(room, now=None) -> None:
    """world_state.observe, after a room report is accepted (every 4-5 s). Records only: by a window or main place,
    object ids never reported before, the mirror's last look. Never raises."""
    try:
        now = time.time() if now is None else now
        things = _things(room)
        with _LOCK:
            _load(now)
            for ident, t in things.items():
                if (ident in WINDOWS or ident in dict(MAIN)) and t['distance_m'] <= BY_M:
                    _S['by'][ident] = {'at': now, 'how': 'room report'}
                    _S['dirty'] = True
            seen = set(_S['seen'])
            fresh = [i for i in things if i not in seen]
            if fresh:
                if seen:   # the first report is the baseline, not news
                    for i in fresh:
                        if _is_new_kind(i, things[i]):
                            _S['new'][i] = {'at': now}
                _S['seen'] = (list(seen) + fresh)[-400:]
                _S['dirty'] = True
            m = _mirror_live()
            if m > _S['mirror_at']:
                _S['mirror_at'] = m
                _S['dirty'] = True
            _save(now)
    except Exception:  # noqa: BLE001
        pass


def _is_new_kind(ident, thing) -> bool:
    if ident in FIXED or thing.get('kind') in OUTDOOR:
        return False
    return not (ident.startswith(('tree', 'flowers_', 'crystal')))


def note_beat(beat, now=None) -> None:
    """app.waking_watcher, every beat (~1.2 s). Keeps the newest "I could go to X" the body code produced. Never raises."""
    try:
        nxt = str((beat or {}).get('next') or '')
        pre = 'I could go to '
        if os.environ.get('ASTRA_IDLE_FACTS', '0') == '1' and nxt.startswith('in view: '):   # pad_reach_pkg
            pre = 'in view: '
        if not nxt.startswith(pre):
            return
        thing = nxt[len(pre):].strip()[:60]
        if not thing:
            return
        now = time.time() if now is None else now
        with _LOCK:
            b = _S['beat']
            if b and b['thing'] == thing:
                b['last'] = now
            else:
                _S['beat'] = {'thing': thing, 'since': now, 'last': now}
    except Exception:  # noqa: BLE001
        pass


# --------------------------------------------------------------------------- reading
def live_room():
    """The room report exactly as world_state.room_view() decides it is live (same clock, same test); None otherwise."""
    import world_state  # noqa: PLC0415
    if not world_state.room_on():
        return None
    import body_telemetry  # noqa: PLC0415
    with world_state.LOCK:
        body = dict(world_state._BODY)
    room = body.get('room')
    age = time.time() - body.get('at', 0)
    live = (bool(room) and 0 <= age < world_state.room_view_fresh_s()
            and (not body.get('publisher_id') or body['publisher_id'] == body_telemetry.owner()))
    return room if live else None


def posture_words(now=None, skeleton=None) -> str:
    """'standing 47 min' from the settled posture; unknown said plainly."""
    now = time.time() if now is None else now
    try:
        if skeleton is None:
            import proprioception  # noqa: PLC0415
            skeleton = proprioception.read()
        import body_sense  # noqa: PLC0415
        if not body_sense._fresh(skeleton, now)['available']:
            return 'posture unknown (no fresh body report)'
        p = skeleton.get('posture') or {}
        name = p.get('settled') or p.get('name')
        if not isinstance(name, str) or not name or name == 'unknown':
            return 'posture unknown'
        since = p.get('since')
        words = name
        if isinstance(since, (int, float)) and 0 <= now - since < 7 * 86400:
            words += ' ' + _dur(now - since)
        if p.get('transition'):
            words += f" (changing: {str(p['transition'])[:30]})"
        return words
    except Exception:  # noqa: BLE001
        return 'posture unknown'


def place_line(room, now=None, skeleton=None) -> str:
    """Line 1. room = a live room report (world_state._BODY['room']) or None."""
    now = time.time() if now is None else now
    if not room:
        return 'Place (own eyes): where the body is is unknown (no live room report).'
    things = _things(room)
    ordered = sorted(things.values(), key=lambda t: t['distance_m'])
    inside = [t for t in ordered if t.get('kind') not in OUTDOOR]
    zone = room.get('zone')
    where = ('in the garden' if zone == 'garden' else 'in the doorway to the garden' if zone == 'doorway'
             else 'in the bedroom')
    if room.get('on_bed'):
        where = 'on the bed'
    elif inside and inside[0]['distance_m'] <= BY_M:
        where = f"at the {_name(inside[0]['id'])}"
    parts = []
    wins = [things[w] for w in WINDOWS if w in things]
    if wins:
        w = min(wins, key=lambda t: t['distance_m'])
        parts.append(f"{_name(w['id'])} {_m(w['distance_m'])}")
    for ident, label in MAIN:
        if ident in things:
            label = 'door' if (ident == 'door' and os.environ.get('ASTRA_PAD_NAME_MAP', '0') == '1') else label   # pad_words_pkg: one name
            parts.append(f"{label} {_m(things[ident]['distance_m'])}")
    reach = [_name(t['id']) for t in ordered if t['distance_m'] <= REACH_M and t.get('kind') not in NOT_HELD][:5]
    short_txt = ''
    if os.environ.get('ASTRA_REACH_TRUE', '0') == '1':   # fix_r25: a hand that fell short is not "within reach"
        try:
            import mirror_facts  # noqa: PLC0415
            try:
                import pad_result  # noqa: PLC0415
                rows = pad_result.receipts()
            except Exception:  # noqa: BLE001
                rows = []
            near = [t for t in ordered if t['distance_m'] <= REACH_M and t.get('kind') not in NOT_HELD][:5]
            got, short = [], []
            for t in near:
                s = mirror_facts.short_for(t['id'], rows)
                (short if s else got).append((t, s))
            reach = [_name(t['id']) for t, _ in got]
            if short:
                short_txt = (' Close, but the hand did not reach: '
                             + ', '.join(mirror_facts.short_words(_name(t['id']), s) for t, s in short) + '.')
        except Exception:  # noqa: BLE001
            short_txt = ''
    line = (f"Place (own eyes, {_clock(now)}): body {where}, {posture_words(now, skeleton)}. "
            + (', '.join(parts)[:1].upper() + ', '.join(parts)[1:] + '. ' if parts else '')
            + 'Within reach: ' + (', '.join(reach) if reach else 'nothing') + '.' + short_txt)
    return line


def _band(day):
    if day is None:
        return None
    return 'night' if day < .05 else 'dusk or dawn' if day < .35 else 'softening daylight' if day < .8 else 'full daylight'


def _snapshot(room, now) -> dict:
    return {'at': now, 'lamps': dict(room.get('lamps') or {}), 'open': dict(room.get('openings') or {}),
            'moon': room.get('moon'), 'band': _band(room.get('daylight'))}


def _dist(things, ident) -> str:
    t = things.get(ident)
    return f', {_m(t["distance_m"])}' if t else ''


def change_facts(room, now=None) -> list:
    """Line 2 items: changes since the last shown snapshot (out of reach only), mirror, window. Under _LOCK."""
    now = time.time() if now is None else now
    out = []
    things = _things(room)
    prev = _S['shown']
    if room and prev:
        was = _clock(prev.get('at') or now)
        for key, words in (('lamps', ('on', 'off')), ('open', ('open', 'closed'))):
            for ident, v in (room.get('openings' if key == 'open' else 'lamps') or {}).items():
                old = (prev.get(key) or {}).get(ident)
                t = things.get(ident)
                if old is not None and old != v and not (t and t['distance_m'] <= REACH_M):
                    out.append(f"{_name(ident)} {words[0] if v else words[1]} now (was {words[1] if v else words[0]} "
                               f"at {was}){_dist(things, ident)}")
        moon, pmoon = room.get('moon') or '', prev.get('moon') or ''
        if moon and pmoon and moon != pmoon:
            if moon.endswith(', up') and not pmoon.endswith(', up'):
                out.append(f"moon up now ({moon[:-4]})")
            elif pmoon.endswith(', up') and not moon.endswith(', up'):
                out.append(f"moon set since {was}")
        band = _band(room.get('daylight'))
        if band and prev.get('band') and band != prev['band']:
            out.append(f"outside now {band} (was {prev['band']} at {was})")
    for ident, rec in sorted(_S['new'].items(), key=lambda kv: kv[1].get('at', 0)):
        if prev and rec.get('at', 0) > (prev.get('at') or 0) and ident in things and things[ident]['distance_m'] > REACH_M:
            out.append(f"new in the room report since {_clock(rec['at'])}: {_name(ident)}{_dist(things, ident)}")
    if os.environ.get('ASTRA_MIRROR_FACTS', '0') == '1':   # fix_r25: one plain mirror line, near or far
        try:
            import mirror_facts  # noqa: PLC0415
            mt = things.get('mirror')
            mirror_at = max(_S['mirror_at'], _mirror_live())
            out.append(mirror_facts.mirror_line(
                f"last look into it {_when(mirror_at, now)}" if mirror_at else
                f"no look into it recorded since {_when(_S['records_since'], now)}", mt['distance_m'] if mt else None))
        except Exception:  # noqa: BLE001
            pass
    elif 'mirror' not in things or things['mirror']['distance_m'] > REACH_M:
        mirror_at = max(_S['mirror_at'], _mirror_live())
        out.append(f"mirror last looked into {_when(mirror_at, now)}" if mirror_at else
                   f"mirror: no look into it recorded since {_when(_S['records_since'], now)}")
    if not any(w in things and things[w]['distance_m'] <= BY_M for w in WINDOWS):
        by = [(r.get('at', 0), w, r) for w, r in _S['by'].items() if w in WINDOWS and isinstance(r, dict)]
        if by:
            at, w, r = max(by, key=lambda x: x[0])
            out.append(f"last by a window ({_name(w)}) {_when(at, now)}" if r.get('how') == 'room report' else
                       f"last window body action {_when(at, now)} ({r.get('how')})")
        else:
            out.append(f"no time by a window recorded since {_when(_S['records_since'], now)}")
    return out


def _seed_windows() -> None:
    """Under _LOCK, once: the newest body action at a window in world.sqlite3 (read-only), so the first turns are
    not blank. Labelled as a body action, not as standing there."""
    if _S['seeded']:
        return
    _S['seeded'] = True
    _S['dirty'] = True
    if any(w in _S['by'] for w in WINDOWS):
        return
    try:
        import sqlite3  # noqa: PLC0415
        import world_state  # noqa: PLC0415
        db = sqlite3.connect('file:' + str(world_state.PATH) + '?mode=ro', uri=True, timeout=2)
        try:
            row = db.execute("SELECT at, json_extract(data,'$.target'), json_extract(data,'$.action'), "
                             "json_extract(data,'$.outcome') FROM body_actions WHERE json_extract(data,'$.target') "
                             "IN ('window_left','window_right') AND json_extract(data,'$.outcome') NOT IN "
                             "('dispatched','') ORDER BY at DESC LIMIT 1").fetchone()
        finally:
            db.close()
        if row:
            _S['by'][row[1]] = {'at': float(row[0]), 'how': f"{row[2]} {_name(row[1])}, {row[3]}"[:60]}
    except Exception:  # noqa: BLE001
        pass


def beat_line(room, now=None) -> str:
    """Line 3: the body code's idle beat. '' when none in the last hour. Under _LOCK."""
    now = time.time() if now is None else now
    b = _S['beat']
    if not b or now - b['last'] > BEAT_SHOWN_S:
        return ''
    t = _things(room).get(b['thing'])
    where = _m(t['distance_m']) if t else 'not in the room report now'
    return f"Body-code idle beat {_clock(b['last'])}: {_name(b['thing'])}, {where}."


def prompt_block(now=None, room=None, skeleton=None) -> str:
    """daily_agenda.step: the whole block, starting with a newline. '' when off."""
    if not on():
        return ''
    now = time.time() if now is None else now
    room = live_room() if room is None else room
    line = place_line(room, now, skeleton)
    with _LOCK:
        _load(now)
        _seed_windows()
        changes = change_facts(room, now)
        beat = beat_line(room, now)
        if room:
            _S['shown'] = _snapshot(room, now)
            _S['dirty'] = True
        _save(now, force=True)
    out = '\n' + line
    if changes:
        out += '\nBeyond reach (own eyes; facts): ' + '; '.join(changes) + '.'
    if beat:
        out += '\n' + beat
    if os.environ.get('ASTRA_SELF_MAP_FACTS', '0') == '1':   # selfmap_r26: plain facts from her self-map
        try:
            import self_map  # noqa: PLC0415
            for _ln in self_map.fact_lines(now, max_lines=3):
                out += '\n' + _ln
        except Exception as _sme:  # noqa: BLE001
            import sm_debug  # noqa: PLC0415
            sm_debug.exc('facts emitted', 'place_facts.prompt_block', _sme)
    return out


def _reset_for_tests() -> None:
    with _LOCK:
        _S.update(loaded=False, records_since=0.0, by={}, mirror_at=0.0, shown=None, seen=[], new={}, seeded=False,
                  beat=None, saved_at=0.0, dirty=False)
