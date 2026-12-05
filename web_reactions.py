"""ASTRA_WEB_REACTIONS (Wren, 21 Oct 2026; Jasper asked 14:12 BST): emoji reactions in my browser chat, both ways.

Default 0 = exactly the old chat: no message ids, no /api/react route, no web_react tool, nothing written here.

On:
  * every chat line gets a stable id (m + 10 hex) when it is recorded (app.append_chat) or pushed to the page
    (app.push_event 'message'); messages.jsonl keeps id, who and the first 240 characters, so an id still means
    the same line after a restart.
  * Jasper reacts from the page: POST /api/react {message_id, emoji[, remove]} -- loopback only, from this app's
    own page (Origin/Referer, the same test as local_owner.py), one Unicode emoji (discord_state.is_one_emoji;
    a custom <:name:id> Discord emoji means nothing in a browser), no repeats, ASTRA_WEB_REACT_HIS_MAX_PER_HOUR
    (default 60). He can take back only his own.
  * I react with web_react(id, emoji): the same validator, ASTRA_WEB_REACT_MAX_PER_HOUR (default 12, apart from
    Discord's), never the same emoji twice on one message, never on my own line, never from a Discord turn.
  * Both show as chips under the message: pushed over the page's existing /stream (no new polling) and returned
    in /state's chat_history.
  * His reactions to MY lines reach me as a fact on my next turn, once each, never starting one:
    'Jasper reacted <emoji> to my message "<snippet>"'. After ASTRA_WEB_REACT_SETTLE_S (20 s, so a mis-click he
    takes back is never filed) they are also filed into his people folder by people_folders.ingest_reactions,
    by the same rules as Discord reactions: positive -> loves / likes / funny, negative about a thing ->
    dislikes.md, negative that may be about me -> held.jsonl for Jasper or Wren to confirm; never my self-model.

Files (ASTRA_WEB_CHAT_DIR, default astra_workspace/web_chat): messages.jsonl, reactions.jsonl (add/remove events,
append-only), told.json (reactions already put to me). Stdlib only; flask is imported only by blueprint().
"""
from __future__ import annotations

import io
import json
import os
import re
import tempfile
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

SWITCH = "ASTRA_WEB_REACTIONS"
ROOT = os.path.dirname(os.path.abspath(__file__))
PALETTE = ("\u2764\ufe0f", "\U0001F602", "\U0001F44D", "\U0001F525", "\U0001F62E", "\U0001F622", "\U0001F44E", "\U0001F389")
HERS_MAX_DEFAULT = 12
HIS_MAX_DEFAULT = 60
SNIP = 240
_TAIL_BYTES = 2 * 1024 * 1024
_MID = re.compile(r"^m[0-9a-f]{10}$")
_VS16 = "\ufe0f"
_LOCK = threading.RLock()
_S: Dict[str, Any] = {"dir": None, "msgs": {}, "order": [], "events": [], "pushed": set()}
_PUSH: Dict[str, Optional[Callable[[str, dict], None]]] = {"fn": None}


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip().lower() in ("1", "on", "yes", "true")


def data_dir() -> str:
    return os.environ.get("ASTRA_WEB_CHAT_DIR", os.path.join(ROOT, "astra_workspace", "web_chat"))


def _int_env(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, str(default)).strip()))
    except ValueError:
        return default


def settle_s() -> float:
    try:
        return max(0.0, float(os.environ.get("ASTRA_WEB_REACT_SETTLE_S", "20")))
    except ValueError:
        return 20.0


def owner() -> str:
    try:
        import local_owner as _lo  # noqa: PLC0415
        return _lo.owner_name()
    except Exception:  # noqa: BLE001
        names = [n.strip() for n in os.environ.get("ASTRA_OWNER_NAMES", "Jasper,Jaspie").split(",") if n.strip()]
        return names[0] if names else "Jasper"


def _one(text: Any, n: int) -> str:
    return " ".join(str(text or "").split())[:n]


def _key(emoji: str) -> str:
    return str(emoji or "").replace(_VS16, "")


def valid_emoji(emoji: str) -> bool:
    """One Unicode emoji (the Discord guard's validator); no custom server emoji in a browser."""
    e = str(emoji or "").strip()
    if not e or e.startswith("<"):
        return False
    import discord_state as _ds  # noqa: PLC0415  (stdlib-only module; the same is_one_emoji as the react guard)
    return _ds.is_one_emoji(e)


# ------------------------------------------------------------------ storage

def _read_tail(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    try:
        with io.open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - _TAIL_BYTES))
            data = fh.read()
    except OSError:
        return rows
    lines = data.decode("utf-8", "replace").splitlines()
    if size > _TAIL_BYTES and lines:
        lines = lines[1:]                      # the first line of a tail is usually cut
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue                           # one torn line never hides the rest
        if isinstance(r, dict):
            rows.append(r)
    return rows


def _append(name: str, row: Dict[str, Any]) -> None:
    d = data_dir()
    os.makedirs(d, exist_ok=True)
    with io.open(os.path.join(d, name), "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _atomic(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _load() -> None:
    d = data_dir()
    if _S["dir"] == d:
        return
    msgs: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for r in _read_tail(os.path.join(d, "messages.jsonl")):
        mid = str(r.get("mid") or "")
        if _MID.match(mid) and mid not in msgs:
            msgs[mid] = r
            order.append(mid)
    events = [e for e in _read_tail(os.path.join(d, "reactions.jsonl"))
              if e.get("ev") in ("add", "remove") and str(e.get("mid") or "") in msgs]
    _S.update({"dir": d, "msgs": msgs, "order": order, "events": events, "pushed": set(order)})


def reset_cache() -> None:
    """Tests (and a changed ASTRA_WEB_CHAT_DIR) start from the files again."""
    with _LOCK:
        _S.update({"dir": None, "msgs": {}, "order": [], "events": [], "pushed": set()})


# ------------------------------------------------------------------ message ids

def register(sender: str, text: str, speaker: Any = None, *, pushed: bool = False) -> str:
    """A new chat line: give it an id and keep who said it and how it began."""
    with _LOCK:
        _load()
        mid = "m" + uuid.uuid4().hex[:10]
        row = {"mid": mid, "ts": round(time.time(), 3), "sender": _one(sender, 16),
               "speaker": _one(speaker, 40) or None, "text": _one(text, SNIP)}
        _append("messages.jsonl", row)
        _S["msgs"][mid] = row
        _S["order"].append(mid)
        if pushed:
            _S["pushed"].add(mid)
        return mid


def stamp(data: Dict[str, Any]) -> Dict[str, Any]:
    """For push_event('message'): the same id the record got (append_chat runs first on every path that does
    both), or a new one for a line that is only shown. Returns a copy with 'id' and 'reactions'."""
    out = dict(data or {})
    if out.get("id"):
        return out
    sender = str(out.get("sender") or "")
    snip = _one(out.get("text"), SNIP)
    with _LOCK:
        _load()
        mid = ""
        for m in reversed(_S["order"][-24:]):
            r = _S["msgs"][m]
            if m not in _S["pushed"] and r.get("sender") == sender and r.get("text") == snip:
                mid = m
                break
        if mid:
            _S["pushed"].add(mid)
        else:
            mid = register(sender, out.get("text") or "", out.get("speaker"), pushed=True)
        out["id"] = mid
        out["reactions"] = chips(mid)
    return out


def message(mid: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        _load()
        r = _S["msgs"].get(str(mid or ""))
        return dict(r) if r else None


# ------------------------------------------------------------------ reactions

def _current() -> Dict[Tuple[str, str, str], Dict[str, Any]]:
    """(mid, by, emoji key) -> the add event, for every reaction not taken back."""
    cur: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for e in _S["events"]:
        k = (str(e.get("mid")), str(e.get("by")), _key(e.get("emoji")))
        if e.get("ev") == "add":
            cur[k] = e
        else:
            cur.pop(k, None)
    return cur


def chips(mid: str) -> List[Dict[str, Any]]:
    """What the page shows under one message: [{emoji, count, by: [names], mine}] in first-reacted order."""
    with _LOCK:
        _load()
        me = owner()
        out: Dict[str, Dict[str, Any]] = {}
        for (m, by, k), e in sorted(_current().items(), key=lambda kv: float(kv[1].get("ts") or 0)):
            if m != mid:
                continue
            c = out.setdefault(k, {"emoji": e.get("emoji"), "count": 0, "by": [], "mine": False})
            c["count"] += 1
            c["by"].append(by)
            c["mine"] = c["mine"] or by == me
        return list(out.values())


def decorate(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """/state's chat_history: copies, each with its reactions when it has an id."""
    out = []
    for r in rows:
        r = dict(r)
        if r.get("id"):
            r["reactions"] = chips(r["id"])
        out.append(r)
    return out


def set_push(fn: Optional[Callable[[str, dict], None]]) -> None:
    _PUSH["fn"] = fn


def _push(mid: str) -> None:
    fn = _PUSH["fn"]
    if fn is None:
        return
    try:
        fn("reaction", {"message_id": mid, "reactions": chips(mid)})
    except Exception:  # noqa: BLE001  (a page that is not listening never fails a reaction)
        pass


def _last_hour(by: str) -> int:
    cut = time.time() - 3600.0
    return sum(1 for e in _S["events"] if e.get("ev") == "add" and e.get("by") == by and float(e.get("ts") or 0) >= cut)


def react_his(mid: str, emoji: str, *, remove: bool = False, who: str = "") -> Tuple[Dict[str, Any], int]:
    """The page's reaction (Jasper's). Returns (json, http status)."""
    who = _one(who, 40) or owner()
    mid = str(mid or "").strip()
    emoji = str(emoji or "").strip()
    if not valid_emoji(emoji):
        return {"ok": False, "error": "one emoji, please"}, 400
    with _LOCK:
        _load()
        if mid not in _S["msgs"]:
            return {"ok": False, "error": "no such message"}, 404
        have = (mid, who, _key(emoji)) in _current()
        if remove:
            if not have:
                return {"ok": False, "error": "that is not your reaction", "reactions": chips(mid)}, 409
            ev = {"ev": "remove", "mid": mid, "emoji": emoji, "by": who, "ts": round(time.time(), 3)}
        else:
            if have:
                return {"ok": False, "error": "you already reacted with that", "reactions": chips(mid)}, 409
            cap = _int_env("ASTRA_WEB_REACT_HIS_MAX_PER_HOUR", HIS_MAX_DEFAULT)
            if _last_hour(who) >= cap:
                return {"ok": False, "error": f"{cap} reactions an hour is the limit"}, 429
            ev = {"ev": "add", "mid": mid, "emoji": emoji, "by": who, "side": "his",
                  "rid": "w" + uuid.uuid4().hex[:11], "ts": round(time.time(), 3)}
        _append("reactions.jsonl", ev)
        _S["events"].append(ev)
        out = chips(mid)
    _push(mid)
    return {"ok": True, "message_id": mid, "reactions": out}, 200


def _latest_theirs() -> str:
    for m in reversed(_S["order"]):
        if _S["msgs"][m].get("sender") == "user":
            return m
    return ""


def recent_ids(n: int = 4) -> str:
    rows = [_S["msgs"][m] for m in _S["order"] if _S["msgs"][m].get("sender") == "user"][-n:]
    return "; ".join(f'{r["mid"]} "{_one(r.get("text"), 40)}"' for r in rows) or "(none)"


def react_hers(mid: str = "", emoji: str = "", by: str = "Astra") -> str:
    """My web_react tool. A refusal is a plain sentence and nothing is added."""
    if not on():
        return "My browser chat reactions are switched off. Nothing was added."
    try:
        import dialogue_context as _dc  # noqa: PLC0415
        if _dc.is_discord():
            return "This is a Discord conversation; there I use discord_react. Nothing was added."
    except Exception:  # noqa: BLE001
        pass
    emoji = str(emoji or "").strip()
    if not valid_emoji(emoji):
        return f"{emoji[:40]!r} is not a single emoji. Nothing was added."
    with _LOCK:
        _load()
        mid = str(mid or "").strip() or _latest_theirs()
        r = _S["msgs"].get(mid)
        if r is None:
            return f"I do not have a browser chat message {mid[:20]!r}. Recent ones: {recent_ids()}. Nothing was added."
        if r.get("sender") == "astra":
            return "That is my own message. Nothing was added."
        cap = _int_env("ASTRA_WEB_REACT_MAX_PER_HOUR", HERS_MAX_DEFAULT)
        done = _last_hour(by)
        if done >= cap and not __import__('her_way').on('ASTRA_NO_REACT_CAP'):   # audit F4: no reaction cap
            return f"I have reacted {done} times in the last hour in my browser chat; my cap is {cap} an hour. Nothing was added."
        if any(e.get("mid") == mid and e.get("by") == by and e.get("ev") == "add" and _key(e.get("emoji")) == _key(emoji)
               for e in _S["events"]):
            return f"I already reacted {emoji} to that message. Nothing was added."
        ev = {"ev": "add", "mid": mid, "emoji": emoji, "by": by, "side": "hers",
              "rid": "w" + uuid.uuid4().hex[:11], "ts": round(time.time(), 3)}
        _append("reactions.jsonl", ev)
        _S["events"].append(ev)
        whose = (str(r.get("speaker")) + "'s") if r.get("speaker") else "their"
    _push(mid)
    return f'Reacted {emoji} to {whose} message "{_one(r.get("text"), 60)}" in my browser chat ({mid}).'


# ------------------------------------------------------------------ his reactions, to me

def _his_on_mine(settled_only: bool) -> List[Dict[str, Any]]:
    me = owner()
    wait = settle_s()
    cut = time.time() - wait
    out = []
    for (mid, by, _k), e in _current().items():
        r = _S["msgs"].get(mid) or {}
        if by != me or r.get("sender") != "astra":
            continue
        if settled_only and wait > 0 and float(e.get("ts") or 0) > cut:
            continue
        out.append(dict(e, my_text=r.get("text") or ""))
    out.sort(key=lambda e: float(e.get("ts") or 0))
    return out


def inbox_rows() -> List[Dict[str, Any]]:
    """For people_folders.ingest_reactions: his settled reactions to my lines, in the Discord inbox row shape."""
    if not on():
        return []
    with _LOCK:
        _load()
        rows = _his_on_mine(True)
    return [{"rid": e["rid"], "ts": e.get("ts"), "message_id": e.get("mid"), "user_id": "web:" + str(e.get("by")),
             "user_name": e.get("by"), "person": e.get("by"), "emoji": e.get("emoji"), "my_kind": "web",
             "my_text": _one(e.get("my_text"), 160), "via": "web", "dialogue_scope": "local"} for e in rows if e.get("rid")]


def fresh_line(limit: int = 3) -> str:
    """Once each, on my next non-Discord turn: what he reacted to. A fact; nothing to answer."""
    if not on():
        return ""
    with _LOCK:
        _load()
        path = os.path.join(data_dir(), "told.json")
        try:
            with io.open(path, encoding="utf-8") as fh:
                told = set(json.load(fh).get("rids") or [])
        except (OSError, ValueError):
            told = set()
        new = [e for e in _his_on_mine(True) if e.get("rid") and e["rid"] not in told]
        if not new:
            return ""
        told.update(e["rid"] for e in new)
        try:
            _atomic(path, json.dumps({"rids": sorted(told)}))
        except OSError:
            return ""                          # untold rather than told twice
    lines = [f'{e.get("by")} reacted {e.get("emoji")} to my message "{_one(e.get("my_text"), 80)}"' for e in new[-limit:]]
    return "In my browser chat (facts; nothing to answer): " + "; ".join(lines) + "."


# ------------------------------------------------------------------ the route

def _own_page(value: str, port: int) -> bool:
    from urllib.parse import urlparse  # noqa: PLC0415
    if not value:
        return False
    try:
        u = urlparse(str(value))
        return (u.scheme in ("http", "https") and (u.hostname or "") in ("127.0.0.1", "localhost", "::1")
                and (u.port or (443 if u.scheme == "https" else 80)) == int(port))
    except (ValueError, TypeError):
        return False


def blueprint(port: int = 5000):
    """POST /api/react, registered by app.py only when the switch is on (off: the route does not exist)."""
    from flask import Blueprint, jsonify, request  # noqa: PLC0415
    bp = Blueprint("web_reactions", __name__)

    @bp.route("/api/react", methods=["POST"])
    def api_react():
        if not on():
            return jsonify({"ok": False, "error": "off"}), 404
        if request.remote_addr not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
            return jsonify({"ok": False, "error": "only from this PC"}), 403
        origin = request.headers.get("Origin") or ""
        referer = request.headers.get("Referer") or ""
        if not (_own_page(origin, port) or (not origin and _own_page(referer, port))):
            return jsonify({"ok": False, "error": "only from my chat page"}), 403
        data = request.get_json(silent=True) or {}
        body, status = react_his(str(data.get("message_id") or ""), str(data.get("emoji") or ""),
                                 remove=bool(data.get("remove")))
        return jsonify(body), status

    return bp
