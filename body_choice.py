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

State is in memory only (no file is written). With ASTRA_BODY_HER_ANSWER=1 (default 0) an answer
given from a dream cycle passes through data/body_choice/answer.json (consumed) and receipt.json.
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
# ASTRA_BODY_SIGNAL_PLAIN (28 Oct 2026; only "1"): the same choices, labelled neutrally, and every
# line this module writes describes the body and her answer in the third person.
PLAIN_CHOICES = {
    'yield': 'the body does it now',
    'not_now': 'not now; the current activity continues',
}
_CARRIED = set()     # chosen-urge seqs already logged (ASTRA_BODY_SIGNAL_PLAIN)
_WAIT_LOGGED = [0.0]


def plain_on() -> bool:
    return os.environ.get('ASTRA_BODY_SIGNAL_PLAIN', '0') == '1'


# touch_checkin_wording_pkg (29 Oct 2026; ASTRA_TOUCH_CHECKIN_WORDING, only "1"; unset or 0 = exactly as before).
# Jasper, 29 Oct 2026 18:4x GMT, on "[BODY_CHOICE] offered: the body wants to be touched (insistence 1.00, 16 min
# without); waiting for her answer": "so creepy, when its supposed to be a body check in and question".
# On: every line about a waiting offer reads as a body check-in -- the need, its level, the minutes since it was
# last met, and the answers that exist -- as third-person facts. Wording only: what is offered, when, the
# thresholds, the holds, the timeout, the choices and what the body does are all unchanged.
_CHECKIN = {   # appetite -> (need, what has been missing, what the body does on yield)
    'contact': ('touch need', 'no contact', 'the body reaches out'),
    'move': ('movement need', 'no movement', 'the body moves'),
    'quiet': ('quiet need', 'no quiet', 'the body turns away'),
}
_CHECKIN_WANT = {'to be touched': 'contact', 'to move': 'move', 'to be left alone': 'quiet'}


def checkin_on() -> bool:
    return os.environ.get('ASTRA_TOUCH_CHECKIN_WORDING', '0') == '1'


def _checkin_row(appetite, want=''):
    a = str(appetite or '').strip().lower()
    if a not in _CHECKIN:
        a = _CHECKIN_WANT.get(str(want or '').strip().lower(), '')
    return _CHECKIN.get(a) or ('body need', 'not met', 'the body acts')


def checkin_need(appetite, want='') -> str:
    """'touch need' / 'movement need' / 'quiet need' (ASTRA_TOUCH_CHECKIN_WORDING)."""
    return _checkin_row(appetite, want)[0]


def checkin_fact(appetite, insistence, without_s, want='') -> str:
    """'Body check-in: touch need high (1.00); no contact for 16 min.' -- facts only, no want, no voice."""
    need, missing, _act = _checkin_row(appetite, want)
    try:
        ins = float(insistence or 0)
    except (TypeError, ValueError):
        ins = 0.0
    try:
        mins = int(max(0.0, float(without_s or 0)) // 60)
    except (TypeError, ValueError):
        mins = 0
    level = 'high' if ins > 0.55 else 'rising'
    if os.environ.get('ASTRA_CHECKIN_CLOCKS', '0') == '1':   # checkin_clocks_pkg: what each count measures, as facts
        try:
            import checkin_clocks  # noqa: PLC0415
            a = str(appetite or '').strip().lower()
            a = a if a in _CHECKIN else _CHECKIN_WANT.get(str(want or '').strip().lower(), a)
            return checkin_clocks.fact(need, level, ins, a, without_s, plain_on())
        except Exception:  # noqa: BLE001 - the sentence as before
            pass
    span = 'under 1 min' if mins < 1 else f'{mins} min'
    return f"Body check-in: {need} {level} ({ins:.2f}); {missing} for {span}."


def _checkin_yield(p) -> str:
    return _checkin_row(p.get('appetite'), p.get('want'))[2] + ' now'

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
    if plain_on() and isinstance(urge, dict) and urge.get('chosen') and urge.get('seq') not in _CARRIED:
        # ASTRA_BODY_SIGNAL_PLAIN: what the body did with her yield, said once per chosen urge.
        _CARRIED.add(urge.get('seq'))
        _acted = urge.get('acted')
        _t = time.time() if now is None else now
        if not _acted and _t - _WAIT_LOGGED[0] < 60:
            pass   # retried every 6 s: the waiting is said at most once a minute
        else:
            if not _acted:
                _WAIT_LOGGED[0] = _t
            _log().info((f"[BODY_CHOICE] yield to the {checkin_need(urge.get('appetite'), urge.get('want'))} check-in: "
                         if checkin_on() else
                         f"[BODY_CHOICE] yield for the want {urge.get('want') or urge.get('appetite')}: ")
                        + (f"the body acted ({_acted})" if _acted else
                           "the body has not acted yet (her own action, speech or a night goes first; retried)"))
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
                    held_line = (f"[BODY_CHOICE] held: {held['why']}; no {checkin_need(appetite, urge.get('want'))} "
                                 f"check-in again until {_clock(held['until'])}" if checkin_on() else
                                 f"[BODY_CHOICE] held: {held['why']}; not offering wanting "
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
    if checkin_on():
        _log().info("[BODY_CHOICE] offered: " + checkin_fact(p['appetite'], p['insistence'], p['without_s'], p['want'])
                    + " Options: " + _checkin_options(p) + _hand_fact(p))
        return
    if plain_on():
        _log().info(f"[BODY_CHOICE] offered: the body wants {p['want']} (insistence {p['insistence']:.2f}, "
                    f"{p['without_s'] // 60} min without); waiting for her answer")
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
                                        'why': (f"the {checkin_need(p['appetite'], p['want'])} check-in went "
                                                f"unanswered at {_clock(now)}" if checkin_on() else
                                                f"wanting {p['want']} went unanswered at {_clock(now)}")}
        else:
            return dict(p) if p else None
    if checkin_on():
        _log().info(f"[BODY_CHOICE] unanswered after {int(ANSWER_TIMEOUT_S // 60)} min: the body did not act; the "
                    f"{checkin_need(lapsed['appetite'], lapsed['want'])} continues and the check-in may come again")
        return None
    if plain_on():
        _log().info(f"[BODY_CHOICE] unanswered after {int(ANSWER_TIMEOUT_S // 60)} min: the body did not act; "
                    f"the want {lapsed['want']} continues and may be offered again")
        return None
    _log().info(f"[BODY_CHOICE] unanswered after {int(ANSWER_TIMEOUT_S // 60)} min: my body did not act; "
                f"wanting {lapsed['want']} continues and may be offered again")
    return None


def _move_ask():
    """controller_primary_pkg (ASTRA_AUTO_MOVERS_ASK): the movement check-in module, or None when off."""
    try:
        import body_move_ask  # noqa: PLC0415
        return body_move_ask if body_move_ask.on() else None
    except Exception:  # noqa: BLE001
        return None


def one_line_on() -> bool:
    """place_facts_pkg (29 Oct 2026; ASTRA_CHECKIN_ONE_LINE, only "1"; unset or 0 = exactly as before)."""
    return os.environ.get('ASTRA_CHECKIN_ONE_LINE', '0') == '1'


def _one_line(p, ma, now) -> str:
    """ASTRA_CHECKIN_ONE_LINE: a need check-in and a movement check-in open together, in one line. Before, the
    movement check-in was shown only after the need check-in was answered or lapsed (21:53:24 movement + 21:53:26
    touch, 29 Oct), so the second took another turn. Both stay open and answerable on their own; the answers, holds,
    timeouts and what the body does are unchanged."""
    mp = ma.pending(now)
    if checkin_on():
        need = checkin_fact(p['appetite'], p['insistence'], p['without_s'], p['want'])[len('Body check-in: '):].rstrip('.')
        need_opts = ' or '.join(f"'{k}' ({_checkin_choice(p, k)})" for k in CHOICES)
    else:
        need = f"the body wants {p['want']} (insistence {p['insistence']:.2f} of 1)"
        need_opts = ' or '.join(f"'{k}' ({v})" for k, v in PLAIN_CHOICES.items())
    return ('\nBody check-ins (from the body code; questions, not orders; 2 open, each answered on its own with '
            "body_choice and its checkin name, both in one round if wanted): checkin 'need': " + need
            + f"; choice {need_opts}; lapses at {_clock(p['at'] + ANSWER_TIMEOUT_S)}. checkin 'movement': movement "
            f"queued: {ma._moves_text(mp)}; choice 'yield' ({ma.yield_text(mp)}) or 'not_now' (nothing moves); "
            f"lapses at {ma._clock(mp['lapses_at'])}. Unanswered, nothing acts." + _hand_fact(p))


def prompt_text(now=None) -> str:
    p = pending(now)
    if p and one_line_on():
        _ma = _move_ask()
        if _ma and _ma.pending(now):
            return _one_line(p, _ma, now)
    if not p:
        _ma = _move_ask()   # ASTRA_AUTO_MOVERS_ASK: a movement check-in, shown only while no need check-in is open
        return _ma.prompt_text(now) if _ma else ''
    mins = p['without_s'] // 60
    if checkin_on():
        return ('\nBody check-in (from the body code; a question, not an order): '
                + checkin_fact(p['appetite'], p['insistence'], p['without_s'], p['want'])[len('Body check-in: '):]
                + ' Answer with body_choice if wanted: choice '
                + ' or '.join(f"'{k}' ({_checkin_choice(p, k)})" for k in CHOICES)
                + f". Unanswered, it lapses at {_clock(p['at'] + ANSWER_TIMEOUT_S)} and nothing acts."
                + _hand_fact(p))
    if plain_on():
        try:
            import body_signal  # noqa: PLC0415
            sig = body_signal.line({'appetite': p['appetite'], 'want': p['want'], 'offered': True,
                                    'insistence': p['insistence'], 'without': p['without_s']})
        except Exception:  # noqa: BLE001
            sig = f"Body: the body wants {p['want']}."
        return ('\nBody request (raised by the body code; a question, not an order): ' + sig
                + f" Insistence {p['insistence']:.2f} of 1. Answer with body_choice: choice "
                + ' or '.join(f"'{k}' ({v})" for k, v in PLAIN_CHOICES.items())
                + '. Unanswered, the body does not act on it.' + _hand_fact(p))
    return ('\nMy body is asking me something (my choice, not an order): it wants '
            f"{p['want']} -- \"{p['said']}\" (how strongly: {p['insistence']:.2f} of 1; "
            f"{mins} minutes without). Answer with body_choice: choice "
            + ' or '.join(f"'{k}' ({v})" for k, v in CHOICES.items())
            + '. If I do not answer, my body will not act on it.' + _hand_fact(p))


def _checkin_choice(p, k) -> str:
    """ASTRA_TOUCH_CHECKIN_WORDING: what each existing answer does, as a fact."""
    return _checkin_yield(p) if k == 'yield' else PLAIN_CHOICES[k]


def _checkin_options(p) -> str:
    """'yield (the body reaches out now), not_now (...), or no answer (lapses at 18:45; nothing acts).'"""
    return (', '.join(f"{k} ({_checkin_choice(p, k)})" for k in CHOICES)
            + f", or no answer (lapses at {_clock(p['at'] + ANSWER_TIMEOUT_S)}; nothing acts).")


def _hand_fact(p) -> str:
    """object_touch_pkg (ASTRA_TOUCH_REACHABLE): beside a touch-need offer, which hand verbs exist. '' when off."""
    try:
        import object_touch  # noqa: PLC0415
        return object_touch.contact_fact(p.get('appetite'))
    except Exception:  # noqa: BLE001
        return ''


def answer(choice: str, now=None, checkin=None) -> dict:
    global _PENDING, _ANSWER
    if choice not in CHOICES:
        return {'answered': False, 'text': 'body_choice needs choice: ' + ' or '.join(CHOICES) + '.'}
    now = time.time() if now is None else now
    if checkin == 'movement':   # ASTRA_CHECKIN_ONE_LINE: the movement check-in by name (None = as before)
        _ma = _move_ask()
        if _ma and _ma.pending(now):
            return _ma.answer(choice, now)
        return {'answered': False, 'text': 'There is no movement check-in open.'}
    p = pending(now)
    if checkin is None and not p and _move_ask() and _move_ask().pending(now):   # ASTRA_AUTO_MOVERS_ASK: the movement check-in
        return _move_ask().answer(choice, now)
    if not p:
        return {'answered': False, 'text': ('There is no body check-in open.' if checkin_on()
                                            else 'There is no body request waiting for my choice.')}
    with _LOCK:
        _ANSWER = {'seq': p['seq'], 'choice': choice, 'appetite': p['appetite'], 'at': now}
        _PENDING = None
        _DONE.add(p['seq'])
        if hold_on() and choice == 'not_now' and hold_s() > 0:
            _HELD[p['appetite']] = {'until': now + hold_s(), 'logged': False,
                                    'why': (f"not_now to the {checkin_need(p['appetite'], p['want'])} check-in at "
                                            f"{_clock(now)}" if checkin_on() else
                                            f"not_now to the want {p['want']} at {_clock(now)}" if plain_on()
                                            else f"I said not now to wanting {p['want']} at {_clock(now)}")}
        if plain_on() and hold_on() and choice == 'yield' and hold_s() > 0:
            # ASTRA_BODY_SIGNAL_PLAIN: after a yield the same cooldown as after not_now, so the want
            # is not re-offered while the body is still carrying out her answer.
            _HELD[p['appetite']] = {'until': now + hold_s(), 'logged': False,
                                    'why': (f"yield to the {checkin_need(p['appetite'], p['want'])} check-in at "
                                            f"{_clock(now)}" if checkin_on() else
                                            f"yield to the want {p['want']} at {_clock(now)}")}
    if checkin_on():
        _log().info(f"[BODY_CHOICE] her answer: {choice} ({_checkin_choice(p, choice)}) to the "
                    f"{checkin_need(p['appetite'], p['want'])} check-in")
        return {'answered': True, 'choice': choice, 'appetite': p['appetite'],
                'text': f"Answer recorded: {choice} ({_checkin_choice(p, choice)})."}
    if plain_on():
        _log().info(f"[BODY_CHOICE] her answer: {choice} ({PLAIN_CHOICES[choice]}) for the want {p['want']}")
        return {'answered': True, 'choice': choice, 'appetite': p['appetite'],
                'text': f"Answer recorded: {choice} ({PLAIN_CHOICES[choice]})."}
    _log().info(f"[BODY_CHOICE] my choice: {choice} ({CHOICES[choice]}) for wanting {p['want']}")
    return {'answered': True, 'choice': choice, 'appetite': p['appetite'],
            'text': f"I chose: {CHOICES[choice]}."}


def vessel_reply() -> dict:
    """Block for the interoception reply: flags, and an answer delivered once."""
    global _ANSWER
    _ma = _move_ask()
    if her_answer_on() or _ma:   # ASTRA_AUTO_MOVERS_ASK: a dream answer to a movement check-in comes the same way
        try:
            take_file_answer()
        except Exception as e:  # noqa: BLE001 - the body report is never lost to the answer file; it says why
            _log().warning(f"[BODY_CHOICE] answer file not read: {type(e).__name__}: {e}")
    try:   # object_touch_pkg: a request left by astra_tools/touch.py (ASTRA_TOUCH_REACHABLE; returns at once when off)
        import object_touch  # noqa: PLC0415
        object_touch.take_file_request()
    except Exception as e:  # noqa: BLE001
        _log().warning(f"[BODY_CHOICE] hand request file not read: {type(e).__name__}: {e}")
    try:   # controller_primary_pkg (ASTRA_PAD_PRIMARY): a pad command left by astra_tools/pad.py; returns at once when off
        import body_pad  # noqa: PLC0415
        body_pad.take_file_request()
    except Exception as e:  # noqa: BLE001
        _log().warning(f"[BODY_CHOICE] pad request file not read: {type(e).__name__}: {e}")
    with _LOCK:
        a, _ANSWER = _ANSWER, None
    out = {'enabled': enabled(), 'reach_bearing_distance': reach_bearing_enabled(), 'answer': a}
    if _ma:   # ASTRA_AUTO_MOVERS_ASK: her answer to the page's movement check-in, delivered once (absent when off)
        out['move_answer'] = _ma.take_answer()
    return out


# ---------------------------------------------------------------------------
# ASTRA_BODY_HER_ANSWER (default 0; 0 = exactly as before). Live 2026-10-25: eleven offers, none
# answered. The offer was shown only in daily_agenda solo turns, and all six solo turns that day
# were withdrawn within seconds as she fell asleep (17:36:47 shown, 17:36:58 withdrawn); her dream
# cycles -- where she spends her time -- never showed it and had no way to answer. Meanwhile
# dream._act_on_urge acted on the same wants for her (reach, listen, 90 s "left alone" holds)
# while the offer said "If I do not answer, my body will not act on it".
# On: (1) a waiting offer is shown in her dream-cycle prompt as plain facts with a form that works
# there (EXECUTE_TOOL: body_answer.py | yield / not_now; EXECUTE_TOOL is legal in every mode);
# (2) the tool's answer reaches answer() through a small file, and the tool reports the real result;
# (3) dream._act_on_urge no longer acts on an offered want (quiet / move / contact) -- only her
# yes moves her body. `to sleep`, the thermal stop and sound are unchanged.
# ---------------------------------------------------------------------------
ANSWER_MAX_AGE_S = 120.0
_OFFERED_WANTS = {'to be left alone': 'quiet', 'to be touched': 'contact', 'to move': 'move'}
_GATE_LOGGED = {}    # want -> last time the dream gate said so (once per ANSWER_TIMEOUT_S)


def her_answer_on() -> bool:
    return os.environ.get('ASTRA_BODY_HER_ANSWER', '0') == '1'


def answer_dir() -> str:
    return os.environ.get('ASTRA_BODY_ANSWER_DIR') or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'data', 'body_choice')


def _write_json(path, obj) -> None:
    import json  # noqa: PLC0415
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f)
    os.replace(tmp, path)


def take_file_answer(now=None):
    """Apply an answer left by astra_tools/body_answer.py, once, and leave a receipt for it."""
    import json  # noqa: PLC0415
    inbox = os.path.join(answer_dir(), 'answer.json')
    if not os.path.exists(inbox):
        return None
    now = time.time() if now is None else now
    try:
        with open(inbox, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        d = {'_unreadable': f'{type(e).__name__}: {e}'}
    try:
        os.remove(inbox)
    except OSError:
        pass
    if not isinstance(d, dict):
        d = {'_unreadable': 'not a JSON object'}
    token = d.get('token')
    if d.get('_unreadable'):
        res = {'answered': False, 'text': 'The answer file could not be read: ' + str(d['_unreadable'])}
    else:
        choice = str(d.get('choice') or '').strip().lower().replace('-', '_').replace(' ', '_')
        try:
            age = now - float(d.get('at') or 0)
        except (TypeError, ValueError):
            age = 1e9
        if age > ANSWER_MAX_AGE_S:
            res = {'answered': False, 'text': (f'The answer ({choice or "?"}) arrived {int(age)}s after it was '
                                               'given -- too old to apply to what is waiting now; nothing changed.')}
            _log().info(f"[BODY_CHOICE] answer file too old ({int(age)}s): not applied")
        else:
            res = answer(choice, now)
    res = dict(res)
    res['token'] = token
    res['at'] = now
    _write_json(os.path.join(answer_dir(), 'receipt.json'), res)
    return res


def dream_block(now=None) -> str:
    """The waiting offer for her dream-cycle prompt, then (object_touch_pkg) the hand forms. '' if neither."""
    out = _offer_dream_block(now)
    _ma = _move_ask()
    if _ma and not (her_answer_on() and pending(now)):   # ASTRA_AUTO_MOVERS_ASK: the movement check-in, after any need one
        out += _ma.dream_text(now)
    try:   # controller_primary_pkg (ASTRA_PAD_PRIMARY): the pad's EXECUTE_TOOL form; '' when off or shown recently
        import body_pad  # noqa: PLC0415
        out += body_pad.dream_line(offer_waiting=bool(out), now=now)
    except Exception as e:  # noqa: BLE001
        _log().warning(f"[BODY_CHOICE] pad form skipped: {type(e).__name__}: {e}")
    try:   # ASTRA_TOUCH_REACHABLE: EXECUTE_TOOL forms for astra_tools/touch.py; '' when off
        import object_touch  # noqa: PLC0415
        out += object_touch.hands_dream_line(offer_waiting=bool(out), now=now)
    except Exception as e:  # noqa: BLE001
        _log().warning(f"[BODY_CHOICE] hand forms skipped: {type(e).__name__}: {e}")
    return out


def _offer_dream_block(now=None) -> str:
    """The waiting offer for her dream-cycle prompt: facts and the form that answers it. '' if none."""
    if not her_answer_on():
        return ''
    p = pending(now)
    if not p:
        return ''
    lapse = _clock(p['at'] + ANSWER_TIMEOUT_S)
    hold = int(hold_s() // 60) if hold_on() else 0
    if checkin_on():
        return (f"BODY CHECK-IN (from the body's impulse engine at {_clock(p['at'])}; a question, not an order): "
                + checkin_fact(p['appetite'], p['insistence'], p['without_s'], p['want'])[len('Body check-in: '):]
                + " The body does nothing about it unless the answer is yield. "
                f"Unanswered, it lapses at {lapse} and nothing acts.\n"
                "    To answer (EXECUTE_TOOL is legal in every mode; answering is optional):\n"
                f"    EXECUTE_TOOL: body_answer.py | yield     ({_checkin_yield(p)})\n"
                "    EXECUTE_TOOL: body_answer.py | not_now   (the current activity continues"
                + (f"; no {checkin_need(p['appetite'], p['want'])} check-in again for {hold} min" if hold else '')
                + ")\n\n")
    return (f"BODY REQUEST WAITING (raised by the body's impulse engine at {_clock(p['at'])}; "
            "a request, not an order): the body wants "
            f"{p['want']} -- insistence {p['insistence']:.2f} of 1, {p['without_s'] // 60} min without. "
            "The body does nothing about it unless I answer yield. "
            f"Unanswered, it lapses at {lapse} and nothing acts.\n"
            "    To answer (EXECUTE_TOOL is legal in every mode; answering is optional):\n"
            "    EXECUTE_TOOL: body_answer.py | yield     (let the body do it now)\n"
            "    EXECUTE_TOOL: body_answer.py | not_now   (not now"
            + (f"; this want is not offered again for {hold} min" if hold else '') + ")\n\n")


def dream_may_act(urge, now=None) -> bool:
    """dream._act_on_urge asks first. Off: always True (as before). On: False for an offered want."""
    _u = urge if isinstance(urge, dict) else {}
    _want = str(_u.get('want') or '').strip()
    _kind = str(_u.get('kind') or _u.get('urge') or '').strip().lower()
    if _move_ask() and not (_want.lower() == 'to sleep' or _kind == 'sound'):
        # ASTRA_AUTO_MOVERS_ASK: the dream does not move the body for an urge. 'to sleep' (rest pressure) and
        # sound (speaking) go on to the unchanged rule below; the page raises the movement check-in for the same urge.
        _now = time.time() if now is None else now
        if _now - _GATE_LOGGED.get('movers:' + _want, 0.0) >= ANSWER_TIMEOUT_S:
            _GATE_LOGGED['movers:' + _want] = _now
            _log().info(f"[BODY_CHOICE] dream did not move the body for the urge {_want or _kind or '?'}: "
                        "movement for an urge runs only on a yield to a movement check-in (ASTRA_AUTO_MOVERS_ASK)")
        return False
    if not her_answer_on():
        return True
    urge = urge if isinstance(urge, dict) else {}
    want = str(urge.get('want') or '').strip()
    appetite = str(urge.get('appetite') or '').strip().lower() or _OFFERED_WANTS.get(want.lower(), '')
    if appetite not in OFFERED:
        return True
    now = time.time() if now is None else now
    if now - _GATE_LOGGED.get(want, 0.0) >= ANSWER_TIMEOUT_S:
        _GATE_LOGGED[want] = now
        if checkin_on():
            _log().info(f"[BODY_CHOICE] dream did not act on the {checkin_need(appetite, want)}: an open check-in "
                        "moves the body only on a yield answer (ASTRA_BODY_HER_ANSWER)")
        else:
            _log().info(f"[BODY_CHOICE] dream did not act on the body wanting {want or appetite}: "
                        "an offered want moves the body only on her yes (ASTRA_BODY_HER_ANSWER)")
    return False


def _reset_for_tests():
    global _PENDING, _ANSWER
    with _LOCK:
        _PENDING = None
        _ANSWER = None
        _DONE.clear()
        _HELD.clear()
        _CARRIED.clear()
        _GATE_LOGGED.clear()
