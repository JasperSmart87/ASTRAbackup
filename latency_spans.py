"""latency_spans.py -- latency_pkg (Wren for Jasper, 4 Nov 2026). ASTRA_TIMING_SPANS (User env var, on only when "1").

Named spans in response_timing.jsonl for the parts of a turn that had no timing: memory_agent._run before its first
model call, each round's pre-model build and model call, the hand-off, brain's delegated rebuild before and after
get_context_box, and the Discord cognitive-lock wait. Each row is one stage name, its elapsed ms and the ms since the
turn's first mark (turn_ms); never any prompt or reply text. Off: marks() returns a no-op and nothing is written.
Measuring never changes, delays or blocks anything she does; a failed write is ignored (response_timing.record).
"""
import contextvars
import os
import time

_CURRENT = contextvars.ContextVar('astra_latency_marks', default=None)


def on():
    return os.environ.get('ASTRA_TIMING_SPANS', '0').strip() == '1'


def on2():
    """latency2b_pkg: the latency2 rows (reply steps, present builds, after-rounds, continuation, heat rests) need
    ASTRA_TIMING_SPANS_2 as well as ASTRA_TIMING_SPANS (each on only when "1"). Off: those rows are not written."""
    return on() and os.environ.get('ASTRA_TIMING_SPANS_2', '0').strip() == '1'


class _Null:
    def mark(self, name, **fields):
        return None

    def restart(self):
        return None


NULL = _Null()


class _Marks:
    def __init__(self):
        self.t0 = self.last = time.perf_counter()
        self.rest = 0.0   # latency2_pkg: heat-rest seconds inside the open span (rest())

    def restart(self):
        self.last = time.perf_counter()

    def mark(self, name, **fields):
        now = time.perf_counter()
        if self.rest:   # latency2_pkg: a heat rest inside this span is its own number, not model/work time
            fields = dict(fields, rest_ms=round(self.rest * 1000, 2),
                          active_ms=round(max(0.0, now - self.last - self.rest) * 1000, 2))
            self.rest = 0.0
        try:
            import response_timing
            response_timing.record(name, now - self.last,
                                   turn_ms=round((now - self.t0) * 1000, 2), **fields)
        except Exception:  # noqa: BLE001
            pass
        self.last = time.perf_counter()


def marks():
    """A span marker: each mark(stage) records the time since the previous mark. Off: a no-op."""
    return _Marks() if on() else NULL


def join():
    """This context's marker: the one an outer caller began (brain.think), else a new one. Returns (marker, token);
    pass the token to end() when the new one is done. Off: (no-op, None)."""
    m = _CURRENT.get()
    if m is not None and on():
        return m, None
    m = marks()
    return m, (_CURRENT.set(m) if m is not NULL else None)


def end(token):
    if token is not None:
        _CURRENT.reset(token)


def current():
    """The marker begun in this context, or a fresh one (or the no-op when off)."""
    m = _CURRENT.get()
    if m is not None and on():
        return m
    return marks()


def current2():
    """latency2b_pkg: current() when ASTRA_TIMING_SPANS_2 is on too, else the no-op."""
    return current() if on2() else NULL


def mark2(m, name, **fields):
    """latency2b_pkg: m.mark(...) only when ASTRA_TIMING_SPANS_2 is on too."""
    if on2():
        m.mark(name, **fields)


def record2(stage, elapsed_s, **fields):
    """latency2b_pkg: record(...) only when ASTRA_TIMING_SPANS_2 is on too."""
    if on2():
        record(stage, elapsed_s, **fields)


def rest(seconds, kind):
    """latency2_pkg: a heat rest of `seconds` just ended on this thread (kind: 'solo_heat_rest' or 'rest_hold').
    Writes its own 'rest.heat_wait' row and tells the open span, whose row then carries rest_ms and active_ms.
    Never raises; off: nothing."""
    try:
        if not on2() or not seconds or seconds <= 0:   # latency2b_pkg: ASTRA_TIMING_SPANS_2
            return
        record('rest.heat_wait', seconds, kind=str(kind))
        m = _CURRENT.get()
        if m is not None and m is not NULL:
            m.rest += float(seconds)
    except Exception:  # noqa: BLE001
        pass


def record(stage, elapsed_s, **fields):
    if on():
        try:
            import response_timing
            response_timing.record(stage, elapsed_s, **fields)
        except Exception:  # noqa: BLE001
            pass
