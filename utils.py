"""
utils.py — Shared utilities for ASTRA modules.

Restored 2026-08-31. The previous version was written by an AI session, never
adopted anywhere (its only importer, dream.py:93, imported `safe_call` and never
called it), and several symbols could not work as written:

  * secure_path() rejected any filename containing ".." and any path starting
    with "/", but on Windows let `C:\\Windows\\...` and `\\\\server\\share` straight
    through when base_dir was omitted, and never resolved junctions/symlinks,
    so a link inside the sandbox escaped it.
  * Memory / ToolResult / StateSnapshot were bare annotated classes — no
    @dataclass, no __init__ — so constructing one and reading a field raised
    AttributeError, and Memory's fields did not match what vessel.py stores.
  * truncate_string() returned a string LONGER than max_length whenever
    max_length <= len(suffix), because the slice index went negative.

Everything here is now exercised by Test/test_core_modules.py.
"""

from __future__ import annotations

import functools
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple, Type, TypeVar, Union

T = TypeVar("T")
PathLike = Union[str, Path]

_SEP_RE = re.compile(r"[\\/]+")


# ==================================================================================
# Path Utilities
# ==================================================================================

class PathEscape(ValueError):
    """A path tried to leave the directory it was confined to.

    A distinct type so callers can catch containment failures without also
    swallowing ordinary ValueErrors from the same block.
    """


def secure_path(
    user_path: str,
    base_dir: Optional[PathLike] = None,
    *,
    allow_absolute: bool = False,
    must_exist: bool = False,
) -> str:
    """Normalise and validate a path that came from a model or a user.

    Confines `user_path` to `base_dir` when given. Containment is checked on the
    REAL path (symlinks and Windows directory junctions resolved), because a
    junction inside the sandbox pointing outside it is exactly how a textual
    ".." check gets bypassed.

    Raises PathEscape if the path is absolute (unless allow_absolute), contains a
    ".." component, or resolves outside base_dir. Raises FileNotFoundError when
    must_exist and it does not.

    >>> secure_path("subdir/file.txt", "/workspace")      # doctest: +SKIP
    '/workspace/subdir/file.txt'
    >>> secure_path("../../etc/passwd", "/workspace")     # doctest: +SKIP
    PathEscape: '..' component is not allowed: '../../etc/passwd'
    """
    if user_path is None or str(user_path).strip() == "":
        raise PathEscape("empty path")
    raw = str(user_path)

    # A '..' PART is traversal; a filename that merely contains dots (`a..b.txt`)
    # is legitimate and must not be rejected.
    if any(part == ".." for part in _SEP_RE.split(raw)):
        raise PathEscape("'..' component is not allowed: {!r}".format(raw))

    # Every absolute form, not just POSIX. On Windows that means a drive
    # (C:\...), a drive-relative root (\foo), and UNC (\\server\share).
    is_abs = (
        os.path.isabs(raw)
        or bool(os.path.splitdrive(raw)[0])
        or raw.startswith(("/", "\\"))
    )
    if is_abs and not allow_absolute:
        raise PathEscape("absolute paths are not allowed: {!r}".format(raw))

    full = os.path.join(str(base_dir), raw) if base_dir else raw
    full = os.path.normpath(os.path.abspath(full))

    if base_dir:
        # realpath resolves junctions/symlinks; normcase makes the comparison
        # case-insensitive on Windows, where FOO\ and foo\ are the same dir.
        base_real = os.path.normcase(os.path.realpath(str(base_dir)))
        full_real = os.path.normcase(os.path.realpath(full))
        if full_real != base_real and not full_real.startswith(base_real + os.sep):
            raise PathEscape("path escapes {!r}: {!r}".format(str(base_dir), raw))

    if must_exist and not os.path.exists(full):
        raise FileNotFoundError(full)
    return full


def ensure_dir_exists(path: PathLike) -> Path:
    """Ensure a directory exists, creating parents as needed. Returns it."""
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def ensure_parent_dir(path: PathLike) -> Path:
    """Ensure the PARENT of a file path exists; returns the file path.

    The shape actually wanted before a write. `Path.parent` of a bare filename is
    `Path('.')`, which mkdir handles, so the `or "."` dance several call sites
    hand-roll around os.path.dirname is unnecessary here.
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def get_file_size_mb(path: PathLike) -> float:
    """File size in megabytes (0.0 if it does not exist)."""
    p = Path(path)
    if not p.exists():
        return 0.0
    return p.stat().st_size / (1024 * 1024)


# ==================================================================================
# Error Handling & Logging
# ==================================================================================

def safe_call(
    logger: Any,
    default_return: Any = None,
    catch_exceptions: Tuple[Type[BaseException], ...] = (Exception,),
    log_level: int = logging.ERROR,
    tag: str = "",
) -> Callable:
    """Decorator: run a function, and on failure log it and return a default.

    For the non-critical work this codebase deliberately never lets raise. The
    `tag` prefix matches the house style of the hand-rolled equivalents it
    replaces, e.g. `@safe_call(log, default_return="", tag="[TETHER]")`.

    Note this LOGS rather than swallowing silently — the difference between
    graceful degradation and a bug nobody can find.
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except catch_exceptions as e:  # noqa: BLE001 - that is the whole point
                msg = "{} {} skipped: {}: {}".format(
                    tag, func.__name__, type(e).__name__, e).lstrip()
                try:
                    logger.log(log_level, msg)
                except Exception:  # noqa: BLE001 - a broken logger must not mask the original
                    print(msg)
                return default_return
        return wrapper
    return decorator


def log_call(logger: Any, level: int = logging.DEBUG) -> Callable:
    """Decorator: log entry and exit of a function. For tracing a call chain."""
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            logger.log(level, "-> {}({} args, {} kwargs)".format(
                func.__name__, len(args), len(kwargs)))
            result = func(*args, **kwargs)
            logger.log(level, "<- {} returned {}".format(
                func.__name__, type(result).__name__))
            return result
        return wrapper
    return decorator


# ==================================================================================
# Value Types
# ==================================================================================

@dataclass(frozen=True)
class Memory:
    """One memory as vessel.py actually stores it.

    Mirrors the metadata dict built in Vessel.add_memory (vessel.py:157): source,
    status, timestamp, salience, residency — with the document text alongside.
    The previous version modelled a flat status/text/salience/timestamp record
    that exists nowhere in the codebase.
    """
    id: str
    text: str
    status: str = "TRUE"
    source: str = "System"
    salience: float = 1.0
    timestamp: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_chroma(cls, mem_id: str, document: str,
                    metadata: Optional[Dict[str, Any]] = None) -> "Memory":
        """Build one from ChromaDB's parallel-list result shape."""
        md = dict(metadata or {})
        return cls(
            id=str(mem_id),
            text=str(document or ""),
            status=str(md.get("status", "TRUE")),
            source=str(md.get("source", "System")),
            salience=float(md.get("salience", 1.0) or 0.0),
            timestamp=float(md.get("timestamp", 0.0) or 0.0),
            metadata=md,
        )


@dataclass(frozen=True)
class ToolResult:
    """Outcome of running a forged tool.

    Note the codebase's own richer result type is outcome.Outcome; this is the
    lightweight producer-side shape for the many call sites that today just
    return an "ERROR: ..." string.
    """
    success: bool
    output: str = ""
    error: Optional[str] = None
    duration_ms: float = 0.0

    @classmethod
    def ok(cls, output: str = "", duration_ms: float = 0.0) -> "ToolResult":
        return cls(success=True, output=output, duration_ms=duration_ms)

    @classmethod
    def failed(cls, error: str, duration_ms: float = 0.0) -> "ToolResult":
        return cls(success=False, output="", error=error, duration_ms=duration_ms)


@dataclass(frozen=True)
class StateSnapshot:
    """A point-in-time view of the agent, for memory or recovery."""
    step_count: int = 0
    ego: str = ""
    project: Dict[str, Any] = field(default_factory=dict)
    recent_insights: list = field(default_factory=list)
    error_count: int = 0


# ==================================================================================
# Validation Helpers
# ==================================================================================

def validate_path_exists(path: PathLike, msg: str = "Path does not exist") -> Path:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError("{}: {}".format(msg, path))
    return p


def validate_is_file(path: PathLike, msg: str = "Path is not a file") -> Path:
    p = validate_path_exists(path, msg)
    if not p.is_file():
        raise FileNotFoundError("{}: {}".format(msg, path))
    return p


def validate_is_dir(path: PathLike, msg: str = "Path is not a directory") -> Path:
    p = validate_path_exists(path, msg)
    if not p.is_dir():
        raise NotADirectoryError("{}: {}".format(msg, path))
    return p


# ==================================================================================
# String Utilities
# ==================================================================================

def truncate_string(text: Any, max_length: int = 100, suffix: str = "\u2026") -> str:
    """Truncate to max_length, appending suffix when shortened.

    Invariant: len(result) <= max_length, always. The previous version broke it
    whenever max_length <= len(suffix), because text[:max_length - len(suffix)]
    became a negative slice and returned a string LONGER than the limit.
    """
    s = "" if text is None else str(text)
    if max_length <= 0:
        return ""
    if len(s) <= max_length:
        return s
    if max_length <= len(suffix):
        return suffix[:max_length]
    return s[:max_length - len(suffix)] + suffix


def indent_text(text: str, indent: str = "  ") -> str:
    """Indent every line."""
    return "\n".join(indent + line for line in str(text).split("\n"))
