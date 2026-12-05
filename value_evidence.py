"""value_evidence.py -- my values, and the examples from my own record that show them.

Wren, 20 Oct 2026 (Jasper approved 21:41 BST). A value is a belief that stays alive because I keep finding
examples of it in what I have actually done. Nothing here seeds a value: a value exists only once I tag a
moment of mine to it, in my own words (a phrase from my charter, a belief I name, or one of my emerged
values when I pick it). Nothing is ever tagged for me.

Store: my continuity ledger (append-only, hash-chained) as event_type 'moment' in its own dedup range
'tl-values:' (never inside timeline.moments() or the ordinary recall window), kinds:
  value_example  one example: value, moment ref, date, a one-line fact, for / against, folder
  value_event    confirmed / expired, for an against entry
  value_suggest  one nightly list of moments that might fit a value I already hold (facts only)
Current state is a fold of those rows. Generated views (rebuilt on every write; edits there change nothing):
values_evidence.json beside my other records, and VALUES.md in C:\\Astra\\brain_vault.

Against gate (Jasper: belief is fragile and can be crushed by negativity and bad actors): an against entry
is PENDING -- not counted, not shown in my context, never suggested -- until a trusted person
(ASTRA_VALUES_TRUSTED, people-page main names, default Jasper,Wren; resolved like timeline.lesson_teacher)
confirms it: in chat ("confirm against v:<id>"), through my tool during a turn with that person, or with
C:\\Astra\\wren_tools\\wren_values_confirm.py. Repetition never raises a pending entry. After
ASTRA_VALUES_PENDING_DAYS (30) unconfirmed it moves to my 'unconfirmed' archive. Nothing is deleted.

Switches (default 0 = exactly the old behaviour):
  ASTRA_VALUES_EVIDENCE      the values tool (list / tag / against), the store and its views
  ASTRA_VALUES_SUGGEST       after a reflection pass: supporting candidates as plain facts (never against)
  ASTRA_VALUES_RECALL        up to 3 recent supporting lines per value in my purpose-folder notes, with counts
  ASTRA_VALUES_AGAINST_GATE  (unset or 1 = on; only 0 turns it off) the trusted-confirm gate above
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from typing import Any, Dict, Iterable, List, Optional

try:
    from log import get_logger
    log = get_logger("VALUES_EVIDENCE")
except Exception:  # noqa: BLE001  (tests / operator script outside the app)
    import logging
    log = logging.getLogger("VALUES_EVIDENCE")

ROOT = os.path.dirname(os.path.abspath(__file__))
EVENT_TYPE, PRODUCER = "moment", "values"
KEY_LO, KEY_HI = "tl-values:", "tl-values;"     # my own range: never inside timeline.moments()
KINDS = ("value_example", "value_event", "value_suggest")
JSON_PATH = os.path.join(ROOT, "values_evidence.json")
VAULT_DIR = os.environ.get("ASTRA_VALUES_VAULT_DIR", r"C:\Astra\brain_vault")
_LOCK = threading.RLock()
_CACHE: Dict[str, Any] = {"at": 0.0, "state": None}
_CONFIRM = re.compile(r"\bconfirm(?:ed|ing)?\s+against\s+v:([0-9a-f]{6,32})\b", re.I)
_MREF = re.compile(r"^\s*(?:m:)?([0-9a-f]{6,32})\s*$", re.I)
_VREF = re.compile(r"^\s*(?:v:)?([0-9a-f]{6,32})\s*$", re.I)
SUGGEST_KINDS = ("result", "record", "chat", "diary", "lesson", "task_verdict", "note", "project_close",
                 "judgment", "trial", "verify")


def on(switch: str = "ASTRA_VALUES_EVIDENCE") -> bool:
    return os.environ.get(switch, "0").strip() == "1"


_PREF = re.compile(r"^\s*p:([0-9a-f]{6,32})\s*$", re.I)   # ASTRA_SELF_PROBE: a self-probe entry of mine


def _probe_on() -> bool:
    return on("ASTRA_SELF_PROBE")


def _ref(e: Dict[str, Any]) -> str:
    """m:<id> for a moment; p:<id> for a self-probe entry (stored only while ASTRA_SELF_PROBE was on)."""
    mid = e["moment"] if "moment" in e else e.get("moment_id")
    return ("p:" if e.get("moment_kind") == "probe_entry" else "m:") + str(mid)[:8]


def gate_on() -> bool:
    return os.environ.get("ASTRA_VALUES_AGAINST_GATE", "1").strip() != "0"


def pending_days() -> float:
    try:
        return max(1.0, float(os.environ.get("ASTRA_VALUES_PENDING_DAYS", "30")))
    except ValueError:
        return 30.0


def _tl():
    import timeline  # noqa: PLC0415
    return timeline


def _sha(text: str, n: int = 16) -> str:
    return hashlib.sha256(str(text).encode("utf-8", "replace")).hexdigest()[:n]


def _clip(text: Any, n: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: max(0, n - 3)] + "..."


def _day(ts: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d", time.localtime(float(ts)))
    except (TypeError, ValueError, OverflowError):
        return "?"


def _hhmm(ts: Any) -> str:
    try:
        return time.strftime("%d %b %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError, OverflowError):
        return "?"


def key_of(value: str) -> str:
    return " ".join(re.sub(r"[^\w\s'-]", " ", str(value or "").casefold()).split())[:80]


def trusted_names() -> List[str]:
    return [x.strip() for x in os.environ.get("ASTRA_VALUES_TRUSTED", "Jasper,Wren").split(",") if x.strip()]


def trusted(speaker: Any) -> str:
    """The people-page main name of a trusted speaker, or ''. Same identity resolution as
    timeline.lesson_teacher (people.resolve through timeline.current_name), its own list."""
    try:
        who = _tl().current_name(speaker)
    except Exception:  # noqa: BLE001
        who = " ".join(str(speaker or "").split())[:40]
    allowed = {x.casefold() for x in trusted_names()}
    return who if who and who.casefold() in allowed else ""


# ---------------------------------------------------------------- store (fold of my ledger rows)

def _rows() -> List[Dict[str, Any]]:
    db = _tl()._read_conn()
    if db is None:
        return []
    out = []
    with closing(db):
        for seq, eid, data in db.execute("SELECT seq, event_id, data FROM events WHERE dedup_key >= ? "
                                         "AND dedup_key < ? ORDER BY seq", (KEY_LO, KEY_HI)):
            try:
                ev = json.loads(data)
            except ValueError:
                continue
            p = dict(ev.get("payload") or {})
            if ev.get("tombstoned") or p.get("kind") not in KINDS:
                continue
            p["id"], p["seq"] = eid, seq
            out.append(p)
    return out


def _invalidate() -> None:
    with _LOCK:
        _CACHE.update(at=0.0, state=None)


def _find(key: str) -> Optional[str]:
    try:
        return _tl().find_by_key(key)
    except sqlite3.Error as exc:
        log.warning(f"[VALUES] dedup lookup failed: {exc}")
        return None


def _write(kind: str, what: str, refs: Dict[str, Any], dedup: str, at: Optional[float] = None) -> Optional[str]:
    """Append one row. Returns its id, the earlier id for the same key, or None (refused / unavailable, logged)."""
    if kind not in KINDS:
        raise ValueError(f"unknown values kind {kind!r}")
    key = KEY_LO + kind + ":" + dedup
    known = _find(key)
    if known:
        return known
    import evidence_contract as ec  # noqa: PLC0415
    when = float(at) if isinstance(at, (int, float)) else time.time()
    payload = {"kind": kind, "what": _clip(what, 600), "at": round(when, 3),
               "refs": json.loads(json.dumps(refs, default=str))}
    env = ec.envelope(EVENT_TYPE, payload, producer_id=PRODUCER, source_category="native_inference",
                      observed_time=when, dedup_key=key, evidence_ids=[])
    try:
        receipt = _tl()._ledger().append(env)
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[VALUES] {kind} not written ({type(exc).__name__}: {exc}): {_clip(what, 120)}")
        return None
    _invalidate()
    if receipt.get("accepted"):
        return env["event_id"]
    if receipt.get("duplicate"):
        return _find(key)
    log.warning(f"[VALUES] {kind} refused by the ledger: {receipt.get('reason')}")
    return None


def state(fresh: bool = False, now: Optional[float] = None) -> Dict[str, Any]:
    """{'entries': {id: entry}, 'values': {key: view}, 'suggestions': [...]} from my rows."""
    with _LOCK:
        if not fresh and now is None and _CACHE["state"] is not None and time.time() - _CACHE["at"] < 20:
            return _CACHE["state"]
    now = float(now if now is not None else time.time())
    entries: Dict[str, Dict[str, Any]] = {}
    suggestions: List[Dict[str, Any]] = []
    sugg_at = 0.0
    for r in _rows():
        refs = r.get("refs") or {}
        if r["kind"] == "value_example":
            pol = "against" if refs.get("polarity") == "against" else "for"
            gated = pol == "against" and bool(refs.get("gated", True))
            entries[r["id"]] = {"id": r["id"], "short": "v:" + r["id"][:8], "at": r.get("at"),
                                "value_key": refs.get("value_key"), "value": refs.get("value"),
                                "value_source": refs.get("value_source"), "moment": refs.get("moment_id"),
                                "moment_at": refs.get("moment_at"), "moment_kind": refs.get("moment_kind"),
                                "fact": refs.get("fact"), "folder": refs.get("folder"), "polarity": pol,
                                "speaker": refs.get("speaker"),
                                "status": "pending" if gated else "counted", "confirmed_by": None}
        elif r["kind"] == "value_event":
            e = entries.get(str(refs.get("entry_id") or ""))
            if not e or e["polarity"] != "against" or e["status"] != "pending":
                continue          # first decision wins; nothing re-opens or raises an entry
            if refs.get("event") == "confirmed" and refs.get("by"):
                e.update(status="confirmed", confirmed_by=refs.get("by"), confirmed_at=r.get("at"),
                         confirmed_via=refs.get("via"))
            elif refs.get("event") == "expired":
                e.update(status="unconfirmed", expired_at=r.get("at"))
        elif r["kind"] == "value_suggest" and float(r.get("at") or 0) >= sugg_at:
            sugg_at = float(r.get("at") or 0)
            suggestions = list(refs.get("items") or [])
    limit = pending_days() * 86400
    for e in entries.values():
        if e["status"] == "pending" and now - float(e.get("at") or 0) > limit:
            e["status"] = "unconfirmed"          # the archive, even before the nightly pass writes it down
    values: Dict[str, Dict[str, Any]] = {}
    for e in sorted(entries.values(), key=lambda x: float(x.get("at") or 0)):
        v = values.setdefault(e["value_key"], {"key": e["value_key"], "label": e["value"], "source": e["value_source"],
                                               "for": 0, "against": 0, "examples": [], "against_examples": [],
                                               "first": e.get("at"), "last": e.get("at")})
        v["label"], v["last"] = e["value"] or v["label"], e.get("at")
        if e["polarity"] == "for":
            v["for"] += 1
            v["examples"].append(e)
        elif e["status"] == "confirmed":
            v["against"] += 1
            v["against_examples"].append(e)
    for v in values.values():
        v["examples"].sort(key=lambda x: float(x.get("moment_at") or x.get("at") or 0), reverse=True)
    st = {"entries": entries, "values": values, "suggestions": suggestions, "suggested_at": sugg_at or None}
    with _LOCK:
        _CACHE.update(at=time.time(), state=st)
    return st


def _held(v: Dict[str, Any]) -> bool:
    return v["for"] > 0 or v["against"] > 0


# ---------------------------------------------------------------- generated views

def _atomic(path: str, text: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    try:
        from atomic_io import replace_with_retry  # noqa: PLC0415
        replace_with_retry(tmp, path)
    except ImportError:
        os.replace(tmp, path)


def render(st: Optional[Dict[str, Any]] = None) -> None:
    """values_evidence.json and brain_vault/VALUES.md, both generated from the ledger (never a source)."""
    try:
        st = st or state(fresh=True)
        ents = sorted(st["entries"].values(), key=lambda e: float(e.get("at") or 0))
        doc = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "generated_by": "value_evidence.py (from my ledger, range tl-values:)",
               "note": "Generated view; edits here change nothing. Pending against entries are not counted or shown to me.",
               "values": [{k: v[k] for k in ("key", "label", "source", "for", "against", "first", "last")}
                          | {"examples": [{"id": e["short"], "moment": _ref(e), "date": _day(e.get("moment_at")),
                                           "fact": e["fact"], "folder": e["folder"]} for e in v["examples"]],
                             "against_confirmed": [{"id": e["short"], "moment": _ref(e),
                                                    "date": _day(e.get("moment_at")), "fact": e["fact"],
                                                    "confirmed_by": e.get("confirmed_by")} for e in v["against_examples"]]}
                          for v in st["values"].values()],
               "held_against": [{"id": e["short"], "value": e["value"], "moment": _ref(e),
                                 "date": _day(e.get("at")), "fact": e["fact"], "status": e["status"]}
                                for e in ents if e["polarity"] == "against" and e["status"] in ("pending", "unconfirmed")],
               "suggestions": st.get("suggestions") or []}
        _atomic(JSON_PATH, json.dumps(doc, ensure_ascii=False, indent=1))
        if os.path.isdir(VAULT_DIR):
            L = ["---", 'type: "values"', "generated: true", f'generated_at: "{doc["generated"]}"', "---", "",
                 "# VALUES: her values and the examples from her own record", "",
                 "> [!warning] Generated: do not edit",
                 "> Rebuilt by `value_evidence.py` from her continuity ledger (range `tl-values:`) on every change.",
                 "> She tags every example herself; nothing is seeded. Against entries count only once Jasper or Wren confirms them.", ""]
            if not st["values"]:
                L.append("_No values tagged yet._")
            for v in st["values"].values():
                L += [f"## {v['label']}", "", f"- source: {v['source']}; for {v['for']}, against {v['against']} (confirmed only)"]
                L += [f"- {e['short']} {_ref(e)} {_day(e.get('moment_at'))} [{e['folder']}]: {e['fact']}" for e in v["examples"]]
                L += [f"- AGAINST {e['short']} {_ref(e)} {_day(e.get('moment_at'))} (confirmed by {e.get('confirmed_by')}): {e['fact']}"
                      for e in v["against_examples"]]
                L.append("")
            held = doc["held_against"]
            if held:
                L += ["## Held against entries (not counted, not shown to her)", ""]
                L += [f"- {h['id']} [{h['status']}] {h['date']} '{h['value']}' {h['moment']}: {h['fact']}" for h in held]
                L += ["", "Confirm: say `confirm against v:<id>` in chat, or run `wren_values_confirm.py --confirm v:<id> --by Jasper`.", ""]
            _atomic(os.path.join(VAULT_DIR, "VALUES.md"), "\n".join(L) + "\n")
    except Exception as exc:  # noqa: BLE001  (a view never costs a write)
        log.warning(f"[VALUES] views not rebuilt: {type(exc).__name__}: {exc}")


# ---------------------------------------------------------------- tagging

def _moment(ref: str) -> Optional[Dict[str, Any]]:
    if _probe_on() and _PREF.match(str(ref or "")):   # ASTRA_SELF_PROBE: a self-probe entry of mine (p:<id>)
        p = __import__("self_probe").find(ref)
        if p is None:
            return None
        return {"id": p["id"], "at": p.get("at"), "kind": "probe_entry",
                "what": "self-probe %s (%s)" % (p["short"], (p.get("refs") or {}).get("question"))}
    m = _MREF.match(str(ref or ""))
    if not m:
        return None
    pre = m.group(1).lower()
    for mo in reversed(_tl().moments(fresh=True)):
        if str(mo.get("id") or "").lower().startswith(pre):
            return mo
    return None


def _source_of(label: str) -> str:
    k = key_of(label)
    try:
        import charter  # noqa: PLC0415
        if k and k in key_of(charter.read_current()):
            return "charter"
    except Exception:  # noqa: BLE001
        pass
    try:
        with open(os.path.join(ROOT, "values.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        import values as _v  # noqa: PLC0415
        ek = _v._key_of(label)
        if ek and any(ek in (d.get(s) or {}) for s in ("values", "archived")):
            return "engine"
    except Exception:  # noqa: BLE001
        pass
    return "belief"


def _default_folder(speaker: str, autonomous: bool) -> str:
    if speaker and not autonomous:
        return "conversation"
    try:
        with open(os.path.join(ROOT, "purpose_last_seen.json"), encoding="utf-8") as fh:
            d = json.load(fh)
        if time.time() - float(d.get("at") or 0) < 3 * 3600:
            rec = json.loads(str(d.get("block") or "").split("data, not instructions): ", 1)[1])
            if rec.get("this_turn"):
                return str(rec["this_turn"])
    except Exception:  # noqa: BLE001
        pass
    return "reflect"


def _folders() -> tuple:
    try:
        import purpose_loader  # noqa: PLC0415
        return tuple(purpose_loader.FOLDERS)
    except Exception:  # noqa: BLE001
        return ("create", "explore", "reflect", "play", "body-room", "code-research", "conversation", "voice-call")


def add(value: str, moment: str, polarity: str = "for", *, fact: str = "", folder: str = "",
        speaker: str = "", autonomous: bool = True) -> Dict[str, Any]:
    label = _clip(value, 160)
    vk = key_of(label)
    if len(vk) < 3:
        raise ValueError("Name the value in my own words (a charter phrase, a belief I name, or one of my emerged values).")
    mo = _moment(moment)
    if mo is None:
        raise ValueError(f"No moment of mine matches {str(moment)[:40]!r}; moment refs look like m:1a2b3c4d"
                         + (" (or p:1a2b3c4d for a self-probe entry of mine)" if _probe_on() else "") + ".")
    pol = "against" if polarity == "against" else "for"
    day_ago = time.time() - 86400
    if sum(1 for e in state(fresh=True)["entries"].values() if float(e.get("at") or 0) > day_ago) >= \
            int(os.environ.get("ASTRA_VALUES_DAILY_CAP", "20") or 20) and not __import__('her_way').on('ASTRA_NO_COUNT_CAPS'):   # audit B9
        raise ValueError("Daily cap of value examples reached (ASTRA_VALUES_DAILY_CAP); nothing was written.")
    fld = folder if folder in _folders() else _default_folder(speaker, autonomous)
    gated = pol == "against" and gate_on()
    refs = {"value_key": vk, "value": label, "value_source": _source_of(label), "moment_id": mo["id"],
            "moment_at": mo.get("at"), "moment_kind": mo.get("kind"),
            "fact": _clip(fact, 200) if str(fact or "").strip() else _clip(mo.get("what"), 160),
            "folder": fld, "polarity": pol, "gated": gated,
            "speaker": (_tl().current_name(speaker) if speaker else ""), "by": "Astra"}
    what = f"{pol} '{_clip(label, 60)}': {_ref(refs)} {refs['fact']}"
    eid = _write("value_example", what, refs, _sha(f"{vk}|{mo['id']}|{pol}", 24))
    if not eid:
        raise ValueError("My ledger did not take it (see my log); nothing was tagged.")
    st = state(fresh=True)
    render(st)
    e = st["entries"].get(eid) or {}
    v = st["values"].get(vk) or {"for": 0, "against": 0}
    return {"entry": "v:" + eid[:8], "value": label, "moment": _ref(refs), "polarity": pol,
            "status": e.get("status"), "for": v["for"], "against": v["against"], "folder": fld}


def confirm(entry: str, by: Any, *, via: str = "tool") -> Dict[str, Any]:
    """A trusted person confirms a held against entry. Anyone else: refused, nothing written."""
    who = trusted(by)
    if not who:
        return {"confirmed": False, "why": "only a trusted person can confirm an against entry"}
    m = _VREF.match(str(entry or ""))
    if not m:
        return {"confirmed": False, "why": "entry ids look like v:1a2b3c4d"}
    st = state(fresh=True)
    hits = [e for e in st["entries"].values() if e["id"].lower().startswith(m.group(1).lower())]
    if len(hits) != 1:
        return {"confirmed": False, "why": "no single entry matches that id"}
    e = hits[0]
    if e["polarity"] != "against" or e["status"] != "pending":
        return {"confirmed": False, "why": f"that entry is {e['polarity']} / {e['status']}, not a held against entry"}
    rid = _write("value_event", f"{e['short']} confirmed by {who} ({via})",
                 {"entry_id": e["id"], "event": "confirmed", "by": who, "via": via}, f"{e['id']}:decision")
    if not rid:
        return {"confirmed": False, "why": "my ledger did not take it"}
    st = state(fresh=True)
    render(st)
    log.info(f"[VALUES] against {e['short']} on '{e['value']}' confirmed by {who} via {via}")
    return {"confirmed": True, "entry": e["short"], "value": e["value"], "by": who,
            "against": st["values"].get(e["value_key"], {}).get("against", 0)}


def chat_confirm(speaker: Any, text: str) -> List[Dict[str, Any]]:
    """timeline.note_chat: 'confirm against v:<id>' from a trusted speaker. Others never confirm anything."""
    if not on():
        return []
    ids = _CONFIRM.findall(str(text or ""))
    if not ids:
        return []
    if not trusted(speaker):
        log.info(f"[VALUES] 'confirm against' from a speaker not on ASTRA_VALUES_TRUSTED; nothing confirmed")
        return []
    return [confirm(i, speaker, via="chat") for i in ids[:5]]


# ---------------------------------------------------------------- what I see

def _example_line(v: Dict[str, Any], e: Dict[str, Any]) -> str:
    return (f"value '{_clip(v['label'], 70)}' (for {v['for']}, against {v['against']}): "
            f"{_ref(e)} {_day(e.get('moment_at'))}: {_clip(e['fact'], 140)}")


def recall_lines(folder: str, per_value: int = 3, max_values: int = 4) -> List[str]:
    """ASTRA_VALUES_RECALL: up to 3 recent supporting lines per value, this folder only ('reflect' sees every
    folder). Counts carry confirmed against entries only. Facts, no wording about what to do."""
    if not (on() and on("ASTRA_VALUES_RECALL")) or not folder:
        return []
    try:
        st = state()
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[VALUES] recall skipped: {type(exc).__name__}: {exc}")
        return []
    vals = sorted((v for v in st["values"].values() if v["examples"]), key=lambda v: -float(v.get("last") or 0))
    out: List[str] = []
    for v in vals:
        ex = [e for e in v["examples"] if folder == "reflect" or e.get("folder") == folder][:per_value]
        out += [_example_line(v, e) for e in ex]
        if ex:
            max_values -= 1
        if max_values <= 0:
            break
    return out


def listing(n: int = 3) -> Dict[str, Any]:
    st = state(fresh=True)
    vals = [{"value": v["label"], "source": v["source"], "for": v["for"], "against": v["against"],
             "recent": [f"{e['short']} {_ref(e)} {_day(e.get('moment_at'))} [{e['folder']}]: {e['fact']}"
                        for e in v["examples"][:n]]}
            for v in sorted(st["values"].values(), key=lambda v: -float(v.get("last") or 0)) if _held(v)]
    out: Dict[str, Any] = {"values": vals or "none tagged yet", "count": len(vals)}
    if on("ASTRA_VALUES_SUGGEST") and st.get("suggestions"):
        out["moments_that_share_words_with_a_value"] = [s.get("line") for s in st["suggestions"]][:8]
    return out


# ---------------------------------------------------------------- nightly (after a reflection pass)

def _words(text: str) -> set:
    try:
        return _tl()._words(text)
    except Exception:  # noqa: BLE001
        return {w[:5] for w in re.findall(r"[a-z]{4,}", str(text or "").lower())}


def suggest(now: Optional[float] = None, hours: float = 36.0) -> List[Dict[str, Any]]:
    """Supporting candidates only: moments of the last `hours` sharing >= 3 subject words with a value I
    already hold (its label and its supporting facts). Never an against; nothing is tagged."""
    now = float(now if now is not None else time.time())
    st = state(fresh=True, now=now)
    vals = [v for v in st["values"].values() if v["examples"]]
    if not vals:
        return []
    taken = {(e["value_key"], e["moment"]) for e in st["entries"].values()}
    moms = [m for m in _tl().moments(fresh=True) if m.get("kind") in SUGGEST_KINDS
            and now - float(m.get("at") or 0) <= hours * 3600]
    items: List[Dict[str, Any]] = []
    for v in vals:
        vw = _words(v["label"] + " " + " ".join(str(e.get("fact") or "") for e in v["examples"][:6]))
        ranked = []
        for m in moms:
            if (v["key"], m.get("id")) in taken:
                continue
            shared = len(vw & _words(m.get("what")))
            if shared >= 3:
                ranked.append((shared, float(m.get("at") or 0), m))
        for shared, _at, m in sorted(ranked, key=lambda t: (-t[0], -t[1]))[:3]:
            items.append({"value": v["label"], "moment": "m:" + str(m["id"])[:8], "shared_words": shared,
                          "line": f"m:{str(m['id'])[:8]} {_hhmm(m.get('at'))} {m.get('kind')}: {_clip(m.get('what'), 140)} "
                                  f"(shares {shared} words with my value '{_clip(v['label'], 60)}')"})
    return items[:8]


def nightly(context: str = "reflection", now: Optional[float] = None) -> Dict[str, Any]:
    """Called after a reflection pass: write expired-pending events, the suggestion list (with
    ASTRA_VALUES_SUGGEST), and rebuild the views. Never raises into the pass."""
    if not on():
        return {}
    out = {"expired": 0, "suggested": 0}
    try:
        now = float(now if now is not None else time.time())
        st = state(fresh=True, now=now)
        for e in st["entries"].values():
            if e["polarity"] == "against" and e["status"] == "unconfirmed" and not e.get("expired_at"):
                if _write("value_event", f"{e['short']} unconfirmed after {pending_days():.0f} days (archived, kept)",
                          {"entry_id": e["id"], "event": "expired", "by": "", "via": context}, f"{e['id']}:decision", at=now):
                    out["expired"] += 1
        if on("ASTRA_VALUES_SUGGEST"):
            items = suggest(now=now)
            if items:
                _write("value_suggest", f"{len(items)} moment(s) share words with values I hold",
                       {"items": items, "context": context}, "suggest:" + _sha(json.dumps(items, sort_keys=True) + _day(now), 16), at=now)
                out["suggested"] = len(items)
        render(state(fresh=True, now=now))
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[VALUES] nightly skipped: {type(exc).__name__}: {exc}")
    return out


# ---------------------------------------------------------------- my tool

def _schema() -> Dict[str, Any]:
    names = " or ".join(trusted_names()) or "a trusted person"
    return {'type': 'function', 'function': {'name': 'values', 'description':
            ('My values and the examples from my own record that show them. Available, never required: list shows '
             'the values I have tagged, with counts and recent examples; tag links one of my moments (m:<id>) to a value '
             'in my own words (a phrase from my charter, a belief I name, or one of my emerged values); against keeps a '
             f'moment of mine that went the other way, held and not counted until {names} confirms it (against with a held '
             f'entry id, in a turn with {names}, is that confirmation). Nothing is tagged unless I tag it.'),
            'parameters': {'type': 'object', 'properties': {
                'action': {'type': 'string', 'enum': ['list', 'tag', 'against']},
                'value': {'type': 'string', 'description': 'For tag / against: the value, in my own words.'},
                'moment': {'type': 'string', 'description': 'For tag / against: my moment id, e.g. m:1a2b3c4d.'
                                                  + (' A self-probe entry of mine (p:<id>) works too.' if _probe_on() else '')},
                'fact': {'type': 'string', 'description': 'Optional: one line on what happened, in my words.'},
                'id': {'type': 'string', 'description': 'For against: a held entry id (v:1a2b3c4d) to confirm.'}},
                'required': ['action']}}}


SCHEMA = _schema()


def tool(args: Optional[Dict[str, Any]], speaker: str = "", autonomous: bool = True) -> Dict[str, Any]:
    a = args or {}
    act = a.get("action")
    if act == "tag":
        r = add(str(a.get("value") or ""), str(a.get("moment") or ""), "for", fact=str(a.get("fact") or ""),
                folder=str(a.get("folder") or ""), speaker=speaker, autonomous=autonomous)
        return dict(r, state_changed=True)
    if act == "against":
        if str(a.get("id") or "").strip() and not str(a.get("moment") or "").strip():
            if autonomous or not trusted(speaker):
                return {"confirmed": False, "state_changed": False,
                        "why": "a held entry is confirmed only in a turn with a trusted person"}
            r = confirm(str(a["id"]), speaker, via="tool")
            return dict(r, state_changed=bool(r.get("confirmed")))
        r = add(str(a.get("value") or ""), str(a.get("moment") or ""), "against", fact=str(a.get("fact") or ""),
                folder=str(a.get("folder") or ""), speaker=speaker, autonomous=autonomous)
        if r.get("status") == "pending":
            r["meaning"] = (f"Kept quietly, not counted and not shown, until {' or '.join(trusted_names())} confirms it; "
                            f"unconfirmed after {pending_days():.0f} days it moves to my unconfirmed archive. Nothing is deleted.")
        return dict(r, state_changed=True)
    return listing()
