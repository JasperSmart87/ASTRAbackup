"""Procedural skills: try, error, reward, fade, do not forget.

Doya: cerebellum = error, basal ganglia = what worked, cortex = cue bind.
Fitts: cognitive → associative → autonomous.
Unused skills get cold. Asked or cued, they still run.
"""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional

from log import get_logger

log = get_logger("SKILL")

_ROOT = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(_ROOT, "skills.json")
_LOCK = threading.RLock()

FADE = 0.04
FLOOR = 0.05
ASSOCIATIVE_OK = 3
AUTONOMOUS_OK = 8
EXPLORE = 0.15
SEED = (
    ("watch_window", "watch a window and keep looks as one sitting"),
    ("stop_watch", "close a watch sitting so it is written"),
    ("speak_short", "speak two short sentences under 220 characters"),
    ("recall_when_asked", "when asked, surface a sitting that exists"),
)


def _blank(name: str, note: str) -> Dict[str, Any]:
    return {
        "id": name,
        "name": name,
        "note": note,
        "cue": {},
        "n_try": 0,
        "n_ok": 0,
        "last_error": "",
        "latency_ema": 0.0,
        "stage": "cognitive",
        "salience": 1.0,
        "residency": "ACTIVE",
        "a": 0.0,
        "updated": 0.0,
        "contents": [],
        "kind": "method",
    }


def _load() -> Dict[str, Any]:
    try:
        with open(PATH, encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict) and isinstance(d.get("skills"), dict):
            return d
        raise ValueError('existing skill book has an invalid shape')
    except FileNotFoundError:
        return {"skills": {}}
    except (OSError, ValueError) as error:
        log.warning('[SKILL] existing book unavailable; retained: ' + str(error))
        raise


def _save(d: Dict[str, Any], *, strict: bool = False) -> None:
    fd, tmp = tempfile.mkstemp(dir=_ROOT, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2)
            fh.flush()
        os.replace(tmp, PATH)
    except OSError as e:
        log.debug("[SKILL] save skipped: " + str(e))
        try:
            os.remove(tmp)
        except OSError:
            pass
        if strict:
            raise


def _ensure() -> Dict[str, Any]:
    d = _load()
    skills = d.setdefault("skills", {})
    d.setdefault("domains", {})
    for name, note in SEED:
        if name not in skills:
            skills[name] = _blank(name, note)
    return d


def get(name: str) -> Dict[str, Any]:
    with _LOCK:
        d = _ensure()
        rec = (d.get("skills") or {}).get(name)
        return dict(rec) if isinstance(rec, dict) else _blank(name, name)


def try_skill(name: str, cue: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Begin an attempt. Binds the current cue (cortex)."""
    with _LOCK:
        d = _ensure()
        rec = d["skills"].setdefault(name, _blank(name, name))
        rec["n_try"] = int(rec.get("n_try") or 0) + 1
        rec["updated"] = time.time()
        rec["salience"] = min(3.0, float(rec.get("salience") or 1.0) + 0.15)
        rec["residency"] = "ACTIVE"
        rec["_open"] = time.time()
        if cue:
            rec["cue"] = {
                "where": str(cue.get("where") or cue.get("title") or "")[:160],
                "sense": str(cue.get("sense") or ""),
                "title": str(cue.get("title") or "")[:160],
                "tokens": list(cue.get("tokens") or [])[:24],
            }
        d["skills"][name] = rec
        _save(d)
        return dict(rec)


def _stage_of(rec: Dict[str, Any]) -> str:
    ok = int(rec.get("n_ok") or 0)
    tries = max(1, int(rec.get("n_try") or 1))
    rate = ok / float(tries)
    transfer = len(set(rec.get("contents") or []))
    if ok >= AUTONOMOUS_OK and rate >= 0.7 and transfer >= 2:
        return "autonomous"
    if (ok >= ASSOCIATIVE_OK and rate >= 0.5) or (ok >= 2 and transfer >= 2):
        return "associative"
    return "cognitive"


def _score_record(rec: Dict[str, Any], ok: bool, error: str, latency_s: float,
                  *, independent_attempt: bool = False) -> str:
    """Update one in-memory record; caller owns the persistence transaction."""
    opened = 0.0 if independent_attempt else float(rec.pop("_open", 0) or 0)
    if opened <= 0:
        rec["n_try"] = int(rec.get("n_try") or 0) + 1
    if latency_s <= 0 and opened > 0:
        latency_s = max(0.0, time.time() - opened)
    if ok:
        rec["n_ok"] = int(rec.get("n_ok") or 0) + 1
        rec["last_error"] = ""
        rec["salience"] = min(3.0, float(rec.get("salience") or 1.0) + 0.25)
    else:
        rec["last_error"] = str(error or "miss")[:160]
        rec["salience"] = max(FLOOR, float(rec.get("salience") or 1.0) - 0.05)
    ema = float(rec.get("latency_ema") or 0.0)
    rec["latency_ema"] = (0.7 * ema + 0.3 * latency_s) if ema else latency_s
    old = str(rec.get("stage") or "cognitive")
    rec["stage"] = _stage_of(rec)
    rec["updated"] = time.time()
    rec["residency"] = "ACTIVE"
    return old


def score(name: str, ok: bool, error: str = "", latency_s: float = 0.0,
          vessel: Any = None, *, independent_attempt: bool = False) -> Dict[str, Any]:
    """Error (miss) or reward (hit). Fade-not-forget stays in the record."""
    with _LOCK:
        d = _ensure()
        rec = d["skills"].setdefault(name, _blank(name, name))
        old = _score_record(rec, ok, error, latency_s, independent_attempt=independent_attempt)
        d["skills"][name] = rec
        _save(d)
    tag = "ok" if ok else "error: " + str(error or "miss")
    log.info("[SKILL] " + name + " " + tag
             + " n=" + str(rec.get("n_ok")) + "/" + str(rec.get("n_try"))
             + " stage=" + str(rec.get("stage")))
    if rec.get("stage") != old and rec.get("stage") in ("associative", "autonomous"):
        _promote(rec, vessel)
    return dict(rec)


def _promote(rec: Dict[str, Any], vessel: Any) -> None:
    if vessel is None:
        return
    line = ("I can " + str(rec.get("note") or rec.get("name"))
            + " (stage " + str(rec.get("stage")) + ", "
            + str(rec.get("n_ok")) + " ok).")
    try:
        vessel.add_memory(line, source="Skill", status="SKILL",
                          kind=str(rec.get("name") or ""))
        log.info("[SKILL] promoted " + str(rec.get("name")))
    except Exception as e:  # noqa: BLE001
        log.debug("[SKILL] promote skipped: " + str(e))


def fade(amount: float = FADE) -> None:
    """Disuse. Cold, not gone."""
    with _LOCK:
        d = _ensure()
        for rec in (d.get("skills") or {}).values():
            if not isinstance(rec, dict):
                continue
            sal = max(FLOOR, float(rec.get("salience") or 1.0) - amount)
            rec["salience"] = sal
            if sal <= FLOOR + 0.001:
                res = str(rec.get("residency") or "ACTIVE")
                rec["residency"] = ("COLD" if res == "WARM" else
                                    "WARM" if res == "ACTIVE" else "COLD")
            rec["a"] = float(rec.get("a") or 0.0) * 0.85
        _save(d)


def remind(text: str) -> List[Dict[str, Any]]:
    """Asked or cued. Ignores how cold the skill is."""
    needle = set(str(text or "").lower().replace("-", " ").split())
    needle = {w for w in needle if len(w) > 2}
    with _LOCK:
        d = _ensure()
        hits = []
        for rec in (d.get("skills") or {}).values():
            if not isinstance(rec, dict):
                continue
            blob = " ".join([
                str(rec.get("name") or ""),
                str(rec.get("note") or ""),
                str((rec.get("cue") or {}).get("title") or ""),
                str((rec.get("cue") or {}).get("where") or ""),
            ]).lower()
            words = set(blob.replace("-", " ").split())
            if needle and len(needle & words) >= 1:
                rec["salience"] = min(3.0, float(rec.get("salience") or 1.0) + 0.2)
                rec["residency"] = "ACTIVE"
                hits.append(dict(rec))
        if hits:
            _save(d)
        hits.sort(key=lambda r: float(r.get("salience") or 0), reverse=True)
        return hits[:4]


def drive(cue: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Ambient: raise `a` when current cues match a skill. May fire thought."""
    cue = cue or {}
    tokens = set(str(t).lower() for t in (cue.get("tokens") or []) if t)
    title = str(cue.get("title") or cue.get("where") or "").lower()
    fired = []
    with _LOCK:
        d = _ensure()
        for rec in (d.get("skills") or {}).values():
            if not isinstance(rec, dict):
                continue
            ct = set(str(t).lower() for t in ((rec.get("cue") or {}).get("tokens") or []))
            stitle = str((rec.get("cue") or {}).get("title") or rec.get("name") or "").lower()
            ov = 0.0
            if tokens and ct:
                ov = len(tokens & ct) / float(len(tokens | ct))
            if title and stitle and (stitle in title or title in stitle):
                ov = min(1.0, ov + 0.4)
            a = 0.82 * float(rec.get("a") or 0.0) + 0.55 * ov
            rec["a"] = max(0.0, min(1.0, a))
            if rec["a"] >= 0.72 and str(rec.get("stage")) != "cognitive":
                fired.append(dict(rec))
        _save(d)
    return fired[:2]


def replay(vessel: Any = None) -> str:
    """Sleep: if a skill succeeded this life, keep one SKILL line."""
    with _LOCK:
        d = _ensure()
        best = None
        for rec in (d.get("skills") or {}).values():
            if not isinstance(rec, dict):
                continue
            if int(rec.get("n_ok") or 0) >= ASSOCIATIVE_OK:
                if best is None or int(rec["n_ok"]) > int(best.get("n_ok") or 0):
                    best = rec
    if best is None:
        return "replay: no practised skill yet"
    _promote(best, vessel)
    return "replay: " + str(best.get("name"))


_HOW = (
    (("chat", "comment", "answers", "reply", "talks to"), "wait_then_speak", ""),
    (("camera", "viewer", "looking at you", "looks at the camera"), "attend_viewer", ""),
    (("pause", "waits", "then speaks", "then talks"), "wait_then_speak", ""),
    (("remember", "look up", "checks"), "check_before_speak", ""),
)

_DOMAIN = (
    (("piano", "keyboard", "keys", "sonata"), "piano", "keys"),
    (("chess", "pawn", "checkmate"), "chess", "board"),
    (("cook", "recipe", "kitchen", "pan"), "cooking", "kitchen"),
    (("minecraft", "gameplay", "lets play", "playthrough"), "game", ""),
    (("youtube", "stream", "vtuber", "neuro"), "stream", ""),
)


def observe_method(name: str, content_id: str, ok: bool, error: str = "") -> Dict[str, Any]:
    """Same method, maybe new content. Transfer is unique content_ids."""
    cid = str(content_id or "").strip()[:80]
    rec = try_skill(name)
    with _LOCK:
        d = _ensure()
        rec = d["skills"].setdefault(name, _blank(name, name))
        contents = list(rec.get("contents") or [])
        if cid and cid not in contents:
            contents.append(cid)
            rec["contents"] = contents[-24:]
        d["skills"][name] = rec
        _save(d)
    return score(name, ok=ok, error=error)


def observe_familiarity(name: str, content_id: str) -> Dict[str, Any]:
    """Keep a method seen in others without claiming my own successful use.

    Executed attempts still use observe_method/try_skill/score. Familiarity
    does not change their counters, transfer contents, stage or open attempt.
    """
    cid = str(content_id or "").strip()[:80]
    with _LOCK:
        d = _ensure()
        rec = d["skills"].setdefault(name, _blank(name, name))
        _familiarity_record(rec, cid)
        _save(d)
        return dict(rec)


def _familiarity_record(rec: Dict[str, Any], cid: str) -> None:
    rec["n_observed"] = int(rec.get("n_observed") or 0) + 1
    contents = list(rec.get("observed_contents") or [])
    if cid and cid not in contents:
        contents.append(cid)
    rec["observed_contents"] = contents[-24:]
    rec["last_observed"] = time.time()
    rec["salience"] = min(3.0, float(rec.get("salience") or 1.0) + 0.1)
    rec["residency"] = "ACTIVE"


def observe_completed_speech(text: str, receipt: Dict[str, Any], *,
                             attempted: bool = False, vessel: Any = None) -> Dict[str, Any]:
    """Record actual completed playback, with caller-admitted attempt ownership.

    Ordinary short playback adds familiarity. Only an explicit per-delivery
    speak_short attempt receives success/failure credit; it never consumes the
    shared try_skill open attempt. Cancelled, stale or absent receipts do nothing.
    The caller supplies a fresh unique delivery id and actual playback duration.
    """
    if not isinstance(receipt, dict):
        return {'accepted': False, 'reason': 'missing playback receipt'}
    delivery_id = receipt.get('delivery_id')
    seconds = receipt.get('seconds')
    valid = (isinstance(delivery_id, str) and 0 < len(delivery_id) <= 160
             and receipt.get('delivery_status') == 'finished'
             and receipt.get('finished') is True
             and isinstance(seconds, (int, float)) and not isinstance(seconds, bool)
             and math.isfinite(seconds) and seconds > 0
             and isinstance(text, str)
             and receipt.get('text') == text)
    if not valid:
        return {'accepted': False, 'reason': 'unverified completed playback'}
    spoken = text.strip()
    sentences = len([part for part in re.split(r'[.!?]+(?:\s|$)', spoken) if part.strip()])
    short = bool(spoken) and len(spoken) <= 220 and sentences <= 2
    with _LOCK:
        try:
            d = _ensure()
        except (OSError, ValueError):
            return {'accepted': False, 'reason': 'existing skill book is unavailable; retained'}
        rec = d['skills'].setdefault('speak_short', _blank('speak_short', 'speak short'))
        seen = list(rec.get('speech_receipt_ids') or [])
        if delivery_id in seen:
            return {'accepted': False, 'reason': 'playback receipt already recorded', 'duplicate': True}
        rec['speech_receipt_ids'] = (seen + [delivery_id])[-128:]
        old_stage = rec.get('stage')
        if attempted is True:
            _score_record(rec, short, '' if short else 'completed speech exceeds short criterion',
                          float(seconds), independent_attempt=True)
        elif short:
            _familiarity_record(rec, delivery_id[:80])
        try:
            # Receipt dedup and credit are a single commit, or neither exists.
            _save(d, strict=True)
        except OSError:
            return {'accepted': False, 'reason': 'playback skill record could not be persisted'}
    if attempted is True and rec.get('stage') != old_stage and rec.get('stage') in ('associative', 'autonomous'):
        _promote(rec, vessel)
    return {'accepted': True, 'delivery_id': delivery_id, 'executed_attempt': attempted is True,
            'short': short, 'stage': rec.get('stage')}


def _slug(text: str) -> str:
    words = [w for w in "".join(ch.lower() if ch.isalnum() else " " for ch in text).split()
             if len(w) > 2][:3]
    return "_".join(words) or "watched"


def birth_domain(name: str, how: str = "", missing: str = "",
                 title: str = "") -> Dict[str, Any]:
    """Anything on screen can start a domain. Motor ok only if missing is empty."""
    name = _slug(name)[:40]
    with _LOCK:
        d = _ensure()
        doms = d.setdefault("domains", {})
        rec = doms.get(name) or {
            "name": name,
            "how": [],
            "missing": str(missing or ""),
            "titles": [],
            "n_seen": 0,
            "salience": 1.0,
            "residency": "ACTIVE",
        }
        rec["n_seen"] = int(rec.get("n_seen") or 0) + 1
        rec["salience"] = min(3.0, float(rec.get("salience") or 1.0) + 0.1)
        if how:
            hs = list(rec.get("how") or [])
            if how not in hs:
                hs.append(how[:80])
            rec["how"] = hs[-12:]
        if missing and not rec.get("missing"):
            rec["missing"] = missing
        if title:
            ts = list(rec.get("titles") or [])
            t = title[:80]
            if t not in ts:
                ts.append(t)
            rec["titles"] = ts[-8:]
        doms[name] = rec
        d["domains"] = doms
        _save(d)
    log.info("[SKILL] domain=" + name
             + ((" how=" + how) if how else "")
             + ((" missing=" + missing) if rec.get("missing") else ""))
    return dict(rec)


def _word_in(blob: str, needle: str) -> bool:
    """watch_music_pkg: needle as a whole word or phrase (plural / -ed / -ing allowed): 'pan' is not 'panel'."""
    return re.search(r"(?<![a-z0-9])" + re.escape(needle) + r"(?:s|es|ed|ing)?(?![a-z0-9])", blob) is not None


def _observe_how_words(look: str, title: str = "", sitting_id: str = "") -> Dict[str, Any]:
    """ASTRA_SKILL_WORD_MATCH: observe_how with whole-word matching; the title is not used to pick a domain
    (a title saying 'cooking up' is not cooking). The how-methods still read look and title."""
    look_l = str(look or "").lower()
    blob = (look_l + " " + str(title or "")).lower()
    how_name = ""
    for needles, method, _m in _HOW:
        if any(_word_in(blob, n) for n in needles):
            how_name = method
            observe_familiarity(method, sitting_id or title or method)
            break
    domain = ""
    missing = ""
    for needles, dname, miss in _DOMAIN:
        if any(_word_in(look_l, n) for n in needles):
            domain = dname
            missing = miss
            break
    if not domain:
        domain = _slug(title or look or "watched")
    rec = birth_domain(domain, how=how_name, missing=missing, title=title)
    return {"how": how_name, "domain": rec.get("name"), "missing": rec.get("missing")}


_LOOK_SEEN: Dict[str, set] = {}   # watch_music2_pkg: look_id -> what that look already noted


def _observe_how_no_title(look: str, title: str = "", sitting_id: str = "", look_id: str = "") -> Dict[str, Any]:
    """ASTRA_SKILL_NO_TITLE: how and domain come from what was seen, never from the window title.

    Hashtags are removed from the look, and a needle that also appears in the window title cannot pick
    a how or a domain (the vision model reads the title off the page: "cooking up", "YouTube"). No match:
    no domain at all -- no domain is made from a slug of the title or the look. One look (look_id, the
    frames of one sequence) notes each how and each domain at most once."""
    look_l = re.sub(r"#\w+", " ", str(look or "").lower())
    title_l = str(title or "").lower()
    seen = _LOOK_SEEN.setdefault(look_id, set()) if look_id else set()
    if look_id and len(_LOOK_SEEN) > 64:
        for old in list(_LOOK_SEEN)[:-64]:
            _LOOK_SEEN.pop(old, None)

    def _hit(n):
        return _word_in(look_l, n) and not _word_in(title_l, n)

    how_name = ""
    for needles, method, _m in _HOW:
        if any(_hit(n) for n in needles):
            how_name = method
            if ("how", method) not in seen:
                seen.add(("how", method))
                observe_familiarity(method, sitting_id or method)
            break
    domain = ""
    missing = ""
    for needles, dname, miss in _DOMAIN:
        if any(_hit(n) for n in needles):
            domain = dname
            missing = miss
            break
    if not domain or ("domain", domain) in seen:
        return {"how": how_name, "domain": domain, "missing": missing, "noted": False}
    seen.add(("domain", domain))
    rec = birth_domain(domain, how=how_name, missing=missing, title=title)
    return {"how": how_name, "domain": rec.get("name"), "missing": rec.get("missing"), "noted": True}


def observe_how(look: str, title: str = "", sitting_id: str = "", look_id: str = "") -> Dict[str, Any]:
    """From a look: method familiarity and/or a new domain. Any sitting."""
    if os.environ.get("ASTRA_SKILL_NO_TITLE", "0") == "1":   # watch_music2_pkg
        return _observe_how_no_title(look, title, sitting_id, look_id)
    if os.environ.get("ASTRA_SKILL_WORD_MATCH", "0") == "1":   # watch_music_pkg
        return _observe_how_words(look, title, sitting_id)
    blob = (str(look or "") + " " + str(title or "")).lower()
    how_name = ""
    for needles, method, _m in _HOW:
        if any(n in blob for n in needles):
            how_name = method
            observe_familiarity(method, sitting_id or title or method)
            break
    domain = ""
    missing = ""
    for needles, dname, miss in _DOMAIN:
        if any(n in blob for n in needles):
            domain = dname
            missing = miss
            break
    if not domain:
        domain = _slug(title or look or "watched")
    rec = birth_domain(domain, how=how_name, missing=missing, title=title)
    return {"how": how_name, "domain": rec.get("name"), "missing": rec.get("missing")}
