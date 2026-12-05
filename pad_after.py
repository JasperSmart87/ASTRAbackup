"""pad_after.py -- pad_after_goal_pkg (Wren, 30 Oct 2026). What happens around her goal walks, said plainly.

Jasper, 30 Oct 2026 09:23 GMT (round 1 of "patch, restart, run, see how it unfolds, find the bugs, then mend them").
Seen live 09:11-09:25 GMT: she stood at the bed's walkable end (0.27 m of route left, about 1.0 m from its centre;
the page arrives only within 0.9 m of a thing's centre), so every "go bed and touch" said "goal set ... 0.27 m",
then "path blocked ... still trying", and the touch never ran (about 30 times). Inputs she wrote after a goal
('go bed, ls left 90 degrees for 5 s') were not sent at all. Her body obeys; nothing here refuses, delays or
relabels what she wrote. Each switch is ON only when exactly "1"; off, body_pad and mind_beat are as before.

ASTRA_PAD_AT_GOAL     when the page's own goal report says she is already within AT_M metres of route from that
                      thing (a live goal to it, or the goal just set), the walk is not (re)started: the reply says
                      "already at bed, 0.27 m of route left", any goal still trying is dropped, and the action she
                      attached runs at once through the pad (touch = X, pick = R1, look = TOUCHPAD, a use = SQ).
ASTRA_PAD_AFTER_GOAL  inputs written after a goal in the same command are kept and sent once the goal arrives (or at
                      once when she is already there); the reply says they are queued; a new pad command of hers, or
                      the goal ending another way, means they are not sent, and the beat tail says which.
ASTRA_PAD_NOW_LINE    each pad reply ends with the HUD's controller line after the inputs ran (pose, speed, heading,
                      what is held), so a crouch or sit that stays until released is in the reply itself.
ASTRA_PAD_AT_KNOWN    (Wren, 11 Nov 2026, Jasper "Yes, install it") 'already there' also needs the thing's own
                      distance in the room report to be KNOWN and within KNOWN_M (2.0 m from its centre). Seen 12:09
                      GMT: crystal2 was 8 m away but not in the report's nearest-things list, so far_from could not
                      tell, the walk was dropped on 0.71 m of route left and R1 reached from 7.9 m. Unknown or further
                      means the walk she set goes on as usual.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

SWITCHES = ('ASTRA_PAD_AT_GOAL', 'ASTRA_PAD_AFTER_GOAL', 'ASTRA_PAD_NOW_LINE')
AT_M = 0.5               # metres of route left that count as already there (the page stops short of furniture)
LIVE = ('moving', 'blocked', 'paused')
KNOWN_M = 2.0            # ASTRA_PAD_AT_KNOWN: the thing's centre within this many metres (the bed's walkable end is ~1.0 m)
ENDED = ('dropped', 'replaced', 'stopped')
WAIT_S = 180.0           # how long queued inputs wait for the goal to arrive
POLL_S = 0.5
SQ_ORDER = ('sit', 'lie', 'open', 'close', 'switch', 'read', 'write', 'push', 'use')   # astra_body_pad.mjs use()


def _sw(name: str) -> bool:
    return os.environ.get(name, '0') == '1'


def at_on() -> bool:
    return _sw('ASTRA_PAD_AT_GOAL')


def after_on() -> bool:
    return _sw('ASTRA_PAD_AFTER_GOAL')


def now_on() -> bool:
    return _sw('ASTRA_PAD_NOW_LINE')


def any_on() -> bool:
    return at_on() or after_on() or now_on() or near_on()


def live_room() -> Optional[Dict[str, Any]]:
    try:
        import place_facts  # noqa: PLC0415
        r = place_facts.live_room()
        return r if isinstance(r, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _gmt(t: float) -> str:
    return time.strftime('%H:%M:%S', time.gmtime(t))


# ---------------------------------------------------------------- already there
def goal_report(room: Any) -> Optional[Dict[str, Any]]:
    pg = (room or {}).get('pad_goal')
    return pg if isinstance(pg, dict) else None


def same_goal(goal: Any, pg: Any) -> bool:
    """The page's goal report is about this goal: the same words, or the same thing (the page's label is its id)."""
    if not isinstance(goal, dict) or not isinstance(pg, dict):
        return False
    if goal.get('words') and pg.get('words') == goal.get('words'):
        return True
    t = str(goal.get('target') or '').strip().lower()
    lab = str(pg.get('target') or '').strip().lower()
    return bool(t) and lab in (t, t.replace(' ', '_'), t.replace(' ', ''))


def not_known_near(goal: Any, room: Any, pg: Any = None) -> bool:
    """ASTRA_PAD_AT_KNOWN on: True when the goal's thing has no known distance in the room report, or it is further
    than KNOWN_M; then 'already there' does not hold and the walk goes on. Off: always False (old path)."""
    if not _sw('ASTRA_PAD_AT_KNOWN'):
        return False
    bp = __import__('beat_plain')
    for tgt in ((pg or {}).get('target') if isinstance(pg, dict) else None,
                (goal or {}).get('target') if isinstance(goal, dict) else None):
        d = bp.thing_distance(tgt, room)
        if d is not None:
            return d > KNOWN_M
    return True


def already_at(goal: Any, room: Any) -> Optional[Tuple[float, str]]:
    """(metres of route left, the page's label) when the page's goal to the same place is still live (moving,
    blocked or paused) and within AT_M; None otherwise."""
    pg = goal_report(room)
    if not pg or not same_goal(goal, pg):
        return None
    left = pg.get('left_m')
    if pg.get('state') in LIVE and isinstance(left, (int, float)) and 0 <= left <= AT_M:
        if __import__('beat_plain').far_from(goal, room, pg):   # round 10 (ASTRA_PAD_AT_TRUE_DIST): the thing is far
            return None
        if not_known_near(goal, room, pg):   # ASTRA_PAD_AT_KNOWN: distance unknown or too far, so walk
            return None
        return float(left), str(pg.get('target') or (goal or {}).get('target'))
    return None


def _thing(target: str, room: Any) -> Optional[Dict[str, Any]]:
    for t in (room or {}).get('things') or []:
        if isinstance(t, dict) and str(t.get('id')) == target:
            return t
    return None


def action_inputs(action: Any, target: str, room: Any) -> Tuple[List[Dict[str, Any]], str]:
    """The pad input that does the goal's arrival action at once, or ([], plain fact why nothing went)."""
    if not action:
        return [], ''
    a = str(action).lower()
    th = _thing(target, room)
    if th is None:
        return [], f"{a}: {target} is a place, not a thing, so there is nothing to {a}"
    if a == 'touch':
        return [{'c': 'X', 'mode': 'press', 'with': [], 'arg': target}], ''
    if a == 'pick':
        return [{'c': 'R1', 'mode': 'press', 'with': [], 'arg': target}], ''
    if a == 'look':
        return [{'c': 'TOUCHPAD', 'mode': 'press', 'with': []}], ''
    uses = [str(u) for u in (th.get('uses') or [])]
    first = next((v for v in SQ_ORDER if v in uses), None)
    if first == a:
        return [{'c': 'SQ', 'mode': 'press', 'with': [], 'arg': target}], ''
    if a not in uses:
        return [], f"{a} is not a use of {target} (uses: {', '.join(uses) or 'none'})" + use_where(a, target, room)
    return [], f"{a} {target}: the pad's SQ on {target} does {first}; {a} was not sent"


def use_needs_page(action: Any, target: str, room: Any) -> bool:
    """bed_lie_fix (Wren, 1 Dec 2026). True when the arrival action is one of the thing's own uses that the pad's
    SQ cannot do: SQ does only the first use in SQ_ORDER (on the bed that is sit), so "go bed and lie" from beside
    the bed said "the pad's SQ on bed does sit; lie was not sent" and nothing happened (770 times, 1 Dec 00:41-08:12
    GMT). The page's own goal arrival runs the named use (useThing(action, id)), and its seat keep says "already"
    when she is already lying there, so the original goal goes to the page instead. False for the first use (SQ
    does it), for touch/pick/look, for things not in the room report, and for verbs that are not a use of it."""
    if not action:
        return False
    a = str(action).lower()
    th = _thing(target, room)
    if th is None:
        return False
    uses = [str(u) for u in (th.get('uses') or [])]
    if a not in uses:
        return False
    first = next((v for v in SQ_ORDER if v in uses), None)
    return first is not None and first != a


def at_line(target: str, left: float, dropped: bool) -> str:
    return (f"already at {target}, {left:.2f} m of route left; no walk was started"
            + ("; the goal that was still trying to reach it was dropped" if dropped else ''))


# ---------------------------------------------------------------- already there, no goal running (round 3)
# Seen 09:56:26-09:56:41 GMT 30 Oct: "sit bed: done", then "go bed sit" set a 5.79 m walk from the bed itself; the
# walk took her off the bed and was blocked 4.33 m from it. already_at() only knew a goal still trying; with no goal
# running it never looked at where she already was.
NEAR_M = AT_M


def near_m() -> float:
    """pad_reach_pkg (ASTRA_PAD_REACH_ONE, only "1"): 'already there' uses the one 'within reach' value the room report,
    the HUD and place_facts use (0.8 m), which is also where the page's goal now arrives; off: NEAR_M (0.5 m)."""
    if os.environ.get('ASTRA_PAD_REACH_ONE', '0') == '1':
        try:
            import place_facts  # noqa: PLC0415
            return float(place_facts.REACH_M)
        except Exception:  # noqa: BLE001
            return 0.8
    return NEAR_M


def near_on() -> bool:
    return os.environ.get('ASTRA_PAD_AT_NEAR', '0') == '1'


def near_at(goal: Any, room: Any) -> Optional[Tuple[str, str]]:
    """(how, the thing's id) when no goal is running and she is already on it / within NEAR_M of it, from the room
    report ('on the bed' or the thing's distance_m); None otherwise (a place, unknown, further, or a goal live)."""
    if not isinstance(goal, dict) or not isinstance(room, dict):
        return None
    pg = goal_report(room)
    if pg and pg.get('state') in LIVE:
        return None
    t = str(goal.get('target') or '').strip().lower()
    if not t:
        return None
    th = None
    for cand in (t, t.replace(' ', '_'), t.replace(' ', '')):
        th = _thing(cand, room)
        if th is not None:
            break
    if th is None:
        return None
    tid = str(th.get('id'))
    if tid == 'bed' and room.get('on_bed'):
        return 'on the bed', tid
    d = th.get('distance_m')
    if isinstance(d, (int, float)) and 0 <= d <= near_m():
        if os.environ.get('ASTRA_PAD_STANCE_FIX', '0') == '1' and tid != 'mirror' \
                and str(goal.get('action') or '').lower() in HAND_ACTIONS + ('grab', 'take'):
            return None   # pad_stance_fix_pkg: the walk goes; the page ends it where her arm reaches the thing's surface
        if reach_on() and str(goal.get('action') or '').lower() in HAND_ACTIONS:   # ASTRA_PAD_NEAR_BY_REACH
            short = last_short(tid)
            if short is not None:
                if os.environ.get('ASTRA_PAD_CLOSE_STOP', '0') == '1':
                    return None   # the page's close stop ends a walk nearer than 0.8 m: the walk goes
                return f'{float(d):.2f} m from it; ' + short_fact(tid, short) + _mirror_fact(tid), tid
        return f'{float(d):.2f} m from it' + _mirror_fact(tid), tid
    return None


def _mirror_fact(tid: str) -> str:
    """fix_r25 ASTRA_MIRROR_FACTS (only "1"): the mirror's floor gap and hand reach; '' otherwise."""
    if tid != 'mirror' or os.environ.get('ASTRA_MIRROR_FACTS', '0') != '1':
        return ''
    try:
        import mirror_facts  # noqa: PLC0415
        return '; ' + mirror_facts.REACH_FACT
    except Exception:  # noqa: BLE001
        return ''


def near_line(target: str, how: str) -> str:
    return f"already at {target} ({how}); no walk was started"


# ---------------------------------------------------------------- fix_r23 (Wren, 2 Nov 2026; only "1" enables each)
# ASTRA_PAD_NEAR_BY_REACH. Seen 20:17-20:22 GMT 2 Nov: she stood 0.77 m from the mirror's centre, every "go mirror and
# touch" said "already at mirror" and the hand stopped 31-39 cm short, 12 times. When the newest hand result on that
# thing (body_actions, or the page's own 'did' words) fell short, the "already at" reply also says how far short the
# hand stopped and that a goal walk to it ends where she already is (with ASTRA_PAD_CLOSE_STOP on she is not counted
# as already there, so the walk goes and the page's close stop ends it). Nothing is blocked or sent differently: the
# touch runs exactly as before. (Box harness, 2 Nov: the walkable floor in front of the wardrobe mirror ends 0.67 m
# from it and the hand reaches it from 0.39 m, so no walk or stick input gets nearer; see the r23 README.)
# ASTRA_PAD_USE_WHERE. After "<use> is not a use of X (uses: ...)": the nearest things in the room report whose uses
# include it, with their distance. A plain fact; nothing is suggested or sent.
HAND_ACTIONS = ('touch', 'pick')
HAND_ROWS = ('hand_contact', 'take')
SHORT_OUT = ('short', 'unseen', 'out_of_reach', 'too_far')
WHERE_N = 3


def reach_on() -> bool:
    return _sw('ASTRA_PAD_NEAR_BY_REACH')


def where_on() -> bool:
    return _sw('ASTRA_PAD_USE_WHERE')


def last_short(tid: str, rows: Optional[List[Dict[str, Any]]] = None,
               did: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The newest hand result on this thing (body_actions, read-only) when it fell short:
    {'at', 'outcome', 'cm' (from the page's own words, or None)}; None otherwise."""
    if rows is None:
        try:
            import pad_result  # noqa: PLC0415
            rows = pad_result.receipts()
        except Exception:  # noqa: BLE001
            return None
    best = None
    for r in rows or []:
        if str(r.get('action') or '') in HAND_ROWS and str(r.get('target') or '') == tid \
                and str(r.get('outcome') or '') not in ('', 'requested', 'dispatched'):
            if best is None or float(r.get('at') or 0) > float(best.get('at') or 0):
                best = r
    if best is None or str(best.get('outcome')) not in SHORT_OUT:
        return None
    said = str(best.get('said') or '')
    if not said:
        try:
            import pad_result  # noqa: PLC0415
            did = pad_result.last_did() if did is None else did
        except Exception:  # noqa: BLE001
            did = None
        if isinstance(did, dict) and str(did.get('id')) == tid and str(did.get('outcome')) == str(best.get('outcome')):
            said = str(did.get('said') or '')
    import re  # noqa: PLC0415
    m = re.search(r'stopped (\d+) cm', said) or re.search(r'(\d+) cm', said)
    return {'at': float(best.get('at') or 0), 'outcome': str(best.get('outcome')), 'cm': int(m.group(1)) if m else None}


def short_fact(tid: str, short: Dict[str, Any]) -> str:
    name = tid.replace('_', ' ')
    by = f"stopped {short['cm']} cm short of it" if short.get('cm') else f"was {short.get('outcome')}"
    arrive = 0.8 if os.environ.get('ASTRA_PAD_REACH_ONE', '0') == '1' else 0.9   # the page's goal arrival radius
    return (f"the last reach for the {name} ({_gmt(short['at'])} GMT) {by}; a goal walk to it ends within "
            f"{arrive:.1f} m of its centre, where I already am")


def use_where(a: str, target: str, room: Any) -> str:
    if not where_on():
        return ''
    got = []
    for t in (room or {}).get('things') or []:
        if not isinstance(t, dict) or str(t.get('id')) == target:
            continue
        d = t.get('distance_m')
        if a in [str(u) for u in (t.get('uses') or [])] and isinstance(d, (int, float)):
            got.append((float(d), str(t.get('id'))))
    got.sort()
    if not got:
        return f"; nothing in the room report has {a} as a use"
    return f"; {a} is a use of: " + ", ".join(f"{i} {d:.1f} m" for d, i in got[:WHERE_N])


# ---------------------------------------------------------------- queued after a goal
_Q: Dict[str, Any] = {'gen': 0, 'pending': None, 'last': None}
_LOCK = threading.Lock()


def cancel(why: str, now: Optional[float] = None) -> None:
    """A new pad command of hers: whatever was queued after an earlier goal is not sent."""
    now = time.time() if now is None else now
    with _LOCK:
        _Q['gen'] += 1
        p = _Q['pending']
        if p:
            _Q['last'] = {'at': now, 'line': f"not sent: '{p['text']}' (queued after \"{p['words']}\" at {_gmt(p['at'])} GMT; {why})"}
        _Q['pending'] = None


def queue(words: str, text: str, send: Callable[[str], Dict[str, Any]], room_fn: Callable[[], Any] = live_room,
          at_fn: Optional[Callable[[Dict[str, Any]], Optional[str]]] = None, wait_s: float = WAIT_S,
          poll_s: float = POLL_S, run_async: bool = True, now: Optional[float] = None) -> Dict[str, Any]:
    """Send `text` once the goal `words` arrives. at_fn(goal report) runs when the page is stuck within AT_M (the
    arrival action) and returns a line or None. Returns the pending record."""
    now = time.time() if now is None else now
    with _LOCK:
        _Q['gen'] += 1
        gen = _Q['gen']
        rec = {'words': words, 'text': text, 'at': now}
        _Q['pending'] = rec

    def _done(line: str) -> None:
        with _LOCK:
            if _Q['gen'] == gen:
                _Q['pending'] = None
                _Q['last'] = {'at': time.time(), 'line': line}

    def _send_now(prefix: str) -> None:
        try:
            r = send(text)
            said = ' '.join(str(r.get('text') or r.get('outcome') or 'sent').split())[:220]
        except Exception as e:  # noqa: BLE001
            said = f'not sent: {type(e).__name__}: {e}'
        _done(f"{prefix} at {_gmt(time.time())} GMT, sent '{text}': {said}")

    def _run() -> None:
        t0 = time.time()
        while time.time() - t0 < wait_s:
            with _LOCK:
                if _Q['gen'] != gen:
                    return
            _r10_room = room_fn()
            pg = goal_report(_r10_room)
            if pg and pg.get('words') == words:
                st = pg.get('state')
                if st == 'done':
                    return _send_now(f"\"{words}\" arrived")
                if st in ENDED:
                    return _done(f"not sent: '{text}' (\"{words}\" ended: {st})")
                left = pg.get('left_m')
                if (at_fn and at_on() and st in LIVE and isinstance(left, (int, float)) and left <= AT_M
                        and not __import__('beat_plain').far_from({'target': pg.get('target')}, _r10_room, pg)   # round 10
                        and not not_known_near({'target': pg.get('target')}, _r10_room, pg)):   # ASTRA_PAD_AT_KNOWN
                    at_fn(pg)
                    return _send_now(f"\"{words}\": already there ({float(left):.2f} m of route left)")
            time.sleep(poll_s)
        _done(f"not sent: '{text}' (\"{words}\" had not arrived after {int(wait_s)} s)")

    if run_async:
        threading.Thread(target=_run, name='pad-after-goal', daemon=True).start()
    else:
        _run()
    return rec


def queue_line(now: Optional[float] = None, keep_s: float = 600.0) -> str:
    """'' or one plain line for the beat tail: what is queued after a goal, or what became of it."""
    now = time.time() if now is None else now
    with _LOCK:
        p, last = _Q['pending'], _Q['last']
    if p:
        return f"Queued after the goal \"{p['words']}\" (since {_gmt(p['at'])} GMT): '{p['text']}', sent when it arrives."
    if last and now - last['at'] <= keep_s:
        return f"Queued inputs ({_gmt(last['at'])} GMT): {last['line']}"
    return ''


# ---------------------------------------------------------------- now line
def now_line(room: Any) -> str:
    try:
        import pad_words  # noqa: PLC0415
        s = pad_words.controller_line(room)
    except Exception:  # noqa: BLE001
        return ''
    return (' ' + s.replace('Controller now (HUD): ', 'Now (HUD): ', 1)) if s else ''
