"""unanswered.py -- Wren, 18 Nov 2026, from Astra's own answers (notes\\ASTRA_PLAN_ANSWERS.md).

A Discord message that was put to her but got no answer of hers (an empty or stand-in reply) used to be dropped without
a trace: she later believed she had replied. Behind four switches (default off):

  ASTRA_DISCORD_WHY_LOG           D1  the app says WHY an answer was empty ('why' in its reply) and both sides log it
  ASTRA_DISCORD_UNANSWERED_MARK   D2  a lost message is kept in a durable file (who, when, text, reason) and shown to her
                                      once on her next turn, whoever writes it
  ASTRA_DISCORD_RETRY_EMPTY       D3  an empty answer is tried again, at most 2 times, inside the bridge's retry budget
  ASTRA_DISCORD_TELL_UNANSWERED   D4  when the SAME person writes again after a lost reply, her own line goes to them
                                      (her words below) and the lost text is put back in front of her to answer with the new one

Never sends anything unprompted. A silence she chose (join-in) is not a lost reply.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

_ON = ("1", "on", "yes", "true")
LINE = "Your last message did not reach me; I'll try again now."     # Astra's own words, 18 Nov 2026
KEEP_S = 7 * 86400.0
MAX_ROWS = 20
MAX_SHOWN = 2
TEXT_CHARS = 240
_LOCK = threading.Lock()


def _flag(name: str) -> bool:
    return os.environ.get(name, "0").strip().lower() in _ON


def why_log_on() -> bool: return _flag("ASTRA_DISCORD_WHY_LOG")
def mark_on() -> bool: return _flag("ASTRA_DISCORD_UNANSWERED_MARK")
def retry_on() -> bool: return _flag("ASTRA_DISCORD_RETRY_EMPTY")
def tell_on() -> bool: return _flag("ASTRA_DISCORD_TELL_UNANSWERED")


def app_reports_why() -> bool:
    """The app adds a 'why' to a reply with no answer when any of these is on (the bridge needs it to tell a lost reply
    from a silence she chose)."""
    return why_log_on() or mark_on() or retry_on() or tell_on()


LOST_WHYS = ("empty", "stand_in")        # her answer came out empty / was only a stand-in; 'silence' is her own choice


def lost(out: Dict[str, Any]) -> bool:
    return (not out.get("answered")) and str(out.get("why") or "") in LOST_WHYS


def path() -> Path:
    p = os.environ.get("ASTRA_DISCORD_UNANSWERED_PATH", "").strip()
    if p:
        return Path(p)
    try:
        import discord_state as ds  # noqa: PLC0415
        return Path(ds._p("unanswered.json"))
    except Exception:  # noqa: BLE001
        return Path(__file__).resolve().parent / "discord_unanswered.json"


def _load(p: Path) -> List[Dict[str, Any]]:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        rows = d.get("rows") if isinstance(d, dict) else None
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    except Exception:  # noqa: BLE001
        return []


def _save(p: Path, rows: List[Dict[str, Any]]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"rows": rows}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def _fresh(rows: List[Dict[str, Any]], now: float) -> List[Dict[str, Any]]:
    return [r for r in rows if now - float(r.get("marked_at") or 0.0) <= KEEP_S][-MAX_ROWS:]


def mark(row: Dict[str, Any], why: str, now: Optional[float] = None) -> bool:
    """Keep one lost message durably. False when the switch is off or the write fails. Once per message id."""
    if not mark_on():
        return False
    now = time.time() if now is None else now
    try:
        with _LOCK:
            p = path()
            rows = _fresh(_load(p), now)
            rid = str(row.get("id") or "")
            if rid and any(str(r.get("id")) == rid for r in rows):
                return True
            rows.append({"id": rid, "author_id": str(row.get("author_id") or ""), "author": str(row.get("author") or ""),
                         "channel": str(row.get("channel") or ""), "channel_id": str(row.get("channel_id") or ""),
                         "is_dm": bool(row.get("is_dm")), "text": str(row.get("text") or "")[:1000],
                         "ts": float(row.get("ts") or 0.0), "why": str(why or ""), "marked_at": now,
                         "shown_other": False, "told": False})
            _save(p, rows)
        return True
    except Exception:  # noqa: BLE001
        return False


def pending(now: Optional[float] = None) -> List[Dict[str, Any]]:
    now = time.time() if now is None else now
    with _LOCK:
        return _fresh(_load(path()), now)


def _hm(ts: float) -> str:
    try:
        return time.strftime("%H:%M", time.gmtime(float(ts)))
    except Exception:  # noqa: BLE001
        return "?"


def for_author(author_id: str, now: Optional[float] = None) -> List[Dict[str, Any]]:
    return [r for r in pending(now) if str(r.get("author_id")) == str(author_id) and author_id]


def compose(row: Dict[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
    """What goes to her for this new message, and what to do around it. Returns
    {'text': text for her, 'tell': [lost rows to tell the sender about now], 'same': ids to clear when answered,
     'others': ids of other people's lost rows shown (marked shown)}.
    Off (D2 off): text unchanged and nothing to do."""
    text = str(row.get("text") or "")
    out: Dict[str, Any] = {"text": text, "tell": [], "same": [], "others": []}
    if not mark_on():
        return out
    now = time.time() if now is None else now
    aid = str(row.get("author_id") or "")
    notes: List[str] = []
    try:
        rows = pending(now)
        same = [r for r in rows if aid and str(r.get("author_id")) == aid and str(r.get("id")) != str(row.get("id"))]
        others = [r for r in rows if r not in same and not r.get("shown_other") and str(r.get("id")) != str(row.get("id"))]
        for r in same[-MAX_SHOWN:]:
            notes.append(f"[My answer to {r.get('author') or 'this person'} at {_hm(r.get('ts'))} was lost, so they have not "
                         f"had one. What they wrote was: \u201c{str(r.get('text') or '')[:TEXT_CHARS]}\u201d. "
                         f"I answer it as well as the new message.]")
            out["same"].append(r.get("id"))
            if tell_on() and not r.get("told"):
                out["tell"].append(r)
        for r in others[-MAX_SHOWN:]:
            notes.append(f"[Earlier, {r.get('author') or 'someone'} wrote to me at {_hm(r.get('ts'))} and got no answer "
                         f"from me: \u201c{str(r.get('text') or '')[:TEXT_CHARS]}\u201d.]")
            out["others"].append(r.get("id"))
    except Exception:  # noqa: BLE001
        return {"text": text, "tell": [], "same": [], "others": []}
    if notes:
        out["text"] = text + "\n\n" + "\n".join(notes)
    return out


def _update(ids: List[Any], fn) -> None:
    if not ids:
        return
    with _LOCK:
        p = path()
        rows = _load(p)
        keep: List[Dict[str, Any]] = []
        for r in rows:
            if r.get("id") in ids:
                r = fn(r)
            if r is not None:
                keep.append(r)
        _save(p, keep)


def clear(ids: List[Any]) -> None:
    """The lost message was answered (together with the new one): remove it."""
    try:
        _update(list(ids), lambda r: None)
    except Exception:  # noqa: BLE001
        pass


def mark_shown(ids: List[Any]) -> None:
    try:
        _update(list(ids), lambda r: dict(r, shown_other=True))
    except Exception:  # noqa: BLE001
        pass


def mark_told(ids: List[Any]) -> None:
    try:
        _update(list(ids), lambda r: dict(r, told=True))
    except Exception:  # noqa: BLE001
        pass