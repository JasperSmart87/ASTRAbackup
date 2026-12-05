"""pad_words.py -- pad_words_pkg (Wren, 30 Oct 2026). Her controller words, read the way she wrote them.

Jasper, 30 Oct 2026 08:06 GMT ("yes"), from the 07:21-07:45 GMT watch of her mind beats: names in her place line
('garden door') were not known to the pad; 'go tree4 pick' and 'go bed 19.1m and sit' were read as odd targets;
'look tree5' looked straight ahead; 'for 3s' and 'ls left 90 degrees' were ignored. Her body obeys; nothing here
refuses an input or narrows what she can do. Every switch is ON only when exactly "1"; off, body_pad and
mind_beat do what they did before, byte for byte (each caller checks the switch first).

ASTRA_PAD_NAME_MAP     one name map for the pad: a goal target, 'until near X', 'x/r1/sq X' and 'look X' resolve
                       through it (the page's own place words, then exact thing ids, place-line labels such as
                       'garden door' -> door, spaces/underscores, a nearest thing whose name starts with or contains
                       the word, a word inside a longer phrase, then a close spelling). The place line says 'door'.
ASTRA_PAD_GOAL_WORDS   'go X <verb>' without 'and' (go tree4 pick, go garden door open); distances such as 19.1m are
                       left out of the name; inputs written before a 'go' in the same command run first, then the goal.
ASTRA_PAD_LOOK_AT      'look <thing>' turns the body to face the thing (RS, held until turned that many degrees) and
                       tilts the head to it; bearing from the live room report and the HUD heading. 'look closely' =
                       TOUCHPAD.
ASTRA_PAD_DURATIONS    '3s', '3 sec', 'for 3s' time any input (it lets go by itself); 'ls left|right N degrees' turns
                       the body N degrees (RS); with a time as well the turn is spread over that time.
ASTRA_BEAT_LAST_RESULT the beat's fact tail adds the last own-eyes look description (it never reached the beat) and the
                       controller state from the HUD (pose, what is held). Facts only.
"""
from __future__ import annotations

import difflib
import math
import os
import re
import threading
from typing import Any, Dict, List, Optional, Tuple

SWITCHES = ('ASTRA_PAD_NAME_MAP', 'ASTRA_PAD_GOAL_WORDS', 'ASTRA_PAD_LOOK_AT', 'ASTRA_PAD_DURATIONS',
            'ASTRA_BEAT_LAST_RESULT')


def _sw(name: str) -> bool:
    return os.environ.get(name, '0') == '1'


def names_on() -> bool:
    return _sw('ASTRA_PAD_NAME_MAP')


def goal_on() -> bool:
    return _sw('ASTRA_PAD_GOAL_WORDS')


def look_on() -> bool:
    return _sw('ASTRA_PAD_LOOK_AT')


def durations_on() -> bool:
    return _sw('ASTRA_PAD_DURATIONS')


def beat_on() -> bool:
    return _sw('ASTRA_BEAT_LAST_RESULT')


# ---------------------------------------------------------------- names
# The page's own place words (astra_vessel_glb.mjs _PAD_PLACES): name -> (x, z). Fixed points on the ground.
PLACES = {'outside': (0.0, -5.0), 'outdoors': (0.0, -5.0), 'garden': (0.0, -5.0), 'sky': (0.0, -5.0),
          'door': (0.0, -3.2), 'doorway': (0.0, -3.2), 'inside': (0.5, 0.5), 'indoors': (0.5, 0.5),
          'bedroom': (0.5, 0.5), 'room': (0.5, 0.5)}
# Labels other code shows her for a thing id (place_facts MAIN: 'garden door' is the id 'door').
LABELS = {'garden door': 'door', 'garden_door': 'door', 'front door': 'door', 'back door': 'door',
          'bedroom door': 'door', 'the garden door': 'door'}
_ARTICLES = re.compile(r'^(?:the|my|a|an|that|this)\s+', re.I)
_DIST = re.compile(r'\(?\b\d+(?:\.\d+)?\s?(?:m|metres|meters|metre|meter)\b\)?', re.I)
_PAREN = re.compile(r'\([^)]*\)')


def clean(words: Any) -> str:
    """Her name words without articles, distances, bracketed notes or end punctuation; lower case, single spaces."""
    w = str(words or '').lower()
    w = _DIST.sub(' ', w)
    w = _PAREN.sub(' ', w)
    w = re.sub(r'[.!?;:]+$', '', w.strip())
    w = ' '.join(w.split())
    while True:
        n = _ARTICLES.sub('', w)
        if n == w:
            break
        w = n
    return w.strip()


def _room(room: Any) -> Optional[Dict[str, Any]]:
    if isinstance(room, dict):
        return room
    try:
        import place_facts  # noqa: PLC0415
        r = place_facts.live_room()
        return r if isinstance(r, dict) else None
    except Exception:  # noqa: BLE001
        return None


def things(room: Any) -> List[Dict[str, Any]]:
    out = []
    for t in (room or {}).get('things') or []:
        if isinstance(t, dict) and t.get('id'):
            out.append(t)
    return sorted(out, key=lambda t: t.get('distance_m') if isinstance(t.get('distance_m'), (int, float)) else 1e9)


_AMB = threading.local()


def _done_on() -> bool:
    return _sw('ASTRA_BODY_DONE_FAILED')


def _ambiguous(w: str, cands: List[str], th: List[Dict[str, Any]]) -> Tuple[None, str]:
    """ASTRA_BODY_DONE_FAILED: a name that fits several things is not guessed; the candidates are named, nearest first."""
    dist = {str(t.get('id')): t.get('distance_m') for t in th}
    named = [f"{c} ({dist[c]} m)" if isinstance(dist.get(c), (int, float)) else c for c in cands[:5]]
    why = f"'{w}' fits more than one thing: " + ', '.join(named) + (' and more' if len(cands) > 5 else '')
    _AMB.last = why
    return None, why


def take_ambiguity() -> Optional[str]:
    """The last unresolved name since the previous call (this thread), then cleared."""
    why = getattr(_AMB, 'last', None)
    _AMB.last = None
    return why


def resolve(words: Any, room: Any = None) -> Tuple[Optional[str], str]:
    """(name the page knows, how) or (None, why). Nearest first wherever more than one thing fits."""
    w = clean(words)
    if not w:
        return None, 'no name given'
    key = w.replace(' ', '_')
    if w in PLACES or key in PLACES:
        return (w if w in PLACES else key), 'place'
    rm = _room(room)
    th = things(rm)
    ids = [str(t['id']) for t in th]
    low = {i.lower(): i for i in ids}
    if key in low:
        return low[key], 'exact'
    lab = LABELS.get(w) or LABELS.get(key)
    if lab and (lab in low or lab in PLACES):
        return low.get(lab, lab), 'label'
    # A named kind resolves to the real object of that kind (nearest first).
    # Not a per-name alias list: whatever kind the room report carries.
    kind_hits = []
    for t in th:
        k = str(t.get('kind') or t.get('type') or '').strip().lower()
        if k and k in (w, key):
            kind_hits.append(str(t['id']))
    if kind_hits:
        if len(kind_hits) > 1 and _done_on():   # ASTRA_BODY_DONE_FAILED: pause, do not guess
            return _ambiguous(w, kind_hits, th)
        return kind_hits[0], 'kind'
    pre = [i for i in ids if i.lower().startswith(key)]
    if pre:
        if len(pre) > 1 and _done_on():   # ASTRA_BODY_DONE_FAILED: pause, do not guess
            return _ambiguous(w, pre, th)
        return pre[0], 'starts with'
    part = [i for i in ids if key in i.lower().split('_')]
    if part:
        if len(part) > 1 and _done_on():   # ASTRA_BODY_DONE_FAILED
            return _ambiguous(w, part, th)
        return part[0], 'part of the name'
    toks = w.split()
    for n in range(len(toks) - 1, 0, -1):          # a known name inside a longer phrase ('the big tree5 there')
        for s in range(0, len(toks) - n + 1):
            k = '_'.join(toks[s:s + n])
            if k in low:
                return low[k], 'inside the words'
            if k in PLACES:
                return k, 'inside the words'
            if k.replace('_', ' ') in LABELS and LABELS[k.replace('_', ' ')] in low:
                return low[LABELS[k.replace('_', ' ')]], 'inside the words'
    cand = list(low.keys()) + list(PLACES.keys())
    close = difflib.get_close_matches(key, cand, n=1, cutoff=0.75)
    if close:
        return low.get(close[0], close[0]), 'close spelling'
    if not th:
        return None, 'no live room report'
    return None, 'not in the room report'


def name_note(words: Any, got: Optional[str], how: str) -> str:
    """One plain line when the name the pad used is not the words as written; '' otherwise."""
    if got is None or how in ('exact', 'place'):
        return ''
    return f"'{clean(words)}' -> {got} ({how})"


# ---------------------------------------------------------------- goal words
ACTIONS = ('pick', 'take', 'grab', 'touch', 'sit', 'lie', 'open', 'close', 'switch', 'read', 'write', 'push', 'use', 'look')
_TRAIL = re.compile(r'\s(' + '|'.join(ACTIONS) + r')(?:\s+(?:up|down|on|in|at|it|them|closely|over))*\s*[.!?]*$', re.I)
# repeat_fix_r18 (ASTRA_PAD_TRUE_USE): 'go bed sleep', 'go vase fill' keep their action. Off: _TRAIL as before.
_TRAIL_TU = re.compile(r'\s(' + '|'.join(ACTIONS + ('sleep', 'fill')) + r')(?:\s+(?:up|down|on|in|at|it|them|closely|over))*\s*[.!?]*$', re.I)


def goal_target(rest: str) -> Tuple[str, Optional[str]]:
    """(target words without distances, trailing action or None) for 'tree4 pick' / 'bed 19.1m'."""
    r = _DIST.sub(' ', str(rest or ''))
    r = ' '.join(r.split())
    m = (_TRAIL_TU if _sw('ASTRA_PAD_TRUE_USE') else _TRAIL).search(' ' + r)
    if m and m.start() > 0:
        return (' ' + r)[:m.start()].strip(), m.group(1).lower()
    return r, None


# ---------------------------------------------------------------- durations
_TIME_TOK = re.compile(r'^(\d+(?:\.\d+)?)(s|sec|secs|second|seconds)$', re.I)
TURN_RATE = 2.1          # radians a second at RS x = 1 (astra_locomotion.mjs PAD_DRIVE.turnRate)


def time_tok(t: str) -> Optional[float]:
    m = _TIME_TOK.match(str(t or ''))
    return float(m.group(1)) if m else None


def spread_turn(angle_deg: float, t: float) -> Optional[float]:
    """Stick size that turns angle_deg in t seconds, or None when that needs more than a full stick."""
    if not t or t <= 0:
        return None
    x = math.radians(abs(angle_deg)) / (TURN_RATE * t)
    return round(x, 3) if 0 < x <= 1 else None


# ---------------------------------------------------------------- look at a thing
EYE_Y = 1.45             # her eye height above the floor, metres (standing)
_HEADING = re.compile(r'\bheading (-?\d+(?:\.\d+)?) deg\b')


def heading(room: Any) -> Optional[float]:
    """Her body heading in degrees from the HUD line in the room report ('... heading 123 deg'), or None."""
    for line in (room or {}).get('hud') or []:
        m = _HEADING.search(str(line))
        if m:
            return float(m.group(1))
    # body_fix_r20 ASTRA_PAD_LOOK_NO_HUD: with the HUD off the room report carries the same heading as a number
    hd = (room or {}).get('heading_deg') if os.environ.get('ASTRA_PAD_LOOK_NO_HUD', '0') == '1' else None
    if isinstance(hd, (int, float)) and not isinstance(hd, bool) and math.isfinite(hd):
        return float(hd)
    return None


def body_xz(room: Any) -> Optional[Tuple[float, float]]:
    """Where the body stands, from the room report alone: every thing's position and its distance from her
    (least squares, a few Gauss-Newton steps). None when fewer than 3 things or the fit is off by > 0.3 m."""
    pts = []
    for t in things(room):
        p, d = t.get('position'), t.get('distance_m')
        if isinstance(p, (list, tuple)) and len(p) >= 3 and isinstance(d, (int, float)):
            try:
                pts.append((float(p[0]), float(p[2]), float(d)))
            except (TypeError, ValueError):
                pass
    if len(pts) < 3:
        return None
    x, z = pts[0][0], pts[0][1] + 0.01      # start beside the nearest thing
    for _ in range(40):
        a11 = a12 = a22 = b1 = b2 = 0.0
        for px, pz, d in pts:
            dx, dz = x - px, z - pz
            r = math.hypot(dx, dz) or 1e-6
            jx, jz, e = dx / r, dz / r, r - d
            a11 += jx * jx; a12 += jx * jz; a22 += jz * jz; b1 += jx * e; b2 += jz * e
        det = a11 * a22 - a12 * a12
        if abs(det) < 1e-9:
            return None
        sx = (a22 * b1 - a12 * b2) / det
        sz = (a11 * b2 - a12 * b1) / det
        x -= sx; z -= sz
        if abs(sx) + abs(sz) < 1e-5:
            break
    rms = math.sqrt(sum((math.hypot(x - px, z - pz) - d) ** 2 for px, pz, d in pts) / len(pts))
    return (x, z) if rms <= 0.3 else None


def _wrap(deg: float) -> float:
    while deg > 180:
        deg -= 360
    while deg <= -180:
        deg += 360
    return deg


def look_inputs(words: Any, room: Any = None) -> Tuple[List[Dict[str, Any]], str]:
    """'look <thing>' -> (pad inputs, one plain line). Inputs: R3 (head straight), RS held until turned the bearing
    (the body faces the thing), then a head tilt to its height. [] with the plain reason when it cannot be placed."""
    rm = _room(room)
    name, how = resolve(words, rm)
    w = clean(words)
    if name is None:
        return [], f"look {w}: {how}; nothing moved" + closely_note(w, None)
    if name in PLACES:
        tx, tz = PLACES[name]
        ty = EYE_Y + (3.0 if name == 'sky' else 0.0)
    else:
        t = next((t for t in things(rm) if str(t['id']) == name), None)
        p = t.get('position') if t else None
        if not (isinstance(p, (list, tuple)) and len(p) >= 3):
            return [], f"look {w}: {name} has no position in the room report; nothing moved"
        tx, ty, tz = float(p[0]), float(p[1]), float(p[2])
    hd = heading(rm)
    if hd is None:
        return [], f"look {w}: the room report has no heading (HUD off), so the bearing to {name} is not known; nothing moved"
    pos = body_xz(rm)
    if pos is None:
        return [], f"look {w}: the body position does not fit the room report; nothing moved"
    dx, dz = tx - pos[0], tz - pos[1]
    dist = math.hypot(dx, dz)
    turn = _wrap(math.degrees(math.atan2(dx, dz)) - hd)
    pitch = max(-35.0, min(35.0, math.degrees(math.atan2(ty - EYE_Y, max(dist, 0.3)))))
    inputs: List[Dict[str, Any]] = [{'c': 'R3', 'mode': 'press', 'with': []}]
    if abs(turn) >= 3:
        inputs.append({'c': 'RS', 'mode': 'axis', 'with': [], 'x': 1 if turn > 0 else -1, 'y': 0,
                       'angle': round(abs(turn), 1), 't': None})
    if abs(pitch) >= 5:
        inputs.append({'c': 'RS', 'mode': 'axis', 'with': ['R3'], 'x': 0, 'y': 1 if pitch > 0 else -1,
                       'angle': round(abs(pitch), 1), 't': None})
    side = 'ahead' if abs(turn) < 3 else f"{abs(turn):.0f} degrees to the {'right' if turn > 0 else 'left'}"
    nm = name_note(words, name, how)
    line = (f"look {w}: {name} is {side}, {dist:.1f} m" + (f", {abs(pitch):.0f} degrees {'up' if pitch > 0 else 'down'}"
            if abs(pitch) >= 5 else '') + (f" ({nm})" if nm else ''))
    return inputs, line + closely_note(w, name)


# fix_r25 ASTRA_PAD_CLOSELY_NOTE (only "1"). Seen 3 Nov: "pad look mirror closely" read 'mirror closely' -> mirror
# (inside the words); the head turned and no picture was taken, and the reply did not say so.
def closely_note(w: str, name: Any) -> str:
    if not _sw('ASTRA_PAD_CLOSELY_NOTE'):
        return ''
    toks = str(w or '').lower().split()
    if not any(t in ('closely', 'close') for t in toks) or 'close' in str(name or '').lower():
        return ''
    return ("; 'closely' was read as part of the thing's name, so no own-eyes picture was taken"
            " (look closely = TOUCHPAD, its own input)")


# ---------------------------------------------------------------- facts for her lines (grammar, plain)
def grammar_facts() -> List[str]:
    out = []
    if names_on():
        out.append("Names: a place-line name (garden door), spaces or underscores, part of a name (lamp) or a near "
                   "spelling finds the thing in the room report, nearest first; the reply says which thing was used.")
    if goal_on():
        out.append("go <thing> <action> works without 'and' (go tree4 pick); a distance written in a name (19.1m) "
                   "is left out; inputs written before a go run first, then the goal starts; inputs written after a go "
                   "are not sent (a stick input during the walk pauses it).")
    if look_on():
        out.append("look <thing>: the body turns to face that thing and the head tilts to its height; "
                   "look closely = TOUCHPAD.")
    if durations_on():
        out.append("Times: 'for 3 s', 'for 3s' or '3s' on an input times it, and it lets go by itself. "
                   "LS left|right N degrees turns the body N degrees (as RS); with a time too, the turn takes that time.")
    return out


# ---------------------------------------------------------------- beat tail (ASTRA_BEAT_LAST_RESULT)
def last_look_line(seen: Any, gmt) -> str:
    """'' or 'Last own-eyes look (HH:MM:SS GMT): <description>.' from body_pad.seen_fact()."""
    if not isinstance(seen, dict) or not str(seen.get('text') or '').strip():
        return ''
    txt = ' '.join(str(seen['text']).split())[:260]
    if os.environ.get('ASTRA_LOOK_CLOSE_REPLY', '0').strip() == '1':   # ends at a sentence, ~500 chars, [truncated] if cut
        import body_pad  # noqa: PLC0415
        txt = body_pad.tidy_description(seen['text'])
    try:
        at = gmt(float(seen.get('at') or 0))
    except (TypeError, ValueError):
        at = '?'
    return f"Last own-eyes look ({at} GMT): {txt}"


def controller_line(room: Any) -> str:
    """'' or 'Controller now (HUD): pose crouched, speed 0.00 m/s, heading 123 deg; held: RS ...' (the HUD's own lines)."""
    bits = []
    for line in (room or {}).get('hud') or []:
        s = str(line)
        if s.startswith('pose ') or s.startswith('held: ') or s.startswith('controller: '):
            bits.append(s[:160])
    return ('Controller now (HUD): ' + '; '.join(bits) + '.') if bits else ''
