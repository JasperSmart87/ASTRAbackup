"""Typed chat from the owner's own chat window counts as the owner -- opt-in (batch 20261013-2030-behaviour).

Live 2026-10-13: web/local turns are journaled with speaker None. app.chat() resolves a typed
message only from a speaker field, a [Name] prefix, a typed introduction, a fresh face, or an
introduction in the last 30 minutes (app.py, the `else:` branch after `if _named:`), and
resolve_speaker("") returns None for anything typed (app.py:403-405, by Jasper's rule of
2026-08-12: a wrong name is worse than an honest gap).

How /chat authenticates: it does not. Flask listens on 127.0.0.1:5000 only (config.py web.host),
and the UI (templates/index.html, static/js/astra_vessel_chat.mjs) posts {text} with no token
or marker. Agents and scripts on this PC (Wren, vessel_watch) post the same body from the same
address, so the address alone cannot tell the owner's window from them. A browser's fetch adds
an Origin (or Referer) header naming the page; a script does not, unless it forges one.

So this is OPT-IN: ASTRA_LOCAL_CHAT_OWNER=1 attributes a typed turn to the owner only when
nothing else named the speaker, the request came over loopback, and its Origin/Referer is this
app's own page. It is said as an assumption, never as seen. Default 0 = exactly as before.
"""
from __future__ import annotations

import os
from urllib.parse import urlparse

import log_bridge

_log = log_bridge.logger("astra.local_owner")
_LOOPBACK = ("127.0.0.1", "::1", "::ffff:127.0.0.1")
_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")
HOW = "assumed: typed in the owner's own chat window on this PC (ASTRA_LOCAL_CHAT_OWNER)"


def on() -> bool:
    return os.environ.get("ASTRA_LOCAL_CHAT_OWNER", "0") == "1" or web_speaker_default_on()


# ASTRA_WEB_SPEAKER_DEFAULT (Wren, 22 Oct 2026, conversation flow build 1; default 1, 0 = exactly as before).
# All 9 of Jasper's web turns on 21 Oct reached the journal with no speaker ("unknown speaker" in her recent dialogue),
# while Discord and voice turns name him. A turn nothing else named, typed in this app's own page over loopback, is his
# dashboard: it is attributed to the owner, said as an assumption (how_known), never as seen. The Origin/Referer and
# loopback checks below are unchanged, so scripts and agents posting to /chat stay unattributed.
HOW_DEFAULT = "assumed: this is Jasper's dashboard, typed in this app's own chat page on this PC (ASTRA_WEB_SPEAKER_DEFAULT)"


def web_speaker_default_on() -> bool:
    return os.environ.get("ASTRA_WEB_SPEAKER_DEFAULT", "1").strip().lower() in ("1", "on", "yes", "true")


def owner_name() -> str:
    names = [n.strip() for n in os.environ.get("ASTRA_OWNER_NAMES", "Jasper,Jaspie").split(",") if n.strip()]
    return names[0] if names else "Jasper"


def _own_page(value, port) -> bool:
    if not value:
        return False
    try:
        u = urlparse(str(value))
        return (u.scheme in ("http", "https") and (u.hostname or "") in _LOCAL_HOSTS
                and (u.port or (443 if u.scheme == "https" else 80)) == int(port))
    except (ValueError, TypeError):
        return False


def owner_for(remote_addr, headers, port):
    """(name, how) when this typed turn is the owner's own window, else None. Logs why either way when on."""
    if not on():
        return None
    if remote_addr not in _LOOPBACK:
        _log.info(f"[LOCAL_OWNER] not the owner's window: request from {remote_addr!r}, not loopback")
        return None
    origin = (headers.get("Origin") or "") if headers is not None else ""
    referer = (headers.get("Referer") or "") if headers is not None else ""
    if not (_own_page(origin, port) or (not origin and _own_page(referer, port))):
        _log.info("[LOCAL_OWNER] not the owner's window: no Origin/Referer from this app's page (a script or agent)")
        return None
    name = owner_name()
    how = HOW if os.environ.get("ASTRA_LOCAL_CHAT_OWNER", "0") == "1" else HOW_DEFAULT
    _log.info(f"[LOCAL_OWNER] typed turn from this app's own page over loopback: speaker {name} ({how})")
    return name, how
