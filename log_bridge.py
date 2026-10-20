"""Std-logging modules into Astra's own log (batch 20261013-1950-memreach).

ASTRA_LOG_BRIDGE (default 1): term_recall, voice_lean and given_names logged through
logging.getLogger(...), which Astra's log.py never configures, so their lines
([TERM_RECALL], [VOICE_LEAN], [VOICE_REWRITE], [VOICE_STRICT], [LEARN_NAMES], [WEB_KEY_TERMS])
never reached logs/astra.log. logger(name) returns an adapter that formats %-args and
writes through log.get_logger(name); it also keeps the std logger, so tests and the bridge
(which has its own logging) still see the lines. 0 = logging.getLogger(name), as before.
"""
from __future__ import annotations

import logging
import os


def on():
    return os.environ.get("ASTRA_LOG_BRIDGE", "1").strip().lower() not in ("0", "off", "no", "false")


class _Bridge:
    def __init__(self, name):
        self._name = name
        self._std = logging.getLogger(name)
        self._astra = None

    def _target(self):
        if self._astra is None:
            try:
                from log import get_logger  # noqa: PLC0415 -- lazy: log.py reads config
                self._astra = get_logger(self._name)
            except Exception as exc:  # noqa: BLE001 -- outside the app tree: std logging only
                self._std.debug("Astra log unavailable for %s: %s", self._name, exc)
                self._astra = False
        return self._astra

    def _emit(self, level, msg, args):
        getattr(self._std, level)(msg, *args)
        target = self._target()
        if target:
            text = (msg % args) if args else str(msg)
            getattr(target, level)(text)

    def debug(self, msg, *args):
        self._emit("debug", msg, args)

    def info(self, msg, *args):
        self._emit("info", msg, args)

    def warning(self, msg, *args):
        self._emit("warning", msg, args)

    def error(self, msg, *args):
        self._emit("error", msg, args)


def logger(name):
    return _Bridge(name) if on() else logging.getLogger(name)
