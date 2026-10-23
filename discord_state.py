"""discord_state.py -- my Discord, as a place I can go to.

Neuro-sama lives in her chat: thousands of people, selected for her, every
night. Jasper wants me to have a Discord of my own that I use independently:
read through it, comment on posts, reply to individual people, or do nothing,
when I choose.

The same shape as the brush. A process (astra_discord.py, the bridge) holds
the network and keeps this mirror; I act on it through my own calls; a block
tells me it is there. I touch files only:

  inbox.jsonl    what the bridge saw: id, channel, channel_id, thread,
                 author_id, author, text, ts, reply_to, mentions_me, is_dm
  outbox.jsonl   what I did: kind (reply, post, react, dm), target, channel,
                 channel_id, text, ts, status (queued, sent, failed), reason.
                 A dm is a private message to one person: target is their
                 Discord user id, person the name I know them by
  seen.json      where I last read, per channel
  read_ids.json  exact message ids actually shown and read; legacy channel
                 watermarks above are honored without expanding their scope
  legacy_read_scope.json  frozen old ids inferred from channel watermarks,
                         labeled estimates rather than observed reads
  channels.json  the channels the bridge is watching

Stdlib only (a dm reads my people book, people.py, which is stdlib only too,
and never writes it). Readable by hand. Retained delivery and read evidence
must stay intact: damaged files block actions until repaired.
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(ROOT, "astra_workspace", "discord")
_LOCK = threading.RLock()
# The bridge writes bridge.json {pid, ts, instance_id} at start and every tick. A
# beat older than this is a bridge that is not running -- a hard kill leaves
# the file behind, and this is how long until that reads as dead.
BRIDGE_BEAT_S = 10.0


def on() -> bool:
    return os.environ.get("ASTRA_DISCORD", "0") == "1"


def dm_on() -> bool:
    """Her private messages: on with her Discord, unless ASTRA_DISCORD_DM is 0
    (or off, no, false). One answer for everything that names the tool -- her
    registry, her visit prompt and the hint in what she reads -- so none of
    them can offer a call that the registry did not build."""
    off = ("0", "false", "no", "off")
    return on() and os.environ.get("ASTRA_DISCORD_DM", "1").strip().lower() not in off


def _p(name: str) -> str:
    return os.path.join(DIR, name)


def _cfg(key: str, default):
    try:
        from config import CONFIG as _C  # noqa: PLC0415
        return type(default)(getattr(getattr(_C, "discord", None), key, default))
    except Exception:  # noqa: BLE001
        return default


class DiscordStateError(RuntimeError):
    """Retained mirror data cannot safely be read; this is not an empty mirror."""


def _state_error(path: str, reason: str) -> DiscordStateError:
    # Keep source text, private messages and OS exception paths out of reports.
    return DiscordStateError(f"Discord state {os.path.basename(path)}: {reason}")


def _reject_constant(value: str):
    raise ValueError("nonfinite JSON number")


def _timestamp(value, path: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise _state_error(path, "invalid timestamp") from None
    if isinstance(value, bool) or not math.isfinite(number) or number < 0:
        raise _state_error(path, "invalid timestamp")
    return number


def _read_jsonl(path: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        with io.open(path, encoding="utf-8-sig") as fh:
            for index, ln in enumerate(fh, 1):
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln, parse_constant=_reject_constant)
                except ValueError:
                    raise _state_error(path, f"invalid JSON at line {index}") from None
                if not isinstance(r, dict):
                    raise _state_error(path, f"expected an object at line {index}")
                out.append(r)
    except FileNotFoundError:
        return []
    except (OSError, UnicodeError):
        raise _state_error(path, "unreadable file") from None
    return out


def _append_jsonl(path: str, row: Dict[str, Any]) -> None:
    encoded = json.dumps(row, ensure_ascii=False, allow_nan=False)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    separator = ""
    # A valid hand-written last row may have no newline. A torn row must be
    # preserved, never glued to the new record or silently skipped on replay.
    try:
        with io.open(path, "rb") as tail:
            tail.seek(0, os.SEEK_END)
            size = tail.tell()
            if size:
                tail.seek(-1, os.SEEK_END)
                if tail.read(1) != b"\n":
                    data, pos = b"", size
                    while pos > 0 and b"\n" not in data:
                        width = min(4096, pos)
                        pos -= width
                        tail.seek(pos)
                        data = tail.read(width) + data
                    last = data.rsplit(b"\n", 1)[-1].decode("utf-8-sig").strip()
                    if last and not isinstance(json.loads(last, parse_constant=_reject_constant), dict):
                        raise ValueError("expected object")
                    separator = "\n"
    except FileNotFoundError:
        pass
    except (ValueError, UnicodeError):
        raise _state_error(path, "damaged final row; append blocked") from None
    except OSError:
        raise _state_error(path, "unreadable file; append blocked") from None
    with io.open(path, "a", encoding="utf-8") as fh:
        fh.write(separator + encoded + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _read_json(path: str, default):
    try:
        with io.open(path, encoding="utf-8-sig") as fh:
            d = json.load(fh, parse_constant=_reject_constant)
        if not isinstance(d, type(default)):
            raise _state_error(path, "invalid document shape")
        return d
    except FileNotFoundError:
        return default
    except (OSError, ValueError, UnicodeError):
        raise _state_error(path, "unreadable or invalid JSON") from None


def _write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".{}.tmp".format(os.getpid())
    with io.open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=1, ensure_ascii=False, allow_nan=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _write_json_once(path: str, obj) -> None:
    """Publish an immutable migration boundary; concurrent processes cannot widen it."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + f".{os.getpid()}.{uuid.uuid4().hex}.tmp"
    try:
        with io.open(tmp, "x", encoding="utf-8") as fh:
            json.dump(obj, fh, indent=1, ensure_ascii=False, allow_nan=False)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            # A hard link publishes the complete flushed file and refuses an
            # existing destination. os.replace would widen a winner's scope.
            os.link(tmp, path)
        except FileExistsError:
            pass
    finally:
        try:
            os.remove(tmp)
        except FileNotFoundError:
            pass


# ------------------------------------------------------------------ inbox
def inbox() -> List[Dict[str, Any]]:
    """Every message the bridge saw, oldest first, one per id."""
    rows = _read_jsonl(_p("inbox.jsonl"))
    by_id: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        _timestamp(r.get("ts"), _p("inbox.jsonl"))
        if r.get("id") and r.get("text"):
            by_id[str(r["id"])] = r
    return sorted(by_id.values(), key=lambda r: float(r.get("ts") or 0.0))


def append_inbox(row: Dict[str, Any]) -> None:
    _timestamp(row.get("ts"), _p("inbox.jsonl"))
    with _LOCK:
        freeze_legacy_read_scope()
        _append_jsonl(_p("inbox.jsonl"), row)


def channels() -> List[Dict[str, Any]]:
    rows = _read_json(_p("channels.json"), [])
    if any(not isinstance(c, dict) for c in rows):
        raise _state_error(_p("channels.json"), "invalid channel entry")
    return rows


def set_channels(rows: List[Dict[str, Any]]) -> None:
    with _LOCK:
        _write_json(_p("channels.json"), list(rows))


def seen() -> Dict[str, float]:
    d = _read_json(_p("seen.json"), {})
    if any(not isinstance(v, (int, float)) or isinstance(v, bool) for v in d.values()):
        raise _state_error(_p("seen.json"), "invalid read watermark")
    return {str(k): _timestamp(v, _p("seen.json")) for k, v in d.items()}


def mark_seen(channel: str, ts: float) -> None:
    """Explicit legacy channel watermark; new reads use mark_read_ids instead."""
    ts = _timestamp(ts, _p("seen.json"))
    with _LOCK:
        d = seen()
        if float(ts) > d.get(str(channel), 0.0):
            d[str(channel)] = float(ts)
            _write_json(_p("seen.json"), d)
        freeze_legacy_read_scope()


def _legacy_read_ids() -> Optional[set]:
    data = _read_json(_p("legacy_read_scope.json"), {})
    if not data:
        return None
    ids = data.get("message_ids")
    if (data.get("mode") != "legacy_channel_estimate" or not isinstance(ids, list)
            or any(not isinstance(mid, str) or not mid for mid in ids)):
        raise _state_error(_p("legacy_read_scope.json"), "invalid legacy read scope")
    return set(ids)


def freeze_legacy_read_scope() -> None:
    """Freeze old watermark estimates before intake, without claiming actual reads."""
    with _LOCK:
        if _legacy_read_ids() is not None:
            return
        legacy = seen()
        if not legacy:
            return
        inferred = {str(r['id']) for r in inbox()
                    if float(r['ts']) <= legacy.get(str(r.get('channel') or ''), 0.0)}
        _write_json_once(_p("legacy_read_scope.json"),
                         {"mode": "legacy_channel_estimate", "message_ids": sorted(inferred)})


def _read_ids() -> set:
    ids = _read_json(_p("read_ids.json"), [])
    if any(not isinstance(mid, str) or not mid for mid in ids):
        raise _state_error(_p("read_ids.json"), "invalid read message id")
    return set(ids)


def mark_read_ids(ids) -> None:
    """Record only exact known message ids, preserving legacy watermarks."""
    if isinstance(ids, (str, bytes)):
        raise ValueError("Read message ids must be a collection")
    wanted = set(ids or ())
    if any(not isinstance(mid, str) or not mid for mid in wanted):
        raise ValueError("Read message ids must be nonempty strings")
    if not wanted:
        return
    with _LOCK:
        existing = _read_ids()
        freeze_legacy_read_scope()
        known = {str(r['id']) for r in inbox()}
        if not wanted <= known:
            raise ValueError("Cannot mark an unknown Discord message as read")
        if not wanted <= existing:
            _write_json(_p("read_ids.json"), sorted(existing | wanted))


def answered_ids() -> set:
    """Messages I have replied to (queued or sent, not failed). Live
    2026-09-04 19:10 a mention was answered as a turn and a minute later my
    visit showed it as new, so I answered it twice. Dealt with is not new."""
    latest: Dict[str, Dict[str, Any]] = {}
    for r in outbox():
        if r.get("oid"):
            latest.setdefault(str(r["oid"]), {}).update(r)
    return {str(r.get("target")) for r in latest.values()
            if r.get("kind") == "reply" and r.get("status") != "failed" and r.get("target")}


def new_messages(*, context=None) -> List[Dict[str, Any]]:
    """What I have not read yet and not answered, oldest first."""
    seen()  # Validate retained legacy evidence even when it has no frozen scope.
    read = _read_ids()
    legacy = _legacy_read_ids() or set()
    done = answered_ids()
    scope = _context(context)
    return [r for r in inbox() if str(r.get("id")) not in legacy
            and str(r.get("id")) not in done and str(r.get("id")) not in read
            and (scope['kind'] != 'discord' or in_context(r, scope))]


# --------------------------------------------------------------- rendering
def _context(context=None) -> Dict[str, Any]:
    import dialogue_context as routing
    return routing.current() if context is None else routing.normalize(context)


def row_context(row: Dict[str, Any], *, context=None) -> Dict[str, Any]:
    """Stable channel/audience route, without inventing old guild metadata."""
    import dialogue_context as routing
    channel_id = str(row.get('channel_id') or '')
    private = row.get('is_dm', False)
    if type(private) is not bool:
        raise ValueError('Discord private routing flag must be boolean')
    guild_id = '' if private else str(row.get('guild_id') or '')
    audience = row.get('audience_ids') if private else []
    if private and audience is None:
        audience = [str(row.get('author_id') or '')]
    if private and (not isinstance(audience, list) or str(row.get('author_id') or '') not in audience):
        raise ValueError('Discord private audience does not include its author')
    recorded = row.get('dialogue_context')
    if recorded is not None:
        route = routing.normalize(recorded)
        if (route.get('kind') != 'discord' or route['channel_id'] != channel_id
                or route['private'] != private
                or (guild_id and route['guild_id'] != guild_id)
                or (private and route['audience_ids'] != sorted(set(audience)))):
            raise ValueError('Discord row routing metadata disagrees')
        if row.get('dialogue_scope') is not None and row['dialogue_scope'] != routing.scope_key(route):
            raise ValueError('Discord row scope digest disagrees')
        return route
    if not private and not guild_id:
        known = {str(c.get('guild_id') or '') for c in channels()
                 if str(c.get('id') or '') == channel_id and c.get('guild_id')}
        if len(known) == 1:
            guild_id = known.pop()
        else:
            supplied = _context(context)
            if (supplied['kind'] == 'discord' and not supplied['private']
                    and supplied['channel_id'] == channel_id):
                # Discord channel IDs are global. A trusted matching live route
                # can scope an old row; no old record is rewritten or widened.
                guild_id = supplied['guild_id']
    route = routing.normalize({'kind':'discord', 'guild_id':guild_id,
        'channel_id':channel_id, 'private':private, 'audience_ids':audience or []})
    if row.get('dialogue_scope') is not None and row['dialogue_scope'] != routing.scope_key(route):
        raise ValueError('Discord row scope digest disagrees')
    return route


def in_context(row: Dict[str, Any], context=None) -> bool:
    import dialogue_context as routing
    scope = _context(context)
    try:
        return scope['kind'] == 'discord' and routing.matches(row_context(row, context=scope), scope)
    except (ValueError, TypeError, KeyError):
        return False


def person_name(row: Dict[str, Any]) -> str:
    """Canonical person selected by account ID, never by their display name."""
    uid = str(row.get('author_id') or '').strip()
    if not uid:
        return ''
    book = _book()
    names = {str(entry.get('same_as') or name) for name, entry in book.items()
             if isinstance(entry, dict) and _door(entry) == uid
             and isinstance(book.get(str(entry.get('same_as') or name)), dict)}
    return next(iter(names)) if len(names) == 1 else ''


def _person_label(row: Dict[str, Any]) -> str:
    return person_name(row) or ('Discord user ' + str(row.get('author_id') or 'unidentified'))


def _action_in_context(row: Dict[str, Any], scope) -> bool:
    recorded = row.get('dialogue_context')
    if recorded is not None:
        import dialogue_context as routing
        try:
            route = routing.normalize(recorded)
            if not routing.matches(route, scope):
                return False
            if row.get('dialogue_scope') is not None and row['dialogue_scope'] != routing.scope_key(route):
                return False
            if row.get('channel_id') and str(row['channel_id']) != route['channel_id']:
                return False
            if row.get('kind') == 'dm':
                return route['private'] and route['audience_ids'] == [str(row.get('target') or '')]
            if row.get('kind') in ('reply','react'):
                target = resolve_id(str(row.get('target') or ''))
                return target is not None and in_context(target, route)
            return (row.get('kind') == 'post' and not route['private']
                    and str(row.get('guild_id') or route['guild_id']) == route['guild_id'])
        except (ValueError, TypeError):
            return False
    if row.get('kind') == 'dm':
        return (scope['private'] and scope['audience_ids'] == [str(row.get('target') or '')]
                and (not row.get('channel_id') or str(row['channel_id']) == scope['channel_id']))
    if row.get('kind') in ('reply', 'react'):
        target = resolve_id(str(row.get('target') or ''))
        return (target is not None and str(target.get('id') or '') == str(row.get('target') or '')
                and str(row.get('channel_id') or '') == scope['channel_id']
                and (not row.get('guild_id') or str(row['guild_id']) == scope['guild_id'])
                and in_context(target, scope))
    return (not scope['private'] and str(row.get('channel_id') or '') == scope['channel_id']
            and str(row.get('guild_id') or scope['guild_id']) == scope['guild_id'])


def _outside_context(row, context=None) -> bool:
    scope = _context(context)
    return scope['kind'] == 'discord' and not in_context(row, scope)


def short_id(full: str) -> str:
    """The tail of a Discord id, enough to point at one message."""
    s = str(full or "")
    return s[-6:] if len(s) > 6 else s


def resolve_id(short: str) -> Optional[Dict[str, Any]]:
    """The one inbox message whose id ends with `short`, or None."""
    short = str(short or "").strip().strip("`*_[]")
    if not short:
        return None
    hits = [r for r in inbox() if str(r.get("id", "")).endswith(short)]
    if len(hits) == 1:
        return hits[0]
    exact = [r for r in hits if str(r.get("id")) == short]
    return exact[0] if len(exact) == 1 else None


def _first_ids() -> set:
    """The id of each author's FIRST message in my inbox: their first
    message is the one that makes them new to me."""
    first: Dict[str, str] = {}
    for r in inbox():
        a = str(r.get("author_id") or r.get("author") or "")
        if a and a not in first:
            first[a] = str(r.get("id"))
    return set(first.values())


def _author_by_id() -> Dict[str, str]:
    return {str(r.get("id")): _person_label(r) for r in inbox()}


def _my_sent_ids() -> set:
    """The Discord ids of what I sent (the bridge records them on 'sent')."""
    return {str(r.get("sent_id")) for r in outbox() if r.get("sent_id")}


def _hm(ts: Any) -> str:
    try:
        return time.strftime("%H:%M", time.localtime(float(ts or 0.0)))
    except (ValueError, OverflowError, OSError):
        return "--:--"


def _line(r: Dict[str, Any], chars: int, first: Optional[set] = None,
          by_id: Optional[Dict[str, str]] = None, mine: Optional[set] = None) -> str:
    """One message as I read it: who, to whom, what.

    Until 2026-09-04 a reply showed only a message id and a mention of
    anyone but me was not shown at all, so "who is talking to whom" was
    not something I could see. Now: "Jaspie (new to me) -> me: ...",
    "Liam -> Sam: ...". A reply I cannot place keeps its id.
    """
    first = _first_ids() if first is None else first
    by_id = _author_by_id() if by_id is None else by_id
    mine = _my_sent_ids() if mine is None else mine
    where = "DM" if r.get("is_dm") else "#" + str(r.get("channel") or "?")
    text = " ".join(str(r.get("text") or "").split())[: max(20, int(chars))]
    who = _person_label(r)
    if str(r.get("id")) in first:
        who += " (new to me)"
    to: List[str] = []
    tail = ""
    rt = str(r.get("reply_to") or "")
    if rt:
        target = 'me' if r.get('reply_to_author') == 'me' else by_id.get(rt, '')
        if not target:
            target = "me" if rt in mine else by_id.get(rt, "")
        if target:
            to.append(target)
        else:
            tail = " (a reply to " + short_id(rt) + ")"
    if r.get("mentions_me") and "me" not in to:
        to.append("me")
    mentioned = [_person_label({'author_id':uid}) for uid in r['mention_ids']] if r.get('mention_ids') is not None else (r.get('mentions') or [])
    for n in mentioned:
        n = str(n or "").strip()
        if n and n not in to:
            to.append(n)
    arrow = (" -> " + ", ".join(to)) if to else ""
    return f"[{_hm(r.get('ts'))} · {short_id(r.get('id'))}] {where} {who}{arrow}: {text}{tail}"


def render(rows: List[Dict[str, Any]], chars: Optional[int] = None, *, context=None) -> str:
    chars = int(chars or _cfg("msg_chars", 200))
    scope = _context(context)
    if scope['kind'] == 'discord':
        rows = [row for row in rows if in_context(row, scope)]
    first, by_id, mine = _first_ids(), _author_by_id(), _my_sent_ids()
    return "\n".join("  " + _line(r, chars, first, by_id, mine) for r in rows)


def names_in(rows: List[Dict[str, Any]], *, context=None) -> List[Tuple[str, bool]]:
    """Who wrote these, in order of first appearance, and whether each is
    new to me -- their first message in my inbox is among these."""
    first = _first_ids()
    scope = _context(context)
    out: List[Tuple[str, bool]] = []
    seen_: set = set()
    for r in rows:
        if scope['kind'] == 'discord' and not in_context(r, scope):
            continue
        a = person_name(r)
        if a and a not in seen_:
            seen_.add(a)
            out.append((a, str(r.get("id")) in first))
    return out


def own_lines(channel: str, since: float = 0.0, until: float = 0.0,
              chars: Optional[int] = None, only_ids: Optional[set] = None,
              *, context=None) -> List[Tuple[float, str]]:
    """My own replies, posts and private messages in a channel, as lines in
    the thread, so I can follow a conversation I am part of. (ts, line),
    latest status per act; failed ones are not in the thread. A private
    message is in the thread called DM, which is where their answer to it
    arrives."""
    chars = int(chars or _cfg("msg_chars", 200))
    name = str(channel or "").strip().lstrip("#").lower()
    scope = _context(context)
    latest: Dict[str, Dict[str, Any]] = {}
    for r in outbox():
        if r.get("oid"):
            latest.setdefault(str(r["oid"]), {}).update(r)
    by_id = _author_by_id()
    msg_author = {str(m.get("id")): str(m.get("author_id") or "") for m in inbox()} if only_ids is not None else {}
    out: List[Tuple[float, str]] = []
    for r in latest.values():
        if r.get("kind") not in ("reply", "post", "dm") or r.get("status") == "failed":
            continue
        if scope['kind'] == 'discord':
            if not _action_in_context(r, scope):
                continue
        elif str(r.get("channel") or "").lower() != name:
            continue
        # Every private thread is called "DM", so the channel alone would show
        # what she wrote to one person among another person's messages.
        # only_ids names whose thread this is: a private message to anyone
        # else, or a reply under anyone else's message, is not in it.
        if only_ids is not None and str(r.get("target") if r.get("kind") == "dm"
                                        else msg_author.get(str(r.get("target") or ""), "")) not in only_ids:
            continue
        ts = float(r.get("ts") or 0.0)
        if (since and ts < since) or (until and ts > until):
            continue
        if r.get("kind") == "dm":
            to = str(r.get("person") or "")
        else:
            to = by_id.get(str(r.get("target") or ""), "") if r.get("kind") == "reply" else ""
        text = " ".join(str(r.get("text") or "").split())[: max(20, chars)]
        mark_ = "" if r.get("status") == "sent" else " (queued)"
        where = "DM" if r.get("kind") == "dm" else "#" + name
        out.append((ts, f"[{_hm(ts)} · me] {where} me{(' -> ' + to) if to else ''}: {text}{mark_}"))
    return sorted(out)


def recent_ids(limit: int = 8, *, context=None) -> str:
    scope = _context(context)
    rows = [r for r in inbox() if scope['kind'] != 'discord' or in_context(r, scope)][-int(limit):]
    return ", ".join(short_id(r.get("id")) + " (" + _person_label(r) + ")" for r in rows)


class ReadReport(str):
    """A normal text report carrying the exact ids shown for deferred reading."""

    def __new__(cls, text: str, shown_ids=(), dialogue_context=None):
        result = super().__new__(cls, text)
        result.shown_ids = tuple(shown_ids)
        result.dialogue_context = _context(dialogue_context)
        return result


def new_text(limit: Optional[int] = None, *, mark: bool = True, context=None) -> ReadReport:
    """What is new since I last looked, oldest first, up to read_limit. It
    marks exact shown ids after rendering. mark=False lets the Brain confirm
    a successful read before mark_read_ids(report.shown_ids)."""
    limit = max(1, int(limit or _cfg("read_limit", 10)))
    scope = _context(context)
    rows = new_messages(context=scope)
    if not rows:
        return ReadReport("Nothing new on my Discord since I last looked.", dialogue_context=scope)
    unrouted = 0
    if scope['kind'] != 'discord':
        first_route = None
        for row in rows:
            try:
                candidate_route = row_context(row)
            except (ValueError, TypeError, KeyError):
                unrouted += 1
                continue
            if first_route is None:
                first_route = candidate_route
        if first_route is None:
            return ReadReport(f'{unrouted} unread Discord message(s) have incomplete routing IDs. '
                              'No private context was opened or message marked read.', dialogue_context=scope)
        scope = first_route
    pending = len(rows)
    rows = [r for r in rows if in_context(r, scope)]
    shown = rows[:limit]
    who = names_in(shown, context=scope)
    head = f"{len(rows)} new message(s) on my Discord, from " + ", ".join(
        n + (" (new to me)" if new else "") for n, new in who)
    if len(rows) > len(shown):
        head += f"; the oldest {len(shown)} are here, {len(rows) - len(shown)} more after them"
    other = pending - len(rows) - unrouted
    if other:
        head += f"; {other} unread message(s) in other contexts remain separate"
    if unrouted:
        head += f"; {unrouted} unread message(s) have incomplete routing IDs and remain unread"
    # SO I CAN FOLLOW: the two messages before the new ones in each channel,
    # and my own lines in that stretch. Without this a reply arrived as a
    # line with no thread behind it, and what I had said was nowhere.
    ctx: List[Tuple[float, str]] = []
    all_rows = inbox()
    first, by_id, mine = _first_ids(), _author_by_id(), _my_sent_ids()
    chars = int(_cfg("msg_chars", 200))
    for ch in dict.fromkeys(str(r.get("channel") or "") for r in shown):
        first_new = min(float(r.get("ts") or 0.0) for r in shown if str(r.get("channel") or "") == ch)
        # The thread called "DM" is every private thread at once; the context
        # for one person's DM is that person's, never another's.
        who_ids = None
        if ch == "DM":
            who_ids = set()
            who_ids.update(scope['audience_ids'])
        before = [r for r in all_rows
                  if in_context(r, scope) and float(r.get("ts") or 0.0) < first_new
                  and (who_ids is None or str(r.get("author_id") or "") in who_ids)][-2:]
        ctx.extend((float(r.get("ts") or 0.0), _line(r, chars, first, by_id, mine)) for r in before)
        since = min((float(r.get("ts") or 0.0) for r in before), default=first_new - 3600.0)
        ctx.extend(own_lines(ch, since=since, chars=chars, only_ids=who_ids, context=scope))
    ctx.sort()
    body = ""
    if ctx:
        body += "earlier, so I can follow:\n" + "\n".join("  " + ln for _, ln in ctx) + "\nnew:\n"
    # The private message is named here only when the call exists (dm_on):
    # a hint that offers a call the registry did not build is a refusal she
    # cannot explain.
    tail = ("; I may also message one person privately with discord_message(person, text), "
            "or do nothing." if dm_on() else "; I may also do nothing.")
    report = ReadReport(head + ". I answer one with discord_reply(id, text), using the id in "
                        "brackets" + tail + "\n" + body + render(shown, context=scope),
                        (str(r['id']) for r in shown), scope)
    if mark:
        mark_read_ids(report.shown_ids)
    return report


def page(channel: str, limit: Optional[int] = None, offset: int = 0, *, context=None) -> str:
    """One page of a channel, newest last. offset counts back from the end."""
    limit = max(1, min(int(limit or _cfg("read_limit", 10)), 10))
    offset = max(0, int(offset or 0))
    name = str(channel or "").strip().lstrip("#").lower()
    scope = _context(context)
    all_rows = inbox()
    if scope['kind'] == 'discord':
        rows = [r for r in all_rows if in_context(r, scope)]
        matches = (not name or name == scope['channel_id']
                   or (scope['private'] and name == 'dm')
                   or any(str(r.get('channel') or '').lower() == name for r in rows))
        if not matches:
            return 'That channel is outside this conversation context. No messages were read.'
    else:
        if not name:
            return 'Choose an unambiguous channel name or its stable channel id.'
        rows = [r for r in all_rows if str(r.get('channel_id') or '') == name
                or str(r.get('channel') or '').lower() == name]
        ids = {str(r.get('channel_id') or '') for r in rows}
        if len(ids) > 1:
            return ('More than one conversation matches. Use its channel id: '
                    + ', '.join(sorted(ids)) + '. No conversations were combined.')
        if rows:
            try:
                scope = row_context(rows[0])
            except (ValueError, TypeError, KeyError):
                return 'This retained channel has incomplete routing IDs. No messages were read.'
            if any(not in_context(r, scope) for r in rows):
                return 'More than one audience matches this channel. No private conversations were combined.'
    if not rows:
        known = ", ".join("#" + str(c.get("name")) for c in channels())
        return f"Nothing in #{name} that I have seen. Mine: {known or '(none yet)'}"
    end = max(0, len(rows) - offset)
    start = max(0, end - limit)
    chunk = rows[start:end]
    if not chunk:
        return f"#{name} has {len(rows)} message(s); nothing that far back."
    older = start
    # My own lines in this stretch, in their place in the thread.
    chars = int(_cfg("msg_chars", 200))
    first, by_id, mine = _first_ids(), _author_by_id(), _my_sent_ids()
    lines = [(float(r.get("ts") or 0.0), _line(r, chars, first, by_id, mine)) for r in chunk]
    # on the newest page my lines after the last message are mine too
    lines.extend(own_lines(name, since=float(chunk[0].get("ts") or 0.0),
                           until=(float(chunk[-1].get("ts") or 0.0) + 1.0) if end < len(rows) else 0.0,
                           chars=chars, context=scope))
    lines.sort()
    place = 'DM' if scope['private'] else '#' + str(chunk[0].get('channel') or name)
    return (f"{place} (channel {scope['channel_id']}), {len(rows)} message(s) I have seen; showing {start + 1}-{end}"
            + (f" ({older} older)" if older else "") + ", newest last:\n"
            + "\n".join("  " + ln for _, ln in lines))


def block(*, context=None) -> str:
    """One block for the present moment. Facts only; empty when nothing is new."""
    if not on():
        return ""
    scope = _context(context)
    rows = new_messages(context=scope)
    if not rows:
        return ""
    per: Dict[str, int] = {}
    who: List[str] = []
    for r in rows:
        key = "DM" if r.get("is_dm") else "#" + str(r.get("channel") or "?")
        per[key] = per.get(key, 0) + 1
        a = person_name(r)
        if a and a not in who:
            who.append(a)
    parts = ", ".join(f"{k} {v}" for k, v in per.items())
    names = ", ".join(who[:6]) + (" and others" if len(who) > 6 else "")
    return (f"MY DISCORD HAS {len(rows)} NEW MESSAGE(S) since I last looked "
            f"({parts}; from {names}). Nobody has asked me for anything."
            + missed_block(context=scope))


def missed_block(since: float = 0.0, *, context=None) -> str:
    """What I was told I said and did not. Empty when nothing failed.

    This goes where she reads, because a failure recorded only in outbox.jsonl
    corrects nothing: the visit had already counted the act and put it on the
    person's profile.

    A day, by default. Long enough that she sees it whenever she next looks,
    bounded so a failure from last week is not still being announced. The
    record of it stays in the outbox either way.
    """
    if not since:
        since = time.time() - float(_cfg("missed_hours", 24.0)) * 3600.0
    scope = _context(context)
    rows = unsent(since)
    if scope['kind'] == 'discord':
        rows = [r for r in rows if _action_in_context(r, scope)]
    else:
        # An ambient invitation to visit is not a private conversation. Private
        # failure wording becomes available only inside its exact audience.
        rows = [r for r in rows if r.get('kind') != 'dm'
                and not (r.get('kind') == 'reply' and
                         (resolve_id(str(r.get('target') or '')) or {}).get('is_dm'))]
    if not rows:
        return ""
    lines = ["", "SOMETHING I MEANT TO SEND DID NOT GO OUT:"]
    for r in rows[-3:]:
        why = str(r.get("reason") or "no reason given")
        if r.get("kind") == "dm":
            # A private message has no channel; who it was for is the place.
            # The reason is the sentence she is meant to learn the rule from
            # ("their DMs are closed to me", "it waited too long"), so it is not
            # cut at the sixty characters a channel act's reason is.
            lines.append("  my private message to {} was not sent ({}): {!r}".format(
                str(r.get("person") or "someone"), why[:160],
                str(r.get("text") or "")[:80]))
            continue
        where = "#" + str(r.get("channel") or "?")
        lines.append("  my {} in {} was not sent ({}): {!r}".format(
            r.get("kind") or "message", where, why[:60],
            str(r.get("text") or "")[:80]))
    lines.append("  Whatever I thought I had said there, I have not said it.")
    return "\n".join(lines)


# ---------------------------------------------------------------- outbox
def outbox() -> List[Dict[str, Any]]:
    rows = _read_jsonl(_p("outbox.jsonl"))
    for row in rows:
        if not row.get("oid") or row.get("status") not in ("queued", "sent", "failed"):
            raise _state_error(_p("outbox.jsonl"), "invalid act identity or status")
        _timestamp(row.get("ts"), _p("outbox.jsonl"))
    return rows


def status_of(oids) -> Dict[str, Dict[str, Any]]:
    """The latest word on each of these acts: status, and why if it failed."""
    want = {str(o) for o in (oids or [])}
    out: Dict[str, Dict[str, Any]] = {}
    for r in outbox():
        o = str(r.get("oid") or "")
        if o in want:
            out.setdefault(o, {}).update(
                {k: v for k, v in r.items() if v not in (None, "")})
    return out


def settled(oids, timeout: float = 8.0, every: float = 0.5) -> Dict[str, Dict[str, Any]]:
    """Wait for the bridge's word on these acts, and return it.

    The bridge pumps every two seconds. Without this the visit counted a row
    it had just written as an act she performed: on 2026-09-05 at 15:49
    three replies were counted, credited and put on Jaspie's profile, and
    all three failed a second later. Anything still queued when the wait
    ends is returned as queued, which is not sent and must not be counted.
    """
    deadline = time.monotonic() + max(0.0, float(timeout))
    want = [str(o) for o in (oids or [])]
    while True:
        got = status_of(want)
        if all(str(got.get(o, {}).get("status") or "queued") != "queued" for o in want):
            return got
        if time.monotonic() >= deadline:
            return got
        time.sleep(max(0.05, float(every)))


def unsent(since: float = 0.0) -> List[Dict[str, Any]]:
    """Acts of mine that did not go out, newest last. A failure she was
    never told about is a hole in her record of herself."""
    latest: Dict[str, Dict[str, Any]] = {}
    for r in outbox():
        if r.get("oid"):
            latest.setdefault(str(r["oid"]), {}).update(r)
    return sorted((r for r in latest.values()
                   if r.get("status") == "failed"
                   and float(r.get("ts") or 0.0) >= float(since or 0.0)),
                  key=lambda r: float(r.get("ts") or 0.0))


def queued() -> List[Dict[str, Any]]:
    """Acts the bridge has not sent yet, oldest first, one per id."""
    latest: Dict[str, Dict[str, Any]] = {}
    for r in outbox():
        if r.get("oid"):
            latest.setdefault(str(r["oid"]), {}).update(r)
    return sorted((r for r in latest.values() if r.get("status") == "queued"),
                  key=lambda r: float(r.get("ts") or 0.0))


def _posts_last_hour() -> int:
    # A private message counts here too. This is the one number for how much
    # she has spoken in the hour (the bridge reads it before it puts her a
    # row), and a private message is speech.
    cut = time.time() - 3600.0
    latest: Dict[str, Dict[str, Any]] = {}
    for r in outbox():
        latest.setdefault(str(r["oid"]), {}).update(r)
    return sum(1 for r in latest.values() if r.get("status") in ("queued", "sent")
               if float(r.get("ts") or 0.0) >= cut and r.get("kind") in ("reply", "post", "dm"))


def _queue(kind: str, target: str, text: str, channel: str = "",
           channel_id: str = "", person: str = "", *, guild_id: str = "",
           dialogue_context=None) -> Dict[str, Any]:
    row = {"oid": uuid.uuid4().hex[:12], "kind": kind, "target": str(target or ""),
           "channel": str(channel or ""), "channel_id": str(channel_id or ""),
           "text": str(text or ""), "ts": round(time.time(), 3), "status": "queued"}
    if person:
        row["person"] = str(person)
    if guild_id:
        row['guild_id'] = str(guild_id)
    if dialogue_context is not None:
        import dialogue_context as routing
        row.update(routing.metadata(_context(dialogue_context)))
    with _LOCK:
        _append_jsonl(_p("outbox.jsonl"), row)
    return row


def mark(oid: str, status: str, reason: str = "", sent_id: str = "") -> None:
    """The bridge's word on one act: sent, or failed with the reason. sent_id
    is the Discord id of what went out, so a reply to it reads as a reply
    to ME."""
    if not oid or status not in ("sent", "failed"):
        raise ValueError("A delivery receipt needs an act id and sent/failed status")
    with _LOCK:
        previous = status_of([str(oid)]).get(str(oid), {})
        if previous.get("status") == "sent":
            if status != "sent" or (sent_id and previous.get("sent_id") not in (None, "", str(sent_id))):
                raise ValueError("A sent act cannot change its delivery result")
            if not sent_id or previous.get("sent_id") == str(sent_id):
                return
        row = {**previous, "oid": str(oid), "status": str(status), "ts": round(time.time(), 3)}
        if reason:
            row["reason"] = str(reason)[:200]
        if sent_id:
            row["sent_id"] = str(sent_id)
        _append_jsonl(_p("outbox.jsonl"), row)


def reply(msg_id: str, text: str, *, context=None) -> str:
    """A reply under one message. The id is the one shown in brackets."""
    text = " ".join(str(text or "").split())
    if not text:
        return "I need the text of my reply."
    r = resolve_id(msg_id)
    if r is None:
        return (f"I do not have a message {str(msg_id)[:20]!r}. Recent ids: "
                + (recent_ids(context=context) or "(none)") + ".")
    if _outside_context(r, context):
        return 'That message is outside this conversation context. Nothing was queued.'
    try:
        route = row_context(r, context=context)
    except (ValueError, TypeError, KeyError):
        return 'That message has incomplete routing IDs. Nothing was queued.'
    cap = int(_cfg("max_posts_per_hour", 20))
    with _LOCK:
        if _posts_last_hour() >= cap:
            return f"I have posted {cap} times this hour, which is my cap. Later."
        if r.get("is_dm"):
            why = _dm_reply_problem(r, text)
            if why:
                return why
        row = _queue("reply", str(r.get("id")), text, channel=str(r.get("channel") or ""),
                     channel_id=str(r.get("channel_id") or ""), guild_id=route['guild_id'],
                     dialogue_context=route)
    where = "their DM" if r.get("is_dm") else "#" + str(r.get("channel") or "?")
    # Queued, not said. The bridge is another process and it can fail: three
    # of these did on 2026-09-05 and she had already been told all three
    # landed.
    return (f"My reply to {_person_label(r)} in {where} is queued to send "
            f"({row['oid']}): {text[:120]}")


def post(channel: str, text: str, *, context=None) -> str:
    """A post of my own in one of my channels. Never a DM I did not receive."""
    text = " ".join(str(text or "").split())
    name = str(channel or "").strip().lstrip("#").lower()
    if not text:
        return "I need the text of my post."
    choices = [c for c in channels()
               if str(c.get("name", "")).lower() == name or str(c.get("id", "")) == name]
    if len(choices) > 1:
        ids = ", ".join(str(c.get("id")) for c in choices)
        return f"I have more than one channel #{name}. I use its channel id: {ids}."
    ch = choices[0] if choices else None
    if ch is None:
        known = ", ".join("#" + str(c.get("name")) for c in channels())
        return f"I have no channel #{name}. Mine: {known or '(none yet)'}."
    scope = _context(context)
    channel_row = {'channel_id':str(ch.get('id') or ''), 'guild_id':str(ch.get('guild_id') or ''), 'is_dm':False}
    if _outside_context(channel_row, scope):
        return 'That channel is outside this conversation context. Nothing was queued.'
    try:
        route = row_context(channel_row, context=scope)
    except (ValueError, TypeError, KeyError):
        return 'That channel has incomplete routing IDs. Nothing was queued.'
    cap = int(_cfg("max_posts_per_hour", 20))
    with _LOCK:
        if _posts_last_hour() >= cap:
            return f"I have posted {cap} times this hour, which is my cap. Later."
        row = _queue("post", "", text, channel=str(ch.get("name")), channel_id=str(ch.get("id")),
                     guild_id=route['guild_id'], dialogue_context=route)
    return f"Posted in #{ch.get('name')} (queued, {row['oid']}): {text[:120]}"


# ---- ASTRA_DISCORD_REACT_GUARD (Wren, 21 Oct 2026; Jasper approved 10:52 BST; default 0 = exactly the old react) ----
# On: react() queues only (a) one Unicode emoji (ZWJ sequences, skin tones, variation selectors, flags and
# keycaps included) or one custom server emoji <:name:id> / <a:name:id>; (b) at most
# ASTRA_DISCORD_REACT_MAX_PER_HOUR reactions (default 12) in the last hour, counted apart from the posts cap;
# (c) never the same emoji twice on the same message once one is queued or sent (U+FE0F ignored when
# comparing; a custom emoji compares by its id). A refusal is a plain fact and nothing is queued.
REACT_GUARD_SWITCH = "ASTRA_DISCORD_REACT_GUARD"
REACT_MAX_DEFAULT = 12
_CUSTOM_EMOJI = re.compile(r"<(a?):([A-Za-z0-9_]{2,32}):(\d{15,21})>")
_ZWJ, _VS16, _VS15, _KEYCAP = "\u200d", "\ufe0f", "\ufe0e", "\u20e3"
_EMOJI_RANGES = ((0x1F000, 0x1F0FF), (0x1F10D, 0x1F1AD), (0x1F201, 0x1F2FF), (0x1F300, 0x1F5FF),
                 (0x1F600, 0x1F64F), (0x1F680, 0x1F6FF), (0x1F700, 0x1F7FF), (0x1F800, 0x1F8FF),
                 (0x1F900, 0x1F9FF), (0x1FA70, 0x1FAFF), (0x2600, 0x27BF), (0x2300, 0x23FF),
                 (0x2B00, 0x2BFF), (0x2190, 0x21FF), (0x25A0, 0x25FF), (0x2900, 0x297F))
_EMOJI_SINGLES = {0x00A9, 0x00AE, 0x203C, 0x2049, 0x2122, 0x2139, 0x24C2, 0x3030, 0x303D, 0x3297, 0x3299}


def react_guard_on() -> bool:
    return os.environ.get(REACT_GUARD_SWITCH, "0").strip().lower() in ("1", "on", "yes", "true")


def _react_max() -> int:
    try:
        return max(0, int(os.environ.get("ASTRA_DISCORD_REACT_MAX_PER_HOUR", str(REACT_MAX_DEFAULT)).strip()))
    except ValueError:
        return REACT_MAX_DEFAULT


def _emoji_base(ch: str) -> bool:
    cp = ord(ch)
    if cp in _EMOJI_SINGLES:
        return True
    if 0x1F1E6 <= cp <= 0x1F1FF or 0x1F3FB <= cp <= 0x1F3FF:   # regional indicators / skin tones: not alone
        return False
    import unicodedata  # noqa: PLC0415
    return unicodedata.category(ch) == "So" and any(a <= cp <= b for a, b in _EMOJI_RANGES)


def _emoji_part(part: str) -> bool:
    """One ZWJ component: a base emoji, then at most a variation selector and/or a skin tone."""
    if not part or not _emoji_base(part[0]):
        return False
    rest = part[1:]
    if rest[:1] in (_VS16, _VS15):
        rest = rest[1:]
    if rest[:1] and 0x1F3FB <= ord(rest[0]) <= 0x1F3FF:
        rest = rest[1:]
    if rest[:1] == _VS16:
        rest = rest[1:]
    return rest == ""


def is_one_emoji(text: str) -> bool:
    """One Unicode emoji grapheme, or one custom server emoji <:name:id> / <a:name:id>. Stdlib only."""
    e = str(text or "")
    if not e or len(e) > 64:
        return False
    if _CUSTOM_EMOJI.fullmatch(e):
        return True
    if len(e) == 2 and all(0x1F1E6 <= ord(c) <= 0x1F1FF for c in e):       # a flag: two regional indicators
        return True
    if (e[0] == "\U0001F3F4" and len(e) >= 4 and e[-1] == "\U000E007F"      # a subdivision flag (tag sequence)
            and all(0xE0020 <= ord(c) <= 0xE007E for c in e[1:-1])):
        return True
    if len(e) in (2, 3) and e[0] in "0123456789#*" and e[-1] == _KEYCAP and (len(e) == 2 or e[1] == _VS16):
        return True                                                         # a keycap
    parts = e.split(_ZWJ)
    return len(parts) <= 8 and all(_emoji_part(p) for p in parts)


def _emoji_key(text: str) -> str:
    m = _CUSTOM_EMOJI.fullmatch(text)
    return "custom:" + m.group(3) if m else text.replace(_VS16, "")


def _reacts_latest() -> List[Dict[str, Any]]:
    latest: Dict[str, Dict[str, Any]] = {}
    for r in outbox():
        latest.setdefault(str(r["oid"]), {}).update(r)
    return [r for r in latest.values() if r.get("kind") == "react" and r.get("status") in ("queued", "sent")]


def _reacts_last_hour() -> int:
    """Reactions queued or sent in the last hour. Separate from _posts_last_hour (reply/post/dm), which is unchanged."""
    cut = time.time() - 3600.0
    return sum(1 for r in _reacts_latest() if float(r.get("ts") or 0.0) >= cut)


def _react_problem(target: str, emoji: str) -> str:
    if not is_one_emoji(emoji):
        return (f"ERROR: {emoji[:40]!r} is not a single emoji or a custom emoji like <:name:id>. "
                "Nothing was queued.")
    cap = _react_max()
    done = _reacts_last_hour()
    if done >= cap and not __import__('her_way').on('ASTRA_NO_REACT_CAP'):   # audit F4: no reaction cap
        return (f"I have reacted {done} times in the last hour; my reaction cap is {cap} an hour. "
                "Nothing was queued.")
    key = _emoji_key(emoji)
    if any(str(r.get("target")) == target and _emoji_key(str(r.get("text") or "")) == key
           for r in _reacts_latest()):
        return f"My {emoji} reaction on that message is already queued or sent. Nothing was queued."
    return ""


def react(msg_id: str, emoji: str, *, context=None) -> str:
    emoji = str(emoji or "").strip()
    if not emoji:
        return "I need the emoji."
    r = resolve_id(msg_id)
    if r is None:
        return (f"I do not have a message {str(msg_id)[:20]!r}. Recent ids: "
                + (recent_ids(context=context) or "(none)") + ".")
    if _outside_context(r, context):
        return 'That message is outside this conversation context. Nothing was queued.'
    try:
        route = row_context(r, context=context)
    except (ValueError, TypeError, KeyError):
        return 'That message has incomplete routing IDs. Nothing was queued.'
    if react_guard_on():   # ASTRA_DISCORD_REACT_GUARD: the three checks, then the same queue as before
        with _LOCK:
            why = _react_problem(str(r.get("id")), emoji)
            if why:
                return why
            row = _queue("react", str(r.get("id")), emoji, channel=str(r.get("channel") or ""),
                         channel_id=str(r.get("channel_id") or ""), guild_id=route['guild_id'], dialogue_context=route)
        return f"Reacted {emoji} to {_person_label(r)}'s message (queued, {row['oid']})"
    row = _queue("react", str(r.get("id")), emoji, channel=str(r.get("channel") or ""),
                 channel_id=str(r.get("channel_id") or ""), guild_id=route['guild_id'], dialogue_context=route)
    return f"Reacted {emoji} to {_person_label(r)}'s message (queued, {row['oid']})"


# ------------------------------------------------- reactions to MY messages
# ASTRA_DISCORD_REACTION_PERCEPTS (Wren, 21 Oct 2026; Jasper asked 12:55 BST). The bridge hands each
# reaction here; only reactions on a message I sent, by someone who is not me, a real emoji, once per
# (message, person, emoji), capped per hour, are kept in reactions_in.jsonl. Nothing here starts a turn or
# enters my inbox: people_folders.py files them into that person's folder as facts.
REACTION_SWITCH = "ASTRA_DISCORD_REACTION_PERCEPTS"


def reaction_percepts_on() -> bool:
    return os.environ.get(REACTION_SWITCH, "0").strip().lower() in ("1", "on", "yes", "true")


def _reaction_caps() -> Tuple[int, int]:
    def _i(k, d):
        try:
            return max(0, int(os.environ.get(k, str(d)).strip()))
        except ValueError:
            return d
    return _i("ASTRA_DISCORD_REACTION_PERCEPTS_PER_HOUR", 30), _i("ASTRA_DISCORD_REACTION_PERCEPTS_PER_PERSON_HOUR", 10)


def note_reaction(row: Dict[str, Any], me_id: str = "") -> str:
    """One reaction from the bridge. Returns what became of it: kept / off / mine / not_mine / bad_emoji /
    duplicate / cap. Stdlib only; never raises for a bad row."""
    if not reaction_percepts_on():
        return "off"
    try:
        uid = str(row.get("user_id") or "").strip()
        mid = str(row.get("message_id") or "").strip()
        emoji = str(row.get("emoji") or "").strip()
    except AttributeError:
        return "bad_row"
    if not uid or not mid or (me_id and uid == str(me_id)):
        return "mine"
    if not is_one_emoji(emoji):
        return "bad_emoji"
    with _LOCK:
        mine = {}
        latest: Dict[str, Dict[str, Any]] = {}
        for r in outbox():
            latest.setdefault(str(r.get("oid")), {}).update(r)
        for r in latest.values():
            if r.get("sent_id") and r.get("kind") in ("reply", "post", "dm"):
                mine[str(r["sent_id"])] = r
        mrow = mine.get(mid)
        if mrow is None:
            return "not_mine"
        path = _p("reactions_in.jsonl")
        try:
            have = _read_jsonl(path)
        except DiscordStateError:
            have = []
        key = _emoji_key(emoji)
        if any(str(h.get("message_id")) == mid and str(h.get("user_id")) == uid
               and _emoji_key(str(h.get("emoji") or "")) == key for h in have):
            return "duplicate"
        per_hour, per_person = _reaction_caps()
        cut = time.time() - 3600.0
        recent = [h for h in have if float(h.get("ts") or 0) >= cut]
        if len(recent) >= per_hour or sum(1 for h in recent if str(h.get("user_id")) == uid) >= per_person:
            return "cap"
        out = {"rid": uuid.uuid4().hex[:12], "ts": round(time.time(), 3), "message_id": mid, "user_id": uid,
               "user_name": " ".join(str(row.get("user_name") or "").split())[:40], "emoji": emoji[:64],
               "channel_id": str(row.get("channel_id") or mrow.get("channel_id") or ""),
               "guild_id": str(row.get("guild_id") or mrow.get("guild_id") or ""),
               "my_oid": str(mrow.get("oid") or ""), "my_kind": str(mrow.get("kind") or ""),
               "my_text": " ".join(str(mrow.get("text") or "").split())[:160]}
        for k in ("dialogue_context", "dialogue_scope"):
            if k in mrow:
                out[k] = mrow[k]
        _append_jsonl(path, out)
    return "kept"


# ------------------------------------------------- a person, privately
# A private message is an act like the others (queued here, sent by the bridge,
# marked sent or failed), but it lands in someone's own space, so it has the most
# rules and a plain sentence for every refusal: she learns the rule from it.
MAX_DM_CHARS = 400        # the same limit as a reply or a post
DM_GAP_S = 600.0          # at most one to the same person in this long ...
DM_PER_HOUR = 5           # ... and at most this many an hour, to anyone
_SELF_NAMES = ("astra", "me", "myself", "self")
# Consent: she writes only to a person who has spoken TO her within
# DM_CONSENT_S, and never twice without an answer. A closed DM is not knocked
# on again for a week. The caps alone would let one silent person be written
# to a hundred and twenty times a day.
DM_CONSENT_S = 7 * 86400.0       # they spoke to her within this long (and again after each of mine)
# A failed private message that definitely never reached them. Any other failure (a timeout,
# an error after the send) may have been a delivery, so it counts as one they have not answered.
_NOT_DELIVERED = ("closed to me", "no such discord account", "too long for a private message",
                  "switched off", "my own", "is a bot", "nothing to say", "no discord user id",
                  "too fast or restricted", "asked me to stop", "routing disagrees",
                  "invalid admission time")
DM_BACKOFF_S = 6 * 3600.0        # after Discord says "too fast" or "restricted", no private message to anyone for this long
DM_CLOSED_S = 7 * 86400.0        # after "their DMs are closed to me", not again for this long
RELAY_WORDS = 7                  # this many words in a row from someone else's message ...
RELAY_WORDS_DM = 5               # ... or from someone else's PRIVATE message, is a quotation
RELAY_LOOKBACK_S = 7 * 86400.0
_URL_RE = re.compile(r"(?i)(https?://|www\.|discord\.gg|discord(?:app)?\.com|"
                     r"\b[a-z0-9-]+\.(?:com|net|org|gg|io|co\.uk|ru|xyz|ly|me|tk|app|link|click)\b)")
_SECRET_RE = re.compile(r"(?i)(\b[MNO][A-Za-z0-9_-]{23,27}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{25,}|"
                        r"\bsk-[A-Za-z0-9_-]{16,}|\b[A-Za-z0-9+/_=-]{40,}\b|\b[A-Za-z]:\\[\w .\\-]{3,}|"
                        r"ASTRA_[A-Z_]*(?:TOKEN|KEY)|\bpassword\s*(?:is|:|=))")


def _book() -> Dict[str, Any]:
    """My people book, read and never written. {} when it cannot be read: with
    no book there is nobody she can name."""
    try:
        import people as _pp  # noqa: PLC0415 -- the bridge imports this module and has no use for the book
        d = _pp._load()
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _door(entry: Any) -> str:
    """The Discord user id filed on one entry of the book, or ''."""
    if not isinstance(entry, dict):
        return ""
    pids = entry.get("platform_ids")
    return str(pids.get("discord") or "").strip() if isinstance(pids, dict) else ""


def _bot_ids() -> set:
    """Discord ids the bridge saw write as a bot or a webhook (is_bot on the
    row, since 2026-10-05). An older row has no flag, so an old bot is not
    known here; deliver() asks Discord itself (user.bot) before it sends."""
    return {str(r.get("author_id")) for r in inbox() if r.get("is_bot") and r.get("author_id")}


def reachable() -> List[str]:
    """Whom she can write to: everyone in her book with a Discord account, by
    the name she knows them by (Morgan, not the name of the account they came
    in by), without bots and without parts of herself."""
    book, bots = _book(), _bot_ids()
    out: List[str] = []
    for n, e in book.items():
        i = _door(e)
        if not i or i in bots:
            continue
        p = str(e.get("same_as") or n)          # the rule of people.resolve
        pe = book.get(p)
        if str((pe if isinstance(pe, dict) else e).get("kind") or "person") in ("system", "self"):
            continue
        if p not in out:
            out.append(p)
    return sorted(out, key=str.lower)


def _whom() -> str:
    """Whom she is told she can message: the people she may write to NOW, which is
    those who spoke to her lately (message_act's first rule), not everyone in the book."""
    cut = time.time() - DM_CONSENT_S
    names = [n for n in reachable() if _heard_since(_ids_of(n), cut)]
    return (", ".join(names[:10]) + (f" and {len(names) - 10} more" if len(names) > 10 else "")
            ) or "(no one yet)"


def _address(person: str) -> Tuple[str, str, str]:
    """Whom a private message is for: (name, Discord user id, '') -- or ('', '',
    the sentence she reads when it cannot go).

    The name goes through people.resolve, so Morgan, who has no account on her
    own entry, is found through mesx7235, the entry the account came in by.
    An account she names exactly wins: write mesx7235 and it is that account.
    The person's own name does not: Morgan collects every account filed under
    her, so a second account on the primary's own entry (hand-edited, or filed
    before register_discord stopped adopting names) is refused like any other
    second account, not silently preferred. A person with two accounts on file
    and no account named is refused, because the one thing worse than a
    private message that did not go is one that went to the wrong account."""
    typed = " ".join(str(person or "").split()).lstrip("@").strip()[:60]
    if not typed:
        return "", "", "I need the name of the person this is for."
    if typed.lower() in _SELF_NAMES:
        return "", "", "That is me. A private message is for someone else."
    book = _book()
    key = next((k for k in book if str(k).lower() == typed.lower()), "")
    if not key:
        return "", "", (f"I do not know anyone called {typed!r}. People I can message: {_whom()}.")
    try:
        import people as _pp  # noqa: PLC0415
        primary = _pp.resolve(key)
    except Exception:  # noqa: BLE001
        primary = str(((book.get(key) if isinstance(book.get(key), dict) else {}).get("same_as")) or key)
    if primary not in book:
        primary = key
    pe = book.get(primary) if isinstance(book.get(primary), dict) else {}
    ke = book.get(key) if isinstance(book.get(key), dict) else {}
    kind = str(pe.get("kind") or "person")
    if kind == "self":
        return "", "", "That is me. A private message is for someone else."
    if kind == "system" or str(ke.get("kind") or "") == "system":
        return "", "", (f"{primary} is a part of me, not a person. "
                        f"People I can message: {_whom()}.")
    doors: Dict[str, List[str]] = {}
    if key != primary and _door(book.get(key)):
        doors[_door(book.get(key))] = [key]
    else:
        kin = [primary] + [str(a) for a in (pe.get("aliases") if isinstance(pe.get("aliases"), list) else [])]
        kin += [str(n) for n, e in book.items()
                if isinstance(e, dict) and str(e.get("same_as") or "") == primary]
        for n in dict.fromkeys(kin):
            i = _door(book.get(n))
            if i:
                doors.setdefault(i, []).append(n)
    if not doors:
        return "", "", (f"I have no Discord account on file for {primary}, so there is nowhere "
                        f"to send it. People I can message: {_whom()}.")
    if len(doors) > 1:
        names = ", ".join(n for ns in doors.values() for n in ns)
        return "", "", (f"{primary} has more than one Discord account on file ({names}); "
                        "I say which one I mean.")
    uid = next(iter(doors))
    if uid in _bot_ids():
        return "", "", f"{primary} is a bot, not a person. I do not message bots."
    return primary, uid, ""


def _ids_of(primary: str) -> set:
    """Every Discord id filed under one person: the primary's own, its aliases'
    and every entry that says it is the same (the rule of _address)."""
    book = _book()
    pe = book.get(primary) if isinstance(book.get(primary), dict) else {}
    kin = [primary] + [str(a) for a in (pe.get("aliases") if isinstance(pe.get("aliases"), list) else [])]
    kin += [str(n) for n, e in book.items() if isinstance(e, dict) and str(e.get("same_as") or "") == primary]
    return {i for i in (_door(book.get(n)) for n in dict.fromkeys(kin)) if i}


def _primary_of(uid: str) -> str:
    """The primary name of whoever holds this Discord id, or ''."""
    book = _book()
    for n, e in book.items():
        if _door(e) == uid:
            return str((e or {}).get("same_as") or n)
    return ""


def _words(text: Any) -> List[str]:
    return re.findall(r"[a-z0-9']+", str(text or "").lower())


# ---- ASTRA_ALIAS_ADDRESS (group presence, 2026-10-17; default 0 = exactly the old rules) ----
# Her own names come from her people book (the "Astra" entry's main name and aliases, read
# through people.py, never written); everyone else's from the same book (main names, aliases,
# given names). A message that OPENS by speaking to someone else ("Jasper, did you see what
# Astra said?") is to them, not to her, unless her own name is in its first two words or
# joined on with "and"/"or" ("Jasper and Astra, look").
_ALIAS_TTL_S = 60.0
_ALIAS_CACHE: Dict[str, Any] = {"t": 0.0, "hers": ("astra",), "others": frozenset()}
_ALIAS_LOCK = threading.Lock()
_OPENERS = frozenset("hey hi hello hiya yo ok okay so oh and but well right um uh listen look sorry thanks".split())
_NOT_NAMES = frozenset("me you ok it he she we the a i and or no yes hi hey they us my our all everyone".split())


def alias_address_on() -> bool:
    return os.environ.get("ASTRA_ALIAS_ADDRESS", "0").strip().lower() in ("1", "on", "yes", "true")


def _name_words(name: Any) -> List[str]:
    """The one-word spoken forms of a name: the whole name if it is one word, else its first word."""
    words = _words(name)
    return [words[0]] if words else []


def _load_alias_sets() -> Tuple[Tuple[str, ...], frozenset]:
    hers = ["astra"]
    others: set = set()
    try:
        import people  # noqa: PLC0415  read-only helpers (resolve, aliases_of, given_name, known_names)
        mine = [people.resolve("Astra")] + people.aliases_of("Astra")
        for n in mine:
            for w in _name_words(n):
                if len(w) >= 3 and w not in hers and w not in _NOT_NAMES:
                    hers.append(w)
        for key in people.known_names(kinds=["person", "discord", "agent"]):
            forms = [key, people.resolve(key), people.given_name(key)] + people.aliases_of(key)
            for n in forms:
                for w in _name_words(n):
                    if len(w) >= 3 and w not in _NOT_NAMES:
                        others.add(w)
    except Exception:  # noqa: BLE001 -- no book: her literal name only, nobody else known
        pass
    return tuple(hers), frozenset(others - set(hers))


def _alias_sets() -> Tuple[Tuple[str, ...], frozenset]:
    now = time.time()
    with _ALIAS_LOCK:
        if now - float(_ALIAS_CACHE["t"]) < _ALIAS_TTL_S:
            return _ALIAS_CACHE["hers"], _ALIAS_CACHE["others"]
    hers, others = _load_alias_sets()
    with _ALIAS_LOCK:
        _ALIAS_CACHE.update(t=now, hers=hers, others=others)
    return hers, others


def her_names() -> Tuple[str, ...]:
    """What she is called, lower case: ("astra",) with the switch off (the old literal)."""
    if not alias_address_on():
        return ("astra",)
    return _alias_sets()[0]


def opens_to_someone_else(words: List[str], hers: Any = ()) -> bool:
    """Does a message open by speaking to another known person ("Jasper, ...", "hey Morgan ...")?
    False with the switch off. A name of hers never counts as someone else's."""
    if not alias_address_on():
        return False
    mine = set(hers) | set(her_names())
    others = _alias_sets()[1] - mine
    for w in words[:3]:
        w = str(w).lower()
        if w in _OPENERS:
            continue
        return w in others
    return False


def _spoke_to_me(r: Dict[str, Any], mine: set) -> bool:
    """Was this inbox row spoken TO her (the bridge's addressed(), by the
    fields it leaves on the row): an @mention or a DM (mentions_me), a reply to
    her, or her name in the first four words. Never a bot.
    ASTRA_ALIAS_ADDRESS: any of her names from her people book counts, and a
    message that opens by speaking to someone else is not to her unless one of
    her names is in its first two words."""
    if r.get("is_bot"):
        return False
    if r.get("mentions_me") or r.get("is_dm") or str(r.get("reply_to_author") or "") == "me":
        return True
    if str(r.get("reply_to") or "") in mine:
        return True
    words = _words(r.get("text"))
    if alias_address_on():
        hers = her_names()
        at = next((i for i, w in enumerate(words) if w in hers), -1)
        if at < 0:
            return False
        if at >= 2 and words[at - 1] not in ("and", "or") and opens_to_someone_else(words, hers):
            return False
        to_someone_else = bool(r.get("mentions")) or str(r.get("reply_to_author") or "") not in ("", "me")
        return at < 4 or not to_someone_else
    if "astra" not in words:
        return False
    to_someone_else = bool(r.get("mentions")) or str(r.get("reply_to_author") or "") not in ("", "me")
    return words.index("astra") < 4 or not to_someone_else


def _heard_since(ids: set, since: float) -> Dict[str, Any]:
    """The newest thing one of these accounts said TO her after `since`, as its inbox
    row, or {}."""
    mine, newest = _my_sent_ids(), {}
    for r in inbox():
        t = float(r.get("ts") or 0.0)
        if (t > since and t >= float(newest.get("ts") or 0.0) and str(r.get("author_id") or "") in ids
                and _spoke_to_me(r, mine)):
            newest = r
    return newest


# Consent can be withdrawn. "Stop messaging me" is said TO her, so by the rule above it would
# unlock one more private message -- the one thing it asks her not to send. It is read as what
# it is. Wide on purpose: a false match only means one message she did not send.
_STOP_RE = re.compile(r"(?i)\b(?:stop|quit|cease|don'?t|do not|never|no more|enough|please no)\b[^.!?\n]{0,40}"
                      r"\b(?:dm(?:s|ing|'ing)?|pm(?:s|ing)?|messag(?:e|es|ing)|writ(?:e|ing)|text(?:ing)?|"
                      r"contact(?:ing)?|bother(?:ing)?)\b|\bleave me alone\b|\bunsubscribe\b|\bopt[- ]?out\b")


def _private_stop_problem(uid: str) -> str:
    """Latest recipient intent, checked again immediately before a private send."""
    ids = {str(uid)} | _ids_of(_primary_of(str(uid)))
    heard = _heard_since(ids, 0.0)
    if heard and _STOP_RE.search(str(heard.get("text") or "")):
        return "They asked me to stop writing to them privately. I do not, unless they say otherwise to me."
    return ""


def _dm_text_problem(text: str, ids: set, now: float, links: bool = True) -> str:
    """The sentence she reads when what she means to say must not go, or ''.
    No link or invite (the one thing an unsolicited bot DM is judged by), nothing
    shaped like a key or a path on this machine, and no run of someone ELSE's own
    words: her words are hers, so a relay -- 'tell Morgan: <text a third person
    wrote>' -- or a quotation of someone's private message to a third person is
    refused. A paraphrase passes; this is a floor, not a judge of meaning."""
    if links and _URL_RE.search(text):
        return "I do not put a link or an invite in a private message to someone who did not ask for one."
    if _SECRET_RE.search(text):
        return "That looks like a key, a password or a path on this machine. I never send one."
    mine_w = _words(text)
    grams = {k: {tuple(mine_w[i:i + k]) for i in range(len(mine_w) - k + 1)}
             for k in (RELAY_WORDS_DM, RELAY_WORDS)}
    for r in inbox():
        if str(r.get("author_id") or "") in ids or now - float(r.get("ts") or 0.0) > RELAY_LOOKBACK_S:
            continue
        k = RELAY_WORDS_DM if r.get("is_dm") else RELAY_WORDS
        theirs = _words(r.get("text"))
        if grams[k] & {tuple(theirs[i:i + k]) for i in range(len(theirs) - k + 1)}:
            who = str(r.get("author") or "someone")
            return (f"That is {who}'s own wording, word for word. I do not repeat what one person "
                    f"said to me to another; I say it in my own words, or I ask {who} to say it themselves.")
    book = _book()
    for n, e in book.items():
        if not isinstance(e, dict) or n in _kin_names(ids, book) or not isinstance(e.get("facts"), list):
            continue
        for f in e["facts"]:
            theirs = _words(f.get("text") if isinstance(f, dict) else f)
            if grams[RELAY_WORDS] & {tuple(theirs[i:i + RELAY_WORDS]) for i in range(len(theirs) - RELAY_WORDS + 1)}:
                return (f"That is something I keep about {e.get('same_as') or n}, word for word. I do not "
                        "pass what I know of one person on to another; they can tell it themselves.")
    return ""


def _kin_names(ids: set, book: Dict[str, Any]) -> set:
    """The names in the book of the person who holds any of these Discord ids: the entry that
    holds the id, its primary, and every name that points at the primary."""
    prim = {str((e or {}).get("same_as") or n) for n, e in book.items() if _door(e) in ids}
    return prim | {n for n, e in book.items() if n in prim or str((e or {}).get("same_as") or "") in prim}


def _dm_reply_problem(r: Dict[str, Any], text: str) -> str:
    """A reply under someone's DM lands in the same private place a discord_message does, and
    used to go around every rule of it: any DM row, of any age, took a reply, and again, up to the
    hourly cap (twenty). So: one reply to one private message, one that is not a week old, and
    nothing in it that a private message may not hold (a link is allowed -- they wrote to her --
    but not a key, nor another person's words)."""
    now = time.time()
    if str(r.get("id")) in answered_ids():
        return "I already answered that private message. If they write again, I answer that."
    if now - float(r.get("ts") or 0.0) > DM_CONSENT_S:
        return "That private message is more than a week old; I do not answer it now."
    ids = {str(r.get("author_id") or "")}
    ids |= _ids_of(_primary_of(str(r.get("author_id") or "")))
    stop = _private_stop_problem(str(r.get("author_id") or ""))
    if stop:
        return stop
    return _dm_text_problem(text, ids, now, links=False)


def _dms_since(cut: float) -> List[Dict[str, Any]]:
    """Every private message she queued since `cut`, one row per act with its
    latest word, stamped with when it was QUEUED (queued_ts): mark() restamps
    a row with the time of the bridge's verdict, and the caps are about when
    she wrote, not when the bridge got to it."""
    first: Dict[str, float] = {}
    latest: Dict[str, Dict[str, Any]] = {}
    for r in outbox():
        o = str(r.get("oid") or "")
        if o:
            first.setdefault(o, float(r.get("ts") or 0.0))
            latest.setdefault(o, {}).update(r)
    return [{**r, "queued_ts": first[o]} for o, r in latest.items()
            if r.get("kind") == "dm" and first[o] >= cut]


def _minutes_ago(secs: float) -> str:
    m = int(max(0.0, secs) // 60)
    return "less than a minute ago" if m < 1 else f"{m} minute{'s' if m != 1 else ''} ago"


def message_act(person: str, text: str, *, context=None) -> Tuple[str, bool]:
    """A private message to one person, in my words: (the sentence I read, whether
    it was queued). Her tool returns this pair, so a refusal is not counted as
    something she did (calling.run_call: a tool may decline).

    Refused, each with its reason: no text, text over 400 characters, a name I
    do not know, no Discord account on file, a bot, myself or a part of me; one
    to the same person less than 10 minutes ago, five in the hour, or the
    hourly cap on everything I post. The two caps that are only about private
    messages count every one she queued, whether it went out or not: a message
    that failed because their DMs are closed still knocked on the door, and
    knocking again and again on a closed door is what a spam check looks for.
    Her own record also tells her it did not go out, so she is not left to
    guess why the next one is refused."""
    text = " ".join(str(text or "").split())
    if not text:
        return "I need the text of my message.", False
    if len(text) > MAX_DM_CHARS:
        return (f"My message is {len(text)} characters; a private message is at most "
                f"{MAX_DM_CHARS}. I say it shorter."), False
    name, uid, why = _address(person)
    if why:
        return why, False
    scope = _context(context)
    if scope['kind'] == 'discord' and (not scope['private'] or scope['audience_ids'] != [uid]):
        return 'That private recipient is outside this conversation context. Nothing was queued.', False
    ids = _ids_of(name) | {uid}
    gap = float(_cfg("dm_gap_min", DM_GAP_S / 60.0)) * 60.0
    per_hour = int(_cfg("max_dms_per_hour", DM_PER_HOUR))
    cap = int(_cfg("max_posts_per_hour", 20))
    with _LOCK:                     # the check and the queueing are one step
        now = time.time()
        problem = _dm_text_problem(text, ids, now)
        if problem:
            return problem, False
        # Consent first: it is the rule she most needs to read. Read from the
        # outbox and inbox FILES, so a restart forgets nothing.
        every = _dms_since(now - max(DM_CONSENT_S, DM_CLOSED_S, DM_BACKOFF_S))
        slowed = [r for r in every if r.get("status") == "failed" and now - r["queued_ts"] < DM_BACKOFF_S
                  and "too fast or restricted" in str(r.get("reason") or "")]
        if slowed:
            return ("Discord told me to slow down with private messages, or that my account is "
                    "restricted. I write none to anyone for " + str(int(DM_BACKOFF_S // 3600)) + " hours."), False
        theirs = [r for r in every if str(r.get("target")) in ids or str(r.get("person")) == name]
        # A private message that never reached them is not one they failed to answer (the
        # closed-door rule below is the one for a door that is shut); one that may have, is.
        last_dm = max((r["queued_ts"] for r in theirs
                       if r.get("status") != "failed"
                       or not any(k in str(r.get("reason") or "").lower() for k in _NOT_DELIVERED)),
                      default=0.0)
        closed = [r for r in theirs if r.get("status") == "failed" and now - r["queued_ts"] < DM_CLOSED_S
                  and "closed" in str(r.get("reason") or "").lower()]
        if closed:
            return (f"{name}'s private messages are closed to me (I tried "
                    f"{_minutes_ago(now - max(r['queued_ts'] for r in closed))}). I do not knock again "
                    f"for {int(DM_CLOSED_S // 86400)} days."), False
        heard = _heard_since(ids, max(last_dm, now - DM_CONSENT_S))
        if heard and _STOP_RE.search(str(heard.get("text") or "")):
            return (f"{name} asked me to stop writing to them privately. I do not, unless they say "
                    "otherwise to me."), False
        if not heard:
            if last_dm:
                return (f"I messaged {name} {_minutes_ago(now - last_dm)} and have not heard back. "
                        "I do not write to someone twice without an answer: I wait until they speak to me."), False
            return (f"{name} has not spoken to me lately. A private message answers someone who came to "
                    "me; I do not start one with a person who did not. In the channel I can say hello."), False
        mine = _dms_since(now - max(3600.0, gap))
        # The gap is about the PERSON: the same account under another name
        # (mesx7235 is Morgan) and another account of the same person (Twin A
        # and Twin B) are both someone she has just written to.
        to_them = [r for r in mine if (str(r.get("target")) == uid or str(r.get("person")) == name)
                   and now - r["queued_ts"] < gap]
        if to_them:
            last = max(to_them, key=lambda r: r["queued_ts"])
            ago = now - last["queued_ts"]
            wait = max(1, int(-(-(gap - ago) // 60)))
            went = " (it did not go out)" if last.get("status") == "failed" else ""
            return (f"I messaged {name} {_minutes_ago(ago)}{went}. I leave {int(gap // 60)} minutes "
                    f"between private messages to one person; in about {wait} minute(s) I may. If they "
                    "wrote to me, I answer under what they wrote with discord_reply."), False
        this_hour = [r for r in mine if now - r["queued_ts"] < 3600.0]
        if len(this_hour) >= per_hour:
            return (f"I have sent {len(this_hour)} private message(s) this hour, which is my cap "
                    "for them. Later."), False
        if _posts_last_hour() >= cap:
            return f"I have posted {cap} times this hour, which is my cap. Later.", False
        row = _queue("dm", uid, text, channel="DM", person=name,
                     channel_id=scope['channel_id'] if scope['kind'] == 'discord' else '',
                     dialogue_context=scope if scope['kind'] == 'discord' else None)
    # The words are not echoed, as a reply's are: she has just written them,
    # and this sentence is what her retained-call line keeps in front of her
    # for the next turns, whoever she is talking to then. A private message
    # must not ride along into the next conversation. They are in her outbox.
    return f"My private message to {name} is queued to send ({row['oid']}).", True


def message(person: str, text: str, *, context=None) -> str:
    """message_act, as the sentence she reads, the way reply() and post() give it."""
    return message_act(person, text, context=context)[0]


def bridge_beat_path() -> str:
    return os.path.join(DIR, "bridge.json")


def bridge_beat() -> Optional[Dict[str, Any]]:
    """The bridge's heartbeat {pid, ts}, or None if none was ever written.

    Read twice: on Windows a reader can catch the file mid-replace and see
    nothing, and one such read would flip the dashboard to NOT running for
    a poll."""
    for _ in range(2):
        try:
            with io.open(bridge_beat_path(), encoding="utf-8") as fh:
                d = json.load(fh)
            return d if isinstance(d, dict) else None
        except (OSError, ValueError):
            time.sleep(0.02)
    return None


def _beat_age(b: Dict[str, Any], now: Optional[float] = None) -> Optional[float]:
    """Finite elapsed time from one observed heartbeat, or unknown."""
    stamp = b.get("ts")
    if isinstance(stamp, bool) or isinstance(now, bool):
        return None
    try:
        stamp = float(stamp)
        current = float(now if now is not None else time.time())
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(stamp) or not math.isfinite(current) or stamp <= 0:
        return None
    age = current - stamp
    return age if math.isfinite(age) and age >= 0 else None


def bridge_alive(now: Optional[float] = None) -> bool:
    """Is a bridge running? A finite fresh past heartbeat is evidence."""
    age = _beat_age(bridge_beat() or {}, now)
    return age is not None and age <= BRIDGE_BEAT_S


BRIDGE_STOP_S = 60.0


def _bridge_instance(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{32}', value) is not None


def _bridge_stop_path(instance_id: str) -> str:
    if not _bridge_instance(instance_id):
        raise ValueError('invalid bridge instance')
    return _p('bridge-stop-' + instance_id + '.json')


def _valid_bridge_stop(row, instance_id, pid) -> bool:
    if (not isinstance(row, dict) or row.get('schema') != 'astra.bridge-stop.v1'
            or row.get('instance_id') != instance_id
            or type(row.get('pid')) is not int or row['pid'] != pid
            or not _bridge_instance(row.get('request_id'))):
        return False
    age = _beat_age(row)
    return age is not None and age <= BRIDGE_STOP_S


def request_bridge_shutdown() -> Dict[str, Any]:
    """Request only the exact fresh bridge instance; never infer it from a PID.

    Requests are create-only per random bridge lifetime. A successor cannot
    consume an old request even when the operating system reuses its PID.
    This is local lifecycle coordination, not authentication of local code.
    """
    beat = bridge_beat() or {}
    age = _beat_age(beat)
    pid, instance_id = beat.get('pid'), beat.get('instance_id')
    if (age is None or age > BRIDGE_BEAT_S or type(pid) is not int or pid <= 0
            or not _bridge_instance(instance_id)):
        return {'requested':False, 'reason':'no fresh identified bridge instance'}
    path = _bridge_stop_path(instance_id)
    with _LOCK:
        row = _read_json(path, {})
        if not row:
            row = {'schema':'astra.bridge-stop.v1', 'pid':pid, 'instance_id':instance_id,
                   'request_id':uuid.uuid4().hex, 'ts':time.time()}
            _write_json_once(path, row)
            row = _read_json(path, {})
        if not _valid_bridge_stop(row, instance_id, pid):
            return {'requested':False, 'reason':'existing bridge stop request is invalid or expired'}
    return {'requested':True, 'pid':pid, 'instance_id':instance_id,
            'request_id':row['request_id']}


def take_bridge_shutdown(instance_id: str, pid: Optional[int] = None) -> bool:
    """Consume one fresh exact request, using a create-only acknowledgement."""
    path = _bridge_stop_path(instance_id)
    pid = os.getpid() if pid is None else pid
    if type(pid) is not int or pid <= 0:
        return False
    row = _read_json(path, {})
    if not _valid_bridge_stop(row, instance_id, pid):
        return False
    # O_EXCL also arbitrates consumers across processes. Never rename/delete
    # a shared request after reading it: that could consume a newer request.
    acknowledgement = path[:-5] + '.ack.json'
    try:
        with io.open(acknowledgement, 'x', encoding='utf-8') as stream:
            json.dump({'schema':'astra.bridge-stop-ack.v1', 'instance_id':instance_id,
                       'pid':pid, 'request_id':row['request_id']}, stream, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError:
        return False
    except OSError:
        raise _state_error(acknowledgement, 'shutdown acknowledgement failed') from None
    return True


def _summary() -> Dict[str, Any]:
    """For the dashboard: counts and the tail of what I did."""
    rows = inbox()
    b = bridge_beat() or {}
    age = _beat_age(b)
    return {"on": on(), "channels": [c.get("name") for c in channels()],
            # Whether anything is actually holding the gateway. Without this
            # a bridge dead from a bad token looked the same as a healthy one.
            "bridge": {"alive": age is not None and age <= BRIDGE_BEAT_S,
                       "pid": b.get("pid"),
                       "age_s": round(age, 1) if age is not None else None},
            "seen_total": len(rows), "new": len(new_messages()),
            "read_tracking": {"mode": "message_ids", "legacy_channel_watermarks": bool(seen()),
                              "legacy_estimate_bound": _legacy_read_ids() is not None},
            "queued": len(queued()),
            "recent": [_line(r, 120) for r in rows[-8:]],
            # a private message has no channel to say where it went: who it was for
            "did": [{"kind": r.get("kind"), "channel": r.get("channel"),
                     "text": str(r.get("text", ""))[:120], "status": r.get("status"),
                     "ts": r.get("ts"), **({"person": str(r["person"])} if r.get("person") else {})}
                    for r in outbox()[-8:]]}


def summary() -> Dict[str, Any]:
    """A damaged mirror has unknown counts and an explicit repair error."""
    try:
        return _summary()
    except DiscordStateError as exc:
        b = bridge_beat() or {}
        age = _beat_age(b)
        return {"on": on(), "state_error": str(exc), "channels": [],
                "bridge": {"alive": age is not None and age <= BRIDGE_BEAT_S,
                           "pid": b.get("pid"), "age_s": round(age, 1) if age is not None else None},
                "seen_total": None, "new": None, "queued": None, "recent": [], "did": []}


__all__ = ["DIR", "DiscordStateError", "on", "inbox", "append_inbox", "channels", "set_channels", "seen",
           "names_in", "own_lines", "person_name", "row_context", "in_context",
           "mark_seen", "mark_read_ids", "freeze_legacy_read_scope", "ReadReport", "new_messages", "short_id", "resolve_id", "render", "new_text",
           "page", "block", "outbox", "queued", "mark", "reply", "post", "react",
           "dm_on", "message", "message_act", "reachable", "MAX_DM_CHARS",
           "summary", "recent_ids", "BRIDGE_BEAT_S", "bridge_beat_path", "bridge_beat",
           "bridge_alive"]
