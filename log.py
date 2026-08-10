"""
log.py — One small, dependency-free structured logger for the whole organism.

Astra used to narrate herself through bare `print()` calls scattered across every
module, each with its own ad-hoc `[TAG]:` convention. This centralises that into a
single helper so every subsystem speaks in the same voice, levels can be filtered with
one env var (ASTRA_LOG_LEVEL=DEBUG|INFO|WARN|ERROR), and the timestamp/format is
consistent.

Usage:
    from log import get_logger
    log = get_logger("BRAIN")
    log.info("Neural link established")
    log.warn("Vision server returned an empty payload")
"""

from __future__ import annotations

import os
import re
import sys
import threading
import time
import unicodedata


_UNICODE_TO_ASCII = {
    "\u03a9": "Omega",
    "\u03c9": "omega",
    "\u03b8": "theta",
    "\u03b1": "alpha",
    "\u03b2": "beta",
    "\u03b3": "gamma",
    "\u03bb": "lambda",
    "\u03c0": "pi",
    "\u03b5": "epsilon",
    "\u0394": "Delta",
    "\u2192": "->",
    "\u2190": "<-",
    "\u2194": "<->",
    "\u2212": "-",
    "\u2014": "-",
    "\u2013": "-",
    "\u2011": "-",
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2026": "...",
    "\u2265": ">=",
    "\u2264": "<=",
    "\u2248": "~=",
    "\u2260": "!=",
    "\u2208": "in",
    "\u221e": "infinity",
    "\u03c6": "phi",
    "\u222b": "integral",
    "\u2211": "sum",
    "\u211d": "R",
    "\u2102": "C",
    "\u2124": "Z",
    "\u2282": " subset ",
    "\u2070": "0",
    "\u00b9": "1",
    "\u00b2": "2",
    "\u00b3": "3",
    "\u2074": "4",
    "\u2075": "5",
    "\u2076": "6",
    "\u2077": "7",
    "\u2078": "8",
    "\u2079": "9",
    "\u207f": "n",
    "\u2080": "0",
    "\u2081": "1",
    "\u2082": "2",
    "\u2083": "3",
    "\u2084": "4",
    "\u2085": "5",
    "\u2086": "6",
    "\u2087": "7",
    "\u2088": "8",
    "\u2089": "9",
    "\u00b0": " deg",
    "\u00b7": "-",
    "\u00a0": " ",
    "\u2022": "*",
    "\u2605": "*",
    "\u2713": "ok",
    "\u274c": "x",
    "â€™": "'",
    "â€˜": "'",
    "â€œ": '"',
    "â€�": '"',
    "â€”": "-",
    "â€“": "-",
    "â€¦": "...",
    "â†’": "->",
    "â‰ ": "!= ",
    "â‰ ": "!=",
    "â‰¤": "<=",
    "â‰¥": ">=",
    "âŠ‚": " subset ",
    "âˆ«": "integral",
    "âˆ‘": "sum",
    "â„": "R",
    "Î»": "lambda",
    "Ï€": "pi",
    "Î³": "gamma",
    "Îµ": "epsilon",
    "â‚": "1",
    "â¿": "n",
}

_MOJIBAKE_MARKERS = ("\u00c3", "\u00c2", "\u00e2", "\u00ce", "\u00cf")
_MOJIBAKE_RUN_RE = re.compile(
    r"[\u00a0-\u00ff\u20ac\u2122\u0152\u0153\u0160\u0161\u0178\u017d\u017e"
    r"\u2013\u2014\u2018\u2019\u201c\u201d]+"
)


def _repair_mojibake(text: str) -> str:
    """Undo common UTF-8 text that was decoded as Windows-1252/Latin-1."""
    value = str(text)
    if not any(marker in value for marker in _MOJIBAKE_MARKERS):
        return value

    def repair_run(match: re.Match) -> str:
        fragment = match.group(0)
        try:
            repaired = fragment.encode("cp1252").decode("utf-8")
        except UnicodeError:
            return fragment
        return repaired

    for _ in range(2):
        repaired = _MOJIBAKE_RUN_RE.sub(repair_run, value)
        if repaired == value:
            break
        value = repaired
    return value


def _configure_console_streams() -> None:
    """Keep Windows' legacy console encodings from crashing lifecycle logs."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors="replace")
        except Exception:
            pass


def _console_safe_text(text: str) -> str:
    value = _repair_mojibake(str(text))
    if os.environ.get("ASTRA_UNICODE_LOGS"):
        return value
    for old, new in _UNICODE_TO_ASCII.items():
        value = value.replace(old, new)
    value = unicodedata.normalize("NFKD", value)
    value = value.encode("ascii", errors="ignore").decode("ascii")
    return value


def _safe_print(text: str, *, file=None) -> None:
    stream = file or sys.stdout
    text = _console_safe_text(text)
    try:
        print(text, file=stream, flush=True)
    except UnicodeEncodeError:
        encoding = getattr(stream, "encoding", None) or "utf-8"
        safe = str(text).encode(encoding, errors="replace").decode(
            encoding,
            errors="replace",
        )
        print(safe, file=stream, flush=True)


def console_print(text: str = "", *, file=None) -> None:
    """Print user-facing console text through the same Windows-safe path."""
    _safe_print(text, file=file)


_configure_console_streams()

_LEVELS = {"DEBUG": 10, "INFO": 20, "WARN": 30, "ERROR": 40}
_ACTIVE_LEVEL = _LEVELS.get(os.environ.get("ASTRA_LOG_LEVEL", "INFO").upper(), 20)

# A single lock so concurrent daemon threads (voice, dream, persona) don't interleave
# half-written lines on the console.
_WRITE_LOCK = threading.Lock()

# ANSI colour, auto-disabled when output isn't a TTY (e.g. piped to a file).
_USE_COLOR = sys.stdout.isatty() and os.environ.get("ASTRA_NO_COLOR") is None
_COLORS = {"DEBUG": "\033[90m", "INFO": "\033[36m", "WARN": "\033[33m", "ERROR": "\033[31m"}
_RESET = "\033[0m"


class _Logger:
    __slots__ = ("subsystem",)

    def __init__(self, subsystem: str):
        self.subsystem = subsystem

    def _emit(self, level: str, msg: str) -> None:
        if _LEVELS[level] < _ACTIVE_LEVEL:
            return
        stamp = time.strftime("%H:%M:%S")
        tag = f"{level:<5}"
        line = f"[{stamp}] {tag} [{self.subsystem}] {msg}"
        if _USE_COLOR:
            line = f"{_COLORS[level]}{line}{_RESET}"
        with _WRITE_LOCK:
            stream = sys.stderr if level == "ERROR" else sys.stdout
            _safe_print(line, file=stream)

    def debug(self, msg: str) -> None:
        self._emit("DEBUG", msg)

    def info(self, msg: str) -> None:
        self._emit("INFO", msg)

    def warn(self, msg: str) -> None:
        self._emit("WARN", msg)

    # stdlib-logging compatibility aliases. Several modules call log.warning() /
    # critical() / exception(); the custom logger only defined warn()/error(), so
    # those AttributeError'd at runtime and killed the dream thread when the LLM
    # dropped (llm.py offline path + omega_bridge bracket handler, 2026-06-28).
    def warning(self, msg: str) -> None:
        self._emit("WARN", msg)

    def critical(self, msg: str) -> None:
        self._emit("ERROR", msg)

    def exception(self, msg: str) -> None:
        self._emit("ERROR", msg)

    def error(self, msg: str) -> None:
        self._emit("ERROR", msg)

    def banner(self, msg: str) -> None:
        """A visually distinct separator for major lifecycle moments."""
        bar = "=" * max(8, min(60, len(msg) + 6))
        with _WRITE_LOCK:
            _safe_print(f"\n{bar}\n  {msg}\n{bar}")


class heartbeat:
    """Progress pulse for slow synchronous work.

    On CPU-only inference, "thinking" and "hung" are indistinguishable from
    the console: a 7B monologue or a stalled socket both look like two silent
    minutes (live 2026-07-12, the RESEARCH "hang" that was actually working).
    Wrapping the slow call gives the console a pulse:

        with heartbeat(log, "architect completion"):
            response = client.chat.completions.create(...)

    Nothing is printed for fast operations (first pulse only after `delay`
    seconds); after that a line appears every `interval` seconds with elapsed
    time. So silence < delay = fine, pulses = working, silence >> interval
    with no pulse = truly stuck. The thread is daemon and costs nothing when
    the operation finishes quickly.
    """

    def __init__(self, logger: _Logger, label: str,
                 interval: float = 15.0, delay: float = 20.0):
        self._logger = logger
        self._label = label
        self._interval = float(interval)
        self._delay = float(delay)
        self._stop = threading.Event()
        self._t0 = 0.0

    def __enter__(self) -> "heartbeat":
        self._t0 = time.time()
        t = threading.Thread(target=self._beat, daemon=True,
                             name=f"heartbeat:{self._label[:24]}")
        t.start()
        return self

    def _beat(self) -> None:
        if self._stop.wait(self._delay):
            return
        while True:
            elapsed = time.time() - self._t0
            self._logger.info(
                f"{self._label} - still working ({elapsed:.0f}s elapsed)")
            if self._stop.wait(self._interval):
                return

    def __exit__(self, *exc) -> None:
        self._stop.set()


def get_logger(subsystem: str) -> _Logger:
    return _Logger(subsystem.upper())
