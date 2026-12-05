"""Group social rules (Wren, 18 Nov 2026; planned with Astra, Jasper t1554u). Every part defaults off.

Her answers (notes/ASTRA_ANSWERS.md): quiet by default; speak unasked only when (1) addressed, (2) a line follows
on from a conversation she was in, (3) someone asks the whole room an open question; (4) only a DIRECT call for
help ("Help!"), not a reading of distress; never more than once per ten minutes per channel; she may always
choose silence; Discord replies carry no tint, but she may end one with a one-word mood tag she chooses.

  ASTRA_JOIN_IN_TEXT        Discord text: a line not addressed to her may be put to her when it is an open question
                            to the room (she spoke in that channel recently) or a direct call for help.
  ASTRA_JOIN_IN_VOICE       the same in a voice call (astra_voice _address_fallback).
  ASTRA_JOIN_IN_GAP_S       gap between lines she speaks unasked, per channel (default 600).
  ASTRA_JOIN_IN_RECENT_S    an open question counts only when she spoke there this recently (default 900).
  ASTRA_GROUP_ROSTER_TEXT   text turns get a plain fact: who has spoken in this channel lately and who this line was aimed at.
  ASTRA_MOOD_TAG            she may end a Discord reply with [mood]; it becomes one word, her current social mood.

A line put to her this way is marked so she is told it was not addressed to her, and may reply with
SILENCE_TOKEN (or nothing) to say nothing; is_silence() recognises that. Pure functions, a clock passed in."""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

SILENCE_TOKEN = "[stay quiet]"
JOIN_REASONS = ("open_question", "call_for_help")


def _flag(name: str) -> bool:
    return os.environ.get(name, "0").strip().lower() in ("1", "on", "yes", "true")


def join_in_text_on() -> bool:
    return _flag("ASTRA_JOIN_IN_TEXT")


def join_in_voice_on() -> bool:
    return _flag("ASTRA_JOIN_IN_VOICE")


def roster_text_on() -> bool:
    return _flag("ASTRA_GROUP_ROSTER_TEXT")


def mood_tag_on() -> bool:
    return _flag("ASTRA_MOOD_TAG")


def _num(name: str, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(os.environ.get(name, str(default)))))
    except ValueError:
        return default


def gap_s() -> float:
    return _num("ASTRA_JOIN_IN_GAP_S", 600.0, 30.0, 86400.0)


def recent_s() -> float:
    return _num("ASTRA_JOIN_IN_RECENT_S", 900.0, 30.0, 86400.0)


# ------------------------------------------------------------------ reading a line
_HELP = [
    re.compile(r"^\W*(?:(?:oh\s+)?please\s+)?help(?:\s+(?:me|us))?(?:\s+please)?\W*$", re.I),
    re.compile(r"^\W*(?:somebody|someone|anybody|anyone)\s+(?:please\s+)?help(?:\s+(?:me|us))?\W*$", re.I),
    re.compile(r"^\W*(?:i|we)\s+need\s+(?:some\s+)?help(?:\s+(?:now|please|here))?\W*$", re.I),
    re.compile(r"^\W*help\s+(?:me|us)\s+(?:please|now)\W*$", re.I),
]
_ROOM = re.compile(
    r"\b(?:anyone|anybody|everyone|everybody|y'?all|you\s+(?:all|guys|lot)|all\s+of\s+you|"
    r"what\s+do\s+you\s+(?:all|guys)\s+think|any\s+(?:ideas|thoughts|suggestions)|"
    r"does\s+(?:any|some)(?:one|body)|who\s+(?:here|knows|has|can))\b", re.I)


def classify(text: str) -> str:
    """'call_for_help', 'open_question' or ''. Narrow on purpose: a bare "Help!" or "I need help"; a question
    that asks the whole room (anyone, everyone, you guys, any ideas...). Anything else is not for her."""
    t = " ".join(str(text or "").split())
    if not t:
        return ""
    if len(t.split()) <= 6 and any(p.match(t) for p in _HELP):
        return "call_for_help"
    if t.endswith("?") and len(t.split()) >= 4 and _ROOM.search(t):
        return "open_question"
    return ""


_SILENCE = re.compile(
    r"^\W*\[?\s*(?:stay(?:ing)?\s+(?:quiet|silent)|silence|no\s+reply|nothing\s+to\s+say|i\s+stay\s+quiet)\s*\]?\W*$", re.I)


def is_silence(text: Any) -> bool:
    """True for an empty reply or the silence token: she chose to say nothing."""
    s = str(text or "").strip()
    return (not s) or bool(_SILENCE.match(s))


# ------------------------------------------------------------------ the gate
class Gate:
    """At most one unasked line per channel per gap_s; an open question also needs her to have spoken
    in that channel within recent_s. Nothing is counted until note() (a line was actually put to her)."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        self._last: Dict[str, float] = {}
        self._lock = threading.Lock()

    def check(self, channel: str, reason: str, last_spoke: float) -> bool:
        now = self._clock()
        with self._lock:
            if reason not in JOIN_REASONS:
                return False
            if now - self._last.get(channel, -1e12) < gap_s():
                return False
        if reason == "open_question" and not (last_spoke and 0 <= now - float(last_spoke) <= recent_s()):
            return False
        return True

    def note(self, channel: str) -> None:
        with self._lock:
            self._last[channel] = self._clock()


def decide(text: str, *, aimed_elsewhere: bool, channel: str, last_spoke: float, gate: Gate) -> str:
    """The reason to put an unaddressed line to her, or ''. A line aimed at somebody else is never taken."""
    if aimed_elsewhere:
        return ""
    reason = classify(text)
    return reason if reason and gate.check(channel, reason, last_spoke) else ""


def decide_row(row: Dict[str, Any], *, last_spoke: float, gate: Gate, me_id: str = "") -> str:
    """Discord text row -> reason or ''. Never a bot, a DM (already hers), her own line, or one that
    @mentions or replies to somebody else."""
    if not isinstance(row, dict) or row.get("is_bot") or row.get("is_dm"):
        return ""
    if me_id and str(row.get("author_id") or "") == str(me_id):
        return ""
    elsewhere = bool(row.get("mentions")) or str(row.get("reply_to_author") or "") not in ("", "me")
    return decide(str(row.get("text") or ""), aimed_elsewhere=elsewhere,
                  channel=str(row.get("channel_id") or ""), last_spoke=last_spoke, gate=gate)


def last_spoke_in_channel(chan: str, inbox_rows: Iterable[Dict[str, Any]], outbox_rows: Iterable[Dict[str, Any]]) -> float:
    """When she last replied in this channel (her outbox replies, placed by the row they answered)."""
    by_id = {str(r.get("id")): r for r in inbox_rows}
    best = 0.0
    for r in outbox_rows:
        if r.get("kind") != "reply" or r.get("status") == "failed":
            continue
        tgt = by_id.get(str(r.get("target") or ""))
        if tgt is not None and str(tgt.get("channel_id") or "") == chan:
            best = max(best, float(r.get("ts") or 0.0))
    return best


# ------------------------------------------------------------------ what she is told
def join_note(reason: str, medium: str = "text") -> str:
    """A plain fact for how_known / the call prompt. '' for anything that is not a join-in reason."""
    if reason == "open_question":
        why = "was asked of everyone here, not of me"
    elif reason == "call_for_help":
        why = "was a call for help, not said to me in particular"
    else:
        return ""
    return ("; this %s line %s, so it is not addressed to me. I may answer, or reply with %s to say nothing"
            % (medium, why, SILENCE_TOKEN))


def roster_fact(rows: Iterable[Dict[str, Any]], row: Dict[str, Any], label: Callable[[Dict[str, Any]], str],
                aim: str, now: float, window_s: float = 3600.0, limit: int = 12) -> str:
    """Who has spoken in this channel lately, and who this line was aimed at ('me', a name, 'the room', 'unclear')."""
    chan = str(row.get("channel_id") or "")
    seen: List[str] = []
    for r in rows:
        if r.get("is_bot") or str(r.get("channel_id") or "") != chan:
            continue
        if now - float(r.get("ts") or 0.0) > window_s:
            continue
        n = label(r)
        if n and n not in seen:
            seen.append(n)
    me = label(row)
    if me and me not in seen:
        seen.append(me)
    return ("People who have spoken in this channel in the last %d min: %s. This line, from %s, was aimed at: %s."
            % (int(window_s // 60), ", ".join(seen[:limit]) or "nobody else", me or "someone", aim or "unclear"))


def aim_of(row: Dict[str, Any], addressed_why: str, author_by_id: Dict[str, str]) -> str:
    """'me', a name, several names, 'the room' (a plain line, nobody singled out) or 'unclear'."""
    if addressed_why:
        return "me"
    names: List[str] = []
    rt = str(row.get("reply_to") or "")
    if rt and author_by_id.get(rt):
        names.append(author_by_id[rt])
    for n in row.get("mentions") or []:
        n = str(n or "").strip()
        if n and n not in names:
            names.append(n)
    if names:
        return ", ".join(names)
    if str(row.get("reply_to_author") or "") not in ("", "me"):
        return "unclear"
    return "the room"


# ------------------------------------------------------------------ the mood tag
_TAG = re.compile(r"\s*\[\s*mood\s*\]\s*", re.I)
TAG_NOTE = ("; I may end this reply with [mood] to show one word for how I feel now (my own choice; "
            "leave it off to show nothing)")


def apply_mood_tag(reply: str, word: str) -> str:
    """Replace a closing [mood] with '(word)'; with no word, or a [mood] anywhere else, just remove it."""
    text = str(reply or "")
    if not _TAG.search(text):
        return text
    m = re.search(r"\s*\[\s*mood\s*\]\s*$", text, re.I)
    body = _TAG.sub(" ", text[:m.start()] if m else text).strip()
    if m and word:
        return (body + " (" + word + ")").strip()
    return body


def current_mood_word(now: Optional[float] = None) -> str:
    """Her strongest current mood from SOCIAL conversation only (never her private thoughts), '' if none."""
    try:
        import spectrum  # noqa: PLC0415
        top = spectrum.get_store().top_moods(1, now=now, source=spectrum.SOURCE_SOCIAL)
        return str(top[0][0]) if top else ""
    except Exception:  # noqa: BLE001
        return ""
