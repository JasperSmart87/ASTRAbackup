"""room_addressee.py -- build 76 (Wren for Jasper, 28 Nov 2026; staged, not applied).

ASTRA_ROOM_ADDRESSEE: who a line heard by my room microphone was said TO.
    unset / "0" / anything else  off: nothing computed, nothing written, nothing in my prompt
    "shadow"                     computed and logged only (room_addressee.jsonl); my prompt and every
                                 decision are exactly as before
    "1"                          also one fact in my prompt for that turn: "said to: me / <name> / the
                                 room / unclear", with how it was judged and how sure. I still decide
                                 whether and how to answer; nothing is gated or worded for me here.

How: the same rules my Discord voice uses (astra_voice/addressing.guess_addressee -- a name spoken TO at the
start/end of a sentence or between commas; a name only mentioned is not to them; a reply straight after my
own line; a question after a pause) run on the room transcript, with the people in the room (faces I see,
people heard in the last minutes) as the participants and my recent room lines as the turn order. Then the
camera's gaze cue (voices.who_is_addressing_me: one person looking at me / faces present and nobody looking)
is combined with it. A plural address ("everyone", "you all", "guys") is the room. Never above 0.9: a
transcript and a glance cannot prove an addressee.

The shadow log has no transcript text (word count and a short hash only; my conversation log already holds
the words at the same time), so the guesses can be scored later against what really happened.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import os
import re
import threading
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

SW = "ASTRA_ROOM_ADDRESSEE"
LOG_PATH = Path(os.environ.get("ASTRA_ROOM_ADDRESSEE_PATH", Path(__file__).with_name("room_addressee.jsonl")))
HER = "astra"
ME, ROOM, UNCLEAR = "me", "the room", "unclear"
HISTORY_S = 600.0            # people heard in the room this recently count as present
MAX_LINES = 24
FACE_FRESH_S = 8.0           # voices.who_is_addressing_me's own freshness rule
FACT_CHARS = 160             # [CharLim=160] the prompt fact line, hard cap (one short line)
_GROUP = re.compile(r"\b(?:every(?:one|body)|you\s+(?:all|guys|lot|two|both)|y'?all|guys|folks|"
                    r"both\s+of\s+you|all\s+of\s+you|you\s+lot)\b", re.I)
_LINES: deque = deque(maxlen=MAX_LINES)     # {who, t0, t1, to} in time.time()
_LOCK = threading.Lock()
_FACT: contextvars.ContextVar = contextvars.ContextVar("astra_room_addressee_fact", default=None)
_JUDGE: contextvars.ContextVar = contextvars.ContextVar("astra_room_addressee_judge", default=None)


def mode() -> str:
    v = os.environ.get(SW, "").strip().lower()
    return "shadow" if v == "shadow" else ("on" if v == "1" else "off")


def on() -> bool:
    return mode() != "off"


def _addressing():
    from astra_voice import addressing  # noqa: PLC0415  (stdlib-only module; the package __init__ is light)
    return addressing


# ------------------------------------------------------------------ room turn order

def note_line(who: Any, t0: float, t1: Optional[float] = None, to: Any = None) -> None:
    """One line in the room: a person's (their name, or None for someone unknown) or mine (HER)."""
    if not on():
        return
    w = HER if str(who or "").strip().lower() in (HER, "me") else (str(who).strip() if who else "someone")
    with _LOCK:
        _LINES.append({"who": w, "t0": float(t0), "t1": float(t1 if t1 is not None else t0),
                       "to": (HER if str(to or "").strip().lower() in (HER, ME) else (to or None))})


def recent_lines(now: Optional[float] = None) -> List[Dict[str, Any]]:
    now = time.time() if now is None else float(now)
    with _LOCK:
        return [dict(r) for r in _LINES if now - r["t1"] <= HISTORY_S]


def _people_present(face: Optional[dict], speaker: Optional[str], lines: Sequence[Dict[str, Any]],
                    now: float, extra: Sequence[str] = ()) -> List[str]:
    names: List[str] = [str(n) for n in (extra or ()) if n]
    if isinstance(face, dict):
        try:
            fresh = now - float(face.get("at") or 0) <= FACE_FRESH_S * 4
        except (TypeError, ValueError):
            fresh = False
        if fresh:
            names += [str(n) for n in (face.get("names") or []) if n and "unfamiliar" not in str(n).lower()]
    names += [str(r["who"]) for r in lines if r["who"] not in (HER, "someone")]
    if speaker:
        names.append(str(speaker))
    out, seen = [], set()
    for n in names:
        k = n.strip().lower()
        if k and k != HER and k not in seen:
            seen.add(k)
            out.append(n.strip())
    return out


def _gaze(face: Optional[dict], now: float):
    try:
        import voices  # noqa: PLC0415
        return voices.who_is_addressing_me(face, now=now)
    except Exception:  # noqa: BLE001
        return None, "no gaze"


# ------------------------------------------------------------------ the judgement

def judge(text: str, *, speaker: Optional[str] = None, face: Optional[dict] = None,
          now: Optional[float] = None, lines: Optional[Sequence[Dict[str, Any]]] = None,
          present_names: Sequence[str] = ()) -> Dict[str, Any]:
    """{'said_to': me | <name> | the room | unclear, 'confidence': 0..0.9, 'how': [...], 'text_reason': ...}"""
    now = time.time() if now is None else float(now)
    lines = recent_lines(now) if lines is None else list(lines)
    present = _people_present(face, speaker, lines, now, extra=present_names)
    others = [p for p in present if not speaker or p.lower() != str(speaker).lower()]
    ad = _addressing()
    participants = {p: p for p in present}
    who, conf, reason = ad.guess_addressee(
        text, speaker or "someone", participants, ("astra",), lines, t=now, her_id=HER,
        weak_aliases=ad.WHISPER_NEAR_MISSES, mention_follow_up=True, third_person_guard=True,
        sentence_vocative=True, solo_mention=True)
    looker, gaze = _gaze(face, now)
    how = ["words: " + str(reason)]
    said_to, c = UNCLEAR, float(conf or 0.0)
    her_guess = who is not None and str(who).lower() == HER
    if her_guess and c >= ad.MEDIUM:
        said_to = ME
        if gaze == "looking at me" and (not speaker or not looker or str(looker).lower() == str(speaker).lower()):
            c, how = min(0.9, c + 0.15), how + ["gaze: looking at me"]
        elif gaze == "in the room, not looking at me" and c < ad.HIGH:
            c, how = max(0.0, c - 0.15), how + ["gaze: not looking at me"]
    elif who is not None and not her_guess:
        said_to = str(who)
        if gaze == "looking at me" and c < ad.MEDIUM:
            how.append("gaze: looking at me")
    elif _GROUP.search(str(text or "")) and (others or present):
        said_to, c, how = ROOM, 0.6, how + ["words: a plural address"]
    elif gaze == "looking at me" and (not speaker or not looker or str(looker).lower() == str(speaker).lower()):
        said_to, c, how = ME, 0.5, how + ["gaze: looking at me"]
    elif gaze == "in the room, not looking at me":
        if len(others) == 1:
            said_to, c, how = others[0], 0.4, how + ["gaze: not looking at me", "one other person here"]
        elif len(others) > 1:
            said_to, c, how = ROOM, 0.3, how + ["gaze: not looking at me", f"{len(others)} others here"]
        else:
            how.append("gaze: not looking at me")
    elif her_guess:
        said_to = ME                                  # a weak guess from the words alone; the band says so
    return {"said_to": said_to, "confidence": round(min(0.9, c), 2), "band": ad.band(c), "how": how,
            "text_reason": reason, "gaze": gaze, "present": len(present), "others": len(others)}


def fact_line(j: Dict[str, Any]) -> str:
    """The one plain fact for my prompt (mode "1" only). [CharLim=160]"""
    if not j:
        return ""
    sure = {"high": "fairly sure", "medium": "a guess", "low": "a weak guess"}.get(j.get("band"), "a guess")
    how = "; ".join(str(h) for h in (j.get("how") or [])[:2])
    return (f"said to: {j.get('said_to')} ({sure}; {how})")[:FACT_CHARS]


def log_shadow(j: Dict[str, Any], text: str, *, speaker: Optional[str], intent: str) -> None:
    words = len(re.findall(r"[\w']+", str(text or "")))
    row = {"at": round(time.time(), 3), "mode": mode(), "intent": intent, "speaker_known": bool(speaker),
           "words": words, "text_sha8": hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:8], **j}
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError:
        pass


def for_turn(text: str, *, speaker: Optional[str], face: Optional[dict], intent: str = "YES",
             now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """The room-voice path: judge once the speaker is known, log it, remember the line. Never raises."""
    if not on():
        return None
    try:
        now = time.time() if now is None else float(now)
        j = judge(text, speaker=speaker, face=face, now=now)
        log_shadow(j, text, speaker=speaker, intent=intent)
        to = HER if j["said_to"] == ME else (None if j["said_to"] in (ROOM, UNCLEAR) else j["said_to"])
        note_line(speaker, now, now, to)
        return j
    except Exception:  # noqa: BLE001
        return None


def edge_targets(j: Optional[Dict[str, Any]]) -> List[str]:
    """Who a local (room or typed) line should be recorded as said TO, as people-page names.
    'me' is Astra; a person's name is that name; 'the room' and 'unclear' name nobody."""
    if not j:
        return []
    who = str(j.get("said_to") or "")
    if who == ME:
        return ["Astra"]
    if who in (ROOM, UNCLEAR, ""):
        return []
    return [who]


def log_edge_would(would: List[str], j: Optional[Dict[str, Any]], *, speaker: Optional[str] = None) -> None:
    """Shadow only: what refs.to would have been, with no transcript text."""
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "at": round(time.time(), 3), "kind": "edge", "mode": mode(),
                "speaker_known": bool(speaker),
                "would_to": list(would),
                "said_to": None if not j else j.get("said_to"),
                "band": None if not j else j.get("band"),
                "text_reason": None if not j else j.get("text_reason"),
            }) + "\n")
    except OSError:
        pass


def local_edge_to(speaker: Optional[str], user_text: str, *, face: Optional[dict] = None,
                  present: Sequence[str] = ()) -> tuple:
    """For people_graph.edges on a room or typed turn.

    Returns (to_use, would, judgement). to_use is a list when the switch is "1"
    (maybe empty: said to the room, or unclear) and None when the switch is off or
    shadow, so the caller keeps today's always-Astra behaviour. Shadow still logs
    `would`. Never raises.
    """
    if not on():
        return None, None, None
    try:
        j = current_judgement()
        if j is None:
            j = judge(user_text, speaker=speaker, face=face, present_names=present)
        would = edge_targets(j)
        if mode() == "shadow":
            log_edge_would(would, j, speaker=speaker)
            return None, would, j
        return would, would, j
    except Exception:  # noqa: BLE001
        return None, None, None


@contextmanager
def turn_fact(j: Optional[Dict[str, Any]]):
    """Mode "1": the fact rides with this brain turn (memory_agent reads current_fact()).
    The judgement is kept in both "1" and "shadow", so people_graph.edges can use (or log) it."""
    tok_f = _FACT.set(fact_line(j) if (j and mode() == "on") else None)
    tok_j = _JUDGE.set(j)
    try:
        yield
    finally:
        _FACT.reset(tok_f)
        _JUDGE.reset(tok_j)


def current_fact() -> Optional[str]:
    return _FACT.get() if mode() == "on" else None


def current_judgement() -> Optional[Dict[str, Any]]:
    return _JUDGE.get()
