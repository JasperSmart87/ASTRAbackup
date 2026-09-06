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
  outbox.jsonl   what I did: kind (reply, post, react), target, channel,
                 channel_id, text, ts, status (queued, sent, failed), reason
  seen.json      where I last read, per channel
  channels.json  the channels the bridge is watching

Stdlib only. Readable by hand. Deletable without harm.
"""
from __future__ import annotations

import io
import json
import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(ROOT, "astra_workspace", "discord")
_LOCK = threading.RLock()
# The bridge writes bridge.json {pid, ts} at start and every pump tick. A
# beat older than this is a bridge that is not running -- a hard kill leaves
# the file behind, and this is how long until that reads as dead.
BRIDGE_BEAT_S = 10.0


def on() -> bool:
    return os.environ.get("ASTRA_DISCORD", "0") == "1"


def _p(name: str) -> str:
    return os.path.join(DIR, name)


def _cfg(key: str, default):
    try:
        from config import CONFIG as _C  # noqa: PLC0415
        return type(default)(getattr(getattr(_C, "discord", None), key, default))
    except Exception:  # noqa: BLE001
        return default


def _read_jsonl(path: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        with io.open(path, encoding="utf-8-sig", errors="replace") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out.append(r)
    except OSError:
        return []
    return out


def _append_jsonl(path: str, row: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with io.open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _read_json(path: str, default):
    try:
        with io.open(path, encoding="utf-8-sig") as fh:
            d = json.load(fh)
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def _write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".{}.tmp".format(os.getpid())
    with io.open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


# ------------------------------------------------------------------ inbox
def inbox() -> List[Dict[str, Any]]:
    """Every message the bridge saw, oldest first, one per id."""
    rows = _read_jsonl(_p("inbox.jsonl"))
    by_id: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        if r.get("id") and r.get("text"):
            by_id[str(r["id"])] = r
    return sorted(by_id.values(), key=lambda r: float(r.get("ts") or 0.0))


def append_inbox(row: Dict[str, Any]) -> None:
    with _LOCK:
        _append_jsonl(_p("inbox.jsonl"), row)


def channels() -> List[Dict[str, Any]]:
    return [c for c in _read_json(_p("channels.json"), []) if isinstance(c, dict)]


def set_channels(rows: List[Dict[str, Any]]) -> None:
    with _LOCK:
        _write_json(_p("channels.json"), list(rows))


def seen() -> Dict[str, float]:
    d = _read_json(_p("seen.json"), {})
    return {str(k): float(v) for k, v in d.items() if isinstance(v, (int, float))}


def mark_seen(channel: str, ts: float) -> None:
    with _LOCK:
        d = seen()
        if float(ts) > d.get(str(channel), 0.0):
            d[str(channel)] = float(ts)
            _write_json(_p("seen.json"), d)


def answered_ids() -> set:
    """Messages I have replied to (queued or sent, not failed). Live
    2026-09-04 19:10 a mention was answered as a turn and a minute later my
    visit showed it as new, so I answered it twice. Dealt with is not new."""
    latest: Dict[str, Dict[str, Any]] = {}
    for r in outbox():
        if r.get("oid"):
            latest[str(r["oid"])] = r
    return {str(r.get("target")) for r in latest.values()
            if r.get("kind") == "reply" and r.get("status") != "failed" and r.get("target")}


def new_messages() -> List[Dict[str, Any]]:
    """What I have not read yet and not answered, oldest first."""
    s = seen()
    done = answered_ids()
    return [r for r in inbox()
            if float(r.get("ts") or 0.0) > s.get(str(r.get("channel") or ""), 0.0)
            and str(r.get("id")) not in done]


# --------------------------------------------------------------- rendering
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
    return {str(r.get("id")): str(r.get("author") or "?") for r in inbox()}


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
    who = str(r.get("author") or "?")
    if str(r.get("id")) in first:
        who += " (new to me)"
    to: List[str] = []
    tail = ""
    rt = str(r.get("reply_to") or "")
    if rt:
        target = str(r.get("reply_to_author") or "")
        if not target:
            target = "me" if rt in mine else by_id.get(rt, "")
        if target:
            to.append(target)
        else:
            tail = " (a reply to " + short_id(rt) + ")"
    if r.get("mentions_me") and "me" not in to:
        to.append("me")
    for n in (r.get("mentions") or []):
        n = str(n or "").strip()
        if n and n not in to:
            to.append(n)
    arrow = (" -> " + ", ".join(to)) if to else ""
    return f"[{_hm(r.get('ts'))} · {short_id(r.get('id'))}] {where} {who}{arrow}: {text}{tail}"


def render(rows: List[Dict[str, Any]], chars: Optional[int] = None) -> str:
    chars = int(chars or _cfg("msg_chars", 200))
    first, by_id, mine = _first_ids(), _author_by_id(), _my_sent_ids()
    return "\n".join("  " + _line(r, chars, first, by_id, mine) for r in rows)


def names_in(rows: List[Dict[str, Any]]) -> List[Tuple[str, bool]]:
    """Who wrote these, in order of first appearance, and whether each is
    new to me -- their first message in my inbox is among these."""
    first = _first_ids()
    out: List[Tuple[str, bool]] = []
    seen_: set = set()
    for r in rows:
        a = str(r.get("author") or "").strip()
        if a and a not in seen_:
            seen_.add(a)
            out.append((a, str(r.get("id")) in first))
    return out


def own_lines(channel: str, since: float = 0.0, until: float = 0.0,
              chars: Optional[int] = None) -> List[Tuple[float, str]]:
    """My own replies and posts in a channel, as lines in the thread, so I
    can follow a conversation I am part of. (ts, line), latest status per
    act; failed ones are not in the thread."""
    chars = int(chars or _cfg("msg_chars", 200))
    name = str(channel or "").strip().lstrip("#").lower()
    latest: Dict[str, Dict[str, Any]] = {}
    for r in outbox():
        if r.get("oid"):
            latest[str(r["oid"])] = r
    by_id = _author_by_id()
    out: List[Tuple[float, str]] = []
    for r in latest.values():
        if r.get("kind") not in ("reply", "post") or r.get("status") == "failed":
            continue
        if str(r.get("channel") or "").lower() != name:
            continue
        ts = float(r.get("ts") or 0.0)
        if (since and ts < since) or (until and ts > until):
            continue
        to = by_id.get(str(r.get("target") or ""), "") if r.get("kind") == "reply" else ""
        text = " ".join(str(r.get("text") or "").split())[: max(20, chars)]
        mark_ = "" if r.get("status") == "sent" else " (queued)"
        out.append((ts, f"[{_hm(ts)} · me] #{name} me{(' -> ' + to) if to else ''}: {text}{mark_}"))
    return sorted(out)


def recent_ids(limit: int = 8) -> str:
    rows = inbox()[-int(limit):]
    return ", ".join(short_id(r.get("id")) + " (" + str(r.get("author", "?")) + ")" for r in rows)


def new_text(limit: Optional[int] = None) -> str:
    """What is new since I last looked, oldest first, up to read_limit. It
    marks what it shows as seen; a second call shows the next batch."""
    limit = int(limit or _cfg("read_limit", 10))
    rows = new_messages()
    if not rows:
        return "Nothing new on my Discord since I last looked."
    shown = rows[:limit]
    for r in shown:
        mark_seen(str(r.get("channel") or ""), float(r.get("ts") or 0.0))
    who = names_in(shown)
    head = f"{len(rows)} new message(s) on my Discord, from " + ", ".join(
        n + (" (new to me)" if new else "") for n, new in who)
    if len(rows) > len(shown):
        head += f"; the oldest {len(shown)} are here, {len(rows) - len(shown)} more after them"
    # SO I CAN FOLLOW: the two messages before the new ones in each channel,
    # and my own lines in that stretch. Without this a reply arrived as a
    # line with no thread behind it, and what I had said was nowhere.
    ctx: List[Tuple[float, str]] = []
    all_rows = inbox()
    first, by_id, mine = _first_ids(), _author_by_id(), _my_sent_ids()
    chars = int(_cfg("msg_chars", 200))
    for ch in dict.fromkeys(str(r.get("channel") or "") for r in shown):
        first_new = min(float(r.get("ts") or 0.0) for r in shown if str(r.get("channel") or "") == ch)
        before = [r for r in all_rows
                  if str(r.get("channel") or "") == ch and float(r.get("ts") or 0.0) < first_new][-2:]
        ctx.extend((float(r.get("ts") or 0.0), _line(r, chars, first, by_id, mine)) for r in before)
        since = min((float(r.get("ts") or 0.0) for r in before), default=first_new - 3600.0)
        ctx.extend(own_lines(ch, since=since, chars=chars))
    ctx.sort()
    body = ""
    if ctx:
        body += "earlier, so I can follow:\n" + "\n".join("  " + ln for _, ln in ctx) + "\nnew:\n"
    return (head + ". I answer one with discord_reply(id, text), using the id in "
            "brackets; I may also do nothing.\n" + body + render(shown))


def page(channel: str, limit: Optional[int] = None, offset: int = 0) -> str:
    """One page of a channel, newest last. offset counts back from the end."""
    limit = max(1, min(int(limit or _cfg("read_limit", 10)), 10))
    offset = max(0, int(offset or 0))
    name = str(channel or "").strip().lstrip("#").lower()
    if not name:
        return "Which channel? Mine: " + (", ".join("#" + str(c.get("name")) for c in channels()) or "(none yet)")
    rows = [r for r in inbox() if str(r.get("channel") or "").lower() == name]
    if not rows:
        known = ", ".join("#" + str(c.get("name")) for c in channels())
        return f"Nothing in #{name} that I have seen. Mine: {known or '(none yet)'}"
    end = len(rows) - offset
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
                           chars=chars))
    lines.sort()
    return (f"#{name}, {len(rows)} message(s) I have seen; showing {start + 1}-{end}"
            + (f" ({older} older)" if older else "") + ", newest last:\n"
            + "\n".join("  " + ln for _, ln in lines))


def block() -> str:
    """One block for the present moment. Facts only; empty when nothing is new."""
    if not on():
        return ""
    rows = new_messages()
    if not rows:
        return ""
    per: Dict[str, int] = {}
    who: List[str] = []
    for r in rows:
        key = "DM" if r.get("is_dm") else "#" + str(r.get("channel") or "?")
        per[key] = per.get(key, 0) + 1
        a = str(r.get("author") or "")
        if a and a not in who:
            who.append(a)
    parts = ", ".join(f"{k} {v}" for k, v in per.items())
    names = ", ".join(who[:6]) + (" and others" if len(who) > 6 else "")
    return (f"MY DISCORD HAS {len(rows)} NEW MESSAGE(S) since I last looked "
            f"({parts}; from {names}). Nobody has asked me for anything."
            + missed_block())


def missed_block(since: float = 0.0) -> str:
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
    rows = unsent(since)
    if not rows:
        return ""
    lines = ["", "SOMETHING I MEANT TO SEND DID NOT GO OUT:"]
    for r in rows[-3:]:
        where = "#" + str(r.get("channel") or "?")
        why = str(r.get("reason") or "no reason given")
        lines.append("  my {} in {} was not sent ({}): {!r}".format(
            r.get("kind") or "message", where, why[:60],
            str(r.get("text") or "")[:80]))
    lines.append("  Whatever I thought I had said there, I have not said it.")
    return "\n".join(lines)


# ---------------------------------------------------------------- outbox
def outbox() -> List[Dict[str, Any]]:
    return _read_jsonl(_p("outbox.jsonl"))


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
    deadline = time.time() + max(0.0, float(timeout))
    want = [str(o) for o in (oids or [])]
    while True:
        got = status_of(want)
        if all(str(got.get(o, {}).get("status") or "queued") != "queued" for o in want):
            return got
        if time.time() >= deadline:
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
            latest[str(r["oid"])] = r
    return sorted((r for r in latest.values() if r.get("status") == "queued"),
                  key=lambda r: float(r.get("ts") or 0.0))


def _posts_last_hour() -> int:
    cut = time.time() - 3600.0
    return sum(1 for r in queued() + [r for r in outbox() if r.get("status") == "sent"]
               if float(r.get("ts") or 0.0) >= cut and r.get("kind") in ("reply", "post"))


def _queue(kind: str, target: str, text: str, channel: str = "",
           channel_id: str = "") -> Dict[str, Any]:
    row = {"oid": uuid.uuid4().hex[:12], "kind": kind, "target": str(target or ""),
           "channel": str(channel or ""), "channel_id": str(channel_id or ""),
           "text": str(text or ""), "ts": round(time.time(), 3), "status": "queued"}
    with _LOCK:
        _append_jsonl(_p("outbox.jsonl"), row)
    return row


def mark(oid: str, status: str, reason: str = "", sent_id: str = "") -> None:
    """The bridge's word on one act: sent, or failed with the reason. sent_id
    is the Discord id of what went out, so a reply to it reads as a reply
    to ME."""
    row = {"oid": str(oid), "status": str(status), "ts": round(time.time(), 3)}
    if reason:
        row["reason"] = str(reason)[:200]
    if sent_id:
        row["sent_id"] = str(sent_id)
    for r in queued():
        if str(r.get("oid")) == str(oid):
            row = {**r, **row}
            break
    with _LOCK:
        _append_jsonl(_p("outbox.jsonl"), row)


def reply(msg_id: str, text: str) -> str:
    """A reply under one message. The id is the one shown in brackets."""
    text = " ".join(str(text or "").split())
    if not text:
        return "I need the text of my reply."
    r = resolve_id(msg_id)
    if r is None:
        return (f"I do not have a message {str(msg_id)[:20]!r}. Recent ids: "
                + (recent_ids() or "(none)") + ".")
    cap = int(_cfg("max_posts_per_hour", 20))
    if _posts_last_hour() >= cap:
        return f"I have posted {cap} times this hour, which is my cap. Later."
    row = _queue("reply", str(r.get("id")), text, channel=str(r.get("channel") or ""),
                 channel_id=str(r.get("channel_id") or ""))
    where = "their DM" if r.get("is_dm") else "#" + str(r.get("channel") or "?")
    # Queued, not said. The bridge is another process and it can fail: three
    # of these did on 2026-09-05 and she had already been told all three
    # landed.
    return (f"My reply to {r.get('author', '?')} in {where} is queued to send "
            f"({row['oid']}): {text[:120]}")


def post(channel: str, text: str) -> str:
    """A post of my own in one of my channels. Never a DM I did not receive."""
    text = " ".join(str(text or "").split())
    name = str(channel or "").strip().lstrip("#").lower()
    if not text:
        return "I need the text of my post."
    ch = next((c for c in channels() if str(c.get("name", "")).lower() == name), None)
    if ch is None:
        known = ", ".join("#" + str(c.get("name")) for c in channels())
        return f"I have no channel #{name}. Mine: {known or '(none yet)'}."
    cap = int(_cfg("max_posts_per_hour", 20))
    if _posts_last_hour() >= cap:
        return f"I have posted {cap} times this hour, which is my cap. Later."
    row = _queue("post", "", text, channel=str(ch.get("name")), channel_id=str(ch.get("id")))
    return f"Posted in #{ch.get('name')} (queued, {row['oid']}): {text[:120]}"


def react(msg_id: str, emoji: str) -> str:
    emoji = str(emoji or "").strip()
    if not emoji:
        return "I need the emoji."
    r = resolve_id(msg_id)
    if r is None:
        return (f"I do not have a message {str(msg_id)[:20]!r}. Recent ids: "
                + (recent_ids() or "(none)") + ".")
    row = _queue("react", str(r.get("id")), emoji, channel=str(r.get("channel") or ""),
                 channel_id=str(r.get("channel_id") or ""))
    return f"Reacted {emoji} to {r.get('author', '?')}'s message (queued, {row['oid']})"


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


def bridge_alive(now: Optional[float] = None) -> bool:
    """Is a bridge running? Fresh beat, yes. Stale or absent, no."""
    b = bridge_beat()
    if not b:
        return False
    t = float(now if now is not None else time.time())
    return (t - float(b.get("ts") or 0.0)) <= BRIDGE_BEAT_S


def summary() -> Dict[str, Any]:
    """For the dashboard: counts and the tail of what I did."""
    rows = inbox()
    b = bridge_beat() or {}
    return {"on": on(), "channels": [c.get("name") for c in channels()],
            # Whether anything is actually holding the gateway. Without this
            # a bridge dead from a bad token looked the same as a healthy one.
            "bridge": {"alive": bridge_alive(), "pid": b.get("pid"),
                       "age_s": (round(time.time() - float(b["ts"]), 1) if b.get("ts") else None)},
            "seen_total": len(rows), "new": len(new_messages()),
            "queued": len(queued()),
            "recent": [_line(r, 120) for r in rows[-8:]],
            "did": [{"kind": r.get("kind"), "channel": r.get("channel"),
                     "text": str(r.get("text", ""))[:120], "status": r.get("status"),
                     "ts": r.get("ts")} for r in outbox()[-8:]]}


__all__ = ["DIR", "on", "inbox", "append_inbox", "channels", "set_channels", "seen",
           "names_in", "own_lines",
           "mark_seen", "new_messages", "short_id", "resolve_id", "render", "new_text",
           "page", "block", "outbox", "queued", "mark", "reply", "post", "react",
           "summary", "recent_ids", "BRIDGE_BEAT_S", "bridge_beat_path", "bridge_beat",
           "bridge_alive"]
