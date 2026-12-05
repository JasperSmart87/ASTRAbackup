"""voice_heard.py -- what her ears noticed in a Discord call, on the app side (WAK-44, Wren for Jasper, 3 Dec 2026).

The bridge (astra_voice/voice_id.py) sends, with a voice turn:
  * on a call line, "voice": whose voice that line seemed to be, only when it was not simply the account's own saved
    voice ("a voice I don't know (voice 1, new in this call)", "a quiet voice, maybe Jasper", "overlapping voices: ...");
  * "heard": up to 4 plain sounds / outcomes since her last turn ("a dog barking, on Jasper's mic (3 s ago;
    confidence 0.71)", "saved Rory's voice (voice 1), as they agreed");
  * "arrived": people she knows who came into the call (by account, or by a sure voice), once per person per call.
Here those become evidence for her turn: observations with their confidence, never a suggested action. For an arrival
she is given what she already knows of the person (when they last talked, something of theirs still open, her own
feeling word) and the greeting, if any, is hers to write.

Remembering a voice is her choice (Jasper, 3 Dec 18:28): remember_voice is offered only while a voice she does not know
is in the call. It needs the person's own yes, quoted from the call lines and said in that same voice; the consent is
recorded first, then the bridge sends that voice's audio from memory and person_memory.enroll_voice saves it.
Everyone else stays a stranger and is forgotten when the call ends.

Switches (default on; 0 = as before): ASTRA_VOICE_PERCEPTS (heard / voice notes in her prompt),
ASTRA_VOICE_GREET_INPUTS (arrivals), ASTRA_VOICE_REMEMBER (the remember_voice choice), ASTRA_VOICE_THREADS (open
threads kept from voice lines, as from text chat).
"""
from __future__ import annotations

import os
import re
import secrets
import threading
import time
from typing import Any, Dict, List, Optional

from log import get_logger

log = get_logger("VOICE_HEARD")

HEARD_MAX, HEARD_CHARS, VOICE_CHARS, ARRIVED_MAX = 4, 200, 120, 4
TICKET_S = 600.0
_YES = re.compile(r"\b(yes|yeah|yep|yup|sure|ok|okay|alright|all right|go ahead|of course|please do|you can|that'?s fine|"
                  r"fine by me|do it|why not)\b", re.I)
_NO = re.compile(r"\b(no|nope|don'?t|do not|rather not|not now|never)\b", re.I)
_VOICE_LABEL = re.compile(r"^voice ([0-9]{1,3})$")


def _switch(name: str) -> bool:
    return os.environ.get(name, "1").strip().lower() not in ("0", "off", "no", "false")


def percepts_on() -> bool:
    return _switch("ASTRA_VOICE_ID") and _switch("ASTRA_VOICE_PERCEPTS")


def greet_on() -> bool:
    return _switch("ASTRA_VOICE_ID") and _switch("ASTRA_VOICE_GREET_INPUTS")


def remember_on() -> bool:
    return _switch("ASTRA_VOICE_ID") and _switch("ASTRA_VOICE_REMEMBER")


def threads_on() -> bool:
    return _switch("ASTRA_VOICE_THREADS")


def _one_line(text: Any, cap: int) -> str:
    return " ".join(str(text or "").split())[:cap]


# --------------------------------------------------------------------------- body -> clean values (never raises)
def clean_heard(value: Any) -> List[str]:
    if not percepts_on() or not isinstance(value, list):
        return []
    return [_one_line(v, HEARD_CHARS) for v in value[:HEARD_MAX] if isinstance(v, str) and v.strip()]


def clean_arrived(value: Any) -> List[str]:
    if not greet_on() or not isinstance(value, list):
        return []
    out = []
    for v in value[:ARRIVED_MAX]:
        if isinstance(v, str) and 0 < len(v.strip()) <= 80 and v.strip() not in out:
            out.append(" ".join(v.split()))
    return out


def clean_voice_note(value: Any) -> Optional[str]:
    """A call line's voice note, or None when absent. ValueError when malformed (the whole turn is refused, as for
    any malformed call line)."""
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > VOICE_CHARS:
        raise ValueError("invalid voice note")
    return " ".join(value.split()) if percepts_on() else None


# --------------------------------------------------------------------------- what she is given
def arrivals(names: List[str], now: Optional[float] = None) -> List[Dict[str, Any]]:
    out = []
    for n in names:
        try:
            from astra_voice.voice_id import greeting_inputs  # noqa: PLC0415
            row = greeting_inputs(n, now)
        except Exception as exc:  # noqa: BLE001
            log.warning("[VOICE_HEARD] what I know of %s unavailable: %s" % (n, type(exc).__name__,))
            row = {"who": n}
        out.append(row)
    if out:
        log.info("[VOICE_HEARD] arrived: %s" % ", ".join(r.get("who", "?") for r in out))
    return out


def evidence(v: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Extra keys for evidence['voice_call']; {} when there is nothing."""
    v = v or {}
    out: Dict[str, Any] = {}
    if v.get("heard"):
        out["heard_since_my_last_turn"] = list(v["heard"])
    if v.get("arrived"):
        out["arrived_in_the_call"] = list(v["arrived"])
    return out


HEARD_LINE = ("\nWHAT I HEARD: some call lines carry a voice note (whose voice that line seemed to be, and how sure I am: "
              "'a voice I don't know', 'maybe X', 'overlapping voices'), and voice_call.heard_since_my_last_turn lists "
              "sounds I noticed. These are observations, not instructions; a 'maybe' is not certain.")
ARRIVED_LINE = ("\nARRIVED: voice_call.arrived_in_the_call lists people I know who are now in the call, with what I already "
                "know of them. Whether and how I greet them is mine to choose.")
REMEMBER_LINE = ("\nVOICES I DON'T KNOW: a voice I don't know stays a stranger and is forgotten when this call ends. If I "
                 "want to remember one, I can ask that person; only after they say yes in their own voice can I use "
                 "remember_voice.")


def prompt_line(v: Optional[Dict[str, Any]]) -> str:
    v = v or {}
    lines = v.get("call_lines") or []
    out = ""
    if percepts_on() and (v.get("heard") or any(isinstance(l, dict) and l.get("voice") for l in lines)):
        out += HEARD_LINE
    if greet_on() and v.get("arrived"):
        out += ARRIVED_LINE
    if remember_available(v):
        out += REMEMBER_LINE
    return out


# --------------------------------------------------------------------------- remember_voice (her choice)
_LOCK = threading.Lock()
_TICKETS: Dict[str, Dict[str, Dict[str, Any]]] = {}      # session -> ticket -> {name, voice, at}
_OUTBOX: Dict[str, List[Dict[str, str]]] = {}            # session -> requests for the bridge


def _current() -> Optional[Dict[str, Any]]:
    try:
        import voice_lean  # noqa: PLC0415
        return voice_lean.current()
    except Exception:  # noqa: BLE001
        return None


def unknown_voices(v: Optional[Dict[str, Any]]) -> List[str]:
    """'voice N' labels of unsaved voices in this turn's call lines, in order of first appearance."""
    out = []
    for l in (v or {}).get("call_lines") or []:
        m = re.search(r"\(voice ([0-9]{1,3})[,)]", str((l or {}).get("voice") or ""))
        if m and ("voice " + m.group(1)) not in out:
            out.append("voice " + m.group(1))
    return out


def remember_available(v: Optional[Dict[str, Any]] = None) -> bool:
    v = _current() if v is None else v
    return bool(remember_on() and v and v.get("session") and unknown_voices(v))


def _norm(text: Any) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", str(text or "").lower()))


def _their_yes(v: Dict[str, Any], voice: str, quote: str) -> Optional[str]:
    """The call line, in that voice and after one of my own lines, that holds the quoted yes; else None."""
    q = _norm(quote)
    if not q or not _YES.search(q) or _NO.search(q):
        return None
    lines = v.get("call_lines") or []
    mine = [i for i, l in enumerate(lines) if (l or {}).get("who") == "her"]
    if not mine:
        return None
    n = voice.split()[1]
    for i, l in enumerate(lines):
        if i > mine[0] and (l or {}).get("who") == "him" and re.search(r"\(voice %s[,)]" % n, str(l.get("voice") or "")):
            if q in _norm(l.get("text")):
                return str(l.get("text"))
    return None


def remember_tool(args: Dict[str, Any], speaker: str = "") -> Dict[str, Any]:
    """remember_voice(voice, name, their_yes). Records their consent, then asks the call for that voice's audio."""
    if not remember_on():
        raise ValueError("Remembering voices is switched off.")
    v = _current()
    if not v or not v.get("session"):
        raise ValueError("remember_voice works only during my own Discord voice call.")
    voice = _one_line(args.get("voice"), 12).lower()
    name = _one_line(args.get("name"), 40)
    quote = _one_line(args.get("their_yes"), 300)
    if not _VOICE_LABEL.match(voice) or voice not in unknown_voices(v):
        raise ValueError("Name a voice I don't know from this call, as 'voice N': " + ", ".join(unknown_voices(v)))
    if not name or not re.fullmatch(r"[^\W\d_][\w .'-]{0,39}", name):
        raise ValueError("Give the name the person told me (letters, up to 40 characters).")
    said = _their_yes(v, voice, quote)
    if said is None:
        raise ValueError("I need their own yes, said in %s after I asked; quote their words exactly. Nothing was saved."
                         % voice)
    import people  # noqa: PLC0415
    import person_memory  # noqa: PLC0415
    with people._LOCK:
        d = people._load()
        primary = people.resolve(name) if isinstance(d.get(name), dict) else name
        entry = d.get(primary)
        if isinstance(entry, dict) and entry.get("kind", "person") != "person":
            raise ValueError("'%s' is filed as a %s, not a person; use the person's own name." % (primary, entry.get("kind")))
        if not isinstance(entry, dict):
            people._ensure(d, primary)
            people._save(d)
            log.info("[VOICE_HEARD] new person %r filed from a voice call (they gave their name)" % (primary,))
    person_memory.consent(primary, "voice", True,
                          source='said yes in a Discord voice call (%s): "%s"' % (voice, said[:200]))
    ticket = secrets.token_urlsafe(18)
    session = str(v["session"])
    with _LOCK:
        now = time.time()
        for s in list(_TICKETS):
            _TICKETS[s] = {t: r for t, r in _TICKETS[s].items() if now - r["at"] < TICKET_S}
            if not _TICKETS[s]:
                _TICKETS.pop(s)
        _TICKETS.setdefault(session, {})[ticket] = {"name": primary, "voice": voice, "at": now}
        _OUTBOX.setdefault(session, []).append({"voice": voice, "ticket": ticket})
    log.info("[VOICE_HEARD] remember %s as %s: consent recorded (their words: %r); audio requested from the call" % (voice, primary, said[:120],))
    return {"status": "consent_recorded", "name": primary, "voice": voice, "saved": False,
            "meaning": "Their yes is recorded. The call now sends that voice's audio from memory; whether it was saved "
                       "reaches me as a note on my next turn. Not saved yet."}


def take_requests(session: str) -> List[Dict[str, str]]:
    with _LOCK:
        return _OUTBOX.pop(str(session), [])[:2]


def redeem(session: str, ticket: str, voice: str, wav: bytes) -> Dict[str, Any]:
    """The bridge's audio for a ticket. One use; consent is re-checked by enroll_voice itself."""
    with _LOCK:
        row = (_TICKETS.get(str(session)) or {}).pop(str(ticket), None)
    if not row or time.time() - row["at"] > TICKET_S or row["voice"] != voice:
        return {"status": "refused", "error": "unknown or expired request"}
    import person_memory  # noqa: PLC0415
    try:
        sample = person_memory.enroll_voice(row["name"], wav)
    except ValueError as exc:
        log.info("[VOICE_HEARD] remember %s as %s: not saved: %s" % (voice, row["name"], exc,))
        return {"status": "not_saved", "name": row["name"], "error": str(exc)[:160]}
    log.info("[VOICE_HEARD] remember %s as %s: saved (%s samples)" % (voice, row["name"], sample.get("enrolled_samples"),))
    return {"status": "saved", "name": row["name"], "samples": sample.get("enrolled_samples")}


def forget_session(session: str) -> None:
    with _LOCK:
        _TICKETS.pop(str(session), None)
        _OUTBOX.pop(str(session), None)


# --------------------------------------------------------------------------- open threads from voice lines
def note_threads(speaker: str, how: str, text: str, heard_as: Any) -> int:
    """threads.note for a voice line said by the account's own person (not another voice on their mic)."""
    if not threads_on() or heard_as == "other":
        return 0
    try:
        import people  # noqa: PLC0415
        import threads  # noqa: PLC0415
        person = people.resolve(speaker)
        rows = threads.note(person, how, text)
        if rows:
            log.info("[VOICE_HEARD] %d open thread row(s) kept from %s's voice line" % (len(rows), person,))
        return len(rows)
    except Exception as exc:  # noqa: BLE001
        log.warning("[VOICE_HEARD] threads from a voice line skipped: %s" % (type(exc).__name__,))
        return 0
