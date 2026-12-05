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
  - a message ADDRESSED to her -- an @mention, a DM, a reply to something she
    said, or her name spoken to her -- is put to her as a turn (POST
    /api/discord/inbound on her app, which binds 127.0.0.1) by ONE worker
    thread, which tries again while she is busy and drops what her own visit
    has already answered;
  - ONLY WHEN SWITCHED ON (ASTRA_DISCORD_NUDGE=1, off by default): once
    someone else has spoken and the channel has gone quiet, she is asked once
    whether she wants to look (POST /api/discord/ask). Whether she looks, and
    what she does there, stays hers;
  - what she queued (reply, post, react, and dm: a private message to one
    person) is sent, and marked sent or failed with the reason;
  - every line this process says is also appended to logs/discord_bridge.log.

Environment, read once at start: ASTRA_DISCORD_NUDGE (0; 1 turns the ask on --
it is a think turn into her dialogue every few minutes, so it is a choice, not
a default), ASTRA_DISCORD_NUDGE_S (60, quiet seconds before it, least 5),
ASTRA_DISCORD_NUDGE_GAP_MIN (10, least minutes between two asks, least 1),
ASTRA_DISCORD_NUDGE_RETRY_MIN (20, for how many minutes an ask that found her
not free is repeated, two minutes apart; 0 = never), ASTRA_DISCORD_LOG (a path,
or 0 for no file). The token is read in main() (and check(), which only asks
whether it is set); it is never printed or logged.

The parts that decide what a message is and what an act does are plain
functions over duck-typed objects, so they are tested with fakes and no
network. The discord library is imported only where it is needed: main(),
and the reply reference.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import sys
import threading
import time
import uuid
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import discord_state as ds

APP_URL = os.environ.get("ASTRA_APP_URL", "http://127.0.0.1:5000")

# The log file. None until main() opens it, so a test that calls _log (deliver
# does) never writes into her real logs/ folder.
_LOG_PATH: Optional[str] = None
_LOG_LOCK = threading.Lock()
_LOG_MAX_BYTES = 5 * 1024 * 1024          # past this the file is moved to .1 and a new one begun


def default_log_path() -> str:
    """ASTRA_DISCORD_LOG if set ("0" turns the file off), else
    <repo>/logs/discord_bridge.log next to astra.log."""
    env = os.environ.get("ASTRA_DISCORD_LOG", "").strip()
    if env:
        return "" if env.lower() in ("0", "off", "no", "false") else env
    return os.path.join(ds.ROOT, "logs", "discord_bridge.log")


def open_log(path: Optional[str] = None) -> str:
    """Start appending every [DISCORD] line to a file. Returns the path, or
    '' when the file is off.

    Until 2026-10-05 the bridge's only record was its stdout. Morgan's message
    that day was ignored and nothing could say what the bridge had seen, so the
    whole incident had to be rebuilt from the mirror and the app's log."""
    global _LOG_PATH
    p = default_log_path() if path is None else str(path)
    _LOG_PATH = p or None
    return p


def _log_to_file(line: str) -> None:
    """One plain-ASCII line, appended. Never raises: a full disk or a locked
    file must not take the bridge down."""
    path = _LOG_PATH
    if not path:
        return
    try:
        text = time.strftime("[%Y-%m-%d %H:%M:%S] ") + " ".join(line.split())
        with _LOG_LOCK:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            try:
                if os.path.getsize(path) > _LOG_MAX_BYTES:
                    os.replace(path, path + ".1")
            except OSError:
                pass
            with open(path, "a", encoding="ascii", errors="replace") as fh:
                fh.write(text + "\n")        # errors="replace" above: whatever is not ASCII becomes ?
    except Exception:  # noqa: BLE001
        pass


def _log(msg: str) -> None:
    line = "[DISCORD] " + msg
    try:
        sys.stdout.write(time.strftime("[%H:%M:%S] ") + line + "\n")
        sys.stdout.flush()
    except Exception:  # noqa: BLE001 -- a closed or redirected stdout is not a reason to stop
        pass
    _log_to_file(line)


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


def row_from(message, me_id: int, allow: List[str], text_override: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """An inbox row for one message, or None when it is not hers to see.
    text_override (voice_start_sleep_r22_pkg): the plain voice-note fact that stands for an empty body."""
    author = getattr(message, "author", None)
    if author is None or int(getattr(author, "id", 0) or 0) == int(me_id):
        return None
    channel = getattr(message, "channel", None)
    if channel is None or not watched(channel, allow):
        return None
    # A system notice is not anyone's speech: for thread_created, discord.py puts
    # the thread's NAME in content. A message without a type (test fakes) is ordinary.
    mtype = getattr(message, "type", None)
    if mtype is not None and str(getattr(mtype, "name", mtype)).lower() not in ("default", "reply"):
        return None
    text = " ".join(str(getattr(message, "content", "") or "").split())
    if text_override is not None:
        text = " ".join(str(text_override).split())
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
    mention_ids: List[str] = []
    for u in mentions:
        if int(getattr(u, "id", 0) or 0) == int(me_id):
            continue
        uid = str(getattr(u, 'id', '') or '')
        if uid and uid not in mention_ids:
            mention_ids.append(uid)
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
    # A bot or webhook is mirrored but never put to her: two bots answering each
    # other's name would be a loop with no end.
    is_bot = bool(getattr(author, "bot", False) or getattr(message, "webhook_id", None))
    guild = getattr(message, 'guild', None) or getattr(channel, 'guild', None)
    guild_id = '' if is_dm else str(getattr(guild, 'id', '') or '')
    audience = []
    if is_dm:
        audience = sorted({str(getattr(u, 'id', '') or '')
                           for u in (list(getattr(channel, 'recipients', None) or []) + [author])
                           if getattr(u, 'id', None) and int(u.id) != int(me_id)})
    row = {
        "id": str(getattr(message, "id", "")),
        "channel": "DM" if is_dm else name,
        "channel_id": str(getattr(channel, "id", "") or ""),
        "guild_id": guild_id,
        "audience_ids": audience,
        "thread": thread,
        "author_id": str(getattr(author, "id", "") or ""),
        "author": str(getattr(author, "display_name", None) or getattr(author, "name", "") or "?"),
        "text": text[:2000],
        "ts": round(ts, 3),
        "reply_to": reply_to,
        "reply_to_author": reply_to_author,
        "mentions": others,
        "mention_ids": mention_ids,
        "mentions_me": bool(mentions_me or is_dm),
        "is_dm": bool(is_dm),
        "is_bot": is_bot,
    }
    try:   # build 161 ASTRA_PORTRAIT_AVATAR: the speaker's own avatar URL (a pointer; followed only after their recorded yes)
        import portrait_avatar as _pav
        _au = _pav.bridge_avatar_url(author)
        if _au:
            row["avatar_url"] = _au
    except Exception:  # noqa: BLE001
        pass
    # Only gateway metadata determines routing; names and message text do not.
    import dialogue_context as routing
    try:
        row.update(routing.metadata({'kind':'discord',
            'guild_id':guild_id, 'channel_id':row['channel_id'],
            'private':is_dm, 'audience_ids':audience}))
    except ValueError:
        # Keep incomplete historical/test source visible in the mirror, but
        # post_inbound will refuse a turn without usable stable routing IDs.
        pass
    return row


# Her app reads a turn that BEGINS with "[OVERRIDE]" or "[CRITICAL OVERRIDE]" as a command from Jasper,
# and with ASTRA_OVERRIDE_TOKEN unset it checks nothing else. From Discord that tag is a stranger's,
# so it is kept as what a person wrote.
_OVERRIDE_TAG = re.compile(r"^[\s*_~`>|]*(?:<@!?\d+>[\s*_~`>|]*)*\[\s*(?:critical\s+)?override\s*\]", re.IGNORECASE)


def defang_override(text: str) -> str:
    """The text as it is put to her: unchanged, unless it begins with an override tag (possibly behind
    markdown or a mention), in which case it is introduced as what the person wrote, so that her app
    reads a message and not a command. The words are all kept; she can see someone tried."""
    t = str(text or "")
    if _OVERRIDE_TAG.match(t):
        return "They wrote, in the form of a command that I do not take from Discord: " + t
    return t


def post_inbound(row: Dict[str, Any], url: str = APP_URL, timeout: float = 240.0) -> Dict[str, Any]:
    """Put a mention or a DM to her as a turn. Her app decides whether she is
    free; busy comes back as {"busy": true} and the bridge tries later."""
    body = json.dumps({**{k: row.get(k) for k in
                          ("id", "channel", "channel_id", "guild_id", "audience_ids", "author", "author_id", "text", "is_dm")},
                       **({"join_in": row["join_in"]} if row.get("join_in") else {}),
                       "dialogue_context": ds.row_context(row),
                       "text": defang_override(row.get("text"))}
                      ).encode("utf-8")
    req = urllib.request.Request(url.rstrip("/") + "/api/discord/inbound", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def ask_app(url: str = APP_URL, timeout: float = 900.0) -> Dict[str, Any]:
    """Ask her app to ask HER whether she wants to look at her Discord now:
    the dashboard button's endpoint. The app answers what happened, in
    "what": 'visited', 'no', 'nothing new', 'busy', 'in conversation',
    'occupied', 'still waking' ... The call lasts as long as her thinking
    does -- a yes is a whole visit -- hence the long timeout."""
    req = urllib.request.Request(url.rstrip("/") + "/api/discord/ask", data=b"{}",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


# ------------------------------------------------------------ who is spoken to
# Her name in the text is a way to speak to her, not only an @mention or a DM
# (2026-10-05: a stranger's "Hey Astra" was mirrored and never looked at).
NAMES = ("astra",)
NAME_LEAD_WORDS = 4       # her name this early in a message is speech TO her, even beside another @mention

_URL_RE = re.compile(r"(?:https?://|ftp://|www\.)\S+", re.I)
# Discord's own markup inside message.content: <@id> <@!id> <@&id> <#id>, and a
# custom emoji <:name:id> or <a:name:id> (an emoji named :astra: is not her name).
_MARKUP_RE = re.compile(r"<(?:@[!&]?\d+|#\d+|a?:\w+:\d+)>")
_WORD_SPLIT_RE = re.compile(r"[\s,;:!?()\[\]{}<>\"|*~]+")
_TRIM_RE = re.compile(r"^[\W_]+|[\W_]+$")        # whatever is not a letter or digit, off both ends
# curly quotes to straight; an ellipsis, an en dash and an em dash to a space, so a
# dash typed straight after her name does not glue the next word onto it (ordinals:
# this file stays ASCII)
_TYPO = {0x201C: 34, 0x201D: 34, 0x2018: 39, 0x2019: 39, 0x2026: 32, 0x2013: 32, 0x2014: 32}


def _words(text: str) -> List[str]:
    """The words of a message as a person counts them: URLs and Discord markup
    gone, whatever is not a letter or digit trimmed off the ends ('@Astra',
    'Astra.', an emoji stuck to her name). 'astra.py', 'ASTRA-main',
    'astra_bot' and 'Astraeus' stay ONE word each, which is why her name inside
    them is not her name."""
    t = _MARKUP_RE.sub(" ", _URL_RE.sub(" ", str(text or "")))
    out: List[str] = []
    for tok in _WORD_SPLIT_RE.split(t.translate(_TYPO)):
        tok = _TRIM_RE.sub("", tok)
        if tok:
            out.append(tok)
    return out


def _is_name(word: str, names: Iterable[str]) -> bool:
    w = word.lower()
    if w.endswith("'s"):
        w = w[:-2]                        # "Astra's room"
    return w in names


def continuing(row: Dict[str, Any], inbox_rows: Iterable[Dict[str, Any]],
               outbox_rows: Iterable[Dict[str, Any]], me_id: str = "",
               window_s: float = 300.0) -> bool:
    """Is this row the next line of a conversation she is in? She replied to
    this author in this channel within window_s before it, and no other
    human has spoken there since. Never a bot, a DM (already addressed), or
    a row that @mentions or replies to somebody else."""
    if row.get("is_bot") or row.get("is_dm"):
        return False
    author = str(row.get("author_id") or "")
    chan = str(row.get("channel_id") or "")
    if not author or not chan or (me_id and author == str(me_id)):
        return False
    if row.get("mentions") or str(row.get("reply_to_author") or "") not in ("", "me"):
        return False
    t_row = float(row.get("ts") or 0.0)
    by_id = {str(r.get("id")): r for r in inbox_rows}
    latest: Dict[str, Dict[str, Any]] = {}
    for r in outbox_rows:
        if r.get("oid"):
            latest.setdefault(str(r["oid"]), {}).update(r)
    last = 0.0
    for r in latest.values():
        if r.get("kind") != "reply" or r.get("status") == "failed":
            continue
        target = by_id.get(str(r.get("target") or ""))
        if (target is None or str(target.get("author_id") or "") != author
                or str(target.get("channel_id") or "") != chan):
            continue
        ts = float(r.get("ts") or 0.0)
        if ts <= t_row + 5.0:
            last = max(last, ts)
    if not last or t_row - last > window_s:
        return False
    for r in inbox_rows:
        if str(r.get("channel_id") or "") != chan or r.get("is_bot"):
            continue
        ts = float(r.get("ts") or 0.0)
        if last < ts < t_row and str(r.get("author_id") or "") not in (author, str(me_id or "")):
            return False
    return True


def addressed(row: Dict[str, Any], names: Iterable[str] = NAMES, mine: Iterable[str] = (),
              me_id: str = "", follow: bool = False) -> Tuple[bool, str]:
    """Is this row spoken TO her? (True, reason) or (False, '').

    reasons, strongest first:
      'dm'          a DM to her
      'mention'     an @mention of her (a reply that pings her is one)
      'reply_to_me' a reply to something she said. Her bridge only sees
                    reply_to_author when the library had the message cached,
                    so a reply to an id in `mine` (the Discord ids of what she
                    sent, from her outbox) is one too
      'name'        her name as a whole word, in the text. Counted when nobody
                    else was @mentioned or replied to, or when it comes in the
                    first four words ("Hey Astra, ...", "Astra, ..."): in
                    "<@Liam> did you see this? Astra would love it" the speaker
                    is talking to Liam about her

    Never: a bot or webhook, her own message (when me_id is given), an empty
    text. Her name inside another word (Astraeus, astra_bot), in a URL or a
    custom emoji does not count: the words are split first (_words)."""
    if not isinstance(row, dict) or row.get("is_bot"):
        return False, ""
    if me_id and str(row.get("author_id") or "") == str(me_id):
        return False, ""
    text = " ".join(str(row.get("text") or "").split())
    if not text:
        return False, ""
    if row.get("is_dm"):
        return True, "dm"
    if row.get("mentions_me"):
        return True, "mention"
    reply_author = str(row.get("reply_to_author") or "")
    reply_to = str(row.get("reply_to") or "")
    if reply_author == "me" or (reply_to and reply_to in {str(m) for m in mine}):
        return True, "reply_to_me"
    wanted = {str(n).strip().lower() for n in names if str(n).strip()}
    # ASTRA_ALIAS_ADDRESS (default 0): her names from her people book as well, and a message
    # that opens by speaking to someone else ("Jasper, did you see what Astra said") is to them.
    alias_on = ds.alias_address_on()
    if alias_on:
        wanted |= set(ds.her_names())
    words = _words(text)
    at = next((i for i, w in enumerate(words) if _is_name(w, wanted)), -1)
    opens_other = alias_on and ds.opens_to_someone_else(words, wanted)
    if at < 0:
        # 'continuing': see continuing(); never when spoken to somebody else.
        if follow and not (bool(row.get("mentions")) or reply_author not in ("", "me") or opens_other):
            return True, "continuing"
        return False, ""
    if opens_other and at >= 2 and words[at - 1].lower() not in ("and", "or"):
        return False, ""                     # "Jasper and Astra, ..." is still to her too
    # Someone else was spoken to: an @mention of them, or a reply to them (a
    # reply that does not ping carries no mention, so both are looked at).
    to_someone_else = bool(row.get("mentions")) or reply_author not in ("", "me")
    if at < NAME_LEAD_WORDS or not to_someone_else:
        return True, "name"
    return False, ""


# ---------------------------------------------------- putting it to her, safely
# One worker owns the retries: a mention that met a busy app used to be lost.
RETRY_BUDGET_S = 20 * 60.0                       # a row is put to her for this long, then it is let go
BUSY_DELAYS_S = (15.0, 30.0, 60.0, 90.0, 120.0)  # after each 'busy'; the last repeats
ERROR_DELAYS_S = (10.0, 30.0, 60.0, 120.0)       # after each transport error; a fifth one ends it
FLOOD_LIMIT = 6                                  # rows one author may put to her ...
FLOOD_WINDOW_S = 10 * 60.0                       # ... in this long
MAX_PENDING = 50                                 # rows waiting for her at once
CAP_HOLD_S = 120.0                               # a row waits this long, then looks again, while her hourly post cap is spent
CATCHUP_WINDOW_S = 3 * 3600.0                    # at start: unanswered rows this recent ...
CATCHUP_MAX = 5                                  # ... at most this many (the newest of them)
NUDGE_AFTER_TURN_S = 5 * 60.0                    # no ask this soon after a turn the worker gave her
NUDGE_RETRY_S = 120.0                            # an ask that found her not free is repeated this often ...
NUDGE_RETRY_FOR_S = 20 * 60.0                    # ... for this long
# What the app says when she was not free to be asked (and our word for an
# app that could not be reached). Not her choice, so the ask is tried again
# soon; the app refuses these before any model call.
_NOT_FREE = ("busy", "occupied", "in conversation", "still waking", "unreachable")


def _post_cap_used() -> bool:
    """Has she posted as often this hour as discord_state lets her? (Its own
    count and its own cap: the bridge does not keep a second one.) False when
    that cannot be read, so a broken read never stops her being spoken to."""
    try:
        return int(ds._posts_last_hour()) >= int(ds._cfg("max_posts_per_hour", 20))
    except ds.DiscordStateError:
        raise
    except Exception:  # noqa: BLE001
        return False


def retry_delay(busy_n: int) -> float:
    """Seconds to wait after the busy_n-th 'busy' (1-based): 15, 30, 60, 90,
    120, then 120 for as long as the budget lasts."""
    n = max(1, int(busy_n))
    return BUSY_DELAYS_S[min(n, len(BUSY_DELAYS_S)) - 1]


@dataclass(frozen=True)
class Settings:
    """Read once at bridge start (from the launcher's environment)."""
    # ASTRA_DISCORD_NUDGE: off unless it is '1'. Each ask is a whole think turn
    # every few minutes and she has mostly said no; turning it on is Jasper's
    # call. The class default is off too.
    nudge: bool = False
    nudge_s: float = 60.0         # ASTRA_DISCORD_NUDGE_S: quiet seconds after the last unaddressed row (least 5)
    nudge_gap_s: float = 600.0    # ASTRA_DISCORD_NUDGE_GAP_MIN (minutes): least time between asks (least 60 s)
    nudge_retry_s: float = NUDGE_RETRY_FOR_S   # ASTRA_DISCORD_NUDGE_RETRY_MIN (minutes): how long a not-free ask is repeated; 0 = one ask, then the gap

    @classmethod
    def from_env(cls, env: Optional[Dict[str, str]] = None) -> "Settings":
        env = os.environ if env is None else env

        def num(name: str, default: float) -> float:
            try:
                v = float(str(env.get(name, "")).strip() or default)
            except ValueError:
                return default
            # inf and nan are not numbers to use: float("inf") parses, and an
            # int() of it raised OverflowError at bridge start
            return v if (math.isfinite(v) and v >= 0.0) else default
        on = str(env.get("ASTRA_DISCORD_NUDGE", "0")).strip().lower() in ("1", "true", "yes", "on")
        # A floor on both, so a 0 typed for "no delay" cannot become an ask on every message.
        return cls(nudge=on, nudge_s=max(5.0, num("ASTRA_DISCORD_NUDGE_S", 60.0)),
                   nudge_gap_s=max(60.0, num("ASTRA_DISCORD_NUDGE_GAP_MIN", 10.0) * 60.0),
                   nudge_retry_s=num("ASTRA_DISCORD_NUDGE_RETRY_MIN", NUDGE_RETRY_FOR_S / 60.0) * 60.0)


class FloodGuard:
    """At most `limit` rows per author per `window_s` are put to her. One
    person who pastes a hundred lines that each say her name gets six turns,
    not a hundred; the rest stay in the mirror for her to read when she looks.
    A refused row is not counted, so the window frees up on its own."""

    def __init__(self, limit: int = FLOOD_LIMIT, window_s: float = FLOOD_WINDOW_S):
        self.limit, self.window_s = int(limit), float(window_s)
        self._seen: Dict[str, List[float]] = {}

    def allow(self, who: str, now: float) -> bool:
        for k in [k for k, v in self._seen.items() if not v or now - v[-1] >= self.window_s]:
            del self._seen[k]
        keep = [t for t in self._seen.get(who, []) if now - t < self.window_s]
        ok = len(keep) < self.limit
        if ok:
            keep.append(now)
        self._seen[who] = keep
        return ok


class Nudger:
    """When to ask her whether she wants to look at her Discord.

    Everything that is not addressed to her only waits in the mirror, and
    until 2026-10-05 only her own urge (at most one offer in 45 minutes) or a
    press of the dashboard button could make her look. So: when a human has
    written something not meant for her and the channel has been quiet for
    nudge_s, she is asked ONCE, then not again for gap_s. Whether she looks,
    and what she does there, is hers (the app asks her; a no is a no).

    The app refuses the ask without a model call while she is busy, occupied,
    in conversation with Jasper (5 minutes after he types) or still waking
    (10 minutes after every start of her app). Those are not her answer, so
    they are tried again every retry_s for retry_for_s -- longer than the
    waking clock, or a row that came just after a restart would never be
    asked about. Only a counted ask, or the end of that time, starts the gap.
    The app cannot see a Discord exchange as a conversation, so the bridge
    keeps idle_s of quiet after every turn it gave her itself.

    A clock-free state machine: every method takes `now`, so tests drive it
    with a fake clock."""

    def __init__(self, enabled: bool = True, debounce_s: float = 60.0, gap_s: float = 600.0,
                 retry_s: float = NUDGE_RETRY_S, retry_for_s: float = NUDGE_RETRY_FOR_S,
                 idle_s: float = NUDGE_AFTER_TURN_S):
        self.enabled = bool(enabled)
        self.debounce_s, self.gap_s = float(debounce_s), float(gap_s)
        self.retry_s, self.retry_for_s, self.idle_s = float(retry_s), float(retry_for_s), float(idle_s)
        self.pending: Dict[str, float] = {}      # channel -> when its latest unread human row came
        self.last_ask: Optional[float] = None    # when the last ask that counted finished
        self.last_turn: Optional[float] = None   # when the worker last gave her a turn
        self.retry_at = 0.0
        self._first: Optional[float] = None      # when the first not-free answer of this series came

    def note(self, channel: str, now: float) -> None:
        if self.enabled:
            self.pending[str(channel)] = float(now)

    def note_turn(self, now: float) -> None:
        """The worker has just given her an addressed row as a turn."""
        self.last_turn = float(now)

    def due_at(self) -> Optional[float]:
        """The earliest time an ask is allowed, or None when there is nothing to ask about."""
        if not self.enabled or not self.pending:
            return None
        at = min(self.pending.values()) + self.debounce_s
        if self.last_ask is not None:
            at = max(at, self.last_ask + self.gap_s)
        if self.last_turn is not None:
            at = max(at, self.last_turn + self.idle_s)
        return max(at, self.retry_at)

    def due(self, now: float) -> bool:
        at = self.due_at()
        return at is not None and now >= at

    def done(self, now: float, what: str, started: float) -> str:
        """The app has answered. 'deferred' when she was not free and the
        series has not run retry_for_s yet (asked again in retry_s), else
        'asked': the gap starts, and what was waiting when the ask began is
        dealt with. A row that came while the ask was running is still waiting."""
        if str(what) in _NOT_FREE:
            if self._first is None:
                self._first = float(now)
            if float(now) - self._first < self.retry_for_s:        # 0 = never repeated
                self.retry_at = float(now) + self.retry_s
                return "deferred"
        self._first, self.retry_at, self.last_ask = None, 0.0, float(now)
        for ch in [c for c, t in self.pending.items() if t <= started]:
            del self.pending[ch]
        return "asked"


def catchup_rows(rows: Iterable[Dict[str, Any]], answered: Iterable[str], now: float,
                 me_id: str = "", names: Iterable[str] = NAMES, mine: Iterable[str] = (),
                 known: Iterable[str] = (), window_s: float = CATCHUP_WINDOW_S,
                 limit: Optional[int] = CATCHUP_MAX) -> List[Dict[str, Any]]:
    """At start: the mirror's rows that were spoken to her, in the last
    window_s, that she never answered and that this process has not handled,
    at most `limit` of the NEWEST, in the order they were written (oldest
    first). Morgan's 14:35 row is one: the bridge that read it did not count
    her name as being spoken to. The newest, not the oldest: after a long
    outage the person still waiting is the one who wrote last, and answering
    three-hour-old rows while skipping the latest would be the wrong way round."""
    done, seen = {str(a) for a in answered}, {str(k) for k in known}
    # names is looked at once per row: a generator would be empty after the first
    mine, names = set(mine), tuple(names)
    out: List[Dict[str, Any]] = []
    for r in rows:
        rid = str(r.get("id") or "")
        if not rid or rid in done or rid in seen:
            continue
        try:
            age = float(now) - float(r.get("ts") or 0.0)
        except (TypeError, ValueError):
            continue
        if age > window_s:
            continue
        if addressed(r, names, mine, me_id)[0]:
            out.append(r)
    out.sort(key=lambda r: float(r.get("ts") or 0.0))
    return out if limit is None else (out[-int(limit):] if int(limit) > 0 else [])


def _my_sent_ids() -> set:
    """The Discord ids of what she sent (recorded on 'sent'): a reply to one of
    these is a reply to her even when the library did not resolve the message."""
    return {str(r.get("sent_id")) for r in ds.outbox() if r.get("sent_id")}


class _Item:
    """One addressed row on its way to her."""

    def __init__(self, row: Dict[str, Any], why: str, now: float, seq: int):
        self.row, self.why, self.seq = row, why, seq
        self.id = str(row.get("id") or "")
        self.queued_at = self.next_at = float(now)
        self.busy_n = self.err_n = 0
        self.empty_n = 0              # ASTRA_DISCORD_RETRY_EMPTY: tries after an empty answer
        self.held = False             # said once that her post cap is spent


def _un_mark(row: Dict[str, Any], why: str, now: Optional[float] = None) -> None:
    """ASTRA_DISCORD_UNANSWERED_MARK: keep a lost message durably (never raises, off = nothing)."""
    try:
        import unanswered as _un  # noqa: PLC0415
        _un.mark(row, why, now)
    except Exception:  # noqa: BLE001
        pass


def _who(row: Dict[str, Any]) -> str:
    where = "DM" if row.get("is_dm") else "#" + str(row.get("channel") or "?")
    return f"{str(row.get('author') or '?')[:40]} in {where}"


class Inbound:
    """The one worker between the bridge and her app: addressed rows are put to
    her (POST /api/discord/inbound) one at a time, and when nothing addressed
    is waiting, the nudge asks her to look (POST /api/discord/ask).

    ONE thread (run) serves everything, however many people write: a row waits
    in a bounded list with its own retry time, and step() does whatever is due.
    She thinks one thing at a time, and her app answers 'busy' to the rest, so
    a second thread would only add a second row of 'busy'.

    Everything outside the decision is injected -- post, ask, answered (her
    outbox), mine, post_cap (is her hourly post cap spent), clock, sleep, log
    -- so a test drives it with fakes and a clock it advances itself. step()
    is the whole logic; run() only sleeps."""

    def __init__(self, settings: Optional[Settings] = None, post: Optional[Callable] = None,
                 ask: Optional[Callable] = None, answered: Optional[Callable] = None,
                 mine: Optional[Callable] = None, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep, log: Optional[Callable] = None,
                 max_pending: int = MAX_PENDING, post_cap: Optional[Callable[[], bool]] = None):
        self.settings = settings or Settings()
        self._post = post or post_inbound
        self._ask = ask or ask_app
        self._answered = answered or ds.answered_ids
        self._mine = mine or _my_sent_ids
        self._cap_used = post_cap or _post_cap_used
        self._clock, self._sleep = clock, sleep
        self._say = log or _log
        self.max_pending = int(max_pending)
        self.names: Tuple[str, ...] = NAMES
        self.me_id = ""
        self.flood = FloodGuard()
        self.nudger = Nudger(self.settings.nudge, self.settings.nudge_s, self.settings.nudge_gap_s,
                             retry_for_s=self.settings.nudge_retry_s)
        self._lock = threading.RLock()
        self._pending: List[_Item] = []
        self._known: set = set()      # every id ever accepted into the queue: never accepted twice
        self._handled: set = set()    # the ones she was actually given (or had already answered)
        self._seq = 0
        self._stop = False

    # ------------------------------------------------------------ intake
    def identify(self, user) -> None:
        """Who she is on Discord (client.user), so her own rows are never put to her."""
        self.me_id = str(getattr(user, "id", "") or "")

    def known_ids(self) -> set:
        with self._lock:
            return set(self._known)

    def handled_ids(self) -> set:
        with self._lock:
            return set(self._handled)

    def pending_ids(self) -> List[str]:
        with self._lock:
            return [i.id for i in self._pending]

    def _my_ids(self) -> set:
        try:
            return {str(x) for x in (self._mine() or ())}
        except ds.DiscordStateError:
            raise
        except Exception:  # noqa: BLE001
            return set()

    def _answered_ids(self) -> set:
        try:
            return {str(x) for x in (self._answered() or ())}
        except ds.DiscordStateError:
            raise
        except Exception as e:  # noqa: BLE001
            self._say(f"could not read what she has answered ({type(e).__name__}); going on without it")
            return set()

    def _note_unread(self, row: Dict[str, Any], now: float) -> None:
        with self._lock:
            self.nudger.note(str(row.get("channel_id") or row.get("channel") or ""), now)

    def consider(self, row: Dict[str, Any]) -> str:
        """What one mirrored row is to her, and what is done about it. Returns
        'self', 'bot' (nothing: mirrored only), 'queued', 'dup', 'flood',
        'full' (put-to-her refused, see put) or 'unaddressed' (a human spoke
        to someone else: the nudge hears of it)."""
        if self.me_id and str(row.get("author_id") or "") == self.me_id:
            return "self"
        if row.get("is_bot"):
            return "bot"
        ok, why = addressed(row, self.names, self._my_ids(), self.me_id)
        if not ok and self._continuing(row):
            ok, why = addressed(row, self.names, self._my_ids(), self.me_id, follow=True)
        self._learned_shadow(row, ok, why)
        if ok:
            return self.put(row, why)
        _join = self._join_in(row)
        if _join:
            return self.put(dict(row, join_in=_join), "join_in " + _join)
        self._note_unread(row, self._clock())
        return "unaddressed"

    def _join_in(self, row: Dict[str, Any]) -> str:
        """ASTRA_JOIN_IN_TEXT (default 0): an unaddressed line that asks the whole room, or calls for help, may be put
        to her, at most once per ASTRA_JOIN_IN_GAP_S per channel. '' = stay quiet (always, with the switch off)."""
        if os.environ.get("ASTRA_JOIN_IN_TEXT", "0").strip().lower() not in ("1", "on", "yes", "true"):
            return ""
        try:
            import group_social as gs  # noqa: PLC0415
            if not gs.classify(row.get("text")):
                return ""
            if self._clock() - float(row.get("ts") or 0.0) > 300.0:
                return ""                       # an old line is not joined
            if getattr(self, "_join_gate", None) is None:
                self._join_gate = gs.Gate(self._clock)
            chan = str(row.get("channel_id") or "")
            last = gs.last_spoke_in_channel(chan, ds.inbox(), ds.outbox())
            why = gs.decide_row(row, last_spoke=last, gate=self._join_gate, me_id=self.me_id)
            if why:
                self._join_gate.note(chan)
            return why
        except Exception as _je:  # noqa: BLE001
            self._say(f"join-in check skipped: {_je}")
            return ""

    def _continuing(self, row: Dict[str, Any]) -> bool:
        """continuing() on the mirror. Off with ASTRA_DISCORD_CONTINUING=0;
        the window is ASTRA_DISCORD_CONTINUING_S (300 s)."""
        if os.environ.get("ASTRA_DISCORD_CONTINUING", "1") != "1":
            return False
        try:
            window = float(os.environ.get("ASTRA_DISCORD_CONTINUING_S", "300"))
        except ValueError:
            window = 300.0
        try:
            return continuing(row, ds.inbox(), ds.outbox(), self.me_id, window)
        except Exception as _ce:  # noqa: BLE001
            self._say(f"continuing check skipped: {_ce}")
            return False

    def _learned_shadow(self, row: Dict[str, Any], ok: bool, why: str) -> None:
        """ASTRA_ADDRESSEE_LEARNED_SHADOW / ASTRA_SPEAK_LEARNED_SHADOW (default 0, only "1" turns on): write one
        log line of numbers (never the text) beside what the rules decided. Changes nothing, never raises."""
        if (os.environ.get("ASTRA_ADDRESSEE_LEARNED_SHADOW", "0") != "1"
                and os.environ.get("ASTRA_SPEAK_LEARNED_SHADOW", "0") != "1"):
            return
        try:
            if row.get("is_dm"):
                return                          # a DM is hers by rule; the models never see it
            import learned_social as _ls  # noqa: PLC0415
            text = row.get("text")
            _ls.shadow_addressee("text", text, row.get("id"), row.get("channel_id"), ok, why,
                                 mentions_me=bool(row.get("mentions_me")))
            aimed_elsewhere = bool(row.get("mentions")) or str(row.get("reply_to_author") or "") not in ("", "me")
            if not ok and not aimed_elsewhere and _ls.speak_on():
                import group_social as _gs  # noqa: PLC0415
                ctx = _ls.text_context(row, ds.inbox(), ds.outbox())
                _ls.shadow_speak("text", text, row.get("id"), row.get("channel_id"), _gs.classify(text), ctx)
        except Exception:  # noqa: BLE001
            pass

    def put(self, row: Dict[str, Any], why: str = "") -> str:
        """Queue one addressed row. 'queued', 'dup' (this process has had it
        already: delivered at most once), 'full' or 'flood'. The last two leave
        the row in the mirror and tell the nudge, so she may still read it."""
        now = self._clock()
        rid = str(row.get("id") or "")
        if not rid:
            return "bad"
        with self._lock:
            if rid in self._known:
                return "dup"
            if len(self._pending) >= self.max_pending:
                self._say(f"queue full ({self.max_pending}): {_who(row)} is left for her to find")
                self._note_unread(row, now)
                return "full"
            if not self.flood.allow(str(row.get("author_id") or row.get("author") or ""), now):
                self._say(f"{_who(row)}: already {self.flood.limit} put to her in "
                          f"{self.flood.window_s / 60:.0f} min; this one is skipped (it stays in her mirror)")
                self._note_unread(row, now)
                return "flood"
            self._known.add(rid)
            self._seq += 1
            self._pending.append(_Item(row, why, now, self._seq))
        self._say(f"addressed to her ({why or '?'}): {_who(row)} -> queued")
        return "queued"

    def catch_up(self, rows: Iterable[Dict[str, Any]]) -> List[str]:
        """At start: queue what was spoken to her in the last 3 hours and never
        answered. Returns what put() said for each, oldest first. Of more than
        CATCHUP_MAX the NEWEST are taken; the older ones stay in her mirror
        for her next look (and tell the nudge, when that is on)."""
        now = self._clock()
        mine = self._my_ids()
        want = catchup_rows(rows, self._answered_ids(), now, self.me_id, self.names,
                            mine, self.known_ids(), limit=None)
        skip, take = want[:-CATCHUP_MAX], want[-CATCHUP_MAX:]     # want is oldest first
        got = [self.put(r, "catch-up, " + addressed(r, self.names, mine, self.me_id)[1])
               for r in take]
        for r in skip:
            self._note_unread(r, now)
        self._say(f"catch-up: {len(want)} unanswered row(s) spoken to her in the last "
                  f"{CATCHUP_WINDOW_S / 3600:.0f} h"
                  + (f"; the {len(skip)} older than the newest {CATCHUP_MAX} left to her next look" if skip else ""))
        return got

    # ------------------------------------------------------------ the work
    def step(self) -> Optional[float]:
        """Do whatever is due now: one attempt at the earliest due row, else the
        nudge (only when no addressed row is waiting: a mention comes first).
        Returns the seconds until something is next due -- 0.0 straight after
        work -- or None when there is nothing at all to wait for."""
        now = self._clock()
        item = None
        with self._lock:
            due = [i for i in self._pending if i.next_at <= now]
            if due:
                item = min(due, key=lambda i: (i.next_at, i.seq))
        if item is not None:
            self._attempt(item, now)
            return 0.0
        with self._lock:
            go = (not self._pending) and self.nudger.due(now)
        if go:
            self._run_nudge(now)
            return 0.0
        with self._lock:
            times = [i.next_at for i in self._pending]
            at = None if self._pending else self.nudger.due_at()
            if at is not None:
                times.append(at)
        return max(0.0, min(times) - now) if times else None

    def _drop(self, item: _Item) -> None:
        with self._lock:
            if item in self._pending:
                self._pending.remove(item)

    def _give_up(self, item: _Item, why: str) -> None:
        self._drop(item)
        self._say(f"gave up putting {_who(item.row)} to her ({why}; {item.busy_n} busy, "
                  f"{item.err_n} error(s)); it stays in her mirror")
        self._note_unread(item.row, self._clock())
        _un_mark(item.row, f"given up: {why}", self._clock())

    def _attempt(self, item: _Item, now: float) -> None:
        try:
            already_answered = item.id in self._answered_ids()
        except ds.DiscordStateError as exc:
            self._failed(item, exc)
            return
        if already_answered:
            # Her own visit already replied; a second turn would be a second reply.
            self._drop(item)
            with self._lock:
                self._handled.add(item.id)
            self._say(f"{_who(item.row)}: she has already answered it; not put to her")
            return
        if now - item.queued_at > RETRY_BUDGET_S:
            self._give_up(item, f"older than {RETRY_BUDGET_S / 60:.0f} min")
            return
        try:
            spent = bool(self._cap_used())
        except ds.DiscordStateError as exc:
            self._failed(item, exc)
            return
        except Exception:  # noqa: BLE001
            spent = False
        if spent:
            # Her hourly post cap is used up: a turn now would be thought and its reply
            # dropped (reply() queues nothing past the cap, yet the app answers
            # {"answered": true}). The row waits for the cap, inside the retry budget.
            if not item.held:
                item.held = True
                self._say(f"{_who(item.row)}: her hourly post cap is used; holding it, "
                          f"looking again every {CAP_HOLD_S:.0f}s")
            self._later(item, now, CAP_HOLD_S)
            return
        _comp = None
        _row_for_her = item.row
        try:   # D2 / D4: lost messages put back in front of her; her own line to the same person (both off = nothing)
            import unanswered as _un  # noqa: PLC0415
            if _un.mark_on():
                _comp = _un.compose(item.row, now)
                if _comp["text"] != str(item.row.get("text") or ""):
                    _row_for_her = dict(item.row, text=_comp["text"])
                if _comp["tell"]:
                    try:
                        import discord_state as _dsx  # noqa: PLC0415
                        _sent = _dsx.reply(item.id, _un.LINE, context=_dsx.row_context(item.row))
                        if "is queued to send" in str(_sent):
                            _un.mark_told([r.get("id") for r in _comp["tell"]])
                            self._say(f"{_who(item.row)}: her line about the lost reply is queued")
                        else:
                            self._say(f"{_who(item.row)}: her line about the lost reply was not queued ({str(_sent)[:80]})")
                    except Exception as _te:  # noqa: BLE001
                        self._say(f"{_who(item.row)}: her line about the lost reply failed ({type(_te).__name__})")
        except Exception:  # noqa: BLE001
            _comp = None
            _row_for_her = item.row
        try:
            out = self._post(_row_for_her)
            if not isinstance(out, dict):
                raise ValueError("her app did not answer with a JSON object")
        except Exception as e:  # noqa: BLE001
            self._failed(item, e)
            return
        t = self._clock()
        if out.get("busy"):
            item.busy_n += 1
            delay = retry_delay(item.busy_n)
            if self._later(item, t, delay):
                self._say(f"{_who(item.row)}: she is busy ({out.get('reason') or '?'}); "
                          f"again in {delay:.0f}s (try {item.busy_n})")
            return
        _lost = False
        try:   # D1 / D3: why an answer was empty, and one more try (at most 2, inside the retry budget)
            import unanswered as _un  # noqa: PLC0415
            _lost = _un.lost(out)
            if _un.why_log_on() and not out.get("answered"):
                self._say(f"{_who(item.row)}: no answer of hers, why={out.get('why') or 'not reported'}")
            if _lost and _un.retry_on() and item.empty_n < 2:
                item.empty_n += 1
                delay = retry_delay(item.empty_n)
                if self._later(item, t, delay):
                    self._say(f"{_who(item.row)}: her answer came out empty; again in {delay:.0f}s (retry {item.empty_n} of 2)")
                return
        except Exception:  # noqa: BLE001
            _lost = False
        self._drop(item)
        with self._lock:
            self.nudger.note_turn(t)               # she was given a turn: the nudge stays quiet a while
        if out.get("answered") and out.get("queued") is False:
            # She answered and nothing was queued (the cap ran out, or the row is not in
            # her mirror). That is NOT answered: it stays in the mirror for her own look.
            self._say(f"put to her: {_who(item.row)} -> she answered but nothing was queued "
                      f"(her hourly post cap, or the row is not in her mirror); it stays in her mirror")
            self._note_unread(item.row, t)
            _un_mark(item.row, "answered but nothing queued", t)
            return
        with self._lock:
            self._handled.add(item.id)
        if out.get("answered"):
            self._say(f"put to her: {_who(item.row)} -> answered")
            if _comp:
                try:
                    import unanswered as _un  # noqa: PLC0415
                    _un.clear(_comp["same"])
                    _un.mark_shown(_comp["others"])
                except Exception:  # noqa: BLE001
                    pass
        else:
            self._say(f"put to her: {_who(item.row)} -> no answer of hers, nothing queued")
            self._note_unread(item.row, t)
            if _lost:
                _un_mark(item.row, str(out.get("why") or "empty"), t)

    def _later(self, item: _Item, t: float, delay: float) -> bool:
        """Try this row again in `delay` seconds: True. When that would be
        past its 20 minutes, it is given up NOW and False comes back (the
        check at the start of an attempt alone gave up at 21 min)."""
        if t + delay - item.queued_at > RETRY_BUDGET_S:
            self._give_up(item, f"no try left inside {RETRY_BUDGET_S / 60:.0f} min")
            return False
        item.next_at = t + delay
        return True

    def _failed(self, item: _Item, e: BaseException) -> None:
        code = getattr(e, "code", None)
        if isinstance(code, int) and 400 <= code < 500:
            self._give_up(item, f"her app refused it, HTTP {code}")
            return
        item.err_n += 1
        # A 5xx can come AFTER she thought the turn through, and another try may
        # think it all again, so a server error is tried once more, not four times.
        server = isinstance(code, int) and code >= 500
        if item.err_n > (1 if server else len(ERROR_DELAYS_S)):
            self._give_up(item, f"her app failed {item.err_n} times, the last HTTP {code}" if server else
                          f"{item.err_n} transport errors, the last {type(e).__name__}")
            return
        delay = ERROR_DELAYS_S[item.err_n - 1]
        if self._later(item, self._clock(), delay):
            self._say(f"could not reach her app for {_who(item.row)} ({type(e).__name__}: {str(e)[:80]}); "
                      f"again in {delay:.0f}s (try {item.err_n})")

    def _run_nudge(self, now: float) -> None:
        detail = ""
        try:
            out = self._ask()
            what = str(out.get("what") or out.get("error") or "?") if isinstance(out, dict) else "?"
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "code", None)
            if isinstance(code, int) and 400 <= code < 500:
                what = f"refused, HTTP {code}"          # her app will not take it: not worth repeating
            else:
                what = "unreachable"                    # her app is down or restarting: try again soon
                detail = f" ({type(e).__name__}: {str(e)[:80]})"
        t = self._clock()
        with self._lock:
            how = self.nudger.done(t, what, now)
        self._say(f"asked her whether she wants to look: {what}{detail}"
                  + (f"; again in {self.nudger.retry_s:.0f}s" if how == "deferred" else ""))

    def run(self) -> None:
        """The worker thread's loop. Sleeps in slices of at most a second, so a
        row that arrives is attempted within a second."""
        while not self._stop:
            try:
                wait = self.step()
            except Exception as e:  # noqa: BLE001
                self._say(f"worker: {type(e).__name__}: {str(e)[:100]}")
                wait = 5.0
            if self._stop:
                break
            self._sleep(0.01 if wait == 0.0 else (1.0 if wait is None else min(max(wait, 0.05), 1.0)))

    def stop(self) -> None:
        self._stop = True


async def handle_reaction(payload, user) -> str:
    """One raw reaction from the gateway -> discord_state.note_reaction. Never raises."""
    try:
        me = str(getattr(user, "id", "") or "")
        member = getattr(payload, "member", None)
        row = {"user_id": str(getattr(payload, "user_id", "") or ""),
               "message_id": str(getattr(payload, "message_id", "") or ""),
               "emoji": str(getattr(payload, "emoji", "") or ""),
               "channel_id": str(getattr(payload, "channel_id", "") or ""),
               "guild_id": str(getattr(payload, "guild_id", "") or ""),
               "user_name": str(getattr(member, "display_name", "") or "") if member is not None else ""}
        return await asyncio.to_thread(ds.note_reaction, row, me)
    except Exception as e:  # noqa: BLE001
        _log(f"could not note a reaction: {type(e).__name__}: {str(e)[:100]}")
        return "error"


async def handle_message(message, user, allow: List[str], inbound: Inbound) -> Optional[str]:
    """One message from the gateway: mirror it, then decide what it is to her.
    Returns what became of it (for the tests), or None when it is not hers to
    see. The mirror write comes first and is never skipped: whatever the worker
    does, her visit can still read it."""
    inbound.identify(user)
    _file_text = None
    _inbox_on = os.environ.get('ASTRA_FILE_INBOX_DISCORD', '0').strip() == '1'
    _arrival_on = os.environ.get('ASTRA_FILE_ARRIVAL_EVENT', '0').strip() == '1'
    _caption = str(getattr(message, 'content', '') or '')
    if _inbox_on and (_arrival_on or not _caption.strip()):
        import file_tools as _ft
        try:
            _saved = await _ft.discord_inbox_note(message, _ft.workspace_dir())
        except Exception as _fte:
            _log(f'file inbox: {type(_fte).__name__}: {str(_fte)[:120]}')
            _saved = None
        import file_arrival as _fa
        if os.environ.get(_fa.ARRIVAL_TURN, "0").strip() == "1":
            _file_text = _fa.captionless_arrival_text(_saved, _caption, arrival_on=_arrival_on)
        else:
            _file_text = _fa.speech_override(_saved, _caption, _arrival_on)
    row = row_from(message, int(user.id), allow, text_override=_file_text)
    if row is None and _vn_in_on():
        row = await _voice_note_row(message, user, allow)   # voice_start_sleep_r22_pkg (ASTRA_DISCORD_VOICE_NOTES_IN)
    if row is None:
        return None
    try:
        ds.append_inbox(row)
    except Exception as e:  # noqa: BLE001
        _log(f"could not mirror a message: {type(e).__name__}: {str(e)[:100]}")
    try:
        _routed = await asyncio.to_thread(inbound.consider, row)
    except Exception as e:  # noqa: BLE001
        _log(f"could not route a message: {type(e).__name__}: {str(e)[:100]}")
        return "error"
    try:
        import file_arrival as _fa_route
        _fa_route.log_arrival_turn_route(_routed, locals().get("_caption", ""), locals().get("_saved"))
    except Exception:
        pass
    return _routed


def _vn_in_on() -> bool:
    return os.environ.get("ASTRA_DISCORD_VOICE_NOTES_IN", "0") == "1"


def _vn_out_on() -> bool:
    return os.environ.get("ASTRA_DISCORD_VOICE_NOTES_OUT", "0") == "1"


async def _voice_note_row(message, user, allow: List[str]) -> Optional[Dict[str, Any]]:
    """voice_start_sleep_r22_pkg (ASTRA_DISCORD_VOICE_NOTES_IN, only "1"): a voice note has no text,
    so row_from dropped it. Its row: the same routing, text = '[voice note from X, 12 s, transcribed]: ...'."""
    try:
        import voice_notes as vn  # noqa: PLC0415
        att = vn.voice_attachment(message)
        if att is None:
            return None
        probe = row_from(message, int(user.id), allow, text_override="[voice note]")
        if probe is None:          # not hers to see (her own, an unwatched channel, a system notice)
            return None
        size = int(getattr(att, "size", 0) or 0)
        if size > vn.MAX_NOTE_BYTES:
            text, secs, problem = "", float(getattr(att, "duration", 0) or 0), (
                f"the file is {size // 1048576} MB, over the {vn.MAX_NOTE_BYTES // 1048576} MB limit")
        else:
            data = await att.read()
            t0 = time.time()
            text, secs, problem = await asyncio.to_thread(vn.transcribe, data, None, [probe.get("author")])
            _log(f"voice note {getattr(message, 'id', '?')}: {secs:.1f} s audio, "
                 f"{'transcribed' if not problem else 'not transcribed: ' + problem} in {time.time() - t0:.1f} s")
        if not secs:
            secs = float(getattr(att, "duration", 0) or 0)
        row = row_from(message, int(user.id), allow,
                       text_override=vn.row_text(probe.get("author"), secs, text, problem))
        if row is not None:
            row["voice_note"] = {"seconds": round(float(secs or 0), 1),
                                 "transcribed": bool(text) and not (problem and not problem.startswith("only"))}
        return row
    except Exception as e:  # noqa: BLE001 - as before: a voice note that cannot be read is not mirrored
        _log(f"voice note not read: {type(e).__name__}: {str(e)[:100]}")
        return None


async def _send_words(client, channel, text: str, reference=None):
    """voice_start_sleep_r22_pkg: (sent, sent_id, how). Off, or no [voice note] marker: channel.send as before."""
    if not _vn_out_on():
        sent = await channel.send(text, reference=reference) if reference is not None else await channel.send(text)
        return sent, str(getattr(sent, "id", "") or ""), ""
    import voice_notes as vn  # noqa: PLC0415
    return await vn.send_choice(client, channel, text, reference=reference, log=_log)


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


def _dm_failure(e: BaseException) -> str:
    """Why a private message did not go, in plain words. Their DMs being closed
    is the ordinary one: Discord answers Forbidden (HTTP 403, code 50007) when
    the person takes no DMs from server members or has blocked her. She reads
    this sentence (missed_block), and 'Forbidden' alone says nothing."""
    name, status, code = type(e).__name__, getattr(e, "status", None), getattr(e, "code", None)
    # Discord's own brakes on a bot that opens direct messages come FIRST: 429
    # (rate limited), 40003 (opening DMs too fast) and 40002 (the account must be
    # verified -- a 403 like the closed door, but it is HER account that is
    # restricted, not their DMs). Not the person's doing, so no one is marked
    # closed; discord_state stops every private message for hours when it reads
    # these words.
    if status == 429 or code in (40002, 40003):
        return f"Discord says I am sending private messages too fast or restricted (code {code or status})"
    # Closed is Discord's 50007 ("cannot send messages to this user"). A 403 with
    # no code (discord.Forbidden built from a bare message) is read the same
    # way, but a 403 that carries another code (missing access, 50013, ...) is
    # not their DMs being closed and is not reported as that: she would learn a
    # rule that is not the one that stopped her, and discord_state would not
    # knock again for a week. Short on purpose: she reads it whole (missed_block).
    if code == 50007 or (not code and (name == "Forbidden" or status == 403)):
        return "their DMs are closed to me (Forbidden)"
    if name == "NotFound" or status == 404:
        return "there is no such Discord account any more (NotFound)"
    return f"{name}: {str(e)[:120]}"


DM_STALE_S = 15 * 60.0           # a private message queued longer ago than this is not sent
_DM_SENT: set = set()            # the oids this process has sent: a private message goes out once, never twice
_ACT_SENT: Dict[str, str] = {}    # confirmed transport receipts, including ones awaiting disk repair


def _delivery_scope(row: Dict[str, Any]):
    """Exact mirrored target plus ID route; legacy names are never a route."""
    import dialogue_context as routing
    recorded = row.get('dialogue_context')
    scope = routing.normalize(recorded) if recorded is not None else None
    kind = row.get('kind')
    if scope is not None:
        if scope['kind'] != 'discord':
            raise ValueError('not a Discord scope')
        if row.get('dialogue_scope') is not None and row['dialogue_scope'] != routing.scope_key(scope):
            raise ValueError('scope digest changed')
    if kind == 'dm':
        if scope is not None and (not scope['private'] or scope['audience_ids'] != [str(row.get('target') or '')]
                or (row.get('channel_id') and str(row['channel_id']) != scope['channel_id'])):
            raise ValueError('private recipient changed')
        return scope  # Operator-originated DM remains an exact account-ID act.
    if kind in ('reply','react'):
        target_id = str(row.get('target') or '')
        target = ds.resolve_id(target_id)
        if (target is None or str(target.get('id') or '') != target_id
                or target.get('is_bot') or not str(target.get('author_id') or '').isdigit()):
            raise ValueError('no exact human mirrored target')
        target_scope = ds.row_context(target)
        if scope is None:
            scope = target_scope
        elif not routing.matches(target_scope, scope):
            raise ValueError('message audience changed')
    elif kind == 'post':
        if scope is None:
            scope = ds.row_context({'channel_id':row.get('channel_id'),
                                    'guild_id':row.get('guild_id'), 'is_dm':False})
        if scope['private']:
            raise ValueError('post requires a server room')
    else:
        raise ValueError('unknown act')
    if (str(row.get('channel_id') or '') != scope['channel_id']
            or (row.get('guild_id') and str(row['guild_id']) != scope['guild_id'])):
        raise ValueError('channel changed')
    return scope


def _delivery_route_problem(row: Dict[str, Any]) -> str:
    """Refuse ambiguous legacy acts and changed typed routes before transport."""
    try:
        _delivery_scope(row)
    except (ValueError, TypeError, KeyError):
        return 'queued act routing disagrees with its conversation context; nothing sent'
    return ''


def _private_delivery_problem(row: Dict[str, Any], scope=None) -> str:
    if row.get('kind') != 'dm' and not (scope and scope['private']):
        return ''
    if not ds.dm_on():
        return 'private messages are switched off (ASTRA_DISCORD_DM)'
    age = ds._beat_age(row)
    if age is None:
        return 'invalid admission time on this private message; nothing sent'
    if age > DM_STALE_S:
        return (f'it waited {int(age // 60)} minutes to be sent, too long for a private message; '
                'I write it again if I still mean it')
    audience = scope['audience_ids'] if scope else [str(row.get('target') or '')]
    for uid in audience:
        stop = ds._private_stop_problem(uid)
        if stop:
            return stop
    return ''


def _channel_route_problem(client, channel, scope) -> str:
    if str(getattr(channel, 'id', '') or '') != scope['channel_id']:
        return 'queued act routing disagrees with the actual channel; nothing sent'
    if not scope['private']:
        valid = str(getattr(getattr(channel, 'guild', None), 'id', '') or '') == scope['guild_id']
    else:
        recipients = getattr(channel, 'recipients', None)
        if recipients is None:
            recipient = getattr(channel, 'recipient', None)
            recipients = [recipient] if recipient is not None else []
        me = str(getattr(getattr(client, 'user', None), 'id', '') or '')
        audience = sorted({str(getattr(person, 'id', '') or '') for person in recipients
                           if str(getattr(person, 'id', '') or '') != me})
        valid = (getattr(channel, 'guild', None) is None and audience == scope['audience_ids'])
    return '' if valid else 'queued act routing disagrees with the actual audience; nothing sent'


def _record_sent(oid: str, sent_id: str, how: str = "") -> None:
    """A completed transport remains sent even if its retained receipt fails.
    how (voice_start_sleep_r22_pkg): 'sent as a voice note, 8 s' and the like, kept as the receipt's reason."""
    for attempt in (1, 2):
        try:
            if how:
                ds.mark(oid, "sent", how, sent_id=sent_id)
            else:
                ds.mark(oid, "sent", sent_id=sent_id)
            return
        except Exception as exc:  # noqa: BLE001
            _log(f"act {oid} went out; its record failed (try {attempt}): {type(exc).__name__}")


async def _deliver_dm(client, row: Dict[str, Any], *, lifecycle=None) -> None:
    """Send one private message: row['target'] is the user's Discord id.

    Not the channel path of every other act: a DM has no channel_id until
    Discord opens one, and user.send() opens it. The user comes from the cache
    (get_user), else one request (fetch_user). Two checks before the send,
    although discord_state.message() made them already, because her book can
    be stale: the account is not her own, and not a bot (a bot that answered
    her would be a loop with no end, which is also why a bot's rows are never
    put to her). What the log keeps is that it went and to whom, not the
    words: the words are in her outbox, and a log file is read by more people
    than a private message is meant for."""
    oid, who = str(row.get("oid") or ""), str(row.get("person") or "someone")
    text = str(row.get("text") or "")
    if oid in _DM_SENT:        # it went; only its record is missing (see below). Not again.
        _record_sent(oid, _ACT_SENT.get(oid, ""))
        return

    def fail(reason: str, detail: str = "") -> None:
        ds.mark(oid, "failed", reason)
        _log(f"failed dm to {who[:40]} ({oid}): {detail or reason}")

    problem = _delivery_route_problem(row)
    if problem:
        fail(problem)
        return
    if lifecycle is not None and await lifecycle.check():
        return

    # Whatever is in the outbox file is what would be sent, so the bridge
    # keeps two rules of its own. The switch: ASTRA_DISCORD_DM=0 in THIS shell
    # stops a private message that was queued before the app was restarted
    # without the tool. The clock: a private message is for the moment she
    # wrote it in; one that waited because the bridge was down is for a moment
    # that has gone (a person, a reason, a time), so it is not sent.
    problem = _private_delivery_problem(row, _delivery_scope(row))
    if problem:
        fail(problem)
        return
    try:
        uid = int(str(row.get("target") or "0") or 0)
    except ValueError:
        uid = 0
    if uid <= 0:
        fail("no Discord user id on this private message")
        return
    if not text.strip():
        fail("nothing to say: the private message was empty")
        return
    me = getattr(getattr(client, "user", None), "id", None)
    if me is not None and int(me) == uid:
        fail("that account is my own; a private message is for someone else")
        return
    try:
        user = client.get_user(uid)
        if user is None:
            user = await client.fetch_user(uid)
        if getattr(user, "bot", False):
            fail("that account is a bot; I do not message bots")
            return
        if lifecycle is not None and await lifecycle.check():
            return
        # Lookup awaited the gateway; intent and the local off switch may
        # have changed while it was in flight. Recheck before the send starts.
        problem = _private_delivery_problem(row, _delivery_scope(row))
        if problem:
            fail(problem)
            return
        _how = ""
        if _vn_out_on() and __import__("voice_notes").split_marker(text)[0]:   # voice_start_sleep_r22_pkg
            _dmc = getattr(user, "dm_channel", None) or await user.create_dm()
            sent, _sid, _how = await _send_words(client, _dmc, text)
            if sent is None:
                sent = type("_Sent", (), {"id": _sid})()
        else:
            sent = await user.send(text)
    except Exception as e:  # noqa: BLE001
        fail(_dm_failure(e), f"{type(e).__name__}: {str(e)[:120]}")
        return
    # It is out. From here nothing may record it as failed (she would be told it
    # did not go out, and send it again) and nothing may send it again: if the
    # record cannot be written it is tried once more, then left, and this process
    # will not send that oid twice.
    _DM_SENT.add(oid)
    # The id of what she sent: her own message comes back from the gateway as
    # an event, and row_from drops it (her own id), so it is never put to her.
    _ACT_SENT[oid] = str(getattr(sent, "id", "") or "")
    if _how:
        _record_sent(oid, _ACT_SENT[oid], _how)
        _log(f"sent dm to {who[:40]} ({len(text)} characters; {_how})")
        return
    _record_sent(oid, _ACT_SENT[oid])
    _log(f"sent dm to {who[:40]} ({len(text)} characters)")


async def deliver(client, row: Dict[str, Any], *, lifecycle=None) -> None:
    """Send one queued act and mark it. client is duck-typed: get_channel(id)
    -> channel with send(text, reference=ref) and, for a react,
    fetch_message(id) -> a message with add_reaction(emoji); for a dm,
    get_user(id) or fetch_user(id) -> a user with send(text)."""
    oid = str(row.get("oid") or "")
    if oid in _ACT_SENT:
        _record_sent(oid, _ACT_SENT[oid])
        return
    problem = _delivery_route_problem(row)
    if problem:
        ds.mark(oid, 'failed', problem)
        return
    if row.get("kind") == "dm":
        await _deliver_dm(client, row, lifecycle=lifecycle)
        return
    if lifecycle is not None and await lifecycle.check():
        return
    try:
        scope = _delivery_scope(row)
        problem = _private_delivery_problem(row, scope)
        if problem:
            ds.mark(oid, 'failed', problem)
            return
        channel = client.get_channel(int(row.get("channel_id") or 0)) if row.get("channel_id") else None
        if channel is None and row.get("kind") in ("reply", "react") and row.get("channel_id"):
            channel = await client.fetch_channel(int(row["channel_id"]))
        if channel is None:
            ds.mark(oid, "failed", "no such channel: " + str(row.get("channel") or row.get("channel_id")))
            return
        kind = row.get("kind")
        sent = None
        _how = ""
        if lifecycle is not None and await lifecycle.check():
            return
        problem = _channel_route_problem(client, channel, scope) or _private_delivery_problem(row, scope)
        if problem:
            ds.mark(oid, 'failed', problem)
            return
        if kind in ("reply", "post") and _vn_out_on():   # voice_start_sleep_r22_pkg (ASTRA_DISCORD_VOICE_NOTES_OUT)
            sent, _sid, _how = await _send_words(client, channel, str(row.get("text") or ""),
                                                 _reply_reference(row) if kind == "reply" else None)
            if sent is None:
                sent = type("_Sent", (), {"id": _sid})()
        elif kind == "reply":
            sent = await channel.send(str(row.get("text") or ""),
                                      reference=_reply_reference(row))
        elif kind == "post":
            sent = await channel.send(str(row.get("text") or ""))
        elif kind == "react":
            msg = await channel.fetch_message(int(row["target"]))
            if lifecycle is not None and await lifecycle.check():
                return
            problem = _channel_route_problem(client, channel, scope) or _private_delivery_problem(row, scope)
            if problem:
                ds.mark(oid, 'failed', problem)
                return
            await msg.add_reaction(str(row.get("text") or ""))
        else:
            ds.mark(oid, "failed", "unknown act " + str(kind))
            return
    except Exception as e:  # noqa: BLE001
        try:
            ds.mark(oid, "failed", f"{type(e).__name__}: {str(e)[:120]}")
        except Exception as record_error:  # noqa: BLE001
            _log(f"failed act {oid}; its record failed: {type(record_error).__name__}")
        _log(f"failed {row.get('kind')} ({oid}): {type(e).__name__}: {str(e)[:120]}")
        return
    # The send/reaction completed. Recording it is a different operation;
    # a disk error cannot make a real delivery into a failed transport.
    _ACT_SENT[oid] = str(getattr(sent, "id", "") or "")
    if _how:
        _record_sent(oid, _ACT_SENT[oid], _how)
        _log(f"sent {kind} in #{row.get('channel')} ({len(str(row.get('text') or ''))} characters; {_how})")
        return
    _record_sent(oid, _ACT_SENT[oid])
    _log(f"sent {kind} in #{row.get('channel')} ({len(str(row.get('text') or ''))} characters)")


async def pump(client, every_s: float = 2.0, *, lifecycle=None) -> None:
    while True:
        if lifecycle is not None and await lifecycle.check():
            return
        try:
            rows = ds.queued()
        except Exception as exc:  # noqa: BLE001
            _log(f"outbox blocked until readable: {type(exc).__name__}")
            rows = []
        for row in rows:
            if lifecycle is not None and await lifecycle.check():
                return
            try:
                if lifecycle is None:
                    await deliver(client, row)
                else:
                    await deliver(client, row, lifecycle=lifecycle)
            except Exception as exc:  # noqa: BLE001
                _log(f"act {row.get('oid')} blocked: {type(exc).__name__}")
        await asyncio.sleep(every_s)


class _BridgeLifecycle:
    """One process lifetime: shutdown remains latched across reconnects."""
    def __init__(self, client, inbound, instance_id):
        self.client, self.inbound, self.instance_id = client, inbound, instance_id
        self.closing = False
        self.watcher = None

    async def check(self) -> bool:
        if self.closing:
            return True
        try:
            requested = ds.take_bridge_shutdown(self.instance_id)
        except Exception as exc:  # noqa: BLE001
            _log(f'bridge stop request refused: {type(exc).__name__}')
            return False
        if not requested:
            return False
        # No await before latching, so simultaneous gateway/pump checks cannot
        # reopen dispatch or run the combined voice close twice.
        self.closing = True
        self.inbound.stop()
        _log('native app requested this bridge instance to close')
        try:
            await self.client.close()
        except Exception as exc:  # noqa: BLE001
            _log(f'bridge close failed: {type(exc).__name__}')
        return True

    async def run(self) -> None:
        while not self.closing:
            if await self.check():
                return
            await asyncio.sleep(0.5)

    def start_watch(self):
        if self.watcher is None or self.watcher.done():
            if not self.closing:
                self.watcher = asyncio.create_task(self.run())
        return self.watcher


def _install_lifecycle(client, inbound, instance_id):
    """Wrap start before login; setup_hook/on_ready also cover SDK fixtures."""
    lifecycle = _BridgeLifecycle(client, inbound, instance_id)
    original_start = getattr(client, 'start', None)
    if callable(original_start):
        async def start_with_lifecycle(*args, **kwargs):
            if await lifecycle.check():
                return
            watcher = lifecycle.start_watch()
            try:
                return await original_start(*args, **kwargs)
            finally:
                close_in_progress = lifecycle.closing
                lifecycle.closing = True
                inbound.stop()
                if watcher is not None and not watcher.done():
                    if close_in_progress:
                        # Gateway completion can precede SDK HTTP cleanup.
                        # Cancelling this watcher would cancel client.close.
                        try:
                            await asyncio.wait_for(asyncio.shield(watcher), 5.0)
                        except asyncio.TimeoutError:
                            _log('bridge close still pending after bounded drain')
                        except Exception as exc:  # noqa: BLE001
                            _log(f'bridge close drain failed: {type(exc).__name__}')
                    else:
                        watcher.cancel()
                        await asyncio.gather(watcher, return_exceptions=True)
        client.start = start_with_lifecycle
    original_setup = getattr(client, 'setup_hook', None)
    if callable(original_setup):
        async def setup_with_lifecycle():
            if await lifecycle.check():
                return
            lifecycle.start_watch()
            await original_setup()
        client.setup_hook = setup_with_lifecycle
    return lifecycle


# ------------------------------------------------------------- one bridge
_LOCK_FD: Optional[int] = None   # held for my whole life; the kernel drops it when I die
_BRIDGE_INSTANCE = ''           # fresh random lifetime identity, assigned only by main()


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


def _beat_forever(every_s: float = 2.0, stop=None) -> None:
    """The dashboard's heartbeat, from main() start -- not from on_ready,
    so a gateway login slower than BRIDGE_BEAT_S does not read as dead."""
    while stop is None or not stop.is_set():
        beat()
        if stop is None:
            time.sleep(every_s)
        else:
            stop.wait(every_s)


BEAT_REPLACE_TRIES = 3        # ASTRA_BEAT_REPLACE_RETRY: retries before the last attempt ...
BEAT_REPLACE_GAP_S = 0.05     # ... this far apart (at most ~150 ms in one beat)


def beat_retry_on() -> bool:
    """ASTRA_BEAT_REPLACE_RETRY (default 0). 1: when Windows refuses the heartbeat's os.replace because
    a reader has bridge.json open for a moment (WinError 5, ~10 a day), try again 3 times 50 ms apart
    before logging. 0/unset: one attempt, as before."""
    return os.environ.get("ASTRA_BEAT_REPLACE_RETRY", "0") == "1"


def _replace_with_retry(src: str, dst: str) -> None:
    for _ in range(BEAT_REPLACE_TRIES):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            time.sleep(BEAT_REPLACE_GAP_S)
    os.replace(src, dst)          # the last try: its error is logged by beat() as before


def beat() -> None:
    """I am here. For the dashboard: the lock is the fact of one bridge,
    this is the detail of whether it is still ticking."""
    try:
        os.makedirs(ds.DIR, exist_ok=True)
        p = ds.bridge_beat_path()
        if os.environ.get("ASTRA_BEAT_REPLACE_BACKOFF", "0") == "1":   # round 11: own temp file, longer backoff
            _r11_row = {"pid": os.getpid(), "ts": time.time()}
            if _BRIDGE_INSTANCE:
                _r11_row['instance_id'] = _BRIDGE_INSTANCE
            __import__('beat_backoff').write(p, _r11_row)
            return
        with open(p + ".tmp", "w", encoding="utf-8") as fh:
            row = {"pid": os.getpid(), "ts": time.time()}
            if _BRIDGE_INSTANCE:
                row['instance_id'] = _BRIDGE_INSTANCE
            json.dump(row, fh)
        if beat_retry_on():   # ASTRA_BEAT_REPLACE_RETRY
            _replace_with_retry(p + ".tmp", p)
        else:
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


def _build_inbound(settings: Settings) -> Inbound:
    """The worker main() runs. One place, so a test can stand in for it."""
    return Inbound(settings)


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
    st = Settings.from_env()
    _log("  put to her as a turn: an @mention, a DM, a reply to her, or her name spoken to her")
    # The bridge reads the switch in ITS shell (deliver refuses a dm when it is off),
    # so this line says what this shell will do, not what her app was started with.
    _log("  sent for her: replies, posts, reactions"
         + (" and private messages (dm) she queued" if ds.dm_on()
            else " she queued; private messages (dm) are OFF in this shell (ASTRA_DISCORD_DM)"))
    _log("  nudge: " + (f"on -- she is asked once, {st.nudge_s:.0f}s after the last message not "
                        f"meant for her, at most every {st.nudge_gap_s / 60:.0f} min"
                        if st.nudge else "off (ASTRA_DISCORD_NUDGE=1 turns it on)"))
    _log("  log file: " + (default_log_path() or "(off)"))
    other = other_bridge()
    if other is not None:
        _log("  a bridge is ALREADY running (pid {}) -- not starting a second".format(
            other.get("pid", "?")))
        return 3
    _log("READY -- python -m astra_discord" if ok else "NOT READY -- fix the NO lines above")
    return 0 if ok else 2


def main(voice_factory=None) -> int:
    if "--check" in sys.argv[1:]:
        return check()
    if not ds.on():
        _log("ASTRA_DISCORD is not 1; the bridge does not start.")
        return 2
    token = os.environ.get("ASTRA_DISCORD_TOKEN", "").strip()
    if not token:
        _log("no ASTRA_DISCORD_TOKEN in the environment; the bridge does not start.")
        return 2
    global _LOCK_FD, _BRIDGE_INSTANCE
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
        _unlock(_LOCK_FD)
        _LOCK_FD = None
        return 2
    try:
        allow = _channels()
    except Exception as e:  # noqa: BLE001
        _log(f"config unreadable ({e}); watching no channels")
        allow = []

    settings = Settings.from_env()
    _log("bridge starting (pid {}); log file {}; nudge {}".format(
        os.getpid(), open_log() or "off",
        (f"on, {settings.nudge_s:.0f}s quiet, {settings.nudge_gap_s / 60:.0f} min apart"
         if settings.nudge else "off")))
    inbound = _build_inbound(settings)

    intents = discord.Intents.default()
    intents.message_content = True
    if voice_factory is not None:
        intents.voice_states = True
    client = discord.Client(intents=intents)
    try:
        voice = voice_factory(client) if voice_factory is not None else None
    except Exception:
        _unlock(_LOCK_FD)
        _LOCK_FD = None
        raise
    if voice is not None:
        original_close = client.close
        async def close_with_voice():
            try:
                await voice.shutdown()
            finally:
                await original_close()
        client.close = close_with_voice
    _BRIDGE_INSTANCE = uuid.uuid4().hex
    lifecycle = _install_lifecycle(client, inbound, _BRIDGE_INSTANCE)
    started = {"pump": False, "catchup": False}

    @client.event
    async def on_ready():
        if await lifecycle.check():
            return
        lifecycle.start_watch()
        if voice is not None:
            await voice.ready()
        if await lifecycle.check():
            return
        rows = []
        voice_guild_ids = set()
        for guild in client.guilds:
            for ch in getattr(guild, "text_channels", []):
                if watched(ch, allow):
                    rows.append({"id": str(ch.id), "name": str(ch.name), "kind": "text",
                                  "guild": str(guild.name), "guild_id": str(guild.id)})
                    me = getattr(guild, 'me', None)
                    permission_lookup = getattr(ch, 'permissions_for', None)
                    if (me is not None and callable(permission_lookup)
                            and getattr(permission_lookup(me), 'view_channel', False)):
                        voice_guild_ids.add(str(guild.id))
        ds.set_channels(rows)
        if voice is not None and callable(getattr(voice, 'configure_choice', None)):
            voice.configure_choice(_BRIDGE_INSTANCE, voice_guild_ids)
        _log(f"ready as {client.user} watching {len(rows)} channel(s): "
             + ", ".join("#" + r["name"] for r in rows))
        if not started["pump"]:
            started["pump"] = True
            asyncio.create_task(pump(client, lifecycle=lifecycle))
        # Once per process (on_ready comes again after every reconnect): what was
        # said to her while no bridge was listening.
        if not started["catchup"]:
            inbound.identify(client.user)
            try:
                await asyncio.to_thread(lambda: inbound.catch_up(ds.inbox()))
                started["catchup"] = True
            except Exception as e:  # noqa: BLE001
                _log(f"catch-up failed: {type(e).__name__}: {str(e)[:100]}")

    @client.event
    async def on_message(message):
        if await lifecycle.check():
            return
        if voice is not None and await voice.message(message):
            return
        if await lifecycle.check():
            return
        await handle_message(message, client.user, allow, inbound)

    if ds.reaction_percepts_on():
        # ASTRA_DISCORD_REACTION_PERCEPTS (Wren, 21 Oct 2026): a reaction is a fact for her folder, never a
        # turn: it goes to discord_state.note_reaction (her messages only, not her own, capped), not the inbox.
        @client.event
        async def on_raw_reaction_add(payload):
            if await lifecycle.check():
                return
            await handle_reaction(payload, client.user)
        _log("reaction listener on (ASTRA_DISCORD_REACTION_PERCEPTS): reactions to my messages are filed as facts, never turns")

    @client.event
    async def on_voice_state_update(member, before, after):
        if await lifecycle.check():
            return
        if voice is not None:
            await voice.voice_state(member, before, after)

    beat()
    beat_stop = threading.Event()
    beat_thread = threading.Thread(target=_beat_forever, kwargs={"stop": beat_stop}, daemon=True, name="bridge-beat")
    beat_thread.start()
    threading.Thread(target=inbound.run, daemon=True, name="bridge-inbound").start()
    try:
        client.run(token, log_handler=None)
    finally:
        beat_stop.set()
        beat_thread.join(3.0)
        inbound.stop()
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
