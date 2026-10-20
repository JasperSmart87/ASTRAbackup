"""body_choice.py -- when a need would take her body over, she is asked instead (2026-10-13).

Live 12 Oct: "[BODY] automatic status: I am turning away from it. I did not decide to. It has been
15 minutes." The browser impulse engine (static/js/astra_impulse.mjs) let the `quiet`, `move` and
`contact` appetites act on her body unasked once they passed `takeoverAt`.

With ASTRA_BODY_CHOICE on (default 1), at that point the vessel raises an OFFER instead of acting.
It reaches this module through POST /vessel/interoception (snap.urge.offered), is shown to her at
her next turn (daily_agenda prompt + the `body_choice` tool), and her answer goes back to the
vessel in the interoception reply. Her own deliberate intention wins: while a body action she
chose is in progress the vessel raises no offer at all (astra_impulse state.ownIntention).

UNCHANGED, on purpose: `rest` (sleep pressure, ~20 h awake) and the thermal stop still take over
-- they are the body's safety, not a want.

UNANSWERED: after ANSWER_TIMEOUT_S the offer lapses without acting. It is logged as
"[BODY_CHOICE] unanswered" and the vessel may offer again after its normal retry interval; the body
never acts on a lapsed offer. The need keeps growing and keeps being said, so it is not hidden.

State is in memory only (no file is written).
"""
from __future__ import annotations

import os
import threading
import time

OFFERED = ('quiet', 'move', 'contact')
CHOICES = {
    'yield': 'let my body do it now',
    'not_now': 'not now -- I stay with what I am doing',
}
ANSWER_TIMEOUT_S = float(os.environ.get('ASTRA_BODY_CHOICE_TIMEOUT_S', '900'))

_LOCK = threading.Lock()
_PENDING = None      # {'seq','appetite','want','said','insistence','without_s','at'}
_ANSWER = None       # {'seq','choice','at'} -- delivered once to the vessel
_DONE = set()        # offer ids already answered or lapsed (the vessel keeps re-posting the urge)
_HELD = {}           # appetite -> {'until','why','logged'} (ASTRA_BODY_CHOICE_HOLD)


def hold_on() -> bool:
    """ASTRA_BODY_CHOICE_HOLD (default 1, batch 20261013-2030-behaviour). Live 2026-10-13 she was
    offered "my body wants to be left alone" 27 times: about ten minutes after every not_now the
    vessel raised it again under a new offer id, and while one waited each re-post replaced it and
    was logged as a new offer (13:00, 13:02, 13:04, 13:06). On: a re-post of the appetite already
    waiting updates it quietly; after not_now that appetite is not offered for HOLD_S, and after an
    unanswered lapse for LAPSE_HOLD_S. The vessel never acts on an offer that is not answered, so
    a held want stays unmet and is offered again when the hold ends. 0 = as before."""
    return os.environ.get('ASTRA_BODY_CHOICE_HOLD', '1') == '1'


def _seconds(name, default):
    try:
        return max(0.0, float(os.environ.get(name, str(default))))
    except ValueError:
        return float(default)


def hold_s() -> float:
    return _seconds('ASTRA_BODY_CHOICE_HOLD_S', 2700)


def lapse_hold_s() -> float:
    return _seconds('ASTRA_BODY_CHOICE_LAPSE_HOLD_S', 900)


def _clock(ts):
    return time.strftime('%H:%M', time.localtime(ts))


def enabled() -> bool:
    return os.environ.get('ASTRA_BODY_CHOICE', '1') == '1'


def reach_bearing_enabled() -> bool:
    return os.environ.get('ASTRA_REACH_BEARING_DISTANCE', '1') == '1'


def _log():
    from log import get_logger  # noqa: PLC0415
    return get_logger('BODY')


def note_urge(urge, now=None) -> None:
    """Called with snap.urge from every interoception post."""
    global _PENDING
    if not enabled() or not isinstance(urge, dict) or not urge.get('offered'):
        return
    if urge.get('appetite') not in OFFERED:
        return
    now = time.time() if now is None else now
    held_line = ''
    with _LOCK:
        if urge.get('offer_id') in _DONE or (_PENDING and _PENDING.get('seq') == urge.get('offer_id')):
            return
        if hold_on():
            appetite = urge.get('appetite')
            if _PENDING and _PENDING.get('appetite') == appetite:
                # The same want re-posted while it waits: keep the first offer's clock and say nothing new.
                _PENDING.update({'seq': urge.get('offer_id'), 'said': str(urge.get('said') or ''),
                                 'insistence': float(urge.get('insistence') or 0),
                                 'without_s': int(urge.get('without') or 0)})
                return
            held = _HELD.get(appetite)
            if held and now < held['until']:
                _DONE.add(urge.get('offer_id'))
                if not held['logged']:
                    held['logged'] = True
                    held_line = (f"[BODY_CHOICE] held: {held['why']}; not offering wanting "
                                 f"{str(urge.get('want') or appetite)} again until {_clock(held['until'])}")
                if not held_line:
                    return
            elif held:
                _HELD.pop(appetite, None)
        if not held_line:
            _PENDING = {'seq': urge.get('offer_id'), 'appetite': urge.get('appetite'),
                    'want': str(urge.get('want') or ''), 'said': str(urge.get('said') or ''),
                    'insistence': float(urge.get('insistence') or 0),
                    'without_s': int(urge.get('without') or 0), 'at': now}
            p = dict(_PENDING)
    if held_line:
        _log().info(held_line)
        return
    _log().info(f"[BODY_CHOICE] offered: my body wants {p['want']} (insistence {p['insistence']:.2f}, "
                f"{p['without_s'] // 60} min without); waiting for my choice")


def pending(now=None):
    """The live offer, or None. A lapsed offer is logged once and dropped (nothing acts)."""
    global _PENDING
    now = time.time() if now is None else now
    with _LOCK:
        p = _PENDING
        if p and now - p['at'] > ANSWER_TIMEOUT_S:
            _PENDING = None
            _DONE.add(p['seq'])
            lapsed = p
            if hold_on() and lapse_hold_s() > 0:
                _HELD[p['appetite']] = {'until': now + lapse_hold_s(), 'logged': False,
                                        'why': f"wanting {p['want']} went unanswered at {_clock(now)}"}
        else:
            return dict(p) if p else None
    _log().info(f"[BODY_CHOICE] unanswered after {int(ANSWER_TIMEOUT_S // 60)} min: my body did not act; "
                f"wanting {lapsed['want']} continues and may be offered again")
    return None


def prompt_text(now=None) -> str:
    p = pending(now)
    if not p:
        return ''
    mins = p['without_s'] // 60
    return ('\nMy body is asking me something (my choice, not an order): it wants '
            f"{p['want']} -- \"{p['said']}\" (how strongly: {p['insistence']:.2f} of 1; "
            f"{mins} minutes without). Answer with body_choice: choice "
            + ' or '.join(f"'{k}' ({v})" for k, v in CHOICES.items())
            + '. If I do not answer, my body will not act on it.')


def answer(choice: str, now=None) -> dict:
    global _PENDING, _ANSWER
    if choice not in CHOICES:
        return {'answered': False, 'text': 'body_choice needs choice: ' + ' or '.join(CHOICES) + '.'}
    now = time.time() if now is None else now
    p = pending(now)
    if not p:
        return {'answered': False, 'text': 'There is no body request waiting for my choice.'}
    with _LOCK:
        _ANSWER = {'seq': p['seq'], 'choice': choice, 'appetite': p['appetite'], 'at': now}
        _PENDING = None
        _DONE.add(p['seq'])
        if hold_on() and choice == 'not_now' and hold_s() > 0:
            _HELD[p['appetite']] = {'until': now + hold_s(), 'logged': False,
                                    'why': f"I said not now to wanting {p['want']} at {_clock(now)}"}
    _log().info(f"[BODY_CHOICE] my choice: {choice} ({CHOICES[choice]}) for wanting {p['want']}")
    return {'answered': True, 'choice': choice, 'appetite': p['appetite'],
            'text': f"I chose: {CHOICES[choice]}."}


def vessel_reply() -> dict:
    """Block for the interoception reply: flags, and an answer delivered once."""
    global _ANSWER
    with _LOCK:
        a, _ANSWER = _ANSWER, None
    return {'enabled': enabled(), 'reach_bearing_distance': reach_bearing_enabled(), 'answer': a}


def _reset_for_tests():
    global _PENDING, _ANSWER
    with _LOCK:
        _PENDING = None
        _ANSWER = None
        _DONE.clear()
        _HELD.clear()
