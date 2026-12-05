"""Drive a Segmenter (or anything with feed/speaking/poll/flush) from a rendered call, on a fake clock.

WHY a fake clock: a real 100-minute call must not take 100 minutes to test, and "the
hangover ran out" must be a statement about audio time, not about how busy the test
machine was. Time only moves when an event says so, plus a poll tick every
`poll_period_s` of event time while nothing is arriving (what the segmenter's timer
thread does in production), so a segment still closes in a long silence.
"""
from __future__ import annotations

import threading
from typing import Iterable, Iterator, List, Optional, Tuple

from .render import RenderedCall


class FakeClock:
    """Monotonic fake time. set() never goes backwards (capture-time frames can be a little
    out of order; the clock is the receiver's wall time and does not)."""

    def __init__(self, t: float = 0.0):
        self.t = float(t)

    def __call__(self) -> float:
        return self.t

    def set(self, t: float) -> None:
        if t > self.t:
            self.t = float(t)

    def advance(self, dt: float) -> None:
        self.t += float(dt)


class Collector:
    """An on_segment callback that keeps what it is given (thread-safe)."""

    def __init__(self):
        self.segments: List = []
        self._lock = threading.Lock()

    def __call__(self, seg) -> None:
        with self._lock:
            self.segments.append(seg)

    def __len__(self) -> int:
        return len(self.segments)


Event = Tuple  # ('frame', uid, pcm, t) | ('speaking', uid, on, t)


def events(call: RenderedCall, *, hints: bool = False, **policy) -> Iterator[Event]:
    """Frames (after the modelled receive path) merged in time order with the speaking events."""
    frames = ((f.t, 0, ("frame", f.user_id, f.pcm, f.t)) for f in call.frames_ex(**policy))
    if not hints:
        for _, _, ev in frames:
            yield ev
        return
    spk = [(t, 1, ("speaking", uid, on, t)) for (t, uid, on) in call.speaking
           if uid not in (call.bot_ids if policy.get("drop_bots", True) else ())]
    merged = sorted(list(frames) + spk, key=lambda x: (x[0], x[1]))
    for _, _, ev in merged:
        yield ev


def segment_call(call: RenderedCall, *, hints: bool = False, seg_kw: Optional[dict] = None, **policy):
    """One-liner for tests of anything downstream of the segmenter: the call through the modelled
    receive path (policy: time_mode, plaintext, bad, unmapped, ...) into a fresh Segmenter on a fake
    clock. Returns (segments, segmenter)."""
    from ..segment import Segmenter
    col, clk = Collector(), FakeClock()
    seg = Segmenter(col, clk, **(seg_kw or {}))
    drive(seg, events(call, hints=hints, **policy), clk)
    return col.segments, seg


def drive(segmenter, evs: Iterable[Event], clock: FakeClock, *, poll_period_s: float = 0.05,
          finish_s: float = 3.0, flush: bool = True) -> None:
    """Feed every event, ticking poll() through the quiet stretches, then let the hangover run out."""
    last_poll: Optional[float] = None
    for ev in evs:
        t = ev[-1]
        if poll_period_s:
            if last_poll is None:
                last_poll = t
            while last_poll + poll_period_s <= t:
                last_poll += poll_period_s
                clock.set(last_poll)
                segmenter.poll()
        clock.set(t)
        if ev[0] == "frame":
            segmenter.feed(ev[1], ev[2], ev[3])
        else:
            segmenter.speaking(ev[1], ev[2])
    clock.advance(finish_s)
    segmenter.poll()
    if flush:
        segmenter.flush()
