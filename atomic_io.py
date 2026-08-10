#!/usr/bin/env python3
"""atomic_io.py -- one durable os.replace for every piece of state she keeps.

Windows refuses os.replace with WinError 5/32 while ANY other handle is
open on the destination -- including the brief read the dashboard takes
when it polls. Flask serves on threads while the dream cycle writes, so
the collision is constant and silent: the write raises, the caller logs
(or worse, does not), and something she just decided is simply gone.

Measured live: interoception 2026-08-06 (nearly every write failing),
body_questions 2026-08-10 15:30 (an answered question never closed),
body_trust 2026-08-10 17:41 (three failures in one cycle). Rather than
patch each module the next time it appears in a log, the retry lives here
and every writer calls it.

The lock removes collisions between her own threads. The retry covers
handles held briefly by something else (the dashboard, antivirus, the
indexer), which a lock cannot reach.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

_IO_LOCK = threading.RLock()


def _cfg(section: str, key: str, default):
    try:
        from config import CONFIG  # noqa: PLC0415
        return getattr(getattr(CONFIG, section, None), key, default)
    except Exception:  # noqa: BLE001
        return default


def replace_with_retry(tmp, path) -> None:
    """os.replace, retried under a lock while Windows holds the target.

    Raises the last PermissionError if every attempt is refused -- callers
    keep their existing error handling; this only removes the failures
    that were never real in the first place.
    """
    tries = max(1, int(_cfg("project", "body_write_retries", 6)))
    backoff = float(_cfg("project", "body_write_backoff_s", 0.02))
    last = None
    with _IO_LOCK:
        for attempt in range(tries):
            try:
                os.replace(tmp, path)
                return
            except PermissionError as _e:      # WinError 5 / 32
                last = _e
                time.sleep(backoff * (attempt + 1))
    if last is not None:
        raise last


def read_text_with_retry(path, encoding: str = "utf-8") -> str:
    """Read a state file, retrying while Windows has it briefly locked.

    The mirror of replace_with_retry, and it matters for the same reason:
    a reader that loses the race does not crash, it returns a DEFAULT --
    live 2026-08-10 23:06, "[body_trust] unreadable ... Permission denied"
    meant her trust in people read as empty while the file on disk was
    perfectly good. A silent wrong answer is worse than a loud failure.

    Raises the last error if every attempt is refused; callers keep their
    existing handling for a genuinely missing or corrupt file.
    """
    tries = max(1, int(_cfg("project", "body_write_retries", 6)))
    backoff = float(_cfg("project", "body_write_backoff_s", 0.02))
    last = None
    for attempt in range(tries):
        try:
            return Path(path).read_text(encoding=encoding)
        except PermissionError as _e:      # WinError 5 / 32
            last = _e
            time.sleep(backoff * (attempt + 1))
    raise last if last is not None else OSError(f"unreadable: {path}")


__all__ = ["replace_with_retry", "read_text_with_retry"]
