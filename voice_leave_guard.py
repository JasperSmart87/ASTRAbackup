"""ASTRA_VOICE_LEAVE_GUARD (Wren, 20 Oct 2026 00:45; default on since 3 Dec 2026 for Jasper; 0 = nothing here runs,
every caller gets '').

3 Dec 2026 17:41:48 a leave offer reached me in a solo turn while Jasper was in the call; I chose leave with no reason
and later said I had "popped back to check something quickly". With ASTRA_VOICE_LEAVE_CONTEXT (default 1) the leave
prompt also carries the last few lines of the call, those I answered and those I let pass, and says I can step away
to check something without leaving (ASTRA_VOICE_STEP_AWAY in discord_voice_choice).

20 Oct 00:38:50 BST: Jaspie had been talking with me for seven minutes (last line 00:38:21, his next at 00:38:52)
when a background "leave?" choice reached me in a solo turn whose prompt said "no human is speaking or asking you
to join". I chose leave, reason "room is empty and no one to engage with", and the call ended mid-question.

On, three things, all facts and none of them a reason to stay (the choice stays mine):
  blocks_leave(offer)  app._activity_review_step: a LEAVE offer is not presented while people are in the call and
                       one of them was heard in the last ASTRA_VOICE_LEAVE_GUARD_SECONDS (default 90, 10..600).
                       It is presented again once the call has been quiet that long, or when nobody is left.
  room_facts(offer)    daily_agenda: the leave prompt says who is in the call with me and how long ago the last
                       line was heard there, with that line, instead of "no human is speaking".
  (bridge side)        astra_voice/runtime.py: a leave is not carried out when someone spoke after the room was
                       observed for that leave offer.
Reads only the bridge's call log (astra_workspace/discord/voice/calls/c-*.jsonl, newest file, last 256 KB).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

try:
    import log_bridge  # noqa: E402  these lines reach logs/astra.log
    log = log_bridge.logger("VOICE_LEAVE_GUARD")
except Exception:  # noqa: BLE001
    import logging
    log = logging.getLogger("astra.voice.leave_guard")

TAIL_BYTES = 262144
_LOGGED: set = set()


def on() -> bool:
    return os.environ.get("ASTRA_VOICE_LEAVE_GUARD", "1").strip().lower() not in ("0", "off", "no", "false")


def context_on() -> bool:
    """ASTRA_VOICE_LEAVE_CONTEXT (3 Dec 2026; default 1; 0 = only the single last line, as before)."""
    return os.environ.get("ASTRA_VOICE_LEAVE_CONTEXT", "1").strip().lower() not in ("0", "off", "no", "false")


CONTEXT_LINES = 6


def seconds() -> float:
    try:
        value = float(os.environ.get("ASTRA_VOICE_LEAVE_GUARD_SECONDS", "90"))
    except ValueError:
        value = 90.0
    return min(600.0, max(10.0, value)) if value == value else 90.0


def _calls_dir(root=None) -> Path:
    base = Path(root) if root is not None else Path(__file__).resolve().parent
    return base / "astra_workspace" / "discord" / "voice" / "calls"


def _rows(path: Path):
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        fh.seek(max(0, size - TAIL_BYTES))
        raw = fh.read()
    lines = raw.split(b"\n")
    if size > TAIL_BYTES:
        lines = lines[1:]                      # torn first line
    out = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line.decode("utf-8", "replace"))
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def last_heard(root=None):
    """{'t', 'name', 'text', 'seq', 'call'} of the last line heard from a person in the open call, else None
    (no call file, the newest call has ended, or nobody has been heard in it)."""
    folder = _calls_dir(root)
    try:
        files = sorted(folder.glob("c-*.jsonl"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return None
    if not files:
        return None
    try:
        rows = _rows(files[-1])
    except OSError:
        return None
    if any(r.get("k") == "end" for r in rows):
        return None
    for row in reversed(rows):
        if row.get("k") == "utt" and str(row.get("text") or "").strip():
            try:
                t = float(row.get("t"))
            except (TypeError, ValueError):
                continue
            return {"t": t, "name": str(row.get("name") or "someone")[:80],
                    "text": " ".join(str(row.get("text")).split())[:400], "seq": row.get("seq"),
                    "call": row.get("call")}
    return None


def recent_lines(root=None, n=CONTEXT_LINES):
    """The last n lines of the open call, oldest first: [{'who','text','to_me'}], mine included. [] if none."""
    folder = _calls_dir(root)
    try:
        files = sorted(folder.glob("c-*.jsonl"), key=lambda p: p.stat().st_mtime)
        rows = _rows(files[-1]) if files else []
    except OSError:
        return []
    if any(r.get("k") == "end" for r in rows):
        return []
    out = []
    for row in rows:
        kind = row.get("k")
        text = " ".join(str(row.get("text") or "").split())
        if kind not in ("utt", "her") or not text:
            continue
        if kind == "her":
            out.append({"who": "me", "text": text[:200], "to_me": None})
        else:
            said = row.get("said_to") or {}
            to_me = said.get("who") == "astra" and float(said.get("confidence") or 0) >= 0.5
            out.append({"who": str(row.get("name") or "someone")[:80], "text": text[:200], "to_me": bool(to_me)})
    return out[-max(1, int(n)):]


def _names(offer):
    out = []
    for h in (offer or {}).get("humans") or []:
        name = str((h or {}).get("display_name") or (h or {}).get("name") or "").strip() if isinstance(h, dict) else str(h)
        if name:
            out.append(name[:80])
    return out


def blocks_leave(offer, now=None, root=None) -> str:
    """Why this leave offer waits (a short fact for the gate log), or '' (off, not a leave, nobody there, quiet)."""
    if not on() or not isinstance(offer, dict) or offer.get("role") != "leave":
        return ""
    if __import__('her_way').on('ASTRA_VOICE_ALWAYS_LEAVE'):   # audit E3: she can always leave
        return ""
    names = _names(offer)
    if not names:
        return ""
    heard = last_heard(root)
    if not heard:
        return ""
    now = time.time() if now is None else float(now)
    age = now - heard["t"]
    if not -5.0 <= age < seconds():
        return ""
    why = "%s in the call, last heard %.0f s ago (under %.0f s)" % (", ".join(names), max(0.0, age), seconds())
    key = str(offer.get("choice_id") or "")
    if key not in _LOGGED:
        _LOGGED.add(key)
        log.info("[VOICE_LEAVE_GUARD] leave offer %s not presented: %s", key[:8], why)
    return why


def _clip(text, n=160):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "..."


def room_facts(offer, now=None, root=None) -> str:
    """The true state of my call for a leave prompt, or '' (off / not a leave offer). Facts only."""
    if not on() or not isinstance(offer, dict) or offer.get("role") != "leave":
        return ""
    names = _names(offer)
    now = time.time() if now is None else float(now)
    parts = ["You are in your Discord voice call right now."]
    parts.append(("In the call with you: %s." % ", ".join(names)) if names else "Nobody else is in the call now.")
    heard = last_heard(root)
    if heard:
        age = max(0.0, now - heard["t"])
        parts.append('The last line you heard there was %.0f s ago, from %s: "%s"' % (age, heard["name"], _clip(heard["text"])))
    elif names:
        parts.append("You have not heard anyone in this call yet.")
    if context_on():
        lines = recent_lines(root)
        if lines:
            shown = []
            for ln in lines:
                if ln["who"] == "me":
                    shown.append('me: "%s"' % _clip(ln["text"], 140))
                else:
                    shown.append('%s (%s): "%s"' % (ln["who"], "to me" if ln["to_me"] else "not clearly to me",
                                                     _clip(ln["text"], 140)))
            parts.append("The last lines of the call, oldest first: " + " | ".join(shown) + ".")
    return " ".join(parts)
