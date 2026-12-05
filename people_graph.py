"""people_graph.py -- who a line was said TO, who was THERE and who it was ABOUT, and what I carry
into a group room about each person in it. Wren, 2026-10-19 (group memory, proposals 1 and 2).

ASTRA_TIMELINE_EDGES (default 0 = exactly the old chat moment): a conversation moment also keeps
  refs.to       the people-page ids the line was said to ("Astra" is me),
  refs.present  who was in the room or call (not me),
  refs.about    who the line named without speaking to them,
  refs.who      the speaker's people-page id, and the room it was said in (dialogue_context and
                dialogue_scope, the same stamp a person fact carries), so a later reply can tell
                which room may see it.
  A Discord voice turn keeps what I actually said aloud (the delivered playback text) instead of
  "(spoken reply)". All of it is additive: refs.speaker and refs.channel are unchanged, the ledger
  envelope and its hash chain are unchanged, and old readers ignore keys they do not know.
ASTRA_PEOPLE_GRAPH_RECALL (default 0 = nothing added): before I answer in a room where two or more
  people are present, one capped line per person -- what they last said and to whom, an open
  thread of theirs, the latest fact I keep about them -- from my own stores, read-only. A room sees
  only what was said in that room (dialogue_context.visible); my private threads are only shown
  locally. Caps: ~600 chars in all, ~120 per person, 6 people.

Names are resolved the way my alias matching resolves them (discord_state, people.py): main names,
aliases, given names and linked Discord entries, one canonical page id each. Nothing here writes.
"""
from __future__ import annotations

import contextvars
import os
import re
import threading
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterable, List, Optional, Sequence

SW_EDGES = "ASTRA_TIMELINE_EDGES"
SW_RECALL = "ASTRA_PEOPLE_GRAPH_RECALL"
HER = "Astra"
MAX_NAMES = 8
TOTAL_CHARS = 600
PERSON_CHARS = 120
MAX_PEOPLE = 6
VOICE_WAIT_S = 90.0
VOICE_POLL_S = 2.0
_NOT_NAMES = frozenset("me you ok it he she we the a i and or no yes hi hey they us my our all everyone".split())
_OPENERS = frozenset("hey hi hello hiya yo ok okay so oh and but well right um uh listen look sorry thanks".split())
_CTX = contextvars.ContextVar("astra_people_graph_block", default=None)
_MAP_TTL_S = 60.0
_MAP: Dict[str, Any] = {"t": 0.0, "words": {}}
_MAP_LOCK = threading.Lock()


def _on(name: str) -> bool:
    return os.environ.get(name, "0").strip().lower() in ("1", "on", "yes", "true")


def edges_on() -> bool:
    return _on(SW_EDGES)


def recall_on() -> bool:
    return _on(SW_RECALL)


def _log():
    try:
        from log import get_logger  # noqa: PLC0415
        return get_logger("PEOPLE_GRAPH")
    except Exception:  # noqa: BLE001
        import logging  # noqa: PLC0415
        return logging.getLogger("PEOPLE_GRAPH")


# ------------------------------------------------------------------ names -> page ids

def _clean(name: Any) -> str:
    return " ".join(str(name or "").split())[:40]


def page_id(name: Any) -> str:
    """The people-page main name for a display name, alias or old name; '' for nobody."""
    n = _clean(name)
    if not n:
        return ""
    if n.lower() in ("me", "astra"):
        return HER
    try:
        import people  # noqa: PLC0415
        book = people._load()                      # read-only
        if isinstance(book.get(n), dict):
            return _clean(people.resolve(n)) or n
    except Exception:  # noqa: BLE001
        return n
    if " " not in n:
        return _word_map().get(n.lower(), "") or n
    return n


def _word_map() -> Dict[str, str]:
    """One spoken word -> the page id it names, from the whole book (main names, aliases, given
    names; the first word of each, as discord_state's alias sets take them). A word two different
    people answer to names nobody."""
    now = time.time()
    with _MAP_LOCK:
        if now - float(_MAP["t"]) < _MAP_TTL_S:
            return _MAP["words"]
    words: Dict[str, str] = {}
    clash: set = set()
    hers = {"astra"}
    try:
        import discord_state  # noqa: PLC0415  her own names, as her alias matching reads them
        hers |= set(discord_state._load_alias_sets()[0])
    except Exception:  # noqa: BLE001
        pass
    try:
        import people  # noqa: PLC0415
        book = people._load()
        for key, e in book.items():
            if not isinstance(e, dict) or str(e.get("kind") or "person") == "system":
                continue
            main = _clean(people.resolve(key)) or key
            if str((book.get(main) or {}).get("kind") or "") == "self" or main.lower() == "astra":
                main = HER
            forms = [key, main, people.given_name(key)] + [str(a) for a in (e.get("aliases") or [])]
            for f in forms:
                w = str(f or "").split()
                if not w:
                    continue
                w = re.sub(r"[^a-z0-9']", "", w[0].lower())
                if len(w) < 3 or w in _NOT_NAMES or (w in hers and main != HER):
                    continue                # a name of mine never names someone else
                if w in words and words[w] != main:
                    clash.add(w)
                words.setdefault(w, main)
    except Exception as exc:  # noqa: BLE001
        _log().debug(f"[PEOPLE_GRAPH] people book not read for names: {type(exc).__name__}")
    for w in clash:
        words.pop(w, None)
    for w in hers:
        words[w] = HER
    with _MAP_LOCK:
        _MAP.update(t=now, words=words)
    return words


def _words(text: Any) -> List[str]:
    return re.findall(r"[a-z0-9']+", str(text or "").lower())


def _uniq(names: Iterable[Any], drop: Iterable[str] = ()) -> List[str]:
    out: List[str] = []
    gone = set(drop)
    for n in names:
        n = _clean(n)
        if n and n not in out and n not in gone:
            out.append(n)
    return out[:MAX_NAMES]


def named_in(text: Any) -> List[str]:
    """Everyone the words name (page ids), in order, me included."""
    m = _word_map()
    return _uniq(m.get(w[:-2] if w.endswith("'s") else w, "") for w in _words(text))


_VOCATIVE = re.compile(r"^\W*(?:(?:hey|hi|hello|hiya|yo|ok|okay|so|oh|and|but|well|right|listen|look|sorry|thanks)\W+)*"
                       r"([A-Za-z][A-Za-z0-9']{2,})\s*(?:[,!:?]|\.\.\.|\s+-)", re.I)
_GREETING = re.compile(r"^\W*(?:hey|hi|hello|hiya|yo|thanks)\W+([A-Za-z][A-Za-z0-9']{2,})\b", re.I)


def opens_to(text: Any) -> str:
    """The page id a line opens by speaking to: a name set off at the start ("Morgan, did you see ...",
    "ok Jasper: ...") or after a greeting ("hey Jasper ..."); '' otherwise. "Morgan wants ..." is ABOUT
    Morgan, not to him."""
    t = str(text or "")
    m = _VOCATIVE.match(t) or _GREETING.match(t)
    if not m:
        return ""
    return _word_map().get(m.group(1).lower(), "")


# ------------------------------------------------------------------ who was here

def present_now(brain: Any = None) -> List[str]:
    """Who is in the room or call for this turn (display names, as the routes hand them over)."""
    try:
        import voice_lean  # noqa: PLC0415
        v = voice_lean.current()
    except Exception:  # noqa: BLE001
        v = None
    if v:
        names = [v.get("speaker") or v.get("speaker_display")] + list(v.get("roster") or [])
        names += [l.get("name") for l in (v.get("call_lines") or []) if l.get("who") == "him"]
        return [n for n in names if n]
    people_here = list(getattr(brain, "_discord_visit_people", ()) or ())
    speaker = str(getattr(brain, "_speaker", "") or "")
    return ([speaker] if speaker else []) + people_here


def _same_room(record: Any) -> bool:
    """Exactly this room. A record with no room stamp is a local one (as dialogue_context.sql_filter
    reads it), so it is shown locally and never in a Discord room; local records never reach a room."""
    import dialogue_context  # noqa: PLC0415
    if not isinstance(record, dict):
        return False
    if dialogue_context.is_discord():
        return dialogue_context.visible(record)
    return str(record.get("dialogue_scope") or "local") == dialogue_context.scope_key()


def _room_meta() -> Dict[str, Any]:
    import dialogue_context  # noqa: PLC0415
    return dict(dialogue_context.metadata())


# ------------------------------------------------------------------ G1: the edges of one line

def edges(speaker: str, user_text: str, *, row: Optional[Dict[str, Any]] = None,
          present: Sequence[str] = ()) -> Dict[str, Any]:
    """refs to add to a chat moment (ASTRA_TIMELINE_EDGES). Never raises: a part that cannot be read is left out."""
    who = page_id(speaker) if speaker else ""
    to: List[str] = []
    try:
        import dialogue_context  # noqa: PLC0415
        discord_text = bool(row) and dialogue_context.is_discord()
    except Exception:  # noqa: BLE001
        discord_text = False
    try:
        import voice_lean  # noqa: PLC0415
        voice = voice_lean.current() is not None
    except Exception:  # noqa: BLE001
        voice = False
    if discord_text:
        import discord_state as ds  # noqa: PLC0415
        try:
            if ds._spoke_to_me(row, ds._my_sent_ids()):
                to.append(HER)
        except Exception:  # noqa: BLE001
            pass
        rt = str(row.get("reply_to") or "")
        if rt:
            if str(row.get("reply_to_author") or "") == "me":
                to.append(HER)
            else:
                try:
                    to.append(page_id(ds._author_by_id().get(rt) or row.get("reply_to_author")))
                except Exception:  # noqa: BLE001
                    to.append(page_id(row.get("reply_to_author")))
        if row.get("mentions_me"):
            to.append(HER)
        for uid in (row.get("mention_ids") or []):
            try:
                to.append(page_id(ds.person_name({"author_id": uid})) or "")
            except Exception:  # noqa: BLE001
                pass
        if row.get("mention_ids") is None:
            to.extend(page_id(n) for n in (row.get("mentions") or []))
    elif voice:
        to.append(HER)                         # the voice route admits only lines said to me
    else:
        # build76 ASTRA_ROOM_ADDRESSEE: a room or typed turn used to always record me as the
        # addressee. On ("1"): use the room-addressee guess (empty when it was the room, or unclear).
        # Shadow: log what that would have been, and keep today's always-me behaviour. Off: as before.
        _used = None
        try:
            import room_addressee as _ra  # noqa: PLC0415
            if _ra.on():
                _used, _would, _j = _ra.local_edge_to(speaker, user_text, present=present)
                if _used is not None:
                    to.extend(page_id(n) for n in _used)
        except Exception:  # noqa: BLE001
            _used = None
        if _used is None:
            to.append(HER)                     # typed or spoken to me here (today's behaviour)
    voc = opens_to(user_text)
    if voc and voc != who:
        to.append(voc)
    to = _uniq(to, drop=[who] if who != HER else [])
    here = _uniq((page_id(p) for p in present), drop=[HER])
    if who and who != HER and who not in here:
        here = _uniq([who] + here, drop=[HER])
    about = _uniq(named_in(user_text), drop=[HER, who] + to)
    out: Dict[str, Any] = {"who": who or None, "to": to, "present": here, "about": about}
    try:
        out.update(_room_meta())
    except Exception:  # noqa: BLE001
        pass
    return out


def note_voice_turn(note, speaker: str, user_text: str, voice_id: str, *, refs: Dict[str, Any],
                    channel: str, affect: Any, at: float, context: Any) -> None:
    """A voice turn's moment, written once the bridge has confirmed what was played (or the wait ran
    out: then the old placeholder). Off-thread; the reply never waits for it."""
    def _run():
        text, deadline = None, time.time() + VOICE_WAIT_S
        try:
            import turn_journal  # noqa: PLC0415
            while time.time() < deadline:
                try:
                    text = turn_journal.delivered_voice_text(voice_id, context=context)
                except Exception:  # noqa: BLE001
                    text = None
                if text:
                    break
                time.sleep(VOICE_POLL_S)
        except Exception:  # noqa: BLE001
            text = None
        r = dict(refs)
        r["spoken"] = "delivered" if text else "not confirmed"
        try:
            note(speaker, user_text, (str(text) if text else "(spoken reply)"), channel=channel,
                 affect=affect, at=at, refs=r)
        except Exception as exc:  # noqa: BLE001
            _log().warning(f"[TIMELINE] voice chat moment not written: {type(exc).__name__}: {exc}")
    threading.Thread(target=_run, name="timeline-voice-chat", daemon=True).start()


# ------------------------------------------------------------------ G2: who is here, and where we left off

@contextmanager
def use(block: str):
    token = _CTX.set(block or None)
    try:
        yield block
    finally:
        _CTX.reset(token)


def current() -> str:
    v = _CTX.get()
    return v if isinstance(v, str) else ""


def _hm(ts: Any) -> str:
    """'16:45' today, '14 Oct' before today, 'in this call' for a line of the call I am in."""
    if ts == "call":
        return "in this call"
    try:
        t = float(ts)
        if time.strftime("%Y%m%d", time.localtime(t)) == time.strftime("%Y%m%d"):
            return time.strftime("%H:%M", time.localtime(t))
        return time.strftime("%d %b", time.localtime(t)).lstrip("0")
    except (TypeError, ValueError, OverflowError, OSError):
        return "?"


def _said_part(text: Any) -> str:
    m = re.match(r'^.{0,60}? said: "(.*?)" -- I answered:', str(text or ""), re.S)
    return " ".join((m.group(1) if m else str(text or "")).split())


def _to_phrase(to: Sequence[str], person: str) -> str:
    names = ["me" if n == HER else n for n in to if n and n != person]
    return (" to " + ", ".join(names[:3])) if names else ""


def _last_lines(people_ids: Sequence[str], *, row: Optional[Dict[str, Any]], user_text: str,
                speaker_id: str) -> Dict[str, Dict[str, Any]]:
    """For each person: the latest line they said in this room, from my timeline (chat moments with
    refs.who), the Discord inbox (this channel) or the call lines. {pid: {at, text, to}}."""
    import dialogue_context  # noqa: PLC0415
    want = set(people_ids)
    best: Dict[str, Dict[str, Any]] = {}

    def offer(pid, at, text, to, shown=None):
        if pid in want and text and (pid not in best or float(at or 0) > float(best[pid]["at"] or 0)):
            best[pid] = {"at": float(at or 0), "text": text, "to": list(to or []), "shown": shown}

    try:
        import timeline  # noqa: PLC0415
        for m in timeline.moments():
            if m.get("kind") != "chat":
                continue
            refs = m.get("refs") or {}
            pid = refs.get("who") or page_id(refs.get("speaker"))
            if pid not in want or not _same_room(refs):
                continue
            offer(pid, m.get("at"), _said_part(m.get("what")), refs.get("to") or [HER])
    except Exception as exc:  # noqa: BLE001
        _log().debug(f"[PEOPLE_GRAPH] timeline not read: {type(exc).__name__}")
    if dialogue_context.is_discord():
        try:
            import voice_lean  # noqa: PLC0415
            v = voice_lean.current()
        except Exception:  # noqa: BLE001
            v = None
        if v:
            now = time.time()
            for i, line in enumerate(v.get("call_lines") or []):
                if line.get("who") != "him":
                    continue
                pid = page_id(line.get("name"))
                if pid == speaker_id and " ".join(str(line.get("text") or "").split()) == " ".join(str(user_text).split()):
                    continue                    # the line I am answering now
                to = [page_id(line.get("to"))] if line.get("to") else []
                offer(pid, now + 1 + i * 1e-3, " ".join(str(line.get("text") or "").split()), to, "call")
        else:
            try:
                import discord_state as ds  # noqa: PLC0415
                context = dialogue_context.current()
                mine = ds._my_sent_ids()
                by_id = ds._author_by_id()
                cur = str((row or {}).get("id") or "")
                for r in ds.inbox():
                    if str(r.get("id")) == cur or r.get("is_bot") or not ds.in_context(r, context):
                        continue
                    pid = page_id(ds.person_name(r))
                    if pid not in want:
                        continue
                    to = []
                    if ds._spoke_to_me(r, mine):
                        to.append(HER)
                    rt = str(r.get("reply_to") or "")
                    if rt and r.get("reply_to_author") != "me":
                        to.append(page_id(by_id.get(rt) or r.get("reply_to_author")))
                    for uid in (r.get("mention_ids") or []):
                        to.append(page_id(ds.person_name({"author_id": uid})))
                    offer(pid, r.get("ts"), " ".join(str(r.get("text") or "").split()), _uniq(to))
            except Exception as exc:  # noqa: BLE001
                _log().debug(f"[PEOPLE_GRAPH] room lines not read: {type(exc).__name__}")
    return best


def _open_thread(pid: str) -> str:
    """A thread they told me that is still open. My threads are not stamped with a room, so they are
    shown only locally (never in a Discord room or call)."""
    import dialogue_context  # noqa: PLC0415
    if dialogue_context.is_discord():
        return ""
    try:
        import threads  # noqa: PLC0415
        if not threads.enabled():
            return ""
        now = time.time()
        rows = [t for t in threads._state().values()
                if page_id(t.get("who")) == pid and t.get("state") == "open"
                and now - float(t.get("at") or now) <= threads.MAX_AGE_S]
        if rows:
            return str(max(rows, key=lambda t: t.get("at") or 0).get("quote") or "")
    except Exception as exc:  # noqa: BLE001
        _log().debug(f"[PEOPLE_GRAPH] threads not read: {type(exc).__name__}")
    return ""


def _latest_fact(pid: str) -> str:
    """The newest fact I keep about them that was kept in this room."""
    try:
        import people  # noqa: PLC0415
        book = people._load()
        facts = []
        for key, e in book.items():
            if isinstance(e, dict) and (key == pid or _clean(e.get("same_as")) == pid):
                facts += [f for f in (e.get("facts") or []) if isinstance(f, dict) and f.get("text")
                          and not f.get("superseded_at") and _same_room(f)]
        if facts:
            return " ".join(str(max(facts, key=lambda f: float(f.get("at") or 0))["text"]).split())
    except Exception as exc:  # noqa: BLE001
        _log().debug(f"[PEOPLE_GRAPH] people book not read: {type(exc).__name__}")
    return ""


def _cut(text: str, n: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: max(0, n - 3)].rstrip() + "..."


def block(speaker: str, user_text: str, *, present: Sequence[str] = (),
          row: Optional[Dict[str, Any]] = None) -> str:
    """ASTRA_PEOPLE_GRAPH_RECALL: one line per person here (speaker first), or '' with fewer than two."""
    sid = page_id(speaker) if speaker else ""
    ids = _uniq(([sid] if sid else []) + [page_id(p) for p in present], drop=[HER, ""])
    if len(ids) < 2:
        return ""
    ids = ids[:MAX_PEOPLE]
    head = "People here and where we left off (my own records, this room only):"
    lines = [head]
    last = _last_lines(ids, row=row, user_text=user_text, speaker_id=sid)
    for pid in ids:
        bits = []
        ln = last.get(pid)
        if ln:
            bits.append("last said" + _to_phrase(ln["to"], pid) + " (" + _hm(ln.get("shown") or ln["at"]) + '): "'
                        + _cut(ln["text"], 44) + '"')
        th = _open_thread(pid)
        if th:
            bits.append('open: "' + _cut(th, 36) + '"')
        fact = _latest_fact(pid)
        if fact:
            bits.append("fact: " + _cut(fact, 34))
        line = "- " + pid + ": " + ("; ".join(bits) if bits else "nothing from this room yet")
        line = _cut(line, PERSON_CHARS)
        if sum(len(x) + 1 for x in lines) + len(line) > TOTAL_CHARS:
            break
        lines.append(line)
    if len(lines) < 2:
        return ""
    out = "\n".join(lines)
    return out[:TOTAL_CHARS]
