"""body_move_ask.py -- controller_primary_pkg (29 Oct 2026), ASTRA_AUTO_MOVERS_ASK (only "1"; unset or 0 = never used).

Jasper, 29 Oct 2026: "Yes I want the controller to be the primary mode of movement". With the switch on, the
automatic movers no longer move her body by themselves; each becomes a body check-in through the existing
body_choice path (prompt line, the body_choice tool, the dream form EXECUTE_TOOL: body_answer.py | ...):

  * page movers (idle wander, look-then-walk, turn-to-see, ordinary impulse urge moves, the automatic arrival
    reach, the auto-wave): the page (static/js/astra_move_asks.mjs) opens the check-in and posts it as
    snap.move_ask on every interoception packet; note_page_ask() mirrors it here; her answer goes back as
    body_choice.move_answer in the interoception reply and the page runs the move only on yield.
  * the server's own mover (app.py: turn to face whoever typed, 'orient to incoming conversation'):
    note_server_ask() holds the move here and runs it only on yield.

Wording: the same neutral body check-in style as ASTRA_TOUCH_CHECKIN_WORDING -- third-person facts, the answers
that exist, what each does. A need check-in (body_choice) open at the same time goes first; this one waits.
State is in memory only.
"""
from __future__ import annotations

import os
import threading
import time

ASK_TIMEOUT_S = 900.0
ASK_GAP_S = 600.0          # server kinds: a new check-in for the same kind at most once per 10 min
HOLD_S = 2700.0            # not_now: that kind is not asked again for 45 min
LAPSE_HOLD_S = 900.0       # unanswered: 15 min
PAGE_GONE_S = 30.0         # a page check-in not re-posted for this long is closed (page reloaded)
SERVER_KINDS = {'attend': 'turn to face the speaker'}

_LOCK = threading.Lock()
_PENDING = None     # {'seq','kind','moves':[{'kind','what'}],'at','lapses_at','origin':'page'|'server','seen'}
_ANSWER = None      # {'seq','choice','at'} for the page, delivered once
_RUN = {}           # server seq -> callable
_DONE = set()
_LAST = {}          # server kind -> time a check-in for it was opened
_HELD = {}          # server kind -> until
_SEQ = [0]
# watch_music_pkg ASTRA_WATCH_FOCUS (only "1"): while Watch is on, attention-turn check-ins from the page
# (turn_to_see) or the server (attend) are not presented; they lapse and nothing moves. app.py sets WATCHING
# to a probe of its Watch state. Her own moves never come through here, so nothing of hers is held.
WATCHING = None
ATTENTION_KINDS = frozenset({'turn_to_see', 'attend'})
_QUIET = set()      # page seqs already logged as not presented while watching


def focus_on() -> bool:
    return os.environ.get('ASTRA_WATCH_FOCUS', '0') == '1'


def _watch_held(kind) -> bool:
    if not focus_on() or str(kind or '') not in ATTENTION_KINDS or not callable(WATCHING):
        return False
    try:
        return bool(WATCHING())
    except Exception:  # noqa: BLE001
        return False


def on() -> bool:
    return os.environ.get('ASTRA_AUTO_MOVERS_ASK', '0') == '1'


def labels_on() -> bool:
    return os.environ.get('ASTRA_BODY_LABELS', '0') == '1'


def yes_source() -> str:
    """The provenance label of a move run on her yield: checkin_yield with ASTRA_BODY_LABELS, else astra_choice."""
    return 'checkin_yield' if labels_on() else 'astra_choice'


def _clock(ts) -> str:
    return time.strftime('%H:%M', time.localtime(ts))


def _log():
    from log import get_logger  # noqa: PLC0415
    return get_logger('BODY')


def _moves_text(p) -> str:
    return '; '.join(str(m.get('what') or '')[:120] for m in p['moves'][-6:] if m.get('what')) or 'a movement'


def fact(p) -> str:
    """'Body check-in: movement queued by the body code: walk to crystal5.' -- facts only, no want, no voice."""
    return f"Body check-in: movement queued by the body code: {_moves_text(p)}."


def yield_text(p) -> str:
    return ('the body does the most recent of these now' if len(p['moves']) > 1
            else f"the body does it now: {p['moves'][-1].get('what')}")


def options(p) -> str:
    return (f"yield ({yield_text(p)}), not_now (nothing moves; no movement check-in of "
            f"{'these kinds' if len(p['moves']) > 1 else 'this kind'} for {int(HOLD_S // 60)} min), "
            f"or no answer (lapses at {_clock(p['lapses_at'])}; nothing moves).")


def note_page_ask(ask, now=None) -> None:
    """snap.move_ask from every interoception post (None when the page has none open)."""
    global _PENDING
    if not on():
        return
    now = time.time() if now is None else now
    line = None
    with _LOCK:
        p = _PENDING
        if not isinstance(ask, dict) or not ask.get('seq'):
            if p and p['origin'] == 'page':
                _PENDING = None
                _DONE.add(p['seq'])
                if now >= p['lapses_at'] - 10:
                    line = ("[BODY_CHOICE] unanswered movement check-in: lapsed at "
                            f"{_clock(now)}; nothing moved ({_moves_text(p)})")
            if line is None:
                return
        else:
            seq = str(ask['seq'])[:60]
            moves = [{'kind': str(m.get('kind') or '')[:20], 'what': str(m.get('what') or '')[:120]}
                     for m in (ask.get('moves') or []) if isinstance(m, dict)][-6:] or [{'kind': 'move', 'what': 'a movement'}]
            if seq in _DONE:
                return
            if p and p['seq'] == seq:
                p['moves'] = moves
                p['seen'] = now
                return
            if _watch_held(moves[-1]['kind']):   # watch_music_pkg ASTRA_WATCH_FOCUS: not presented, nothing moves
                if p and p['origin'] == 'page':
                    _PENDING = None   # the page holds one check-in at a time: a new seq replaces it (as before)
                if seq in _QUIET:
                    return
                if len(_QUIET) > 200:
                    _QUIET.clear()
                _QUIET.add(seq)
                line = ("[BODY_CHOICE] not presented while watching: " + _moves_text({'moves': moves})
                        + "; it lapses and nothing moves")
            if line is not None:
                pass
            elif p and p['origin'] == 'server' and now - p['at'] < ASK_TIMEOUT_S:
                return   # one open at a time: the server's own check-in is answered or lapses first
            try:
                at = float(ask.get('at') or now)
            except (TypeError, ValueError):
                at = now
            at = at if abs(at - now) < ASK_TIMEOUT_S else now
            if line is None:
                _PENDING = {'seq': seq, 'kind': moves[-1]['kind'], 'moves': moves, 'at': at,
                            'lapses_at': at + ASK_TIMEOUT_S, 'origin': 'page', 'seen': now}
                line = "[BODY_CHOICE] offered: " + fact(_PENDING) + " Options: " + options(_PENDING)
    _log().info(line)


def note_server_ask(kind, what, run, now=None) -> str:
    """A server-side mover (orient to the speaker) asks instead of moving. Returns 'opened' | 'held' | 'busy'.
    run() is called only on yield. Never runs anything here."""
    global _PENDING
    now = time.time() if now is None else now
    kind = str(kind or 'move')
    if _watch_held(kind):   # watch_music_pkg ASTRA_WATCH_FOCUS: not presented while watching; nothing moves
        _log().info(f"[BODY_CHOICE] not presented while watching: {str(what or SERVER_KINDS.get(kind, kind))[:120]}; nothing moves")
        return 'held'
    with _LOCK:
        if now < _HELD.get(kind, 0) or now - _LAST.get(kind, -1e18) < ASK_GAP_S:
            return 'held'
        if _PENDING and now < _PENDING['lapses_at'] and (_PENDING['origin'] == 'page' and now - _PENDING['seen'] < PAGE_GONE_S
                                                         or _PENDING['origin'] == 'server'):
            return 'busy'
        _SEQ[0] += 1
        seq = f'srv-{_SEQ[0]}-{int(now)}'
        _PENDING = {'seq': seq, 'kind': kind, 'moves': [{'kind': kind, 'what': str(what or SERVER_KINDS.get(kind, kind))[:120]}],
                    'at': now, 'lapses_at': now + ASK_TIMEOUT_S, 'origin': 'server', 'seen': now}
        _RUN.clear()
        _RUN[seq] = run
        _LAST[kind] = now
        line = "[BODY_CHOICE] offered: " + fact(_PENDING) + " Options: " + options(_PENDING)
    _log().info(line)
    return 'opened'


def pending(now=None):
    """The open movement check-in, or None. A lapsed or abandoned one is closed (nothing moves)."""
    global _PENDING
    if not on():
        return None
    now = time.time() if now is None else now
    line = None
    with _LOCK:
        p = _PENDING
        if not p:
            return None
        if now >= p['lapses_at'] or (p['origin'] == 'page' and now - p['seen'] > PAGE_GONE_S):
            _PENDING = None
            _DONE.add(p['seq'])
            _RUN.pop(p['seq'], None)
            if p['origin'] == 'server':
                _HELD[p['kind']] = now + LAPSE_HOLD_S
            if now >= p['lapses_at']:
                line = f"[BODY_CHOICE] unanswered movement check-in: lapsed at {_clock(now)}; nothing moved ({_moves_text(p)})"
            p = None
        elif _watch_held((p['moves'][-1] if p['moves'] else p).get('kind')):   # watch_music_pkg ASTRA_WATCH_FOCUS: not presented while watching; it lapses
            return None
        else:
            return dict(p, moves=[dict(m) for m in p['moves']])
    if line:
        _log().info(line)
    return None


def prompt_text(now=None) -> str:
    p = pending(now)
    if not p:
        return ''
    return ('\nBody check-in (from the body code; a question, not an order): movement queued: ' + _moves_text(p)
            + '. Answer with body_choice if wanted: choice ' + f"'yield' ({yield_text(p)}) or 'not_now' "
            f"(nothing moves). Unanswered, it lapses at {_clock(p['lapses_at'])} and nothing moves.")


def dream_text(now=None) -> str:
    p = pending(now)
    if not p:
        return ''
    return (f"BODY CHECK-IN (from the body code at {_clock(p['at'])}; a question, not an order): movement queued: "
            f"{_moves_text(p)}. The body does not move for it unless the answer is yield. "
            f"Unanswered, it lapses at {_clock(p['lapses_at'])} and nothing moves.\n"
            "    To answer (EXECUTE_TOOL is legal in every mode; answering is optional):\n"
            f"    EXECUTE_TOOL: body_answer.py | yield     ({yield_text(p)})\n"
            f"    EXECUTE_TOOL: body_answer.py | not_now   (nothing moves; no movement check-in of this kind for {int(HOLD_S // 60)} min)\n\n")


def answer(choice, now=None) -> dict:
    global _PENDING, _ANSWER
    now = time.time() if now is None else now
    p = pending(now)
    if not p:
        return {'answered': False, 'text': 'There is no body check-in open.'}
    run = None
    with _LOCK:
        _PENDING = None
        _DONE.add(p['seq'])
        if p['origin'] == 'page':
            _ANSWER = {'seq': p['seq'], 'choice': choice, 'at': now, 'source': yes_source()}
        else:
            run = _RUN.pop(p['seq'], None) if choice == 'yield' else None
            _RUN.pop(p['seq'], None)
            if choice == 'not_now':
                _HELD[p['kind']] = now + HOLD_S
    done = ''
    if run is not None:
        try:
            run(yes_source())
            done = ' The move was sent to the body.'
        except Exception as e:  # noqa: BLE001
            done = f' The move could not be sent: {type(e).__name__}.'
    what = yield_text(p) if choice == 'yield' else 'nothing moves'
    _log().info(f"[BODY_CHOICE] her answer: {choice} ({what}) to the movement check-in")
    return {'answered': True, 'choice': choice, 'appetite': 'body_move', 'text': f"Answer recorded: {choice} ({what}).{done}"}


def take_answer():
    """The page's answer, delivered once (the interoception reply)."""
    global _ANSWER
    with _LOCK:
        a, _ANSWER = _ANSWER, None
    return a


def _reset_for_tests():
    global _PENDING, _ANSWER
    with _LOCK:
        _PENDING = None
        _ANSWER = None
        _RUN.clear()
        _DONE.clear()
        _LAST.clear()
        _HELD.clear()
        _QUIET.clear()
