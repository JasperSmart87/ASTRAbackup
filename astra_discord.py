"""astra_discord.py -- the bridge between her Discord and her mirror.

Runs as its own process, the way the brush runs as its own process:

    python -m astra_discord

Discord's rules require automation to run as a bot account, so "her own
Discord" is a bot user with her name and avatar, on a server Jasper makes.
The token comes from the environment only (ASTRA_DISCORD_TOKEN); it is never
written to a file. The channels she watches are named in CONFIG.discord.

What this process does, and nothing else:
  - every message in a watched channel, or a DM to her, is appended to her
    inbox (discord_state.append_inbox);
  - a mention of her, or a DM, is put to her at once as a turn
    (POST /api/discord/inbound on her app, which binds 127.0.0.1);
  - what she queued (reply, post, react) is sent, and marked sent or failed
    with the reason.

The parts that decide what a message is and what an act does are plain
functions over duck-typed objects, so they are tested with fakes and no
network. The discord library is imported only where it is needed: main(),
and the reply reference.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional

import discord_state as ds

APP_URL = os.environ.get("ASTRA_APP_URL", "http://127.0.0.1:5000")


def _log(msg: str) -> None:
    sys.stdout.write(time.strftime("[%H:%M:%S] ") + "[DISCORD] " + msg + "\n")
    sys.stdout.flush()


# ------------------------------------------------------------- the message
def _channel_name(channel) -> str:
    """A text channel's name; a thread's name; '' for a DM."""
    return str(getattr(channel, "name", "") or "")


def _parent_name(channel) -> str:
    parent = getattr(channel, "parent", None)
    return str(getattr(parent, "name", "") or "") if parent is not None else ""


def _is_dm(channel) -> bool:
    return type(channel).__name__ in ("DMChannel", "GroupChannel")


def watched(channel, allow: List[str]) -> bool:
    """Is this channel one she watches? By name or id, or its parent's (a
    thread or a forum post lives under a channel). A DM always is."""
    if _is_dm(channel):
        return True
    names = {str(a).lstrip("#").lower() for a in allow}
    for cand in (_channel_name(channel), _parent_name(channel),
                 str(getattr(channel, "id", "") or "")):
        if cand and cand.lower() in names:
            return True
    return False


def row_from(message, me_id: int, allow: List[str]) -> Optional[Dict[str, Any]]:
    """An inbox row for one message, or None when it is not hers to see."""
    author = getattr(message, "author", None)
    if author is None or int(getattr(author, "id", 0) or 0) == int(me_id):
        return None
    channel = getattr(message, "channel", None)
    if channel is None or not watched(channel, allow):
        return None
    text = " ".join(str(getattr(message, "content", "") or "").split())
    if not text:
        return None
    is_dm = _is_dm(channel)
    thread = ""
    name = _channel_name(channel)
    if _parent_name(channel):
        thread, name = name, _parent_name(channel)
    mentions = getattr(message, "mentions", None) or []
    mentions_me = any(int(getattr(u, "id", 0) or 0) == int(me_id) for u in mentions)
    # WHO ELSE was addressed. Until 2026-09-04 only "mentions me" was kept,
    # so "Liam, are you coming?" from Sam read as Sam talking to no one.
    others: List[str] = []
    for u in mentions:
        if int(getattr(u, "id", 0) or 0) == int(me_id):
            continue
        n = str(getattr(u, "display_name", None) or getattr(u, "name", "") or "").strip()[:40]
        if n and n not in others:
            others.append(n)
    ref = getattr(message, "reference", None)
    reply_to = str(getattr(ref, "message_id", "") or "") if ref is not None else ""
    # WHO was replied to, when the library resolved it; "me" when it was her.
    reply_to_author = ""
    _res = getattr(ref, "resolved", None) if ref is not None else None
    _ra = getattr(_res, "author", None) if _res is not None else None
    if _ra is not None:
        if int(getattr(_ra, "id", 0) or 0) == int(me_id):
            reply_to_author = "me"
        else:
            reply_to_author = str(getattr(_ra, "display_name", None)
                                  or getattr(_ra, "name", "") or "").strip()[:40]
    created = getattr(message, "created_at", None)
    try:
        ts = float(created.timestamp()) if created is not None else time.time()
    except Exception:  # noqa: BLE001
        ts = time.time()
    return {
        "id": str(getattr(message, "id", "")),
        "channel": "DM" if is_dm else name,
        "channel_id": str(getattr(channel, "id", "") or ""),
        "thread": thread,
        "author_id": str(getattr(author, "id", "") or ""),
        "author": str(getattr(author, "display_name", None) or getattr(author, "name", "") or "?"),
        "text": text[:2000],
        "ts": round(ts, 3),
        "reply_to": reply_to,
        "reply_to_author": reply_to_author,
        "mentions": others,
        "mentions_me": bool(mentions_me or is_dm),
        "is_dm": bool(is_dm),
    }


def post_inbound(row: Dict[str, Any], url: str = APP_URL, timeout: float = 240.0) -> Dict[str, Any]:
    """Put a mention or a DM to her as a turn. Her app decides whether she is
    free; busy comes back as {"busy": true} and the bridge tries later."""
    body = json.dumps({k: row.get(k) for k in
                       ("id", "channel", "channel_id", "author", "author_id", "text", "is_dm")}
                      ).encode("utf-8")
    req = urllib.request.Request(url.rstrip("/") + "/api/discord/inbound", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


# ------------------------------------------------------------------ acts
def _reply_reference(row: Dict[str, Any]):
    """What a reply points at: two ids off the row, and no fetch.

    Fetching the message first is what failed. On 2026-09-05 at 15:49:32-34
    three of her replies died in fetch_message with "404 Unknown Message"
    (oids 5b0d538f1ce2, 3769da245292, c92d6d154928) because the message she
    was answering had been deleted. By then she had already been told the
    reply was queued and had been recorded as having spoken.

    fail_if_not_exists=False means a reply to a message that is gone lands
    as a plain message in the channel instead of being refused. The flag
    only travels on a MessageReference: PartialMessage's own reference dict
    drops it, so Discord would default it back to true.
    """
    import discord  # noqa: PLC0415
    return discord.MessageReference(message_id=int(row["target"]),
                                    channel_id=int(row["channel_id"]),
                                    fail_if_not_exists=False)


async def deliver(client, row: Dict[str, Any]) -> None:
    """Send one queued act and mark it. client is duck-typed: get_channel(id)
    -> channel with send(text, reference=ref) and, for a react,
    fetch_message(id) -> a message with add_reaction(emoji)."""
    oid = str(row.get("oid") or "")
    try:
        channel = client.get_channel(int(row.get("channel_id") or 0)) if row.get("channel_id") else None
        if channel is None and row.get("kind") in ("reply", "react") and row.get("channel_id"):
            channel = await client.fetch_channel(int(row["channel_id"]))
        if channel is None:
            ds.mark(oid, "failed", "no such channel: " + str(row.get("channel") or row.get("channel_id")))
            return
        kind = row.get("kind")
        sent = None
        if kind == "reply":
            sent = await channel.send(str(row.get("text") or ""),
                                      reference=_reply_reference(row))
        elif kind == "post":
            sent = await channel.send(str(row.get("text") or ""))
        elif kind == "react":
            msg = await channel.fetch_message(int(row["target"]))
            await msg.add_reaction(str(row.get("text") or ""))
        else:
            ds.mark(oid, "failed", "unknown act " + str(kind))
            return
        # The Discord id of what I sent, so a reply to ME can be told apart
        # from a reply to anyone else when I read the thread back.
        ds.mark(oid, "sent", sent_id=str(getattr(sent, "id", "") or ""))
        _log(f"sent {kind} in #{row.get('channel')}: {str(row.get('text'))[:80]}")
    except Exception as e:  # noqa: BLE001
        ds.mark(oid, "failed", f"{type(e).__name__}: {str(e)[:120]}")
        _log(f"failed {row.get('kind')} ({oid}): {type(e).__name__}: {str(e)[:120]}")


async def pump(client, every_s: float = 2.0) -> None:
    while True:
        for row in ds.queued():
            await deliver(client, row)
        await asyncio.sleep(every_s)


# ------------------------------------------------------------- one bridge
_LOCK_FD: Optional[int] = None   # held for my whole life; the kernel drops it when I die


def _lock_path() -> str:
    return os.path.join(ds.DIR, "bridge.lock")


def _try_lock() -> Optional[int]:
    """Take the bridge lock without waiting: the fd, or None if another
    process holds it. Kernel-enforced, released on any death, hard kill
    included -- so there is no window between two launches and nothing to
    go stale. (A heartbeat file has both: two starts within half a second
    both read 'nobody here', and a slow login reads as dead.)"""
    os.makedirs(ds.DIR, exist_ok=True)
    fd = os.open(_lock_path(), os.O_RDWR | os.O_CREAT)
    try:
        if os.name == "nt":
            import msvcrt  # noqa: PLC0415
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl  # noqa: PLC0415
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def _unlock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt  # noqa: PLC0415
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl  # noqa: PLC0415
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    os.close(fd)


def _beat_forever(every_s: float = 2.0) -> None:
    """The dashboard's heartbeat, from main() start -- not from on_ready,
    so a gateway login slower than BRIDGE_BEAT_S does not read as dead."""
    while True:
        beat()
        time.sleep(every_s)


def beat() -> None:
    """I am here. For the dashboard: the lock is the fact of one bridge,
    this is the detail of whether it is still ticking."""
    try:
        os.makedirs(ds.DIR, exist_ok=True)
        p = ds.bridge_beat_path()
        with open(p + ".tmp", "w", encoding="utf-8") as fh:
            json.dump({"pid": os.getpid(), "ts": time.time()}, fh)
        os.replace(p + ".tmp", p)
    except OSError as e:
        _log(f"could not write my heartbeat: {e}")


def other_bridge() -> Optional[Dict[str, Any]]:
    """Is another process holding the bridge lock? Its beat if it has one,
    else {} -- the lock is the fact, the beat is the detail. None if the
    lock is free. Never called by a bridge that already holds the lock.

    Two bridges on one token both receive every event and both pump the
    outbox: every reply she writes posted twice. The bat cannot see a
    window it did not open this launch; the lock can.
    """
    fd = _try_lock()
    if fd is None:
        return ds.bridge_beat() or {}
    _unlock(fd)
    # Belt and braces: a bridge from before the lock existed beats and
    # holds nothing. A fresh beat from another pid is a bridge too. The
    # cost is a wait of up to BRIDGE_BEAT_S after a hard kill.
    b = ds.bridge_beat()
    if b and int(b.get("pid") or 0) != os.getpid() and ds.bridge_alive():
        return b
    return None


# ------------------------------------------------------------------ main
def _channels() -> List[str]:
    """The channel names I watch, from CONFIG (fixed at its import from
    ASTRA_DISCORD_CHANNELS). One place, so check() and main() agree and a
    test can stand in for it."""
    from config import CONFIG  # noqa: PLC0415
    return list(getattr(CONFIG.discord, "channels", ()) or ())


def check() -> int:
    """What is ready and what is not. No network; never prints the token."""
    import importlib
    ok = True

    def line(good, name, fix=""):
        nonlocal ok
        ok = ok and good
        _log(("  yes  " if good else "  NO   ") + name + (("   -> " + fix) if (fix and not good) else ""))

    line(ds.on(), "ASTRA_DISCORD=1 in this shell",
         'PowerShell:  $env:ASTRA_DISCORD = "1"')
    line(bool(os.environ.get("ASTRA_DISCORD_TOKEN", "").strip()),
         "ASTRA_DISCORD_TOKEN is set",
         'PowerShell:  $env:ASTRA_DISCORD_TOKEN = "<the bot token>"')
    try:
        importlib.import_module("discord")
        line(True, "discord.py is installed")
    except ImportError:
        line(False, "discord.py is installed",
             ".venv\\Scripts\\python.exe -m pip install discord.py")
    try:
        chans = tuple(_channels())
    except Exception as e:  # noqa: BLE001
        chans = ()
        _log("  (config unreadable: {})".format(e))
    line(bool(chans), "channels to watch: " + (", ".join("#" + c for c in chans) or "(none)"),
         'PowerShell:  $env:ASTRA_DISCORD_CHANNELS = "general,art"')
    _log("  mirror: " + ds.DIR)
    other = other_bridge()
    if other is not None:
        _log("  a bridge is ALREADY running (pid {}) -- not starting a second".format(
            other.get("pid", "?")))
        return 3
    _log("READY -- python -m astra_discord" if ok else "NOT READY -- fix the NO lines above")
    return 0 if ok else 2


def main() -> int:
    if "--check" in sys.argv[1:]:
        return check()
    if not ds.on():
        _log("ASTRA_DISCORD is not 1; the bridge does not start.")
        return 2
    token = os.environ.get("ASTRA_DISCORD_TOKEN", "").strip()
    if not token:
        _log("no ASTRA_DISCORD_TOKEN in the environment; the bridge does not start.")
        return 2
    global _LOCK_FD
    _LOCK_FD = _try_lock()
    _b = ds.bridge_beat() or {}
    if _LOCK_FD is None or (int(_b.get("pid") or 0) != os.getpid() and ds.bridge_alive()):
        if _LOCK_FD is not None:
            _unlock(_LOCK_FD)
            _LOCK_FD = None
        _log(f"another bridge is already running (pid {_b.get('pid', '?')}); not starting a second -- "
             "two bridges post every reply twice.")
        return 3
    try:
        import discord  # noqa: PLC0415
    except ImportError:
        _log("discord.py is not installed: .venv\\Scripts\\python.exe -m pip install discord.py")
        return 2
    try:
        allow = _channels()
    except Exception as e:  # noqa: BLE001
        _log(f"config unreadable ({e}); watching no channels")
        allow = []

    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents)
    started = {"pump": False}

    @client.event
    async def on_ready():
        rows = []
        for guild in client.guilds:
            for ch in getattr(guild, "text_channels", []):
                if watched(ch, allow):
                    rows.append({"id": str(ch.id), "name": str(ch.name), "kind": "text",
                                 "guild": str(guild.name)})
        ds.set_channels(rows)
        _log(f"ready as {client.user} watching {len(rows)} channel(s): "
             + ", ".join("#" + r["name"] for r in rows))
        if not started["pump"]:
            started["pump"] = True
            asyncio.create_task(pump(client))

    @client.event
    async def on_message(message):
        row = row_from(message, int(client.user.id), allow)
        if row is None:
            return
        ds.append_inbox(row)
        if row["mentions_me"]:
            def _put():
                try:
                    out = post_inbound(row)
                    _log(f"put to her: {row['author']} in {row['channel']} -> "
                         + ("busy, later" if out.get("busy") else "answered"))
                except Exception as e:  # noqa: BLE001
                    _log(f"could not put it to her: {type(e).__name__}: {str(e)[:100]}")
            await asyncio.to_thread(_put)

    beat()
    threading.Thread(target=_beat_forever, daemon=True, name="bridge-beat").start()
    try:
        client.run(token, log_handler=None)
    finally:
        # Gone means gone: the dashboard must not wait ten seconds for my
        # beat to go stale. The lock the kernel releases by itself.
        try:
            os.remove(ds.bridge_beat_path())
        except OSError:
            pass
        _unlock(_LOCK_FD)
        _LOCK_FD = None
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
