"""Correlated monotonic timings. Never store prompt or reply text."""
import contextvars
import functools
import json
import os
from pathlib import Path
import threading
import time
import uuid
from contextlib import contextmanager

PATH = Path(os.environ.get('ASTRA_TIMING_PATH', Path(__file__).with_name('response_timing.jsonl')))
_trace = contextvars.ContextVar('astra_timing', default=None)
_lock = threading.Lock()


def record(stage, elapsed_s=0, **fields):
    context = _trace.get()
    row = dict(at=time.time(), trace=context[0] if context else None, stage=stage,
               elapsed_ms=round(elapsed_s * 1000, 2), **fields)
    if context:
        row['since_start_ms'] = round((time.perf_counter() - context[1]) * 1000, 2)
    try:
        with _lock:
            PATH.parent.mkdir(parents=True, exist_ok=True)
            with PATH.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(row) + '\n')
    except OSError:
        pass  # Measurement must not break conversation.


@contextmanager
def span(stage):
    started = time.perf_counter()
    outcome = 'ok'
    try:
        yield
    except BaseException:
        outcome = 'error'
        raise
    finally:
        record(stage, time.perf_counter() - started, outcome=outcome)


def measured(stage, root=False):
    def decorate(fn):
        @functools.wraps(fn)
        def wrapped(*args, **kwargs):
            token = _trace.set((uuid.uuid4().hex, time.perf_counter())) if root else None
            try:
                with span(stage):
                    return fn(*args, **kwargs)
            finally:
                if token is not None:
                    _trace.reset(token)
        return wrapped
    return decorate


class FirstToken:
    """A passive generation observer. It never stops generation."""
    def __init__(self, started):
        self.started = started
        self.seen = False

    def __call__(self, input_ids, scores=None, **kwargs):
        if not self.seen:
            self.seen = True
            record('model.first_token', time.perf_counter() - self.started)
        return False
