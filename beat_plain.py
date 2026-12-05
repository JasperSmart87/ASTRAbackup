"""beat_plain.py -- round 10 (Wren, 30 Oct 2026, Jasper t990u "yes please"). Four bugs seen in her log 22:40-23:34 GMT.

Each switch is ON only when exactly "1"; unset or anything else = the old code runs, byte for byte the same path.

ASTRA_BEAT_OTHER_OWN    A body beat's 'other' (and a pad wake) went into the chat path as a message from "my body"
                        (23:20: 12 read_body calls, CHAT_FRESH, said out loud, the body addressed as "you"). On: her
                        words are kept, as written, as a plain fact for her own next solo turn (a full turn with all
                        her tools, no speaker, not a chat), and a solo turn is asked to start now, as 'deeper' does.
                        Nothing is said out loud and nothing goes into the chat.
ASTRA_READ_BODY_SAME    A read_body with the same arguments as an earlier read_body in the same turn, with only
                        read_body calls between them, carries one plain fact: same as step N. The reading is still
                        returned; nothing is refused.
ASTRA_PAD_AT_TRUE_DIST  "go water_butt touch" from the bedroom (13.77 m) was taken as "already at water_butt, 0.00 m of
                        route left": the page's route-left read 0 because the walker had been parked by the touch
                        before. On: 'already there' by route-left also needs the thing's own distance in the room
                        report to be within FAR_M (4.0 m); further away, the walk she set goes on.
ASTRA_IDLE_DO_PLAIN     "I am turnRight toward over by the hedge." -- code put "I am" before a raw animation verb. On:
                        a plain fact, "Turning right, near the hedge."
ASTRA_STICK_PLACE_NOTE  "ls bed 1.0 3" was sent as LS 1.00 1.00 (the place name dropped, the numbers guessed). On: a
                        place or thing name inside a stick command gives a plain parse note and that part is not
                        sent (as the x/y placeholder note does); "go bed" is the walk to a place.
"""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

SWITCHES = ('ASTRA_BEAT_OTHER_OWN', 'ASTRA_READ_BODY_SAME', 'ASTRA_PAD_AT_TRUE_DIST', 'ASTRA_IDLE_DO_PLAIN',
            'ASTRA_STICK_PLACE_NOTE')
FAR_M = 4.0            # metres from the thing's origin (the page's distance_m); arrival by a big thing stays inside
OWN_KEEP = 3           # notes kept for her next solo turn
OWN_TTL_S = 3600.0


def _sw(name: str) -> bool:
    return os.environ.get(name, '0') == '1'


def other_own_on() -> bool:
    return _sw('ASTRA_BEAT_OTHER_OWN')


def read_same_on() -> bool:
    return _sw('ASTRA_READ_BODY_SAME')


def true_dist_on() -> bool:
    return _sw('ASTRA_PAD_AT_TRUE_DIST')


def idle_do_on() -> bool:
    return _sw('ASTRA_IDLE_DO_PLAIN')


def stick_place_on() -> bool:
    return _sw('ASTRA_STICK_PLACE_NOTE')


def _gmt(t: float) -> str:
    return time.strftime('%H:%M:%S', time.gmtime(t))


# ------------------------------------------------------------------ 1. a beat's 'other' goes to her own solo turn
_OWN: List[Dict[str, Any]] = []
_OWN_LOCK = threading.Lock()


def own_hold(text: str, now: Optional[float] = None, source: str = 'body beat') -> Dict[str, Any]:
    now = time.time() if now is None else float(now)
    rec = {'at': now, 'text': str(text or '').strip()[:600], 'source': source}
    with _OWN_LOCK:
        _OWN.append(rec)
        del _OWN[:-OWN_KEEP]
    return rec


def own_pending(now: Optional[float] = None) -> List[Dict[str, Any]]:
    now = time.time() if now is None else float(now)
    with _OWN_LOCK:
        _OWN[:] = [o for o in _OWN if 0 <= now - o['at'] <= OWN_TTL_S]
        return [dict(o) for o in _OWN]


def own_lines(now: Optional[float] = None, take: bool = True) -> str:
    """For her solo turn's prompt: '' or one plain line per kept note (taken: shown once)."""
    if not other_own_on():
        return ''
    now = time.time() if now is None else float(now)
    with _OWN_LOCK:
        notes = [o for o in _OWN if 0 <= now - o['at'] <= OWN_TTL_S]
        if take:
            _OWN.clear()
    return ''.join(f"\nFrom my {o['source']} at {_gmt(o['at'])} GMT, my own words, as written (no one sent them; "
                   f"this is not a chat): \"{o['text']}\"" for o in notes)


def waiting_lines(now: Optional[float] = None) -> List[str]:
    """For the beat tail: what is kept for the next solo turn (facts)."""
    if not other_own_on():
        return []
    return [f"Waiting: my other note from {_gmt(o['at'])} GMT is kept for my next solo turn."
            for o in own_pending(now)[-2:]]


def route_other(text: str, start_solo: Optional[Callable[[], Any]] = None, now: Optional[float] = None,
                source: str = 'body beat') -> Tuple[str, bool]:
    """ASTRA_BEAT_OTHER_OWN: keep her words for her own solo turn and ask one to start now. Never busy: the note waits."""
    now = time.time() if now is None else float(now)
    own_hold(text, now, source)
    try:
        import mind_beat  # noqa: PLC0415
        mind_beat.request_escalation(now)
    except Exception:  # noqa: BLE001
        pass
    started = ''
    if start_solo is not None:
        try:
            start_solo()
            started = '; a solo turn was asked to start now'
        except Exception as e:  # noqa: BLE001
            started = f'; a solo turn could not be asked to start ({type(e).__name__})'
    return ('kept, as written, for my own next solo turn (a full turn with all my tools; not a chat, nothing said)'
            + started), False


# ------------------------------------------------------------------ 1b. the same read_body again in one turn
def _name(r: Dict[str, Any]) -> Optional[str]:
    return (r.get('arguments') or {}).get('action') or (r.get('call') or {}).get('name')


def same_body_read(receipt: Dict[str, Any], earlier: List[Dict[str, Any]]) -> Optional[int]:
    """Step number (1-based) of the earlier read_body with the same arguments, when only read_body calls came after
    it; None otherwise or when off."""
    if not read_same_on() or not receipt.get('success') or _name(receipt) != 'read_body':
        return None
    args = receipt.get('tool_arguments') or {}
    if args.get('detail', 'summary') not in ('summary', 'joints', 'internal'):
        return None
    for i in range(len(earlier) - 1, -1, -1):
        old = earlier[i]
        if _name(old) != 'read_body':
            if old.get('success'):
                return None   # something else ran since: a new reading may differ
            continue
        if old.get('success') and (old.get('tool_arguments') or {}) == args:
            return i + 1
    return None


def mark_same_body_read(receipt: Dict[str, Any], earlier: List[Dict[str, Any]]) -> None:
    n = same_body_read(receipt, earlier)
    if n is None or receipt.get('read_comparison'):
        return
    receipt['read_comparison'] = {
        'same_as_step': n,
        'meaning': f'Same as my read_body at step {n} of this turn: nothing but read_body has run since, so this is '
                   'the same one body reading of this turn.'}


# ------------------------------------------------------------------ 2. 'already there' needs the thing near
def thing_distance(target: Any, room: Any) -> Optional[float]:
    t = str(target or '').strip().lower()
    if not t or not isinstance(room, dict):
        return None
    for cand in (t, t.replace(' ', '_'), t.replace(' ', '')):
        for th in room.get('things') or []:
            if isinstance(th, dict) and str(th.get('id', '')).lower() == cand:
                d = th.get('distance_m')
                return float(d) if isinstance(d, (int, float)) else None
    return None


def far_from(goal: Any, room: Any, pg: Any = None) -> bool:
    """True (on) when the goal's thing is in the room report further than FAR_M: route-left 0 is not arrival."""
    if not true_dist_on():
        return False
    for tgt in ((pg or {}).get('target') if isinstance(pg, dict) else None,
                (goal or {}).get('target') if isinstance(goal, dict) else None):
        d = thing_distance(tgt, room)
        if d is not None:
            return d > FAR_M
    return False


# ------------------------------------------------------------------ 3. the automatic status line, as a fact
_VERBS = {'turnright': 'Turning right', 'turnleft': 'Turning left', 'turn': 'Turning', 'walk': 'Walking',
          'start': 'Starting to walk', 'stop': 'Stopping', 'idle': 'Standing', 'run': 'Running',
          'walkstart': 'Starting to walk', 'walkstop': 'Stopping'}
_LEAD = re.compile(r'^(?:toward|towards|to|at)\s+', re.I)
_NEAR = re.compile(r'^(?:over\s+by|by|near|next\s+to|beside)\s+', re.I)


def _words(s: str) -> str:
    s = re.sub(r'([a-z])([A-Z])', r'\1 \2', s).replace('_', ' ')
    return ' '.join(s.split())


def do_fact(do: str) -> str:
    """'turnRight toward over by the hedge' -> 'Turning right, near the hedge.' Plain, not in her voice."""
    first = str(do or '').split(';')[0].strip()
    if not first or first.lower().startswith('i '):
        return ''   # empty or already her own words: the old line stands
    head, _, rest = first.partition(' ')
    verb = _VERBS.get(head.lower())
    if verb is None:
        return 'Body: ' + _words(first).lower().rstrip('.') + '.'
    rest = _LEAD.sub('', rest.strip())
    if not rest:
        return verb + '.'
    if _NEAR.match(rest):
        return f"{verb}, near {_words(_NEAR.sub('', rest))}."
    return f"{verb} toward {_words(rest)}."


# ------------------------------------------------------------------ 4. a place name inside a stick command
_GRAMMAR = {'x', 'y', 'for', 'until', 'and', 'then', 'near', 'at', 'to', 'toward', 'towards', 'the', 'my', 'a', 'an',
            'slowly', 'slow', 'fast', 'gently', 'm', 'metre', 'metres', 'meter', 'meters', 'i', 'am', 'reach'}
_PLACES = {'garden', 'bedroom', 'room', 'outside', 'inside', 'house', 'lawn', 'yard'}


def _room_names() -> set:
    try:
        import place_facts  # noqa: PLC0415
        room = place_facts.live_room()
    except Exception:  # noqa: BLE001
        room = None
    out = set()
    for th in ((room or {}).get('things') or []) if isinstance(room, dict) else []:
        if isinstance(th, dict) and th.get('id'):
            out.add(str(th['id']).lower())
    return out


def stick_place_note(seg: str, main: str, tail: Dict[str, Any], names: Optional[set] = None) -> Optional[str]:
    """A plain parse note (this part not sent) when a stick command carries a thing or place name outside its
    'until near' clause; None when off or none."""
    if not stick_place_on() or main not in ('LS', 'RS'):
        return None
    words = [w for w in (tail.get('words') or []) if w not in _GRAMMAR]
    if not words:
        return None
    known = (_room_names() if names is None else set(names)) | _PLACES
    hit = [w for w in words if w in known]
    if not hit:
        return None
    return (f"'{seg.strip()}': '{hit[0]}' is a place or thing name; {main} takes x (right) and y (forward) as numbers "
            f"from -1 to 1, or a direction word, so the numbers were not guessed and this part was not sent; "
            f"'go {hit[0]}' walks there")
