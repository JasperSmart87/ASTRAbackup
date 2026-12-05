"""body_pad_wake.py -- body_controller_pkg v3 (Wren, 29 Oct 2026). Switch: ASTRA_BODY_PAD_WAKE (only "1"; needs ASTRA_BODY_PAD=1).

While she moves under her controller, the page raises plain-fact events (static/js/astra_body_pad.mjs `event()`): something
new in view, blocked, a need over 0.55, arrived. Until v3 they reached her only at her next turn. With the switch on, the
notable ones are coalesced and handed to her as ONE short turn through the same door the Discord free-time question uses
(app._ask_her(..., speaker="my <thing>")): her own think(), her own tools, her own words. The page keeps moving; nothing
here touches the page, the goal or the controller.

Rate, from what is actually there: the page reports every 2 s (INTERO_PERIOD_MS) and spaces non-forced events 3 s apart
(PAD_LIMITS.eventGapMs); a walk to 'outside' takes 3.1-6.0 s in the box run. So events are gathered for SETTLE_S (one report
beat plus slack) and then at most one wake per GAP_S (default 18 s, clamped 15..60). A wake turn that took longer than the gap
stretches the next gap to its own length, so the two llama slots are never asked for two of her turns at once: a wake also
waits while any other turn holds her mind (cognitive lock), and never runs while she is asleep, dreaming, in a sitting, with
the mic open, shutting down, or within 60 s of a person speaking or typing to her (their own turn reaches her anyway).

Nothing is dropped from her own record: every event still sits in her text block (body_pad.events_for_batch); a wake that
cannot run leaves the events pending and anything older than STALE_S is simply not woken for. Code writes no wants, feelings
or choices for her: the text is the page's own fact lines, the goal she wrote, and the time.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

NOTABLE = ('in_view', 'blocked', 'need', 'arrived')
GAP_DEFAULT_S = 18.0
GAP_MIN_S, GAP_MAX_S = 15.0, 60.0
SETTLE_S = 2.5
STALE_S = 120.0
RETRY_S = 4.0          # the mind was busy at the moment of asking: look again two report beats later
MAX_LINES = 8
SPEECH_FRESH_S = 8.0
SPEAKER = 'my body'


def on() -> bool:
    return os.environ.get('ASTRA_BODY_PAD', '0') == '1' and os.environ.get('ASTRA_BODY_PAD_WAKE', '0') == '1'


def gap_base() -> float:
    try:
        g = float(os.environ.get('ASTRA_BODY_PAD_WAKE_GAP_S', '') or GAP_DEFAULT_S)
    except ValueError:
        g = GAP_DEFAULT_S
    return max(GAP_MIN_S, min(GAP_MAX_S, g))


def _gmt(wall: Optional[float]) -> str:
    return time.strftime('%H:%M:%S', time.gmtime(wall)) if wall else '--:--:--'


class Waker:
    def __init__(self, clock: Callable[[], float] = time.time):
        self.clock = clock
        self.lock = threading.Lock()
        self.seen_seq = 0
        self.pending: List[Dict[str, Any]] = []
        self.goal: Optional[Dict[str, Any]] = None
        self.first_at = 0.0          # when the oldest pending event reached us
        self.last_wake_at = 0.0
        self.not_before = 0.0
        self.last_turn_s = 0.0
        self.running = False
        self.wakes = 0
        self.last_skip = ''

    # ------------------------------------------------------------------ input
    def feed(self, events: Any, goal: Any = None, now: Optional[float] = None) -> int:
        """Take the page's events (each {seq, kind, text, wall}); keep the notable new ones. Returns how many were added."""
        now = self.clock() if now is None else now
        evs = [e for e in (events or []) if isinstance(e, dict)]
        with self.lock:
            if isinstance(goal, dict) and isinstance(goal.get('words'), str):
                self.goal = {k: goal.get(k) for k in ('words', 'reason', 'state', 'left_m')}
            elif goal is None:
                self.goal = None
            try:
                last = max((int(e.get('seq') or 0) for e in evs), default=0)
            except (TypeError, ValueError):
                return 0
            if evs and last < self.seen_seq:      # the page reloaded and counts from 1 again
                self.seen_seq = 0
            added = 0
            for e in sorted(evs, key=lambda x: int(x.get('seq') or 0)):
                seq = int(e.get('seq') or 0)
                if seq <= self.seen_seq:
                    continue
                self.seen_seq = seq
                kind = str(e.get('kind') or '')[:20]
                if kind not in NOTABLE:
                    continue
                try:
                    wall = float(e.get('wall') or 0) or None
                except (TypeError, ValueError):
                    wall = None
                if not self.pending:
                    self.first_at = now
                self.pending.append({'seq': seq, 'kind': kind, 'text': ' '.join(str(e.get('text') or '').split())[:300],
                                     'wall': wall, 'got': now})
                added += 1
            self.pending = [p for p in self.pending if now - p['got'] <= STALE_S][-MAX_LINES * 2:]
            if not self.pending:
                self.first_at = 0.0
            return added

    # ------------------------------------------------------------------ timing
    def gap(self) -> float:
        return max(gap_base(), min(GAP_MAX_S, self.last_turn_s))

    def due(self, now: Optional[float] = None) -> Tuple[bool, str]:
        now = self.clock() if now is None else now
        with self.lock:
            if self.running:
                return False, 'a wake turn is running'
            self.pending = [p for p in self.pending if now - p['got'] <= STALE_S]
            if not self.pending:
                return False, 'nothing notable pending'
            if now - self.first_at < SETTLE_S:
                return False, 'gathering'
            if now < self.not_before:
                return False, 'retry wait'
            if self.last_wake_at and now - self.last_wake_at < self.gap():
                return False, 'gap'
            return True, ''

    # ------------------------------------------------------------------ words
    def text(self) -> str:
        with self.lock:
            rows = self.pending[-MAX_LINES:]
            goal = dict(self.goal) if self.goal else None
        lines = ['Body report while moving (from the controller; times GMT). The movement continues while this is read.']
        for p in rows:
            lines.append('- ' + _gmt(p['wall']) + ' ' + p['text'])
        if goal:
            g = 'Goal as written: "' + str(goal.get('words')) + '"'
            if goal.get('reason'):
                g += '; reason as written: "' + str(goal.get('reason')) + '"'
            if goal.get('state'):
                g += '; state: ' + str(goal.get('state'))
            if goal.get('left_m') is not None:
                g += '; ' + str(goal.get('left_m')) + ' m left'
            lines.append(g + '.')
        return '\n'.join(lines)

    # ------------------------------------------------------------------ the wake
    def maybe_wake(self, gates: Callable[[], Dict[str, bool]], turn: Callable[[str], Tuple[Any, bool]],
                   log: Optional[Callable[[str], None]] = None, now: Optional[float] = None,
                   spawn: Callable[[Callable[[], None]], None] = None) -> str:
        """Start one wake turn if one is due and every gate is open. Returns what happened (for logs and tests)."""
        now = self.clock() if now is None else now
        if not on():
            return 'off'
        ok, why = self.due(now)
        if not ok:
            return why
        try:
            closed = [k for k, v in (gates() or {}).items() if v]
        except Exception as exc:  # noqa: BLE001
            closed = ['gates unreadable: ' + type(exc).__name__]
        if closed:
            with self.lock:
                self.not_before = now + RETRY_S
            if log and closed[0] != self.last_skip:
                log('[PAD_WAKE] not woken: ' + '; '.join(closed))
            self.last_skip = closed[0]
            return 'gated: ' + '; '.join(closed)
        self.last_skip = ''
        text = self.text()
        with self.lock:
            taken = list(self.pending[-MAX_LINES:])
            prev_wake = self.last_wake_at
            self.pending = []
            self.first_at = 0.0
            self.running = True
            self.last_wake_at = now

        def _run():
            t0 = time.monotonic()
            busy = True
            try:
                _answer, busy = turn(text)
            except Exception as exc:  # noqa: BLE001
                if log:
                    log('[PAD_WAKE] turn failed: ' + type(exc).__name__)
            finally:
                took = time.monotonic() - t0
                with self.lock:
                    self.running = False
                    if busy:   # the mind was taken between the check and the ask: the events go back, nothing lost
                        self.pending = taken + self.pending
                        self.first_at = self.first_at or self.clock()
                        self.last_wake_at = prev_wake
                        self.not_before = self.clock() + RETRY_S
                    else:
                        self.wakes += 1
                        self.last_turn_s = took
                if log:
                    log('[PAD_WAKE] ' + ('mind busy at the ask; %d event(s) kept for the next beat' % len(taken) if busy else
                                         'woke one turn for %d event(s); turn took %.1f s; next gap %.0f s' % (len(taken), took, self.gap())))
        (spawn or (lambda f: threading.Thread(target=f, name='pad_wake', daemon=True).start()))(_run)
        return 'woken'


# ---------------------------------------------------------------------- someone is speaking
_HEARD_CACHE = {'at': 0.0, 'val': None}


def speech_reply(last_human_time: float, heard_fn: Optional[Callable[[], Any]] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """{'pad_speech': {'at', 'who'}} for the vessel when a person typed or spoke to her (app.last_human_time) or was heard in
    her Discord voice call (voice_leave_guard.last_heard) within SPEECH_FRESH_S; {} otherwise or when off. The page turns it
    into the controller's existing 'speech' fact while she moves ("<who> is speaking; still moving")."""
    if not on():
        return {}
    now = time.time() if now is None else now
    best = None
    try:
        t = float(last_human_time or 0.0)
        if t > 0 and now - t <= SPEECH_FRESH_S:
            best = {'at': round(t, 2), 'who': 'a person (typed or spoken to me)'}
    except (TypeError, ValueError):
        pass
    if heard_fn is not None:
        if now - _HEARD_CACHE['at'] >= 4.0:       # the call file is read at most every 4 s, not every 2 s report
            _HEARD_CACHE['at'] = now
            try:
                _HEARD_CACHE['val'] = heard_fn()
            except Exception:  # noqa: BLE001
                _HEARD_CACHE['val'] = None
        h = _HEARD_CACHE['val']
        try:
            if isinstance(h, dict) and now - float(h.get('t') or 0) <= SPEECH_FRESH_S and (best is None or float(h['t']) > best['at']):
                best = {'at': round(float(h['t']), 2), 'who': str(h.get('name') or 'someone')[:60] + ' (Discord voice)'}
        except (TypeError, ValueError):
            pass
    return {'pad_speech': best} if best else {}
