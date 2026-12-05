"""Voice reply latency helpers. Behind ASTRA_VOICE_LATENCY_FIX (default off).

Today's call (c-2026-11-23-1400) had median end-to-start latency 36.0 s,
max 87.7 s, 11 replies generated then dropped stale, 2 queue-full drops,
2 unanswered-busy. Per-stage (bridge logs): ASR median 1.5 s, queue-wait
median 0.3 s (max 32.1 s behind an in-flight think), thinking median 28.7 s
(min 15.5, max 52.9), TTS ready median 0.5 s. The time is in serial
brain.think, and in dropping a finished reply when a follow-up arrived
mid-think (gaps 1-45 s) instead of superseding the in-flight turn.

ASTRA_VOICE_COALESCE_TURNS already folds same-speaker turns that are
waiting on the queue. It cannot fold a line that arrives after
request_turn has started. ASTRA_VOICE_DROP_STALE then throws the reply
away after the 20-50 s think. ASTRA_VOICE_STALE_CARRY keeps the words
for the next turn, so the content is not lost, but the wasted think and
the stacked wait remain.

This switch adds:
  1. A short hang (ASTRA_VOICE_HANG_S, default 1.2 s) before request_turn
     so a same-speaker follow-up one second later is folded (seq 21+22,
     the 87.7 s case, were 1.0 s apart).
  2. A cancel token on the in-flight /api/discord/voice/turn, checked
     during the cognitive-lock wait and via brain.think(cancelled=...),
     which the LLM already honours (brain.py / conversation_reply.py /
     local_architect.py). A later same-speaker utterance POSTs
     /api/discord/voice/cancel. The turn returns status=superseded
     instead of being generated and then dropped. The bridge retries
     once with the folded text.

Prior art in her own tree: the cancelled= callback on think; COALESCE_TURNS;
DROP_STALE; STALE_CARRY. Outside: voice endpointing hangover; barge-in abort.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Mapping, Optional

from env_switch import switch_on

SWITCH = "ASTRA_VOICE_LATENCY_FIX"
HANG_SWITCH = "ASTRA_VOICE_HANG_S"
DEFAULT_HANG_S = 1.2
MAX_HANG_S = 3.0
TOKEN_RE_MAX = 128


def latency_fix_on(environ: Optional[Mapping[str, str]] = None) -> bool:
    return switch_on(SWITCH, environ=environ)


def hang_s(environ: Optional[Mapping[str, str]] = None, default: float = DEFAULT_HANG_S) -> float:
    """How long to wait for a same-speaker follow-up before starting a think. 0 disables hang."""
    env = environ
    if env is None:
        import os
        env = os.environ
    raw = env.get(HANG_SWITCH, "")
    try:
        value = float(raw) if str(raw).strip() else float(default)
    except (TypeError, ValueError):
        value = float(default)
    if value != value:  # NaN
        value = float(default)
    return max(0.0, min(MAX_HANG_S, value))


def merge_texts(parts) -> str:
    """Join utterance texts, skipping blanks, capped like a voice turn."""
    chunks = [" ".join(str(p or "").split()) for p in parts]
    text = " ".join(c for c in chunks if c)
    return text[-4000:]


def same_speaker(a, b) -> bool:
    return a is not None and b is not None and str(a) == str(b)


class CancelRegistry:
    """In-process cancel tokens for one in-flight voice turn. Thread-safe."""

    def __init__(self, max_kept: int = 64):
        self._lock = threading.Lock()
        self._cancelled = set()
        self._order = []
        self._max = max_kept

    def cancel(self, token: str) -> bool:
        if not token:
            return False
        with self._lock:
            if token not in self._cancelled:
                self._cancelled.add(token)
                self._order.append(token)
                while len(self._order) > self._max:
                    old = self._order.pop(0)
                    self._cancelled.discard(old)
            return True

    def is_cancelled(self, token: Optional[str]) -> bool:
        if not token:
            return False
        with self._lock:
            return token in self._cancelled

    def finish(self, token: Optional[str]) -> None:
        if not token:
            return
        with self._lock:
            if token in self._cancelled:
                self._cancelled.discard(token)
                try:
                    self._order.remove(token)
                except ValueError:
                    pass


# Shared by the Flask voice blueprint in the main app process.
APP_CANCELS = CancelRegistry()


def poll_lock(lock, wait_s: float, is_cancelled: Callable[[], bool], slice_s: float = 0.2):
    """Acquire lock, checking is_cancelled every slice_s.

    Returns 'ok' (caller holds the lock), 'busy' (timeout, lock not held),
    or 'superseded' (cancelled; if the lock was acquired it is released).
    """
    deadline = time.monotonic() + max(0.0, float(wait_s))
    while True:
        if is_cancelled():
            return "superseded"
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return "busy"
        got = lock.acquire(timeout=min(slice_s, remaining))
        if got:
            if is_cancelled():
                lock.release()
                return "superseded"
            return "ok"


def valid_cancel_token(value) -> Optional[str]:
    if not isinstance(value, str) or not value or len(value) > TOKEN_RE_MAX:
        return None
    for ch in value:
        if not (ch.isalnum() or ch in ":_-"):
            return None
    return value
