"""Strict retained JSON state, with process-local transaction locks.

A missing book can start empty. An existing unreadable book cannot. These
locks coordinate instances in this process; they are not cross-process locks.
"""
from __future__ import annotations

import copy
import json
import math
import os
import tempfile
import threading
from atomic_io import replace_with_retry


class StateReadError(ValueError):
    """Existing retained state could not be read and validated."""


_LOCKS = {}
_LOCKS_LOCK = threading.Lock()


def path_lock(path):
    key = os.path.normcase(os.path.abspath(os.fspath(path)))
    with _LOCKS_LOCK:
        return _LOCKS.setdefault(key, threading.RLock())


def finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) else None


def json_finite(value):
    """Reject non-JSON structures and nonfinite numbers, including nested ones."""
    if value is None or isinstance(value, (str, bool)):
        return
    if isinstance(value, (int, float)):
        if finite(value) is None:
            raise ValueError("nonfinite retained measurement")
        return
    if isinstance(value, list):
        for item in value:
            json_finite(item)
        return
    if isinstance(value, dict) and all(isinstance(k, str) for k in value):
        for item in value.values():
            json_finite(item)
        return
    raise ValueError("invalid JSON state shape")


def read_json(path, default, validate):
    with path_lock(path):
        try:
            with open(path, encoding="utf-8-sig") as fh:
                value = json.load(fh)
        except FileNotFoundError:
            # A dangling symlink is an existing unreadable book too.
            if os.path.lexists(path):
                raise StateReadError(f"unreadable retained state: {path}")
            return copy.deepcopy(default)
        except (OSError, ValueError) as exc:
            raise StateReadError(f"unreadable retained state: {path}: {exc}") from exc
        try:
            json_finite(value)
            validate(value)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise StateReadError(f"invalid retained state: {path}: {exc}") from exc
        return value


def write_json(path, value, validate):
    """Validate before creating a temporary file; report all write failures."""
    json_finite(value)
    validate(value)
    directory = os.path.dirname(os.path.abspath(path))
    with path_lock(path):
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".retained-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(value, fh, ensure_ascii=False, indent=1, allow_nan=False)
                fh.flush()
                os.fsync(fh.fileno())
            replace_with_retry(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
