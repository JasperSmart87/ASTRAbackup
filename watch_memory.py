"""Watch sessions as one event. Many looks, one memory.

Law: watch_law.py. Hear writes heard. Vision writes picture.
Heard must not overwrite picture. Mouth is not stored here.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional

from log import get_logger

log = get_logger("WATCHMEM")

_ROOT = os.path.dirname(os.path.abspath(__file__))
EVENTS_PATH = os.path.join(_ROOT, "watch_events.jsonl")
LIVE_PATH = os.path.join(_ROOT, "watch_session.json")
MAX_LOOKS = 36
# Keep the SHAPE of a sitting, not its tail: live 2026-08-23 a 17-minute
# video kept only the last ~4 minutes of heard lines -- the whole first
# act (the intro, the lost world, the fairy chest) was evicted before
# stop() ever ran. Head stays, tail rolls.
LOOKS_KEEP_HEAD = 8
HEARD_KEEP_HEAD = 8
HEARD_KEEP_TAIL = 40
MAX_LINE = 400
# ~4 s of Piper. Live 72-char lines were still 6-11 s wav (~10 char/s).
WATCH_SAY_LIMIT = 44
_FILLER = {
    "uh", "um", "oh", "okay", "ok", "yeah", "yea", "yes", "no", "nah",
    "like", "just", "wow", "whoa", "dude", "man", "right", "so",
}

_lock = threading.Lock()
_session: Optional[Dict[str, Any]] = None


def _load_live() -> Optional[Dict[str, Any]]:
    try:
        with open(LIVE_PATH, encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict) and d.get("id"):
            return d
    except (OSError, ValueError):
        return None
    return None


def _save_live(sess: Optional[Dict[str, Any]]) -> None:
    if not sess:
        try:
            os.remove(LIVE_PATH)
        except OSError:
            pass
        return
    tmp = LIVE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(sess, fh, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, LIVE_PATH)


def _append_event(event: Dict[str, Any]) -> None:
    with open(EVENTS_PATH, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        fh.flush()


def _too_like(a: str, b: str) -> bool:
    a = " ".join((a or "").lower().split())
    b = " ".join((b or "").lower().split())
    if not a or not b:
        return False
    if a[:72] == b[:72]:
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.86


def start(title: str = "", hwnd: int = 0, cues: Optional[Dict[str, Any]] = None,
          felt: Optional[Dict[str, Any]] = None, where: str = "",
          who: str = "", sense: str = "watch") -> Dict[str, Any]:
    """Open a new session. A live one is closed first so events stay whole."""
    global _session
    with _lock:
        if _session and (_session.get("looks") or []):
            ev = _finish_unlocked()
            try:
                _append_event(ev)
            except OSError as e:
                log.warn("[WATCHMEM] could not keep prior session: " + str(e))
        now = time.time()
        cue = dict(cues or {})
        _session = {
            "id": str(uuid.uuid4()),
            "title": str(title or cue.get("title") or "the screen")[:160],
            "hwnd": int(hwnd or 0),
            "started": now,
            "ended": None,
            "looks": [],
            "where": str(where or cue.get("where") or title or "the screen")[:160],
            "who": str(who or cue.get("who") or ""),
            "sense": str(sense or cue.get("sense") or "watch"),
            "felt": felt or cue.get("felt") or {},
            "cues": cue,
            "qa": [],
            "last_said": "",
            "picture": "",
            "heard": [],
        }
        _save_live(_session)
        return dict(_session)


def note(line: str) -> bool:
    """Add one look to the open session. Near-copies are skipped."""
    global _session
    text = " ".join(str(line or "").split())[:MAX_LINE]
    if not text:
        return False
    with _lock:
        if _session is None:
            _session = _load_live()
        if _session is None:
            return False
        looks = _session.setdefault("looks", [])
        if looks and _too_like(str(looks[-1].get("text") or ""), text):
            return False
        if len(looks) >= MAX_LOOKS:
            # roll the oldest of the TAIL; the first looks stay
            del looks[LOOKS_KEEP_HEAD:LOOKS_KEEP_HEAD + 1]
        looks.append({"at": round(time.time(), 3), "text": text})
        if len(looks) == 1 or not str(_session.get("picture") or "").strip():
            _session["picture"] = text[:220]
        sid = str(_session.get("id") or "")
        title = str(_session.get("title") or "")
        _save_live(_session)
    try:
        import skills as _sk  # noqa: PLC0415
        _sk.observe_how(text, title=title, sitting_id=sid)
    except Exception:
        pass
    return True


def _finish_unlocked() -> Dict[str, Any]:
    global _session
    sess = _session or {}
    now = time.time()
    sess["ended"] = now
    started = float(sess.get("started") or now)
    sess["seconds"] = round(max(0.0, now - started), 1)
    sess["n_looks"] = len(sess.get("looks") or [])
    sess["n_heard"] = int(sess.get("n_heard") or len(sess.get("heard") or []))
    _session = None
    _save_live(None)
    return sess


def stop() -> Optional[Dict[str, Any]]:
    """Close the session and write one grouped event. None if nothing to keep."""
    global _session
    with _lock:
        if _session is None:
            _session = _load_live()
        if _session is None:
            return None
        looks = list(_session.get("looks") or [])
        title = str(_session.get("title") or "")
        if not looks and not title:
            _finish_unlocked()
            return None
        event = _finish_unlocked()
    try:
        _append_event(event)
    except OSError as e:
        log.warn("[WATCHMEM] event not written: " + str(e))
        return event
    log.info("[WATCHMEM] kept event " + str(event.get("id") or "")[:8]
             + " looks=" + str(event.get("n_looks") or 0))
    return event


def format_event(event: Dict[str, Any]) -> str:
    """One block. The looks stay together."""
    title = str(event.get("title") or "the screen")
    started = float(event.get("started") or 0)
    ended = float(event.get("ended") or started)
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(started))
    until = time.strftime("%H:%M", time.localtime(ended))
    secs = float(event.get("seconds") or max(0.0, ended - started))
    mins = int(round(secs / 60.0))
    looks = event.get("looks") or []
    where = str(event.get("where") or title)
    who = str(event.get("who") or "")
    sense = str(event.get("sense") or "watch")
    picture = str(event.get("picture") or "").strip()
    lines = [
        "WATCH EVENT " + when + "-" + until
        + " (" + str(mins) + " min)",
        "Window: " + title,
        "Cues: where=" + where + " sense=" + sense
        + ((" who=" + who) if who else ""),
        "Looks: " + str(len(looks)),
    ]
    if picture:
        lines.append("Picture: " + picture)
    qa = event.get("qa") or []
    heard = event.get("heard") or []
    n_heard = int(event.get("n_heard") or len(heard))
    if heard:
        lines.append("Heard: kept " + str(len(heard))
                     + " of " + str(n_heard))
        head = heard[:3] if len(heard) > 11 else []
        tail = heard[-8:] if len(heard) > 11 else list(heard)
        for h in head:
            bits = str(h.get("text") or "")
            lab = str(h.get("label") or "")
            lines.append("  " + bits + ((" [" + lab + "]") if lab else ""))
        gap = len(heard) - len(head) - len(tail)
        if gap > 0:
            lines.append("  ... " + str(gap) + " more ...")
        for h in tail:
            bits = str(h.get("text") or "")
            lab = str(h.get("label") or "")
            lines.append("  " + bits + ((" [" + lab + "]") if lab else ""))
    if qa:
        lines.append("Talk:")
        for turn in qa[-12:]:
            q = str(turn.get("q") or "").strip()
            a = str(turn.get("a") or "").strip()
            if q:
                lines.append("  She: " + q)
            if a:
                lines.append("  Jasper: " + a)
    for i, look in enumerate(looks, 1):
        lines.append(str(i) + ". " + str(look.get("text") or ""))
    return "\n".join(lines)


def events(limit: int = 8) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    try:
        with open(EVENTS_PATH, encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    rows.append(d)
    except OSError:
        pass
    live = _load_live()
    if live and (live.get("looks") or live.get("title")):
        rows.append(live)
    rows.sort(key=lambda r: float(r.get("started") or 0), reverse=True)
    return rows[: max(1, int(limit))]


def recent_looks(limit: int = 4) -> List[str]:
    """Last looks in the open sitting. Empty if she is not watching."""
    with _lock:
        sess = _session or _load_live()
        if not sess:
            return []
        looks = sess.get("looks") or []
        return [str(x.get("text") or "") for x in looks[-max(1, int(limit)):] if x]


def picture() -> str:
    with _lock:
        sess = _session or _load_live()
        if not sess:
            return ""
        return str(sess.get("picture") or "").strip()


def note_heard(text: str, sample: Optional[Dict[str, Any]] = None) -> None:
    line = clip_say(text, 220)
    if not line:
        return
    sample = sample or {}
    with _lock:
        if _session is None:
            return
        heard = _session.setdefault("heard", [])
        heard.append({
            "text": line,
            "voice": str(sample.get("voice") or ""),
            "label": str(sample.get("label") or ""),
            "hz": sample.get("hz"),
            "wps": sample.get("wps"),
            "at": time.time(),
        })
        _session["n_heard"] = int(_session.get("n_heard") or 0) + 1
        if len(heard) > HEARD_KEEP_HEAD + HEARD_KEEP_TAIL:
            del heard[HEARD_KEEP_HEAD:-HEARD_KEEP_TAIL]
        _save_live(_session)


def clip_say(text: str, limit: int = 220) -> str:
    """Word-safe clip. HARD LIMIT 220 characters."""
    s = " ".join(str(text or "").split())
    if not s:
        return ""
    for sep in ".!?":
        i = s.find(sep)
        if 12 <= i + 1 <= int(limit):
            return s[: i + 1].strip()
    if len(s) <= limit:
        return s
    cut = s[:limit]
    sp = cut.rfind(" ")
    floor = min(24, max(8, int(limit) // 2))
    if sp >= floor:
        cut = cut[:sp]
    return cut.rstrip(" ,;:-")


def recent_heard(limit: int = 4) -> List[str]:
    with _lock:
        sess = _session or _load_live()
        if not sess:
            return []
        out = []
        for h in (sess.get("heard") or [])[-max(1, int(limit)):]:
            t = str(h.get("text") or "").strip()
            lab = str(h.get("label") or "").strip()
            if t:
                out.append(t + ((" [" + lab + "]") if lab else ""))
        return out


def recent_qa(limit: int = 4) -> List[Dict[str, str]]:
    with _lock:
        sess = _session or _load_live()
        if not sess:
            return []
        return list(sess.get("qa") or [])[-max(1, int(limit)):]


def note_question(q: str) -> None:
    line = clip_say(q, 220)
    if not line:
        return
    with _lock:
        if _session is None:
            return
        qa = _session.setdefault("qa", [])
        qa.append({"q": line, "a": ""})
        _session["last_said"] = line
        _save_live(_session)


def note_answer(a: str) -> bool:
    """Jasper's line while Watch is on. Folds into the sitting."""
    global _session
    line = clip_say(a, 220)
    if not line:
        return False
    with _lock:
        if _session is None:
            _session = _load_live()
        if _session is None:
            return False
        qa = _session.setdefault("qa", [])
        if qa and not str(qa[-1].get("a") or "").strip():
            qa[-1]["a"] = line
        else:
            qa.append({"q": "", "a": line})
        pic = str(_session.get("picture") or "").strip()
        extra = "Jasper said: " + line
        if extra.lower() not in pic.lower():
            joined = (pic + " " + extra).strip() if pic else extra
            _session["picture"] = clip_say(joined, 220)
        _save_live(_session)
        return True


def last_said() -> str:
    with _lock:
        sess = _session or _load_live()
        if not sess:
            return ""
        return str(sess.get("last_said") or "").strip()


def last_heard_at() -> float:
    with _lock:
        sess = _session or _load_live()
        if not sess:
            return 0.0
        heard = sess.get("heard") or []
        if not heard:
            return 0.0
        return float(heard[-1].get("at") or 0.0)


def is_worth_speaking(text: str) -> bool:
    """True when a soundtrack line has enough content to say aloud."""
    if is_weak_heard(text):
        return False
    words = [
        w.strip(".,!?;:'\"").lower()
        for w in str(text or "").split()
        if w.strip(".,!?;:'\"")
    ]
    content = [w for w in words if len(w) > 4 and w not in _FILLER]
    return len(content) >= 2


def live_now() -> str:
    """Short block for a live sitting. Soundtrack first. Jasper's line next."""
    with _lock:
        sess = _session or _load_live()
        if not sess:
            return ""
        title = str(sess.get("title") or "the screen")
        heard = [
            str(h.get("text") or "").strip()
            for h in (sess.get("heard") or [])[-6:]
        ]
        heard = [h for h in heard if h]
        pic = str(sess.get("picture") or "").strip()
        jasper = ""
        qa = sess.get("qa") or []
        if qa:
            jasper = str(qa[-1].get("a") or "").strip()
    bits = ["LIVE WATCH: " + title]
    if heard:
        bits.append("SOUNDTRACK (what they just said):")
        bits.extend("- " + h for h in heard)
    if pic:
        bits.append("Picture: " + pic[:160])
    if jasper:
        bits.append("Jasper just said: " + jasper)
    bits.append(
        "Answer Jasper from SOUNDTRACK. One short sentence. "
        "Do not talk about architecture unless he asked."
    )
    return "\n".join(bits)


def is_weak_heard(text: str) -> bool:
    """True when tiny.en output is not worth speaking."""
    words = [
        w.strip(".,!?;:'\"").lower()
        for w in str(text or "").split()
        if w.strip(".,!?;:'\"")
    ]
    if len(words) < 4:
        return True
    uniq = len(set(words))
    if uniq / float(len(words)) < 0.45:
        return True
    filler_n = sum(1 for w in words if w in _FILLER)
    if filler_n / float(len(words)) >= 0.6:
        return True
    return False


def is_own_line(text: str) -> bool:
    """True when headphone STT is her Watch line, not the film."""
    t = " ".join(str(text or "").lower().split())
    if len(t) < 8:
        return False
    with _lock:
        sess = _session or _load_live()
        if not sess:
            return False
        last = str(sess.get("last_said") or "")
    c = " ".join(last.lower().split())
    if not c:
        return False
    if _too_like(t, c):
        return True
    if SequenceMatcher(None, t, c).ratio() >= 0.55:
        return True
    if len(t) >= 12 and t[:12] in c:
        return True
    if len(c) >= 12 and c[:12] in t:
        return True
    return False


def note_said(line: str) -> None:
    s = clip_say(line, 220)
    if not s:
        return
    with _lock:
        if _session is None:
            return
        _session["last_said"] = s
        _save_live(_session)


def script() -> str:
    """Sitting block for speech/prompt. One story."""
    with _lock:
        sess = _session or _load_live()
        if not sess:
            return ""
        return format_event(sess)


def parse_watch_out(text: str) -> Dict[str, str]:
    """Split VL into SAY + PICTURE. SAME means no new beat."""
    raw = str(text or "").strip()
    if raw.upper().startswith("SAME"):
        return {"say": "", "picture": "", "same": True}
    say = ""
    pic = ""
    up = raw
    if "SAY:" in up.upper():
        idx = up.upper().find("SAY:")
        rest = raw[idx + 4:]
        if "PICTURE:" in rest.upper():
            pidx = rest.upper().find("PICTURE:")
            say = rest[:pidx].strip()
            pic = rest[pidx + 8:].strip()
        else:
            say = rest.strip()
    elif "PICTURE:" in up.upper():
        pidx = up.upper().find("PICTURE:")
        say = raw[:pidx].strip()
        pic = raw[pidx + 8:].strip()
    else:
        say = raw
    say = clip_say(say.replace("SAY:", "").strip(), 220)
    pic = clip_say(pic.replace("PICTURE:", "").strip(), 220)
    return {"say": say, "picture": pic, "same": False}


def set_picture(text: str) -> None:
    line = " ".join(str(text or "").split())[:220]
    if not line:
        return
    with _lock:
        if _session is None:
            return
        _session["picture"] = line
        _save_live(_session)


def search(about: str = "", limit: int = 3) -> List[Dict[str, Any]]:
    needle = " ".join(str(about or "").lower().split())
    out = []
    for ev in events(limit=20):
        blob = (str(ev.get("title") or "") + " "
                + " ".join(str(x.get("text") or "") for x in (ev.get("looks") or [])))
        if needle and needle not in blob.lower() and not _words_hit(needle, blob):
            continue
        out.append(ev)
        if len(out) >= limit:
            break
    if not needle:
        return events(limit=limit)
    return out


def _words_hit(needle: str, blob: str) -> bool:
    words = [w for w in needle.split() if len(w) > 3]
    if not words:
        return False
    low = blob.lower()
    return sum(1 for w in words if w in low) >= max(1, len(words) // 2)


def remember_in_vessel(event: Dict[str, Any], vessel: Any = None) -> str:
    """One Chroma row for the whole session. Returns the text stored."""
    text = format_event(event)
    if vessel is None:
        return text
    try:
        vessel.add_memory(
            text,
            source="Watch",
            status="WATCH",
            kind="watch_event",
            title=str(event.get("title") or "")[:160],
            n_looks=int(event.get("n_looks") or 0),
            started=float(event.get("started") or 0),
        )
    except Exception as e:  # noqa: BLE001
        log.warn("[WATCHMEM] vessel skip: " + str(e))
    return text
