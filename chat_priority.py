"""chat_priority.py -- a human waiting for the cognitive lock outranks autonomy.

ASTRA_CHAT_PRIORITY (default 1, Jasper 2026-10-13). /chat used to stamp
last_human_time only AFTER it held cognitive_lock, so a solo activity turn
holding the lock could not see that someone was waiting (13:06:52 chat waited
~44 s). /chat now arrives() before waiting and is admitted() once it holds the
lock; app.available() refuses new or continuing autonomy while anyone waits.
A counter, not a flag: two waiting chats must not clear each other.
"""
from __future__ import annotations

import os
import threading
import time as _time

_lock = threading.Lock()
_waiting = 0


def enabled() -> bool:
    return os.environ.get('ASTRA_CHAT_PRIORITY', '1') != '0'


def arrive() -> bool:
    """A human turn is about to wait for the lock. Returns whether it was counted."""
    global _waiting
    if not enabled():
        return False
    with _lock:
        _waiting += 1
    _lock_wait_watch()   # ASTRA_LOCK_WAIT_STACK (fix172): no-op unless on
    return True


def admitted(counted: bool) -> None:
    """The human turn now holds the lock; it no longer waits."""
    global _waiting
    if not counted:
        return
    with _lock:
        _waiting = max(0, _waiting - 1)


def waiting() -> bool:
    return enabled() and (_waiting > 0 or voice_held())


# ---- ASTRA_VOICE_FIRST (incremental voice, Wren for Jasper, 3 Dec 2026; default 1; 0 = nothing below counts) ----
# Live 3 Dec 2026 16:25-17:59: her solo activity turns (daily_agenda, 13-24k tokens in, 6-18 out, 3-12 s each,
# logged as caller=unknown) and the dream ran on the one model server between a person's lines in her voice call,
# so a line that arrived just then waited behind them. With this on, the voice bridge says "someone in my call is
# talking or waiting for my reply" (POST /api/discord/voice/hold); for that many seconds (renewed by each line,
# at most VOICE_HOLD_MAX_S) waiting() and human_active() are true, so a solo turn yields as it does for a waiting
# chat (its activity resumes later; nothing dropped) and a dream call waits or is cancelled and run again.
VOICE_HOLD_MAX_S = 60.0
_voice_until = 0.0


def voice_first_on() -> bool:
    return enabled() and os.environ.get('ASTRA_VOICE_FIRST', '1').strip().lower() not in ('0', 'off', 'no', 'false')


def voice_hold(seconds, clock=_time.monotonic) -> float:
    """The voice call has a person mid-turn or awaiting a reply for the next `seconds` (0 releases).
    Returns the seconds now held (0.0 when the switch is off)."""
    global _voice_until
    if not voice_first_on():
        return 0.0
    try:
        s = float(seconds)
    except (TypeError, ValueError):
        s = 0.0
    s = 0.0 if s != s else min(VOICE_HOLD_MAX_S, max(0.0, s))
    with _lock:
        _voice_until = clock() + s if s > 0 else 0.0
    return s


def voice_held(clock=_time.monotonic) -> bool:
    return voice_first_on() and _voice_until > clock()


# ---- ASTRA_DREAM_YIELD (batch 20261013-2115-yieldfeel) ----
# Live 2026-10-13 21:08:37 "how are you feeling this evening?" waited 0.0 s for the cognitive lock, then
# 3 min 23 s for its first model reply. The dream cycle never takes cognitive_lock (app.py dream thread:
# dreamer.run_cycle()), so waiting() was already 0 when the chat started thinking, and its architect and
# generic completions kept the one llama-server slot (--parallel 1) ahead of her reply. On: brain.think
# marks a human turn as active for its whole length; dream.run_cycle marks its thread as background; and
# llm.py makes a background completion wait before it starts while a human turn is active, or cancels it
# in flight (its own HTTP connection is closed, so the server stops generating) and runs it again once
# the human turn is over. Nothing is dropped: every wait, cancel and re-run is logged [CHAT_PRIORITY].
# 0 = none of this; dream calls run exactly as before.
import contextlib as _contextlib
import time as _time

_active = 0
_bg = threading.local()
WAIT_MAX_S = 900.0          # a background call waits at most this long, then runs anyway (logged)
POLL_S = 0.25
MAX_CANCELS = 3             # after this many cancels the call runs to the end (logged), never lost


def yield_on() -> bool:
    return enabled() and os.environ.get('ASTRA_DREAM_YIELD', '1') != '0'


def _log():
    import log_bridge  # noqa: PLC0415
    return log_bridge.logger('CHAT_PRIORITY')


@_contextlib.contextmanager
def human_turn():
    """A human turn (chat, voice, mic, Discord) is being answered, start to end."""
    global _active
    if not yield_on():
        yield
        return
    with _lock:
        _active += 1
        _note_turn_started()
    try:
        yield
    finally:
        with _lock:
            _active = max(0, _active - 1)


def human_active() -> bool:
    return yield_on() and (_waiting > 0 or _active > 0 or voice_held())


@_contextlib.contextmanager
def background(label='dream'):
    """Model calls made on this thread inside the block are background work that yields to people."""
    prev = getattr(_bg, 'label', None)
    if full_yield_on() and prev is None:
        wait_for_humans(f"{label} cycle start", max_s=yield_cap_s())   # ASTRA_CHAT_FULL_YIELD: no new task mid-reply
    _bg.label = label
    try:
        yield
    finally:
        _bg.label = prev


def full_yield_on() -> bool:
    """ASTRA_CHAT_FULL_YIELD (default 1): while a human turn is open, background work yields every time
    (no 3-cancel cap) and a new background cycle does not start; both are bounded by yield_cap_s()
    so the background can never starve. 0 = the per-turn/per-call MAX_CANCELS rules, exactly as before."""
    return yield_on() and os.environ.get('ASTRA_CHAT_FULL_YIELD', '1') != '0'


def yield_cap_s() -> float:
    """Longest a background call or cycle gives way in total before it runs anyway (ASTRA_CHAT_YIELD_CAP_S, default 900)."""
    try:
        v = float(os.environ.get('ASTRA_CHAT_YIELD_CAP_S', str(WAIT_MAX_S)))
        return v if v > 0 else WAIT_MAX_S
    except ValueError:
        return WAIT_MAX_S


def background_label():
    return getattr(_bg, 'label', None) if yield_on() else None


def wait_for_humans(what, sleep=_time.sleep, clock=_time.monotonic, max_s=None):
    """Block a background call until no human turn is active. Returns seconds waited."""
    if not human_active():
        return 0.0
    limit = WAIT_MAX_S if max_s is None else max_s
    t0 = clock()
    _log().info(f"[CHAT_PRIORITY] {what} waits: a human turn is active; it starts when that turn is answered")
    while human_active() and clock() - t0 < limit:
        sleep(POLL_S)
    waited = clock() - t0
    if human_active():
        _log().warning(f"[CHAT_PRIORITY] {what} waited {waited:.0f} s (the limit); running it now")
    else:
        _log().info(f"[CHAT_PRIORITY] {what} resumes after waiting {waited:.1f} s")
    return waited


def run_yielding(what, start, sleep=_time.sleep, clock=_time.monotonic):
    """Run a background model call so a human turn can pre-empt it.

    start() -> (result_box, done_event, cancel): begins the call on its own thread; cancel() closes its
    own connection. Returns the call's result; re-raises its exception. A cancelled call is run again
    after the human turn, up to MAX_CANCELS times, then once more without being cancelled.
    ASTRA_DREAM_CANCEL_PER_TURN (default 1): MAX_CANCELS counts per human turn, so a conversation of many
    turns is not left competing with the dream after its third turn; the call still never yields for more
    than WAIT_MAX_S in total (then it runs to the end, logged). 0 = MAX_CANCELS per call, as before."""
    cool_gate(what)   # ASTRA_COOL_CYCLES: a hot machine rests before this call starts (no-op unless dream set a gate)
    cancels = 0
    per_turn = cancel_per_turn_on()
    by_turn = {}
    first = clock()
    while True:
        wait_for_humans(what, sleep=sleep)
        box, done, cancel = start()
        while not done.wait(POLL_S):
            if not human_active():
                continue
            if full_yield_on():                       # ASTRA_CHAT_FULL_YIELD: no per-turn count, only the time cap
                if clock() - first >= yield_cap_s():
                    if not by_turn.get('capped'):
                        by_turn['capped'] = True
                        _log().warning(f"[CHAT_PRIORITY] {what} has yielded for {clock() - first:.0f} s in total "
                                       f"(the {yield_cap_s():.0f} s cap); it now runs to the end so it cannot starve")
                    continue
                cancels += 1
                _log().info(f"[CHAT_PRIORITY] {what} cancelled in flight for a human turn "
                            f"(cancel {cancels}, {clock() - first:.0f} s of {yield_cap_s():.0f} s yielded); "
                            f"it runs again once that turn is answered")
            elif per_turn:
                turn = _turn_seq
                allowed = by_turn.get(turn, 0) < MAX_CANCELS
                if allowed and clock() - first >= WAIT_MAX_S:
                    allowed = False
                    if not by_turn.get('capped'):
                        by_turn['capped'] = True
                        _log().warning(f"[CHAT_PRIORITY] {what} has yielded for {clock() - first:.0f} s in total "
                                       f"(the {WAIT_MAX_S:.0f} s cap); it now runs to the end")
                if not allowed:
                    continue
                by_turn[turn] = by_turn.get(turn, 0) + 1
                cancels += 1
                _log().info(f"[CHAT_PRIORITY] {what} cancelled in flight for a human turn "
                            f"(cancel {by_turn[turn]} of {MAX_CANCELS} for this turn, {cancels} in all); "
                            f"it runs again once that turn is answered")
            elif cancels < MAX_CANCELS:
                cancels += 1
                _log().info(f"[CHAT_PRIORITY] {what} cancelled in flight for a human turn "
                            f"(cancel {cancels} of {MAX_CANCELS}); it runs again once that turn is answered")
            else:
                continue
            cancel()
            if not done.wait(10.0):
                _log().warning(f"[CHAT_PRIORITY] {what}: the cancelled call did not stop within 10 s; "
                               f"leaving its thread to finish on its own and running the call again")
            box['cancelled'] = True
            break
        if box.get('cancelled'):
            continue
        if cancels:
            _log().info(f"[CHAT_PRIORITY] {what} completed after {cancels} cancel(s); its work is kept")
        if 'error' in box:
            raise box['error']
        return box.get('result')


# ---- ASTRA_DREAM_CANCEL_PER_TURN (batch 20261013-2230-soloyield) ----
# Live 2026-10-13 21:56:36 the dream tools call used its 3rd and last cancel on interview question 4; from
# question 5 on the dream ran beside her turns (Q5 took ~21 min). Each human turn now gets its own count.
_turn_seq = 0


def cancel_per_turn_on() -> bool:
    return os.environ.get('ASTRA_DREAM_CANCEL_PER_TURN', '1') != '0'


def _note_turn_started():
    """Called under _lock when a human turn starts: a new turn, a fresh cancel count."""
    global _turn_seq
    _turn_seq += 1


# ---- ASTRA_SOLO_YIELD (batch 20261013-2230-soloyield) ----
# Live 2026-10-13 21:31:44 "how are you feeling this evening?" waited 619.5 s for cognitive_lock behind a
# solo activity turn. app.available() (app.py ~5816) does refuse while chat_priority.waiting(), and
# memory_agent checks daily['interrupted'] (= not available()) between rounds, but each round's model call
# could not be stopped: llm.query_tools (llm.py ~1008, the llama-server path) never looks at `cancelled`
# (only the local_only on-disk path does), and query()'s one-shot call ignores it too. One solo round's
# generation (queued behind the dream on the single --parallel 1 slot) held the lock for ten minutes.
# On: a solo turn (daily_agenda.step) marks its thread with solo_turn(); its model calls run on their own
# connection and are cancelled in flight the moment a human waits for the lock (or are not started while
# one waits). The call raises SoloYielded, llm.py turns that into an empty result, memory_agent ends the
# turn as yielded, daily_agenda records end_reason opportunity_withdrawn, the lock is released and the
# activity (unchanged, its receipts checkpointed) is reviewed again SOLO_RESUME_S later, once no one is
# waiting. Solo threads never wait for humans while holding the lock (that would deadlock /chat).
# 0 = solo model calls run exactly as before.
SOLO_RESUME_S = 60.0
_solo = threading.local()


class SoloYielded(Exception):
    """A solo model call stopped because a person is waiting for the cognitive lock."""


def solo_yield_on() -> bool:
    return enabled() and os.environ.get('ASTRA_SOLO_YIELD', '1') != '0'


@_contextlib.contextmanager
def solo_turn(label='solo'):
    """Model calls on this thread inside the block belong to a solo turn that holds the cognitive lock.
    Yields a state dict; state['yielded'] is True once any of its calls gave way to a person."""
    prev = getattr(_solo, 'state', None)
    state = {'label': label, 'yielded': False, 'what': None}
    _solo.state = state
    try:
        yield state
    finally:
        _solo.state = prev


def solo_label():
    state = getattr(_solo, 'state', None)
    return state['label'] if state and solo_yield_on() else None


def solo_yielded() -> bool:
    state = getattr(_solo, 'state', None)
    return bool(state and state['yielded'] and solo_yield_on())


def _solo_mark(what):
    state = getattr(_solo, 'state', None)
    if state is not None:
        state['yielded'] = True
        state['what'] = what


def run_solo(what, start):
    """Run a solo model call so a person waiting for the lock stops it. Never waits for people itself
    (the solo turn holds the lock they are waiting for). Raises SoloYielded when it gives way."""
    if __import__('solo_heat_rest').on():   # ASTRA_SOLO_HEAT_REST: past the heat bar, the ordinary rest runs first;
        cool_gate(what)                     # then this same call starts. A person waiting ends the rest (below).
    if waiting():
        _log().info(f"[CHAT_PRIORITY] {what} not started: a person is waiting for the cognitive lock; "
                    f"the solo turn yields and its activity resumes later")
        _solo_mark(what)
        raise SoloYielded(what)
    box, done, cancel = start()
    while not done.wait(POLL_S):
        if waiting():
            _log().info(f"[CHAT_PRIORITY] {what} cancelled in flight: a person is waiting for the cognitive "
                        f"lock; the solo turn yields and its activity resumes later")
            cancel()
            if not done.wait(10.0):
                _log().warning(f"[CHAT_PRIORITY] {what}: the cancelled call did not stop within 10 s; "
                               f"leaving its thread to finish on its own")
            _solo_mark(what)
            raise SoloYielded(what)
    if 'error' in box:
        raise box['error']
    return box.get('result')


# ---- ASTRA_COOL_CYCLES (batch 20261015-cool-cycles, Wren) ----
# Live 2026-10-15: she checked the 87 C bar only at the start of each dream cycle, and one cycle (consolidate +
# 3-4 model calls, ~55 s of work) took her from under 87 to 94.8-100.8 C before the next check. With the switch on,
# dream.run_cycle registers a gate on its own thread; every background model call on that thread passes the gate
# before it starts (run_yielding above). The gate reads the temperature (rate-limited) and, past the bar, holds
# this call in her normal thermal night (same rest loop, same 80/87 numbers, same exits); the call then runs as it
# would have. Nothing is cancelled or dropped. No gate registered (switch 0, chat, solo turns) = a single getattr.
def set_cool_gate(fn):
    """Register fn(what) as this thread's pre-call heat gate; returns the previous one (restore it after)."""
    prev = getattr(_bg, 'cool_gate', None)
    _bg.cool_gate = fn
    return prev


def cool_gate(what):
    """Run this thread's heat gate before a background model call, if one is registered."""
    fn = getattr(_bg, 'cool_gate', None)
    if fn is None:
        return
    try:
        fn(what)
    except Exception as exc:  # noqa: BLE001 -- the call itself must still run; the failure is said out loud
        _log().warning(f"[COOL] heat gate before {what} failed ({type(exc).__name__}: {exc}); the call runs unchecked")


# ---- ASTRA_LOCK_WAIT_STACK (fix172, Wren for Jasper, 30 Nov 2026; "1" = on, anything else = nothing runs) ----
# Live 29 Nov 2026 19:36:34: Jasper's chat waited 550.7 s for cognitive_lock. The holder was a solo activity turn
# that spent ~13 min before its first model call (its memory_agent run began 19:45:29), so the yield, which is checked
# only at solo model calls, never fired, and nothing in the logs says what it was doing. With the switch on, when a
# person has waited ASTRA_LOCK_WAIT_STACK_S seconds (default 45) and still waits, every thread's current stack (her
# own files only, innermost 14 frames) is written to astra.log once as [LOCK_WAIT], and once more at 4x that if the
# wait goes on. Read-only: nothing is cancelled, released or changed.
_watch_lock = threading.Lock()
_watch_on = {'t': None}


def lock_wait_stack_on() -> bool:
    return os.environ.get('ASTRA_LOCK_WAIT_STACK', '0').strip() == '1'


def _lock_wait_after_s() -> float:
    try:
        v = float(os.environ.get('ASTRA_LOCK_WAIT_STACK_S', '45'))
        return v if v > 0 else 45.0
    except ValueError:
        return 45.0


def own_stacks(frames=None, limit=14, root=None):
    """{thread name: [file:line function, ...]} for every thread, her own source files only."""
    import sys as _sys  # noqa: PLC0415
    import traceback as _tb  # noqa: PLC0415
    root = root or os.path.dirname(os.path.abspath(__file__))
    names = {t.ident: t.name for t in threading.enumerate()}
    frames = _sys._current_frames() if frames is None else frames
    out = {}
    for ident, frame in frames.items():
        rows = []
        for fs in _tb.extract_stack(frame):
            fn = os.path.abspath(fs.filename)
            if not fn.startswith(root) or os.sep + 'site-packages' + os.sep in fn or os.sep + '.venv' + os.sep in fn:
                continue
            rows.append(f"{os.path.basename(fn)}:{fs.lineno} {fs.name}")
        if rows:
            out[names.get(ident, str(ident))] = rows[-limit:]
    return out


def _lock_wait_dump(waited):
    try:
        stacks = own_stacks()
        me = threading.current_thread().name
        lines = [f"[LOCK_WAIT] a person has waited {waited:.0f} s for the cognitive lock; "
                 f"{len(stacks)} thread(s) in her own code (innermost last):"]
        for name, rows in stacks.items():
            if name == me:
                continue
            lines.append(f"  [{name}] " + " > ".join(rows))
        log = _log()
        for ln in lines:
            log.warning(ln[:1500])
    except Exception as exc:  # noqa: BLE001 -- a diagnostic must never break a chat
        try:
            _log().warning(f"[LOCK_WAIT] stack dump failed: {type(exc).__name__}: {exc}")
        except Exception:  # noqa: BLE001
            pass


def _lock_wait_watch():
    if not lock_wait_stack_on():
        return
    with _watch_lock:
        t = _watch_on['t']
        if t is not None and t.is_alive():
            return

        def run():
            first = _lock_wait_after_s()
            t0 = _time.monotonic()
            for at in (first, first * 4):
                while _time.monotonic() - t0 < at:
                    if _waiting <= 0:
                        return
                    _time.sleep(0.5)
                if _waiting <= 0:
                    return
                _lock_wait_dump(_time.monotonic() - t0)
        t = threading.Thread(target=run, name='astra-lock-wait-watch', daemon=True)
        _watch_on['t'] = t
        t.start()
