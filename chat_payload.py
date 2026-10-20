"""Coerce the /chat JSON payload to text (ASTRA_CHAT_PAYLOAD_COERCE, default 1).

With the switch on, "text"/"message" may be a string, a number, a dict
(the inner string is taken from text, message, content or value,
recursively) or a list (the string parts are joined with a space). Only
when no text can be found does the route answer 400. Log lines carry the
type and keys only, never the values. With the switch at 0 the old
expression runs unchanged.
"""
import logging
import os

import log_bridge  # noqa: E402 -- [CHAT_PAYLOAD] lines reach logs/astra.log (ASTRA_LOG_BRIDGE)

log = log_bridge.logger("CHAT_PAYLOAD")
_INNER_KEYS = ("text", "message", "content", "value")
_MAX_DEPTH = 8


def enabled():
    return os.environ.get("ASTRA_CHAT_PAYLOAD_COERCE", "1").strip() != "0"


def _coerce(value, depth=0):
    if depth > _MAX_DEPTH or value is None or isinstance(value, bool):
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        for key in _INNER_KEYS:
            found = _coerce(value.get(key), depth + 1)
            if found:
                return found
        return ""
    if isinstance(value, (list, tuple)):
        parts = [_coerce(v, depth + 1) for v in value]
        return " ".join(p for p in parts if p)
    return ""


def _shape(value):
    if isinstance(value, dict):
        return "dict keys=%s" % sorted(str(k) for k in value.keys())
    if isinstance(value, (list, tuple)):
        return "%s len=%d" % (type(value).__name__, len(value))
    return type(value).__name__


def message_text(data):
    """Return (text, error). error is set only when the route should answer 400."""
    if not enabled():
        return (data.get("text") or data.get("message") or "").strip(), None
    if not isinstance(data, dict):
        log.warning("[CHAT_PAYLOAD] no text found: body is %s", _shape(data))
        return "", "No text found in request"
    for key in ("text", "message"):
        raw = data.get(key)
        if raw is None or raw == "":
            continue
        text = _coerce(raw)
        if not isinstance(raw, str):
            if text:
                log.info("[CHAT_PAYLOAD] coerced %r from %s", key, _shape(raw))
            else:
                log.warning("[CHAT_PAYLOAD] no text in %r: %s", key, _shape(raw))
        if text:
            return text, None
    present = [k for k in ("text", "message") if data.get(k) not in (None, "")]
    if present:
        return "", "No text found in request"
    return "", None  # empty message: the route's existing "Empty message" 400 handles it
