"""object_touch.py -- ASTRA_TOUCH_REACHABLE and the server half of ASTRA_HAND_CONTACT
(object_touch_pkg, 29 Oct 2026; only "1" turns each on; unset or 0 = exactly as before).

Step 0 finding, 29 Oct 2026 00:50-01:30 GMT: touch_self had been live since 23:11 and was declared by the
page, but no prompt ever told her it existed, and the one way to type it failed:
  * action_registry.offer_line() is never called, so declared verbs never reach a prompt;
  * brain.py's MOVE list sits in _watcher_prompt, which is built and discarded (brain.py:1089);
  * the solo world tool (daily_tools.py) had no touch action; dream cycles had only body_answer.py;
  * app.astra_moves turned "touch_self cheek_left left" into touch/self/cheek/left/left, so
    "touch" hit take's alias with the wrong arity and the move was lost.

ASTRA_TOUCH_REACHABLE fixes how the verbs reach her, without deciding anything for her:
  * dispatch_spaced(): [[MOVE: ...]] is matched against the page's declaration on its own spaced words
    first, so ids and parts with underscores (cheek_left, bedside_lamp) survive;
  * chat_line(): one plain line in the chat body context naming the hand verbs and their forms;
  * dream_line(): the EXECUTE_TOOL forms for astra_tools/touch.py in her dream-cycle prompt (with a
    waiting body request, else at most every 20 min);
  * take_file_request(): applies a request left by astra_tools/touch.py (a subprocess) through the
    same world-tool path (action_outbox, commissioning) and leaves a receipt.

ASTRA_HAND_CONTACT adds the thing form (hand_contact <thing> <hand>) to all of the above.
Every line here is a fact about the body or a form she may use. None says what she wants.
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

# astra_self_touch.mjs PART_NAMES (the test compares the two)
SELF_PARTS = ('forehead', 'cheek_left', 'cheek_right', 'chin', 'neck', 'chest', 'belly', 'hip_left', 'hip_right',
              'thigh_left', 'thigh_right', 'knee_left', 'knee_right', 'upper_arm_left', 'upper_arm_right',
              'forearm_left', 'forearm_right', 'hand_left', 'hand_right', 'palm_left', 'palm_right')
HANDS = ('either', 'left', 'right')
DREAM_EVERY_S = 1200.0
REQUEST_MAX_AGE_S = 120.0
# Jasper, 29 Oct 2026 08:03 GMT: "touch only works while awake". The one fact a touch gets while she is asleep
# or resting; nothing moves. Other choices are untouched.
AWAKE_ONLY_FACT = 'Touch is available while awake.'

_LOCK = threading.Lock()
_STATE: Dict[str, Any] = {'dream_at': 0.0, 'busy': False}


def reachable_on() -> bool:
    return os.environ.get('ASTRA_TOUCH_REACHABLE', '0') == '1'


def self_on() -> bool:
    return reachable_on() and os.environ.get('ASTRA_TOUCH_SELF', '0') == '1'


def hand_on() -> bool:
    return os.environ.get('ASTRA_HAND_CONTACT', '0') == '1'


def asleep_or_resting() -> bool:
    """True while a night or rest runs (thermal.resting(): exhaustion, bed, environment, chosen rest) or
    waking_mind.is_asleep(). If neither can be read: False, so touch behaves exactly as built."""
    try:
        import thermal  # noqa: PLC0415
        if thermal.resting() is not None:
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        import waking_mind  # noqa: PLC0415
        if waking_mind.is_asleep():
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _declared() -> Dict[str, Dict[str, Any]]:
    try:
        import action_registry  # noqa: PLC0415
        if action_registry.live():
            return {str(a.get('op')): a for a in action_registry.current()}
    except Exception:  # noqa: BLE001
        pass
    return {}


def parts() -> Tuple[str, ...]:
    a = _declared().get('touch_self') or {}
    vals = (((a.get('params') or {}).get('part') or {}).get('values')) or None
    return tuple(str(v) for v in vals) if vals else SELF_PARTS


# ------------------------------------------------------------------ [[MOVE: ...]] in chat

def dispatch_spaced(raw: Any) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """The page's declaration, asked on the MOVE's own spaced words. (None, None) = not ours."""
    words = [w.strip(' ,.;:!?"\'') for w in str(raw or '').lower().split()]
    words = [w for w in words if w]
    if len(words) < 2:
        return None, None
    try:
        import action_registry  # noqa: PLC0415
    except ImportError:
        return None, None
    if not action_registry.live():
        return None, None
    head = words[0]
    decl = _declared()
    for op in ('touch_self', 'hand_contact'):
        a = decl.get(op) or {}
        names = [str(a.get('name') or '').lower()] + [str(x).lower() for x in (a.get('aliases') or [])]
        if a and head in names and len(words) == 2:
            words.append('either')     # the hand is optional; either = the body's pick, else the nearer arm
    op, why = action_registry.dispatch(words)
    if op and op.get('op') in ('touch_self', 'hand_contact') and asleep_or_resting():
        return None, AWAKE_ONLY_FACT + ' Nothing moved.'   # awake only; the op is not queued
    return op, why


def chat_line() -> str:
    """One plain line naming the hand verbs for the chat body context. '' when off or nothing declared."""
    if not reachable_on():
        return ''
    decl = _declared()
    bits = []
    if self_on() and (not decl or 'touch_self' in decl):
        bits.append('[[MOVE: touch_self <part> <left|right|either>]] puts a hand on a part of the body '
                    f"(parts: {', '.join(parts())})")
    if hand_on() and (not decl or 'hand_contact' in decl):
        bits.append('[[MOVE: hand_contact <thing in view> <left|right|either>]] puts a hand on a thing in view '
                    '(own space, not the camera), stepping closer first if needed; the feel comes back as plain facts')
    if not bits:
        return ''
    return 'Hand verbs available (optional): ' + '; '.join(bits) + '.'


# ------------------------------------------------------------------ dream cycles (EXECUTE_TOOL)

def dream_line(offer_waiting: bool = False, now: Optional[float] = None) -> str:
    """EXECUTE_TOOL forms for touch.py. '' when off, or shown in the last 20 min and no request is waiting."""
    if not reachable_on() or not (self_on() or hand_on()):
        return ''
    if asleep_or_resting():
        return ''   # awake only: the forms are not offered while she sleeps; the 20-min timer is not spent
    now = time.time() if now is None else now
    with _LOCK:
        if not offer_waiting and now - _STATE['dream_at'] < DREAM_EVERY_S:
            return ''
        _STATE['dream_at'] = now
    rows = []
    if self_on():
        rows.append('    EXECUTE_TOOL: touch.py | self <part> <left|right|either>   (a hand on a part of the body; '
                    'parts: ' + ', '.join(parts()) + ')')
    if hand_on():
        rows.append('    EXECUTE_TOOL: touch.py | <thing id in view> <left|right|either>   (a hand on a thing in view, '
                    'own space; the feel comes back as plain facts)')
    return ('HANDS (optional, any cycle; EXECUTE_TOOL is legal in every mode):\n' + '\n'.join(rows) + '\n\n')


# ------------------------------------------------------------------ the world-tool path (solo turns and touch.py)

def world_hand(action: str, identity: Any, hand: Any = None, part: Any = None) -> Dict[str, Any]:
    """daily_tools world tool: action touch (a thing) or touch_self (a part). Goes through
    world_state.command -> action_outbox -> /vessel/command, like every native world-tool move."""
    import world_state  # noqa: PLC0415
    _routed_from = None
    if action == 'touch' and self_on():   # ASTRA_TOUCH_PART_ROUTE: a body-part word goes to her own body first
        try:
            import body_pad  # noqa: PLC0415
            if body_pad.part_route_on():
                _rk = body_pad.route_key(identity)
                if _rk:
                    part = body_pad._route_side(_rk, str(hand or 'either').strip().lower(), str(identity or ''))
                    _routed_from = str(identity).strip()
                    action = 'touch_self'
        except Exception:  # noqa: BLE001 - off the route, the old path
            _routed_from = None
    if ((action == 'touch_self' and self_on()) or (action == 'touch' and hand_on())) and asleep_or_resting():
        return {'queued': False, 'text': AWAKE_ONLY_FACT + ' Nothing was sent.'}   # awake only
    h = str(hand or 'either').strip().lower()
    if h not in HANDS:
        return {'queued': False, 'text': f'hand must be one of {", ".join(HANDS)}; got {h!r}. Nothing was sent.'}
    if action == 'touch_self':
        if not self_on():
            return {'queued': False, 'text': 'touch_self is not switched on on this run. Nothing was sent.'}
        p = str(part or identity or '').strip().lower()
        if p not in parts():
            return {'queued': False, 'text': f'part must be one of {", ".join(parts())}; got {p!r}. Nothing was sent.'}
        res = world_state.command('touch_self', p, payload={'part': p, 'hand': h})
    elif action == 'take':
        t = str(identity or '').strip()
        if not t:
            return {'queued': False, 'text': 'take needs a thing id from the room report. Nothing was sent.'}
        res = world_state.command('take', t, payload={'hand': h})
    elif action == 'touch':
        if not hand_on():
            return {'queued': False, 'text': 'hand_contact is not switched on on this run. Nothing was sent.'}
        t = str(identity or '').strip()
        if not t:
            return {'queued': False, 'text': 'touch needs a thing id from the room report. Nothing was sent.'}
        # A pick-up turn that used touch (the verb the world tool used to offer
        # for putting a hand on a thing) is a take with hold intent, not a feel-only contact.
        try:
            import body_pad  # noqa: PLC0415
            _hold = bool(body_pad.turn_asks_hold(t))
        except Exception:  # noqa: BLE001
            _hold = False
        if _hold:
            res = world_state.command('take', t, payload={'hand': h, 'carry': True})
        else:
            res = world_state.command('hand_contact', t, payload={'hand': h})
    elif action == 'place':
        dest = str(identity or '').strip()
        if not dest:
            return {'queued': False, 'text': 'place needs a dest id (a surface in the room). Nothing was sent.'}
        res = world_state.command('place', dest)
    elif action == 'drop':
        res = world_state.command('drop', identity or '')
    else:
        return {'queued': False, 'text': f'unknown hand action {action!r}. Nothing was sent.'}
    body = res.get('body_result') or {}
    said = body.get('line') or body.get('said')
    if said:
        res = dict(res)
        res['text'] = f"The body reported {res.get('outcome')}: {said}"
    if _routed_from:   # said once per server run
        try:
            import body_pad  # noqa: PLC0415
            _rn = body_pad.route_note(_routed_from, str(part))
            if _rn:
                body_pad.route_told([_rn])
                res = dict(res)
                res['text'] = ((res.get('text') or '') + ' ' + _rn).strip()
        except Exception:  # noqa: BLE001
            pass
    return res


def _dir() -> str:
    return os.environ.get('ASTRA_HAND_REQUEST_DIR') or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'data', 'hand_request')


def _write_json(path: str, obj: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, default=str)
    os.replace(tmp, path)


def parse_request(words: List[str]) -> Tuple[Optional[Dict[str, str]], str]:
    """touch.py's words -> {'action','identity','hand','part'} or (None, why)."""
    w = [x.strip().lower() for x in words if x and x.strip()]
    if not w:
        return None, 'touch needs: self <part> <hand>, or <thing id> <hand>.'
    hand = 'either'
    if w[-1] in HANDS and len(w) >= 2:
        hand = w.pop()
    if w[0] == 'self':
        if len(w) != 2:
            return None, 'touch self needs one part: ' + ', '.join(SELF_PARTS) + '.'
        return {'action': 'touch_self', 'identity': w[1], 'part': w[1], 'hand': hand}, ''
    if len(w) != 1:
        return None, 'touch needs one thing id (as listed in what is in view) and optionally a hand.'
    return {'action': 'touch', 'identity': w[0], 'part': '', 'hand': hand}, ''


def take_file_request(now: Optional[float] = None, run_async: bool = True) -> Optional[Dict[str, Any]]:
    """Apply a request left by astra_tools/touch.py, once; the receipt follows when the body reports."""
    if not reachable_on():
        return None
    inbox = os.path.join(_dir(), 'request.json')
    if not os.path.exists(inbox):
        return None
    now = time.time() if now is None else now
    try:
        with open(inbox, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        d = {'_unreadable': f'{type(e).__name__}: {e}'}
    try:
        os.remove(inbox)    # the request file is consumed, like body_choice's answer.json
    except OSError:
        pass
    d = d if isinstance(d, dict) else {'_unreadable': 'not a JSON object'}
    token = d.get('token')

    def _receipt(text: str, done: bool) -> Dict[str, Any]:
        r = {'token': token, 'at': time.time(), 'applied': done, 'text': text}
        _write_json(os.path.join(_dir(), 'receipt.json'), r)
        return r

    if d.get('_unreadable'):
        return _receipt('The request file could not be read: ' + str(d['_unreadable']), False)
    try:
        age = now - float(d.get('at') or 0)
    except (TypeError, ValueError):
        age = 1e9
    if age > REQUEST_MAX_AGE_S:
        return _receipt(f'The request arrived {int(age)} s after it was made; too old to apply. Nothing moved.', False)
    req, why = parse_request(list(d.get('words') or []))
    if not req:
        return _receipt(why + ' Nothing was sent.', False)
    with _LOCK:
        if _STATE['busy']:
            return _receipt('A hand request is still running; this one was not sent.', False)
        _STATE['busy'] = True

    def _run():
        try:
            res = world_hand(req['action'], req['identity'], hand=req['hand'], part=req['part'])
            _receipt(str(res.get('text') or res.get('outcome') or 'sent'), bool(res.get('queued')))
        except Exception as e:  # noqa: BLE001 -- the receipt says what happened
            _receipt(f'Not sent: {e}', False)
        finally:
            with _LOCK:
                _STATE['busy'] = False

    if run_async:
        threading.Thread(target=_run, name='hand-request', daemon=True).start()
        return {'token': token, 'started': True}
    _run()
    return {'token': token, 'started': True}


# ------------------------------------------------------------------ daily_tools world schema (empty when off)

def world_enum() -> List[str]:
    # take is the pick-up verb (pad_hold closes the grip). It is offered even
    # when hand_contact is off, because it is a vessel take, not a feel-only touch.
    return ['take', 'place', 'drop'] + (['touch'] if hand_on() else []) + (['touch_self'] if self_on() else [])


def world_props() -> Dict[str, Any]:
    if not world_enum():
        return {}
    out: Dict[str, Any] = {'hand': {'type': 'string', 'enum': list(HANDS),
                                    'description': 'For touch / touch_self: which hand. either = the nearer arm.'}}
    if self_on():
        out['part'] = {'type': 'string', 'enum': list(SELF_PARTS), 'description': 'For touch_self: the body part.'}
    return out


def world_desc() -> str:
    bits = []
    bits.append('take picks up a light thing (identity): the hand closes and you carry it')
    bits.append('if you are already holding that thing, do not approach or take it again; place or drop it')
    bits.append('place puts the held thing onto a surface (identity is the dest, e.g. desk); the name comes from the hand slot, not the dest')
    bits.append('drop lets go of the held thing onto the floor')
    if hand_on():
        bits.append('touch puts a hand on a thing (identity) nearby, stepping closer first if needed, '
                    'and returns how it feels; if this turn already asked you to pick that thing up, take is used and the grip closes')
    if self_on():
        bits.append('touch_self puts a hand on a part of the body')
    return (' ' + '; '.join(bits) + '.') if bits else ''


def contact_fact(appetite: Any) -> str:
    """A plain availability fact beside a contact-need offer. '' unless ASTRA_TOUCH_REACHABLE and a hand verb is on."""
    if not reachable_on() or str(appetite or '') != 'contact':
        return ''
    bits = []
    if self_on():
        bits.append('touch_self puts a hand on a part of the body')
    if hand_on():
        bits.append('hand_contact puts a hand on a thing in view')
    if bits and asleep_or_resting():
        return ' Separate from this answer: ' + AWAKE_ONLY_FACT   # awake only: a plain fact, nothing offered
    return (' Separate from this answer: ' + '; '.join(bits) + '.') if bits else ''


def hands_dream_line(offer_waiting: bool = False, now: Optional[float] = None) -> str:
    """dream_line, also shown at once when a sight line was given in the last 5 min."""
    fresh = False
    try:
        import object_profiles  # noqa: PLC0415
        t = time.time() if now is None else now
        fresh = (t - object_profiles.last_sight_at()) < 300.0
    except Exception:  # noqa: BLE001
        pass
    return dream_line(offer_waiting=offer_waiting or fresh, now=now)
