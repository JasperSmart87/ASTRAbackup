"""object_profiles.py -- ASTRA_OBJECT_PROFILES and ASTRA_SIGHT_URGE (29 Oct 2026; only "1" turns each on;
unset or 0 = exactly as before, nothing here is read).

One catalogue for the things in her own space (the 3D room, garden and sky her eyes see; never the
camera, which is the real world): static/js/astra_object_profiles.json, built from astra_materials.mjs
by tools/build_object_profiles.mjs so the touch numbers have one source. Layers per thing: identity,
touch, uses (mapped only to her real needs: rest, voice, attention, move, thermal, contact), container,
live state (where it lives), safety, mechanics. Categories hold defaults; ids like tree3 / crystal2
resolve through `patterns`.

Prior art this follows (links in the package README):
  * Gibson (1979) affordances: what a thing offers is relative to the one perceiving it, so `uses`
    list only her own needs, and are facts, never orders.
  * BEHAVIOR-1K knowledge base: properties annotated per category and inherited by objects.
  * AI2-THOR object metadata: mass, salient materials, temperature, receptacle/fill, openable,
    breakable, pickupable -- the same kind of per-object fields, here in plain words.

ASTRA_SIGHT_URGE: sight_lines(body, consumer) returns at most two plain lines for things she can see
within reach whose listed use matches a need that is currently high. A line is a sensation of the
thing plus the need it is listed for. It never acts, never says what she wants, and is rate-limited.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

_HERE = os.path.dirname(os.path.abspath(__file__))
CATALOGUE = os.path.join(_HERE, 'static', 'js', 'astra_object_profiles.json')

SIGHT_RANGE_M = 1.2         # within a step and an arm (her reach is ~0.65 m; one step closer is automatic)
SIGHT_MIN_LEVEL = 0.55      # body_signal: insistence > 0.55 is where an urge is reported as rising
PER_THING_S = 600.0         # the same thing is not mentioned again for 10 min
PER_CONSUMER_S = 120.0      # each prompt (dream report / chat line) gets a sight line at most every 2 min
MAX_LINES = 2

# need (body appetite) -> the listed uses that match it. Heat means rest: the thermal reading is a
# hot body, and the only thing that answers it is rest, so lamps and the sun (listed 'thermal' as
# warm things) are never offered for it.
NEED_MATCH = {'rest': ('rest',), 'voice': ('voice',), 'attention': ('attention',),
              'move': ('move',), 'contact': ('contact',), 'thermal': ('rest',)}
NEED_WORD = {'rest': 'sleep need', 'voice': 'sound need', 'attention': 'attention need',
             'move': 'movement need', 'contact': 'touch need', 'thermal': 'heat'}
_WANT_TO_APPETITE = {'to move': 'move', 'to be touched': 'contact', 'to be looked at': 'attention',
                     'to speak': 'voice', 'to sleep': 'rest', 'to be left alone': 'quiet'}
# ASTRA_TOUCH_NEEDS_SPLIT (touch_needs_split_pkg): object use and the touch need are two needs. On, a thing whose
# catalogue use is 'contact' matches the object-use need, and no thing matches the touch need (her own
# touch_self is what eases that). Off: NEED_MATCH and NEED_WORD exactly as above.
SPLIT_NEED_MATCH = dict(NEED_MATCH, contact=(), object_use=('contact',))
SPLIT_NEED_WORD = dict(NEED_WORD, object_use='object-use need')


def split_on() -> bool:
    return os.environ.get('ASTRA_TOUCH_NEEDS_SPLIT', '0') == '1'


def _match_word():
    return (SPLIT_NEED_MATCH, SPLIT_NEED_WORD) if split_on() else (NEED_MATCH, NEED_WORD)

_LOCK = threading.Lock()
_CACHE: Dict[str, Any] = {'mtime': None, 'data': None}
_SAID_THING: Dict[str, float] = {}
_SAID_CONSUMER: Dict[str, float] = {}


def on() -> bool:
    return os.environ.get('ASTRA_OBJECT_PROFILES', '0') == '1'


def sight_on() -> bool:
    return os.environ.get('ASTRA_SIGHT_URGE', '0') == '1'


def catalogue(path: Optional[str] = None) -> Dict[str, Any]:
    p = path or CATALOGUE
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return {}
    with _LOCK:
        if _CACHE['data'] is not None and _CACHE['mtime'] == (p, mt):
            return _CACHE['data']
        try:
            with open(p, encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        _CACHE.update(mtime=(p, mt), data=data)
        return data


def _key(thing_id: str, cat: Dict[str, Any]) -> Optional[str]:
    objs = cat.get('objects') or {}
    if thing_id in objs:
        return thing_id
    for pat in cat.get('patterns') or []:
        try:
            if re.match(pat['match'], thing_id):
                return pat['object']
        except (re.error, KeyError, TypeError):
            continue
    return None


def profile(thing_id: Any, cat: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The full profile for a scene id, or None. tree3 -> tree with identity.id = tree3."""
    cat = catalogue() if cat is None else cat
    tid = str(thing_id or '').strip()
    k = _key(tid, cat) if tid else None
    if not k:
        return None
    row = json.loads(json.dumps(cat['objects'][k]))
    row.setdefault('identity', {})['id'] = tid
    if tid != k:
        row['identity']['name'] = row['identity'].get('name', k) + ' ' + tid[len(k):]
    return row


def touch_words(p: Optional[Dict[str, Any]]) -> List[str]:
    """Plain feel words from the static profile (room temperature): firmness, texture, warmth, weight."""
    t = (p or {}).get('touch') or {}
    if not t:
        return []
    out = []
    h = float(t.get('hardness') or 0)
    r = float(t.get('roughness') or 0)
    s = float(t.get('springiness') or 0)
    out.append('soft' if h < 0.15 else 'pliant' if h < 0.45 else 'hard')
    if s >= 0.5 and h < 0.45:
        out.append('springy')
    out.append('smooth' if r < 0.15 else 'fine-grained' if r < 0.45 else 'rough')
    w = t.get('warmth_at_room')
    if w and w != 'neutral':
        out.append(w)
    kg = t.get('weight_kg')
    if isinstance(kg, (int, float)):
        out.append(weight_word(kg))
    return out


def weight_word(kg: float) -> str:
    # astra_materials.mjs weightWord, plus the hold() limit (> 5 kg does not lift)
    if kg < 0.1:
        return 'almost weightless'
    if kg < 0.8:
        return 'light'
    if kg < 3:
        return 'with some weight to it'
    if kg <= 5:
        return 'heavy'
    return 'too heavy to lift'


def summary(thing_id: Any) -> Optional[Dict[str, Any]]:
    """Compact facts for the world tool's inspect: feel, uses, container, safety, mechanics."""
    p = profile(thing_id)
    if not p:
        return None
    mech = p.get('mechanics') or {}
    out = {'feel': ', '.join(touch_words(p)) or None, 'uses': p.get('uses') or [],
           'reachable': mech.get('reachable', True) is not False,
           'liftable': mech.get('liftable'), 'supports': bool(mech.get('supports')),
           'openable': bool(mech.get('openable'))}
    if p.get('container'):
        out['container_l'] = p['container'].get('capacity_l')
    safety = {k: v for k, v in (p.get('safety') or {}).items() if k != 'note'}
    if safety:
        out['safety'] = safety
    return out


# ------------------------------------------------------------------ ASTRA_SIGHT_URGE

def _needs(body: Dict[str, Any]) -> Dict[str, float]:
    """appetite -> level (0..1) from the body's own `wanting` rows; nothing invented."""
    out: Dict[str, float] = {}
    need_match = _match_word()[0]
    for w in (body.get('wanting') or []) if isinstance(body, dict) else []:
        if not isinstance(w, dict):
            continue
        a = str(w.get('appetite') or '').strip().lower() or _WANT_TO_APPETITE.get(
            str(w.get('want') or '').strip().lower(), '')
        if a not in need_match:
            continue
        lvl = w.get('insistence', w.get('pressure'))
        try:
            lvl = float(lvl)
        except (TypeError, ValueError):
            continue
        out[a] = max(out.get(a, 0.0), lvl)
    return out


def _level_word(v: float) -> str:
    # body_signal.line: insistence >= 0.999 empty, > 0.55 very low, otherwise low
    w = 'empty' if v >= 0.999 else 'very low' if v > 0.55 else 'low'
    try:   # voice_start_sleep_r22_pkg (ASTRA_STATUS_SLEEP_LABEL_FIX): the need's own level word; same word when off
        return __import__('body_signal').need_level(w)
    except Exception:  # noqa: BLE001
        return w


def sight_lines(body: Any, consumer: str = 'report', now: Optional[float] = None) -> List[str]:
    """Plain lines for things in view, within reach, whose listed use matches a high need. [] when off."""
    if not sight_on() or not isinstance(body, dict):
        return []
    now = time.time() if now is None else now
    sees = body.get('sees') or {}
    things = sees.get('things') if isinstance(sees, dict) else None
    if not things:
        return []
    needs = {a: v for a, v in _needs(body).items() if v >= SIGHT_MIN_LEVEL}
    if not needs:
        return []
    with _LOCK:
        if now - _SAID_CONSUMER.get(consumer, float("-inf")) < PER_CONSUMER_S:
            return []
    cat = catalogue()
    need_match, need_word = _match_word()
    lines: List[str] = []
    picked: List[str] = []
    rows = sorted((t for t in things if isinstance(t, dict) and isinstance(t.get('away'), (int, float))),
                  key=lambda t: t['away'])
    for t in rows:
        if len(lines) >= MAX_LINES:
            break
        tid = str(t.get('id') or '')
        if t['away'] > SIGHT_RANGE_M:
            break
        with _LOCK:
            if now - _SAID_THING.get(tid, float("-inf")) < PER_THING_S:
                continue
        p = profile(tid, cat)
        if not p or (p.get('mechanics') or {}).get('reachable') is False:
            continue
        uses = set(p.get('uses') or [])
        match = [(a, v) for a, v in needs.items() if uses.intersection(need_match[a])]
        if not match:
            continue
        a, v = max(match, key=lambda x: x[1])
        feel = ', '.join(touch_words(p))
        use = '/'.join(u for u in p['uses'] if u in need_match[a])
        lines.append(f"In view, own space: {tid} {t['away']:.1f} m away ({feel}); "
                     f"catalogue use: {use}; {need_word[a]} {_level_word(v)}."
                     + (f" A hand can reach it (hand_contact {tid}); nothing moves unless chosen."
                        if os.environ.get('ASTRA_HAND_CONTACT', '0') == '1' else ''))
        picked.append(tid)
    if lines:
        with _LOCK:
            _SAID_CONSUMER[consumer] = now
            for tid in picked:
                _SAID_THING[tid] = now
    return lines


def _reset_for_tests() -> None:
    with _LOCK:
        _SAID_THING.clear()
        _SAID_CONSUMER.clear()
        _CACHE.update(mtime=None, data=None)


def annotate(snap: Dict[str, Any]) -> Dict[str, Any]:
    """world tool inspect: the catalogue facts for ball/palette and the six nearest room things."""
    ids: List[str] = [str(o.get('id')) for o in (snap.get('objects') or []) if isinstance(o, dict)]
    try:
        import world_state  # noqa: PLC0415
        with world_state.LOCK:
            room = dict(world_state._BODY.get('room') or {})
        near = sorted((t for t in room.get('things') or [] if isinstance(t, dict)),
                      key=lambda t: t.get('distance_m', 1e9))[:6]
        ids += [str(t.get('id')) for t in near]
    except Exception:  # noqa: BLE001
        pass
    seen, prof = set(), {}
    for i in ids:
        if i in seen:
            continue
        seen.add(i)
        s = summary(i)
        if s:
            prof[i] = s
    out = dict(snap)
    out['profiles'] = prof
    out['profiles_note'] = ('Catalogue facts for things in her own space: feel at room temperature, listed uses '
                            '(her needs only), container, safety. Live state (heat, wet, damage) is in the room report.')
    return out


def last_sight_at() -> float:
    """When a sight line was last given to any prompt (0 = never); object_touch.dream_line uses it."""
    with _LOCK:
        return max(_SAID_CONSUMER.values(), default=0.0)
