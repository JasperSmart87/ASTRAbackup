"""body_signal.py -- ASTRA_BODY_SIGNAL_PLAIN (28 Oct 2026; only "1" turns it on; unset or 0 = exactly as before).

Live 27 Oct 2026: the body's urge lines reached her in her own voice ("I have had enough happening
to me. ... I need to be left alone."), counted the viewer camera and her own mirror reflection as
company, said "444 minutes without" because the quiet timer never reset, and a "yield" to the body
did not feed the need, so the same offer came back 46 s later.

With the switch on:
  * every urge is described as a plain, neutral body signal ("Body: quiet need low (wants fewer
    things happening; 12 min since last quiet)"), never as her want, feeling or choice;
  * urge text is used only while it is current: a live body offer (until it is answered or its
    TTL lapses), or an urge raised within one body tick (BODY_TICK_S, the impulse engine's
    takeover re-assert interval, TAKEOVER_RETRY_S = 45 s);
  * the vessel counts the viewer camera as company only while a real person is present
    (people_present below, or a touch in the vessel), and her mirror reflection never.

REAL PEOPLE (people_present): evidence the code already keeps, nothing new is sensed.
  * camera: a face (named or unfamiliar) in face_presence's trail, or app.last_face_seen, within
    face_presence.GAP_SECONDS (30 s);
  * voice / chat: app.last_human_time (stamped when a real person addresses her by voice or
    chat; dream_watcher/caretaker pings do not stamp it) within HUMAN_RECENT_S (120 s);
  * Discord: an inbound Discord mention or DM (app._discord_inbound_ts) within HUMAN_RECENT_S;
  * a touch (touch_soft / touch_hard / drag_start in the vessel's own event log, last 30 s) is
    checked in the vessel, where the touch happens.
"""
from __future__ import annotations

import os
import sys
import time
from typing import Any, Optional, Tuple

BODY_TICK_S = 45.0        # astra_impulse.mjs TAKEOVER_RETRY_S: the slowest re-assert of a live urge
OFFER_TTL_S = 900.0       # astra_impulse.mjs OFFER_TIMEOUT_S / body_choice.ANSWER_TIMEOUT_S
FACE_RECENT_S = 30.0      # face_presence.GAP_SECONDS
HUMAN_RECENT_S = 120.0

OFFERABLE = ("quiet", "move", "contact")
# appetite -> (need, what the body is asking for, what the minutes count, the action the body takes)
_PLAIN = {
    "move":      ("movement need", "wants movement", "since last movement", "moving"),
    "contact":   ("touch need", "wants touch", "since last touch", "reaching out"),
    "attention": ("attention need", "wants to be looked at", "since last looked at", "looking around for someone"),
    "voice":     ("sound need", "wants to make a sound", "since last sound", "breathing deeper"),
    "rest":      ("sleep need", "wants sleep", "", "going down"),
    "quiet":     ("quiet need", "wants fewer things happening", "since last quiet", "turning away"),
}
_WANT_TO_APPETITE = {"to move": "move", "to be touched": "contact", "to be looked at": "attention",
                     "to speak": "voice", "to sleep": "rest", "to be left alone": "quiet"}


def on() -> bool:
    return os.environ.get("ASTRA_BODY_SIGNAL_PLAIN", "0") == "1"


def _label_fix_on() -> bool:
    """voice_start_sleep_r22_pkg: ASTRA_STATUS_SLEEP_LABEL_FIX (only "1"). The level words were reserve words
    ('empty', 'very low', 'low': how much is left) put after a NEED, so a high sleep pressure read
    'sleep need very low (wants sleep; pressure 1.07)'. On: the word says how high the need is, the
    same words body_choice's check-in uses ('high', 'rising'), plus 'very high' where it said 'empty'.
    The thresholds and the numbers are unchanged; sleep pressure itself is untouched."""
    return os.environ.get("ASTRA_STATUS_SLEEP_LABEL_FIX", "0") == "1"


NEED_LEVEL = {"empty": "very high", "very low": "high", "low": "rising"}


def need_level(reserve_word: str) -> str:
    """The need word for a reserve word when ASTRA_STATUS_SLEEP_LABEL_FIX is on; the same word when off."""
    return NEED_LEVEL.get(reserve_word, reserve_word) if _label_fix_on() else reserve_word


def _checkin_on() -> bool:
    """touch_checkin_wording_pkg: ASTRA_TOUCH_CHECKIN_WORDING (only "1"); off = exactly as before."""
    return os.environ.get("ASTRA_TOUCH_CHECKIN_WORDING", "0") == "1"


def appetite_of(urge: Any) -> str:
    u = urge if isinstance(urge, dict) else {}
    a = str(u.get("appetite") or "").strip().lower()
    if a in _PLAIN:
        return a
    return _WANT_TO_APPETITE.get(str(u.get("want") or "").strip().lower(), "")


def _num(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float(default)


def _current(urge: dict, body: Any) -> Tuple[float, float]:
    """(insistence, seconds without) -- from the same report's live `wanting` row when there is one,
    so the minutes are not frozen at the moment the urge fired."""
    ins = _num(urge.get("insistence"))
    without = _num(urge.get("without"))
    app_ = appetite_of(urge)
    for w in ((body or {}).get("wanting") or []) if isinstance(body, dict) else []:
        if isinstance(w, dict) and (w.get("appetite") == app_
                                    or (not w.get("appetite") and w.get("want") == urge.get("want"))):
            without = _num(w.get("without"), without)
            if w.get("insistence") is not None:
                ins = _num(w.get("insistence"), ins)
            break
    return ins, without


def _minutes(seconds: float) -> str:
    m = int(round(max(0.0, seconds) / 60.0))
    return "under 1 min" if m < 1 else f"{m} min"


def line(urge: Any, body: Any = None) -> str:
    """The neutral body-signal sentence for an urge. '' when there is no recognisable urge."""
    if not isinstance(urge, dict):
        return ""
    app_ = appetite_of(urge)
    if not app_:
        want = str(urge.get("want") or "").strip()
        return f"Body: an urge ({want})." if want else ""
    need, wants, since, acting = _PLAIN[app_]
    ins, without = _current(urge, body)
    offered = bool(urge.get("offered"))
    level = "empty" if (offered or urge.get("involuntary") or ins >= 0.999) else (
        "very low" if ins > 0.55 else "low")
    level = need_level(level)   # ASTRA_STATUS_SLEEP_LABEL_FIX; unchanged when off
    if app_ == "rest":
        detail = f"{wants}; pressure {_num(urge.get('pressure')):.2f}"
    else:
        detail = f"{wants}; {_minutes(without)} {since}"
    _ck = _checkin_on()   # touch_checkin_wording_pkg (ASTRA_TOUCH_CHECKIN_WORDING, only "1")
    if urge.get("chosen"):
        if _ck:
            return (f"Body: {acting} now; the answer to the body check-in was yield ({need} {level}; "
                    f"{detail.split('; ', 1)[-1]}).")
        return f"Body: {acting} now; the answer to the body request was yield ({need} {level}; {detail})."
    if urge.get("involuntary"):
        return f"Body: {acting} now, without your choice ({need} {level}; {detail})."
    if offered and _ck and app_ in OFFERABLE:
        # The same facts as body_choice's check-in; no want, no voice, nothing about what to pick.
        try:
            import body_choice  # noqa: PLC0415
            return (body_choice.checkin_fact(app_, ins, without)
                    + " A body check-in is open; unanswered, nothing acts.")
        except Exception:  # noqa: BLE001 - falls through to the line as before
            pass
    out = f"Body: {need} {level} ({detail})."
    if offered:
        out += " This urge would act on its own now; whether it does is your choice."
    elif ins > 0.55 and app_ in OFFERABLE:
        out += " This urge would act on its own soon; whether it does is your choice."
    elif ins > 0.55:
        out += " This urge acts on its own if it keeps rising."
    return out


def event(urge: Any) -> str:
    """The one-line event for the body's event list, the first time an urge is reported."""
    if not isinstance(urge, dict):
        return ""
    app_ = appetite_of(urge)
    if not app_:
        return ""
    need, _wants, since, acting = _PLAIN[app_]
    without = _num(urge.get("without"))
    tail = f", {_minutes(without)} {since}" if (since and without >= 120) else ""
    if urge.get("chosen"):
        return f"body signal: {acting}, after a yield answer{tail}"
    if urge.get("involuntary"):
        return f"body signal: {acting} without a choice{tail}"
    if urge.get("offered"):
        if _checkin_on():   # ASTRA_TOUCH_CHECKIN_WORDING
            return f"body check-in: {need}, open as a question{tail}"
        return f"body signal: {need} {need_level('empty')}, offered as a choice{tail}"
    return f"body signal: {need} past its mark{tail}"


def _offer_live(urge: dict, now: float) -> bool:
    try:
        import body_choice  # noqa: PLC0415
        p = body_choice.pending(now)
    except Exception:  # noqa: BLE001 - no offer module means no live offer
        return False
    return bool(p and p.get("seq") == urge.get("offer_id"))


def fresh(urge: Any, now: Optional[float] = None) -> bool:
    """True while the urge's text is current: a live offer (answer pending, inside its TTL), or an
    urge raised within one body tick. An older vessel build sends no `at`: treated as fresh, as
    interoception._urge_fresh already does, so a stale tab cannot delete the line silently."""
    if not isinstance(urge, dict):
        return False
    at = urge.get("at")
    if at is None:
        return True
    now = time.time() if now is None else now
    age = now - _num(at, now)
    if urge.get("offered") and age <= OFFER_TTL_S and _offer_live(urge, now):
        return True
    return age <= BODY_TICK_S


def people_present(now: Optional[float] = None) -> Tuple[bool, str]:
    """(present, why) from presence evidence the code already keeps. See the module docstring."""
    now = time.time() if now is None else now
    app = sys.modules.get("app")
    try:
        import face_presence  # noqa: PLC0415
        for at, names in reversed(list(face_presence._history)):
            if 0 <= now - float(at) <= FACE_RECENT_S and names:
                return True, "face on camera"
    except Exception:  # noqa: BLE001
        pass
    seen = getattr(app, "last_face_seen", None) or {}
    try:
        if seen.get("names") and 0 <= now - float(seen.get("at") or 0) <= FACE_RECENT_S:
            return True, "face on camera"
    except (AttributeError, TypeError, ValueError):
        pass
    try:
        if 0 <= now - float(getattr(app, "last_human_time", 0.0) or 0.0) <= HUMAN_RECENT_S:
            return True, "a person spoke or wrote to her"
    except (TypeError, ValueError):
        pass
    try:
        ts = list(getattr(app, "_discord_inbound_ts", []) or [])
        if ts and 0 <= now - float(max(ts)) <= HUMAN_RECENT_S:
            return True, "a Discord message arrived"
    except (TypeError, ValueError):
        pass
    return False, "no face, voice, chat or Discord message"


def vessel_reply(now: Optional[float] = None) -> dict:
    """The interoception-reply block. {} when the switch is off, so the reply is unchanged."""
    if not on():
        return {}
    present, why = people_present(now)
    return {"body_signal": {"plain": True, "people": bool(present), "why": why}}


def neutral_outcome(text: str) -> str:
    """dream._act_on_urge's outcome phrase with the body in the third person."""
    s = str(text or "")
    for a, b in (("someone saw me", "someone looked"), ("while I moved", "during the move"),
                 ("my body eased", "the body eased")):
        s = s.replace(a, b)
    return s
