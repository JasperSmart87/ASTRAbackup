"""Local IPC for the combined Discord bridge. Stdlib only; no audio imports.

The runtime owns one short-lived capability and call epoch. Public status never
exposes that capability. Raw audio and transcripts do not belong in this file.
"""
from __future__ import annotations

import json
import math
import os
import secrets
import tempfile
import time
from pathlib import Path

HEARTBEAT_TTL = 10.0
PUBLIC_KEYS = (
    "phase", "connected", "listening", "speaking", "channel", "channel_id",
    "guild_id", "call_id", "owner_id", "participants", "counters", "error",
    "session_id", "pid", "ts",
)


def directory(root=None):
    forced = os.environ.get("ASTRA_VOICE_DIR", "").strip()
    if forced:
        return Path(forced)
    if root is None:
        import discord_state
        return Path(discord_state.DIR) / "voice"
    return Path(root) / "astra_workspace" / "discord" / "voice"


def read(name="runtime.json", *, root=None):
    try:
        path = directory(root) / name
        if path.stat().st_size > 65536:
            return {}
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def write(value, name="runtime.json", *, root=None):
    folder = directory(root)
    folder.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".voice-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=True, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        # Windows readers may briefly deny replacement (including winerror 5
        # for an open destination). Retry only that atomic replacement; an
        # actual permission denial still raises after 60 ms of bounded waits.
        for attempt in range(3):
            try:
                os.replace(temporary, folder / name)
                break
            except PermissionError as error:
                if getattr(error, "winerror", None) not in (5, 32, 33) or attempt == 2:
                    raise
                time.sleep((.02, .04)[attempt])
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def fresh(value, *, now=None):
    try:
        age = (time.time() if now is None else now) - float(value["ts"])
        return math.isfinite(age) and 0 <= age <= HEARTBEAT_TTL
    except (KeyError, TypeError, ValueError):
        return False


def status(*, root=None):
    value = read(root=root)
    live = fresh(value) and value.get("phase") != "offline"
    result = {key: value[key] for key in PUBLIC_KEYS if key in value}
    result.update(available=True, running=live)
    if not live:
        result.update(phase="offline", connected=False, listening=False, speaking=False)
    return result


def authenticated(token, session_id, *, root=None):
    value = read(root=root)
    expected = value.get("secret")
    stop = read("control.json", root=root)
    stopping = (stop.get("session_id") == session_id and stop.get("action") == "stop"
                and fresh(stop))
    return bool(
        fresh(value) and not stopping and value.get("phase") in (None, "listening")
        and isinstance(token, str) and isinstance(expected, str)
        and len(expected) >= 32 and secrets.compare_digest(token, expected)
        and session_id == value.get("session_id") and value.get("connected")
        and value.get("listening")
    )


def queue_stop(*, root=None):
    value = read(root=root)
    if not fresh(value):
        return False
    write({"action": "stop", "session_id": value.get("session_id"),
           "ts": time.time()}, "control.json", root=root)
    return True


def take_stop(session_id, *, root=None):
    value = read("control.json", root=root)
    if not value:
        return False
    try:
        (directory(root) / "control.json").unlink()
    except FileNotFoundError:
        pass
    return value.get("session_id") == session_id and value.get("action") == "stop" and fresh(value)
