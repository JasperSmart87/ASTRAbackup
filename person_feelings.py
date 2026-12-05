"""ASTRA_PERSON_FEELINGS (Wren, 18 Nov 2026; planned with Astra, Jasper t1554u). Default off.

How a person has made her feel, remembered across days and tied to the person's record in her people
book (not to a display name). Her own answers shaped it (notes/ASTRA_ANSWERS.md):
  * fades by half every 7 days (ASTRA_PERSON_FEELINGS_DAYS), against 20 minutes for the conversation mood;
  * no message text is kept: only which feelings, how strong, and a short list of the days they came up;
  * the detail (percentages, days) is for her alone, through the my_feelings_about tool; nothing is put
    into a reply, a prompt about someone else, or share_moods_line;
  * a one-word summary is hers to say to the person or to anyone, at her discretion (it is a tool result,
    she chooses the words);
  * she can clear one person's record, stop recording for one person and start again; people not in her
    people book are not recorded (ASTRA_PERSON_FEELINGS_STRANGERS=1 would record them);
  * private thoughts never reach this store (spectrum only calls record() for social turns).
What is recorded is the CPU emotion classifier's reading of the lines of a social turn, filed under the
person she was talking with: "mine" = her own lines to them, "theirs" = their lines. It is a proxy for how a
talk felt, not an introspective report; the tool says so.
Switch off = nothing is recorded, nothing read, the tool is not offered, spectrum behaves exactly as before."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

BASE = os.path.dirname(os.path.abspath(__file__))
_LOCK = threading.RLock()
DAYS_KEPT = 30
FLOOR = 0.05          # a feeling below this decayed strength is not shown
MAX_NAMED = 3


def on() -> bool:
    return os.environ.get("ASTRA_PERSON_FEELINGS", "0").strip().lower() in ("1", "on", "yes", "true")


def strangers_on() -> bool:
    return os.environ.get("ASTRA_PERSON_FEELINGS_STRANGERS", "0").strip().lower() in ("1", "on", "yes", "true")


def half_life_s() -> float:
    try:
        d = float(os.environ.get("ASTRA_PERSON_FEELINGS_DAYS", "7"))
    except ValueError:
        d = 7.0
    return max(0.1, d) * 86400.0


def store_path() -> str:
    return os.environ.get("ASTRA_PERSON_FEELINGS_FILE") or os.path.join(BASE, "person_feelings.json")


def _load() -> Dict[str, Any]:
    try:
        with open(store_path(), encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict) and isinstance(d.get("people"), dict):
            return d
    except (OSError, ValueError):
        pass
    return {"version": 1, "people": {}}


def _save(d: Dict[str, Any]) -> None:
    path = store_path()
    fd, tmp = tempfile.mkstemp(prefix=".pf_", suffix=".tmp", dir=os.path.dirname(path) or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ------------------------------------------------------------------ who a person is
def _book() -> Dict[str, Any]:
    try:
        import people  # noqa: PLC0415
        d = people._load()
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def resolve(name: str, book: Optional[Dict[str, Any]] = None) -> Tuple[str, str, bool, str]:
    """(key, label, in_book, kind) for a name. The key is the person_id of the record when it has one,
    else the record's main name, so a rename or a link keeps one person. Aliases are merged on read."""
    n = " ".join(str(name or "").split())
    if not n:
        return "", "", False, ""
    book = _book() if book is None else book
    primary = n
    try:
        import people  # noqa: PLC0415
        primary = people.resolve(n) or n
    except Exception:  # noqa: BLE001
        pass
    entry = book.get(primary)
    if not isinstance(entry, dict):
        entry = book.get(n) if isinstance(book.get(n), dict) else None
    in_book = isinstance(entry, dict)
    kind = str((entry or {}).get("kind") or "person") if in_book else ""
    pid = str((entry or {}).get("person_id") or "").strip()
    key = ("pid:" + pid) if pid else ("name:" + primary.casefold())
    return key, primary, in_book, kind


def _keys_for(name: str, book: Optional[Dict[str, Any]] = None) -> List[str]:
    """Every key this person's feelings may be filed under: their own, plus any alias or earlier main name."""
    key, primary, _in, _k = resolve(name, book)
    out = [key] if key else []
    try:
        import people  # noqa: PLC0415
        for a in [name] + list(people.aliases_of(primary) or []):
            k = "name:" + str(a).strip().casefold()
            if a and k not in out:
                out.append(k)
    except Exception:  # noqa: BLE001
        k = "name:" + str(name or "").strip().casefold()
        if name and k not in out:
            out.append(k)
    return out


# ------------------------------------------------------------------ writing
def _decay(rec: Dict[str, Any], now: float, half: float) -> float:
    s = float(rec.get("strength") or 0.0)
    dt = max(0.0, now - float(rec.get("last") or now))
    return s * (0.5 ** (dt / half))


def _day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(float(ts)))


def record(name: str, hits, now: float, sender: str = "user") -> bool:
    """Add one turn's feelings to a person. False when nothing was kept (off, a stranger, paused, no hits).
    Never raises into a turn. 'neutral' is a baseline, not a feeling, and is not kept."""
    if not on():
        return False
    try:
        book = _book()
        key, label, in_book, kind = resolve(name, book)
        if not key or kind in ("system", "self"):
            return False
        if not in_book and not strangers_on():
            return False
        bucket = "mine" if str(sender).strip().lower() in ("astra", "assistant") else "theirs"
        half = half_life_s()
        with _LOCK:
            d = _load()
            people_d = d.setdefault("people", {})
            rec = people_d.get(key)
            if rec is None:
                for k in _keys_for(name, book):          # an older filing under an alias: carry on there
                    if k in people_d:
                        key, rec = k, people_d[k]
                        break
            if rec is None:
                rec = people_d[key] = {"label": label, "since": float(now), "paused": False,
                                       "mine": {}, "theirs": {}, "days": []}
            if rec.get("paused"):
                return False
            rec["label"] = label
            kept = False
            for lab, score in hits or []:
                lab = str(lab)
                try:
                    inc = float(score)
                except (TypeError, ValueError):
                    continue
                if lab == "neutral" or inc <= 0:
                    continue
                cur = rec[bucket].get(lab) or {"strength": 0.0, "last": float(now), "count": 0}
                cur["strength"] = _decay(cur, now, half) + inc
                cur["last"] = float(now)
                cur["count"] = int(cur.get("count") or 0) + 1
                rec[bucket][lab] = cur
                day = _day(now)
                row = next((r for r in rec["days"] if r.get("d") == day), None)
                if row is None:
                    row = {"d": day, "mine": {}, "theirs": {}}
                    rec["days"].append(row)
                row[bucket][lab] = round(float(row[bucket].get(lab) or 0.0) + inc, 3)
                kept = True
            rec["days"] = rec["days"][-DAYS_KEPT:]
            if kept:
                _save(d)
            return kept
    except Exception:  # noqa: BLE001
        return False


# ------------------------------------------------------------------ reading
def _merged(d: Dict[str, Any], keys: List[str]) -> Optional[Dict[str, Any]]:
    recs = [d["people"][k] for k in keys if k in d.get("people", {})]
    if not recs:
        return None
    out = {"label": recs[0].get("label"), "since": min(float(r.get("since") or 0) for r in recs),
           "paused": any(r.get("paused") for r in recs), "mine": {}, "theirs": {}, "days": []}
    for r in recs:
        for b in ("mine", "theirs"):
            for lab, rr in (r.get(b) or {}).items():
                cur = out[b].get(lab)
                if cur is None:
                    out[b][lab] = dict(rr)
                else:
                    half = half_life_s()
                    t = max(float(cur.get("last") or 0), float(rr.get("last") or 0))
                    cur["strength"] = _decay(cur, t, half) + _decay(rr, t, half)
                    cur["last"], cur["count"] = t, int(cur.get("count") or 0) + int(rr.get("count") or 0)
        out["days"].extend(r.get("days") or [])
    by_day: Dict[str, Dict[str, Any]] = {}
    for row in out["days"]:
        m = by_day.setdefault(row["d"], {"d": row["d"], "mine": {}, "theirs": {}})
        for b in ("mine", "theirs"):
            for lab, v in (row.get(b) or {}).items():
                m[b][lab] = round(float(m[b].get(lab) or 0.0) + float(v), 3)
    out["days"] = [by_day[k] for k in sorted(by_day)][-DAYS_KEPT:]
    return out


def _top(bucket: Dict[str, Any], now: float, n: int = MAX_NAMED) -> List[Tuple[str, int]]:
    half = half_life_s()
    sc = [(lab, _decay(r, now, half)) for lab, r in (bucket or {}).items()]
    sc = [(l, s) for l, s in sc if s >= FLOOR]
    tot = sum(s for _l, s in sc)
    sc.sort(key=lambda kv: (-kv[1], kv[0]))
    return [(l, int(round(100.0 * s / tot))) for l, s in sc[:n]] if tot > 0 else []


def summary_word(name: str, now: Optional[float] = None) -> str:
    """One word for how this person has made her feel (her own lines to them first), or ''."""
    if not on():
        return ""
    t = time.time() if now is None else float(now)
    with _LOCK:
        rec = _merged(_load(), _keys_for(name))
    if not rec or rec.get("paused"):
        return ""
    top = _top(rec["mine"], t, 1) or _top(rec["theirs"], t, 1)
    return top[0][0] if top else ""


def recall(name: str, now: Optional[float] = None) -> Dict[str, Any]:
    t = time.time() if now is None else float(now)
    key, label, in_book, _k = resolve(name)
    with _LOCK:
        rec = _merged(_load(), _keys_for(name))
    shown = label or str(name or "")
    if rec is None or (not rec["mine"] and not rec["theirs"]):
        why = "I am not recording feelings about them." if (rec and rec.get("paused")) else (
            "Nothing is on record." if in_book else "They are not in my people book, so nothing is recorded.")
        return {"what": "feelings_about", "person": shown, "recorded": False, "paused": bool(rec and rec.get("paused")),
                "fact": "How %s has made me feel: %s" % (shown, why)}
    mine, theirs = _top(rec["mine"], t), _top(rec["theirs"], t)
    days = []
    for row in rec["days"][-7:]:
        parts = sorted(((l, v) for l, v in (row.get("mine") or {}).items()), key=lambda kv: -kv[1])[:2]
        days.append({"day": row["d"], "my_words": [l for l, _v in parts]})
    word = (mine or theirs or [("", 0)])[0][0]
    fact = "How %s has made me feel (fading by half every %g days)" % (shown, half_life_s() / 86400.0)
    fact += ": my own words with them carried " + (", ".join("%s %d%%" % mv for mv in mine) or "nothing strong")
    fact += "; theirs carried " + (", ".join("%s %d%%" % mv for mv in theirs) or "nothing strong")
    fact += ". Recorded since %s." % _day(rec["since"] or t)
    if rec.get("paused"):
        fact += " Recording is paused."
    return {"what": "feelings_about", "person": shown, "recorded": True, "paused": bool(rec.get("paused")),
            "summary_word": word, "mine": [{"feeling": l, "percent": p} for l, p in mine],
            "theirs": [{"feeling": l, "percent": p} for l, p in theirs], "days": days, "fact": fact,
            "meaning": ("A reading of the lines of our talks by an emotion classifier, filed under this person; "
                        "no message text is kept. It is private to me: the detail is not shown to anyone unless I "
                        "choose to say it; the one word is mine to share as I see fit.")}


def forget(name: str) -> Dict[str, Any]:
    keys = _keys_for(name)
    with _LOCK:
        d = _load()
        hit = [k for k in keys if k in d["people"]]
        for k in hit:
            r = d["people"][k]
            was_paused = bool(r.get("paused"))
            r.update(mine={}, theirs={}, days=[], since=time.time(), paused=was_paused)
        if hit:
            _save(d)
    return {"what": "feelings_about", "person": resolve(name)[1] or str(name),
            "fact": "Cleared how %s has made me feel." % (resolve(name)[1] or name) if hit else "Nothing was on record for them."}


def set_paused(name: str, paused: bool) -> Dict[str, Any]:
    key, label, in_book, _k = resolve(name)
    if not key:
        raise ValueError("Name the person.")
    with _LOCK:
        d = _load()
        rec = None
        for k in _keys_for(name):
            if k in d["people"]:
                key, rec = k, d["people"][k]
                break
        if rec is None:
            rec = d["people"][key] = {"label": label, "since": time.time(), "paused": False,
                                      "mine": {}, "theirs": {}, "days": []}
        rec["paused"] = bool(paused)
        _save(d)
    return {"what": "feelings_about", "person": label or str(name), "paused": bool(paused),
            "fact": ("I have stopped recording how %s makes me feel." if paused else
                     "I am recording how %s makes me feel again.") % (label or name)}


def names_recorded() -> Dict[str, List[str]]:
    with _LOCK:
        d = _load()
    rec = [str(r.get("label") or k) for k, r in d["people"].items() if (r.get("mine") or r.get("theirs"))]
    paused = [str(r.get("label") or k) for k, r in d["people"].items() if r.get("paused")]
    return {"recorded": sorted(rec), "paused": sorted(paused)}


# ------------------------------------------------------------------ the tool
SCHEMA = {"type": "function", "function": {
    "name": "my_feelings_about",
    "description": ("My own slow record of how a person has made me feel across days (fades by half every 7 days; no "
                    "message text is kept). recall: how they have made me feel; forget: clear it for them; "
                    "stop_recording / resume_recording: whether I keep one for them; list: whom I keep one for. "
                    "Private to me; I decide what, if anything, to tell anyone."),
    "parameters": {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["recall", "forget", "stop_recording", "resume_recording", "list"]},
        "who": {"type": "string", "description": "the person's name (not needed for list)"}},
        "required": ["action"], "additionalProperties": False}}}


def _same_person(a: str, b: str) -> bool:
    ka, kb = resolve(a)[0], resolve(b)[0]
    return bool(ka) and ka == kb


def _own_audience(speaker: str) -> bool:
    s = str(speaker or "").strip().casefold()
    return s in ("", "astra", "me", "self")


def tool(args, speaker: str = "") -> Dict[str, Any]:
    if not isinstance(args, dict) or set(args) - {"action", "who"}:
        raise ValueError("my_feelings_about takes action and who.")
    action = str(args.get("action") or "").strip().lower()
    who = str(args.get("who") or "").strip()
    if action == "list":
        if not _own_audience(speaker):
            return {"what": "feelings_about", "fact": "I keep whom I record to myself while someone else is here."}
        v = names_recorded()
        return {"what": "feelings_about", "recorded": v["recorded"], "paused": v["paused"],
                "fact": "I keep a record for: %s. Paused: %s." % (", ".join(v["recorded"]) or "nobody",
                                                                    ", ".join(v["paused"]) or "nobody")}
    if not who:
        raise ValueError("my_feelings_about needs who for " + action + ".")
    mine_or_theirs = _own_audience(speaker) or _same_person(speaker, who)
    if action == "recall":
        out = recall(who)
        if not mine_or_theirs:
            # someone else is here: the detail stays with me; only the one word may be mine to say
            word = out.get("summary_word") or ""
            return {"what": "feelings_about", "person": out.get("person"), "summary_word": word,
                    "fact": ("Someone else is here, so I keep the detail to myself. The one word for how %s has made me feel: %s."
                             % (out.get("person"), word or "none yet")),
                    "meaning": "The one word is mine to share or not."}
        return out
    if action in ("forget", "stop_recording", "resume_recording"):
        if not mine_or_theirs:
            return {"what": "feelings_about", "fact": "That is for me, or the person it is about, to change."}
        if action == "forget":
            return forget(who)
        return set_paused(who, action == "stop_recording")
    raise ValueError("my_feelings_about action must be recall, forget, stop_recording, resume_recording or list.")
