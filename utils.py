"""
utils.py — Shared utilities for ASTRA modules.

Consolidates common patterns to reduce duplication and improve maintainability:
- Path operations (secure path handling, directory management)
- Error handling decorators (safe function wrapping)
- Logging helpers (structured logging with context)
- Type definitions (custom types used across modules)
"""

from __future__ import annotations

import functools
import os
import logging
from pathlib import Path
from typing import Callable, Optional, TypeVar, Any, Union, Type, Tuple

# Type aliases
T = TypeVar('T')
PathLike = Union[str, Path]


# ==================================================================================
# Path Utilities
# ==================================================================================

def secure_path(user_path: str, base_dir: Optional[str] = None) -> str:
    """
    Normalize and validate a path to prevent directory traversal attacks.

    Args:
        user_path: The path string provided by user or external source
        base_dir: Optional base directory to join with user_path

    Returns:
        Absolute normalized path

    Raises:
        ValueError: If path escapes base_dir or contains suspicious patterns

    Examples:
        >>> secure_path("../../../etc/passwd")
        ValueError: Path escapes base directory

        >>> secure_path("subdir/file.txt", "/workspace")
        '/workspace/subdir/file.txt'
    """
    # Reject suspicious patterns
    if ".." in user_path or user_path.startswith("/"):
        raise ValueError(f"Path contains suspicious pattern: {user_path}")

    if base_dir:
        full_path = os.path.join(base_dir, user_path)
    else:
        full_path = os.path.abspath(user_path)

    # Ensure it's under base_dir if provided
    if base_dir:
        base_abs = os.path.abspath(base_dir)
        full_abs = os.path.abspath(full_path)
        if not full_abs.startswith(base_abs + os.sep) and full_abs != base_abs:
            raise ValueError(f"Path escapes base directory: {full_path} not under {base_dir}")

    return full_path


def ensure_dir_exists(path: PathLike) -> Path:
    """
    Ensure a directory exists, creating it if necessary.

    Args:
        path: Directory path to ensure exists

    Returns:
        Path object pointing to the directory
    """
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_file_size_mb(path: PathLike) -> float:
    """Get file size in megabytes."""
    return Path(path).stat().st_size / (1024 * 1024)


# ==================================================================================
# Error Handling & Logging
# ==================================================================================

def safe_call(
    logger: logging.Logger,
    default_return: T = None,
    catch_exceptions: Tuple[Type[Exception], ...] = (Exception,),
    log_level: int = logging.ERROR,
) -> Callable:
    """
    Decorator to wrap function calls with error handling and logging.

    Catches specified exceptions, logs them, and returns a default value.
    Useful for non-critical operations that shouldn't crash the agent.

    Args:
        logger: Logger instance for error reporting
        default_return: Value to return if exception is caught
        catch_exceptions: Tuple of exception types to catch
        log_level: Logging level (ERROR, WARNING, etc.)

    Returns:
        Decorator function

    Example:
        @safe_call(log, default_return="", catch_exceptions=(IOError, FileNotFoundError))
        def read_config() -> str:
            return open("config.txt").read()
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        def wrapper(*args, **kwargs) -> T:
            try:
                return func(*args, **kwargs)
            except catch_exceptions as e:
                message = (
                    f"{func.__name__} raised {type(e).__name__}: {e}. "
                    f"Returning default value: {default_return!r}"
                )

                if hasattr(logger, "log"):
                    logger.log(log_level, message)
                elif log_level >= logging.ERROR and hasattr(logger, "error"):
                    logger.error(message)
                elif log_level >= logging.WARNING and hasattr(logger, "warn"):
                    logger.warn(message)
                elif hasattr(logger, "info"):
                    logger.info(message)
                else:
                    print(message)
                return default_return
        return wrapper
    return decorator


def log_call(logger: logging.Logger, level: int = logging.DEBUG) -> Callable:
    """
    Decorator to log function entry/exit with arguments.

    Useful for debugging complex call chains.

    Example:
        @log_call(log)
        def complex_operation(x: int, y: str) -> dict:
            return {"x": x, "y": y}
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            logger.log(level, f"→ {func.__name__}({args}, {kwargs})")
            result = func(*args, **kwargs)
            logger.log(level, f"← {func.__name__} returned {type(result).__name__}")
            return result
        return wrapper
    return decorator


# ==================================================================================
# Type Definitions
# ==================================================================================

class Memory:
    """Type stub for memory entries in vessel."""
    status: str  # "TRUE", "SKILL", "INSIGHT", "INCONCLUSIVE"
    text: str
    salience: float
    timestamp: float


class ToolResult:
    """Result from a tool execution."""
    success: bool
    output: str
    error: Optional[str] = None
    duration_ms: float = 0.0


class StateSnapshot:
    """Snapshot of agent state for memory/recovery."""
    step_count: int
    ego: str
    project: dict
    recent_insights: list
    error_count: int


# ==================================================================================
# Validation Helpers
# ==================================================================================

def validate_path_exists(path: PathLike, msg: str = "Path does not exist") -> Path:
    """
    Validate that a path exists.

    Raises:
        FileNotFoundError: If path does not exist
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"{msg}: {path}")
    return p


def validate_is_file(path: PathLike, msg: str = "Path is not a file") -> Path:
    """Validate that path is a regular file."""
    p = validate_path_exists(path, msg)
    if not p.is_file():
        raise FileNotFoundError(f"{msg}: {path}")
    return p


def validate_is_dir(path: PathLike, msg: str = "Path is not a directory") -> Path:
    """Validate that path is a directory."""
    p = validate_path_exists(path, msg)
    if not p.is_dir():
        raise NotADirectoryError(f"{msg}: {path}")
    return p


# ==================================================================================
# String Utilities
# ==================================================================================

def truncate_string(text: str, max_length: int = 100, suffix: str = "…") -> str:
    """Truncate string to max length, adding suffix if truncated."""
    if len(text) <= max_length:
        return text
    return text[:max_length - len(suffix)] + suffix


def indent_text(text: str, indent: str = "  ") -> str:
    """Indent every line of text."""
    return "\n".join(indent + line for line in text.split("\n"))
