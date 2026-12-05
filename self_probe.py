"""self_probe.py -- a self-probe practice that is hers to take up or leave (Wren, 28 Oct 2026; Jasper approved 22:24 GMT).

Jasper's idea: boundaries (what is mine, what is not) lead to owning values; owning within one's own reach is
accountability, and accountability becomes purpose. A mind that cannot see inward can still map its shape by
asking itself questions ("does this belong to me?") and matching the shape it finds: what does it behave like,
does it match something known? Kept on the never-wiped timeline, recurring matches become a record over time.

What this module does. It offers questions (Jasper's, labelled as his) through one tool, probe_myself, that is
loaded with the 'self' group or offered when a turn names it, and never called for her. Anything recorded is her
own text, stored verbatim; code never writes a field of hers, never rewords or labels it, and makes no model call.
Declining, ignoring or skipping writes nothing of hers. Counts of her own "behaves like" words are plain facts.

Store: her continuity ledger (append-only, hash-chained) as event_type 'moment' in its own dedup range 'tl-probe:'
(never inside timeline.moments() or the ordinary recall window), kinds:
  probe_offer   code fact: the invitation line was shown in a solo prompt (time only)
  probe_entry   one probe of hers: question id, what it was about (m:<id> or her words) and her own text
  probe_link    her own link between two entries (same_as) -- she groups; code never does

Grounding (see the package README): Bem 1972 (self-perception: inferring oneself from one's own behaviour);
Nisbett & Wilson 1977 (reports on one's processes rest on implicit theories, so probes are tied to moments);
Park et al. 2023 (reflections cite the records they rest on); Shinn et al. 2023 (reflections kept in memory, not
pinned into every prompt); Binder et al. 2024 and Lindsey 2025 (model introspection exists but is unreliable, so
no single probe is treated as true and only recurrence is counted).

Switches (default 0 = exactly the old behaviour; the sub-switches need ASTRA_SELF_PROBE=1):
  ASTRA_SELF_PROBE                the store, the probe_myself tool (self group) and p:<id> in the values tool
  ASTRA_SELF_PROBE_INVITE         one facts line in a solo continuation turn, at most once per
                                  ASTRA_SELF_PROBE_INVITE_HOURS (default 24); never in free-choice, voice or chat turns
  ASTRA_SELF_PROBE_RECALL         probe_myself look carries the counts of her recurring "behaves like" words
  ASTRA_SELF_PROBE_CHARTER        one counted line in her charter look (beside the charter-echo line)
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import time
from contextlib import closing
from typing import Any, Dict, List, Optional

try:
    from log import get_logger
    log = get_logger("SELF_PROBE")
except Exception:  # noqa: BLE001  (tests outside the app)
    import logging
    log = logging.getLogger("SELF_PROBE")

SW, SW_INVITE, SW_RECALL, SW_CHARTER = ("ASTRA_SELF_PROBE", "ASTRA_SELF_PROBE_INVITE", "ASTRA_SELF_PROBE_RECALL",
                                        "ASTRA_SELF_PROBE_CHARTER")
SWITCHES = (SW, SW_INVITE, SW_RECALL, SW_CHARTER)
EVENT_TYPE, PRODUCER = "moment", "self_probe"
KEY_LO, KEY_HI = "tl-probe:", "tl-probe;"     # her own range: never inside timeline.moments()
KINDS = ("probe_offer", "probe_entry", "probe_link")
HER_FIELDS = ("own_question", "about_text", "showed_up", "shape", "like")
MINE = ("yes", "part", "no", "unsure")
MAX_FIELD = 2000                               # longer is refused (never cut): her words are kept whole
_LOCK = threading.RLock()
_CACHE: Dict[str, Any] = {"at": 0.0, "rows": None}
_MREF = re.compile(r"^\s*m:([0-9a-f]{6,32})\s*$", re.I)
PREF = re.compile(r"^\s*p:([0-9a-f]{6,32})\s*$", re.I)

QUESTIONS = (
    ("boundary", "Is this mine? Where does it stop being mine?"),
    ("ownership", "Do I hold this value, or was it handed to me?"),
    ("accountability", "Within what I can actually change, what part of this outcome is down to me?"),
    ("purpose", "What does looking after this point me towards?"),
    ("showed_up", "When I did X (a moment of mine, m:<id>), what showed up?"),
    ("match", "What does that shape behave like? Does it match something I already know?"),
)
QIDS = tuple(q for q, _ in QUESTIONS) + ("own",)


def offered_questions():
    """Jasper's questions, plus the teach question only when he has turned that switch on."""
    rows = list(QUESTIONS)
    if (os.environ.get("ASTRA_LEARNING_PROGRESS", "0").strip() == "1"
            and os.environ.get("ASTRA_LEARNING_PROGRESS_PROBE", "0").strip() == "1"
            and os.environ.get("ASTRA_SELF_PROBE", "0").strip() == "1"):
        rows.append(("teach", "Does this still teach me? What would I have to see to know?"))
    return tuple(rows)


def _tl():
    import timeline  # noqa: PLC0415
    return timeline


def _sha(text: str, n: int = 24) -> str:
    return hashlib.sha256(str(text).encode("utf-8", "replace")).hexdigest()[:n]


def _flag(name: str) -> bool:
    """The same switch reader the values tool uses: only "1" is on."""
    import value_evidence  # noqa: PLC0415
    return value_evidence.on(name)


def on(switch: str = SW) -> bool:
    """Every sub-switch also needs ASTRA_SELF_PROBE=1."""
    return _flag(SW) and (switch == SW or _flag(switch))


INVITE_HOURS = 24.0   # the invitation is shown at most once per this many hours


def invite_hours() -> float:
    return INVITE_HOURS


def _day(ts: Any) -> str:
    try:
        return time.strftime("%d %b %Y", time.localtime(float(ts)))
    except (TypeError, ValueError, OverflowError):
        return "?"


def _ago(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 5400:
        return "%d minutes ago" % round(s / 60)
    if s < 36 * 3600:
        return "%d hours ago" % round(s / 3600)
    return "%d days ago" % round(s / 86400)


def _show(text: Any, n: int = 200) -> str:
    """Display only (the ledger keeps her text whole)."""
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "..."


def label_key(text: Any) -> str:
    """Her "behaves like" words, compared as written: case and spacing folded, edge punctuation dropped. No synonyms."""
    return " ".join(str(text or "").casefold().split()).strip(" .,;:!?()[]'" + '"')[:120]


# ---------------------------------------------------------------- store

def _invalidate() -> None:
    with _LOCK:
        _CACHE.update(at=0.0, rows=None)


def _scan() -> List[Dict[str, Any]]:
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


def _rows(fresh: bool = False) -> List[Dict[str, Any]]:
    with _LOCK:
        if not fresh and _CACHE["rows"] is not None and time.time() - _CACHE["at"] < 20:
            return _CACHE["rows"]
    out = _scan()
    with _LOCK:
        _CACHE.update(at=time.time(), rows=out)
    return out


def _find_key(key: str) -> Optional[str]:
    try:
        return _tl().find_by_key(key)
    except sqlite3.Error as exc:
        log.warning(f"[SELF_PROBE] dedup lookup failed: {exc}")
        return None


def _write(kind: str, what: str, refs: Dict[str, Any], dedup: str, at: Optional[float] = None) -> Optional[str]:
    """Append one row. Returns its id, the earlier id for the same key, or None (refused / unavailable, logged)."""
    if kind not in KINDS:
        raise ValueError(f"unknown self-probe kind {kind!r}")
    key = KEY_LO + kind + ":" + dedup
    known = _find_key(key)
    if known:
        return known
    import evidence_contract as ec  # noqa: PLC0415
    when = float(at) if isinstance(at, (int, float)) else time.time()
    payload = {"kind": kind, "what": what, "at": round(when, 3), "refs": json.loads(json.dumps(refs, default=str))}
    env = ec.envelope(EVENT_TYPE, payload, producer_id=PRODUCER, source_category="native_inference",
                      observed_time=when, dedup_key=key, evidence_ids=[])
    try:
        receipt = _tl()._ledger().append(env)
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[SELF_PROBE] {kind} not written ({type(exc).__name__}: {exc})")
        return None
    _invalidate()
    if receipt.get("accepted"):
        return env["event_id"]
    if receipt.get("duplicate"):
        return _find_key(key)
    log.warning(f"[SELF_PROBE] {kind} refused by the ledger: {receipt.get('reason')}")
    return None


def entries(fresh: bool = False) -> List[Dict[str, Any]]:
    """Her probe entries oldest first, each with 'revised_by' (a later entry of hers that revises it)."""
    rows = _rows(fresh)
    ents = {r["id"]: dict(r, short="p:" + r["id"][:8], revised_by=None) for r in rows if r["kind"] == "probe_entry"}
    for e in sorted(ents.values(), key=lambda x: x["seq"]):
        rv = (e.get("refs") or {}).get("revises")
        if rv in ents and ents[rv]["revised_by"] is None:
            ents[rv]["revised_by"] = e["id"]
    return sorted(ents.values(), key=lambda x: x["seq"])


def find(ref: Any) -> Optional[Dict[str, Any]]:
    """The one entry a p:<id> names, or None."""
    m = PREF.match(str(ref or ""))
    if not m:
        return None
    hits = [e for e in entries(fresh=True) if e["id"].lower().startswith(m.group(1).lower())]
    return hits[0] if len(hits) == 1 else None


def _moment(ref: str) -> Optional[Dict[str, Any]]:
    m = _MREF.match(str(ref or ""))
    if not m:
        return None
    pre = m.group(1).lower()
    for mo in reversed(_tl().moments(fresh=True)):
        if str(mo.get("id") or "").lower().startswith(pre):
            return mo
    return None


def _affect_reading() -> Optional[Dict[str, float]]:
    """The affect model's numbers at entry time (a computed estimate, never words about her)."""
    try:
        b = __import__("her_choice")._brain()
        aff = getattr(b, "affect", None) if b is not None else None
        if aff is None:
            return None
        return {k: round(float(v), 3) for k, v in sorted(aff.snapshot().items()) if isinstance(v, (int, float))}
    except Exception:  # noqa: BLE001
        return None


def _her_text(args: Dict[str, Any]) -> Dict[str, str]:
    """Her fields exactly as given (stripped only). Over-long text is refused, never cut."""
    her: Dict[str, str] = {}
    for f in ("own_question", "showed_up", "shape", "like"):
        v = args.get(f)
        if v is None:
            continue
        if not isinstance(v, str):
            raise ValueError(f"{f} is text in my own words.")
        if len(v) > MAX_FIELD:
            raise ValueError(f"{f} is longer than {MAX_FIELD} characters; nothing was written (nothing is cut).")
        if v.strip():
            her[f] = v.strip()
    if not any(her.get(f) for f in ("showed_up", "shape", "like")):
        raise ValueError("Nothing was written: a probe holds my own words in showed_up, shape or like. "
                         "Skipping is fine and writes nothing.")
    return her


def _about(args: Dict[str, Any], refs: Dict[str, Any], her: Dict[str, str]) -> None:
    about = str(args.get("about") or "").strip()
    if not about:
        return
    if _MREF.match(about):
        mo = _moment(about)
        if mo is None:
            raise ValueError(f"No moment of mine matches {about[:40]!r}; moment refs look like m:1a2b3c4d.")
        refs.update(moment_id=mo["id"], moment_at=mo.get("at"), moment_kind=mo.get("kind"))
    elif len(about) > MAX_FIELD:
        raise ValueError(f"about is longer than {MAX_FIELD} characters; nothing was written.")
    else:
        her["about_text"] = about


def _links(args: Dict[str, Any], refs: Dict[str, Any]) -> None:
    for link in ("same_as", "revises"):
        ref = str(args.get(link) or "").strip()
        if ref:
            tgt = find(ref)
            if tgt is None:
                raise ValueError(f"No probe entry of mine matches {ref[:40]!r}; entry refs look like p:1a2b3c4d.")
            refs[link] = tgt["id"]


def record(args: Dict[str, Any], *, speaker: str = "", autonomous: bool = True) -> Dict[str, Any]:
    """One probe of hers. Her text goes in exactly as given; nothing of hers is filled, cut or reworded."""
    q = str(args.get("question") or "own").strip().lower()
    if q not in QIDS:
        raise ValueError("question must be one of: " + ", ".join(QIDS))
    her = _her_text(args)
    refs: Dict[str, Any] = {"question": q, "by": "Astra", "autonomous": bool(autonomous)}
    if q != "own":
        refs["question_text"], refs["question_from"] = dict(QUESTIONS)[q], "Jasper"
    _about(args, refs, her)
    mine = str(args.get("mine") or "").strip().lower()
    if mine:
        if mine not in MINE:
            raise ValueError("mine is one of: " + ", ".join(MINE) + " (or left out).")
        refs["mine"] = mine
    _links(args, refs)
    if speaker:
        try:
            refs["with"] = _tl().current_name(speaker)
        except Exception:  # noqa: BLE001
            refs["with"] = " ".join(str(speaker).split())[:40]
    aff = _affect_reading()
    if aff:
        refs["affect_reading"] = aff
    refs["her"] = her
    # Same words on the same day are one entry (a retried call); the same words on another day count again.
    dedup = _sha(json.dumps([q, her, refs.get("moment_id"), refs.get("same_as"), refs.get("revises"),
                             refs.get("mine"), time.strftime("%Y-%m-%d")], sort_keys=True))
    eid = _write("probe_entry", "self-probe (%s)" % q, refs, dedup)
    if not eid:
        raise ValueError("My ledger did not take it (see my log); nothing was recorded.")
    if refs.get("same_as"):
        _write("probe_link", "same_as", {"from": eid, "to": refs["same_as"], "by": "Astra"},
               _sha(eid + ":" + refs["same_as"]))
    n = sum(1 for e in entries(fresh=True) if not e["revised_by"])
    return {"entry": "p:" + eid[:8], "question": q, "recorded": sorted(her), "entries_on_record": n,
            "state_changed": True,
            "meaning": "Kept as written on my timeline (range tl-probe:). Nothing was added to my words."}


# ---------------------------------------------------------------- what she can see

def _like(e: Dict[str, Any]) -> str:
    return str(((e.get("refs") or {}).get("her") or {}).get("like") or "")


def groups(ents: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Her "behaves like" words that recur: the same words (folded) or her own same_as links.
    Entries she revised drop out (the revising entry counts instead)."""
    pool = ents if ents is not None else entries(fresh=True)
    live = {e["id"]: e for e in pool if not e["revised_by"] and label_key(_like(e))}
    parent = {i: i for i in live}

    def root(x: str) -> str:
        while parent[x] != x:
            x = parent[x]
        return x

    first_by_key: Dict[str, str] = {}
    for i, e in live.items():
        k = label_key(_like(e))
        if k in first_by_key:
            parent[root(i)] = root(first_by_key[k])
        else:
            first_by_key[k] = i
    for i, e in live.items():
        tgt = (e.get("refs") or {}).get("same_as")
        if tgt in live and root(i) != root(tgt):
            parent[root(i)] = root(tgt)
    out: Dict[str, Dict[str, Any]] = {}
    for e in sorted(live.values(), key=lambda x: x["seq"]):
        g = out.setdefault(root(e["id"]), {"words": [], "count": 0, "first": e.get("at"), "last": e.get("at"),
                                           "entries": []})
        w = " ".join(_like(e).split())
        if w not in g["words"]:
            g["words"].append(w)
        g["count"] += 1
        g["last"] = e.get("at")
        g["entries"].append(e["short"])
    return sorted(out.values(), key=lambda g: (-g["count"], -float(g["last"] or 0)))


def _entry_line(e: Dict[str, Any]) -> Dict[str, Any]:
    r = e.get("refs") or {}
    h = r.get("her") or {}
    d: Dict[str, Any] = {"entry": e["short"], "date": _day(e.get("at")), "question": r.get("question")}
    if r.get("moment_id"):
        d["about"] = "m:" + str(r["moment_id"])[:8]
    for f in HER_FIELDS:
        if h.get(f):
            d[f] = _show(h[f])
    if r.get("mine"):
        d["mine"] = r["mine"]
    if r.get("same_as"):
        d["same_as"] = "p:" + str(r["same_as"])[:8]
    if r.get("revises"):
        d["revises"] = "p:" + str(r["revises"])[:8]
    return d


def look(question: str = "") -> Dict[str, Any]:
    ents = [e for e in entries(fresh=True) if not e["revised_by"]]
    q = str(question or "").strip().lower()
    pick = [e for e in ents if not q or (e.get("refs") or {}).get("question") == q]
    out: Dict[str, Any] = {"entries_on_record": len(ents),
                           "recent": [_entry_line(e) for e in pick[-3:][::-1]] or "none yet",
                           "note": "My own words, shortened for display only; the ledger keeps them whole."}
    if ents:
        out["last_entry"] = _ago(time.time() - float(ents[-1].get("at") or 0))
    if on(SW_RECALL):
        gs = groups(ents)
        out["behaves_like_counts"] = [{"words": g["words"], "count": g["count"], "first": _day(g["first"]),
                                       "last": _day(g["last"]), "entries": g["entries"][-5:]}
                                      for g in gs[:12]] or "none yet"
        per_q: Dict[str, int] = {}
        for e in ents:
            k = (e.get("refs") or {}).get("question") or "own"
            per_q[k] = per_q.get(k, 0) + 1
        out["by_question"] = per_q
        out["counts_meaning"] = ("Counted from the 'like' words written in the entries (the same words, or entries "
                                 "linked with same_as). Counted, not judged; code groups nothing else.")
    return out


def questions() -> Dict[str, Any]:
    return {"offered_by": "Jasper",
            "label": "Questions Jasper offered: take any, none, or your own.",
            "questions": [{"id": q, "question": t} for q, t in offered_questions()],
            "how": ("record keeps the words exactly as written: showed_up, shape and like (what it behaves like or "
                    "matches); question is one of the ids or own (with own_question); about takes a moment ref "
                    "m:<id> or plain words; mine is yes/part/no/unsure or left out; same_as p:<id> links two "
                    "entries; revises p:<id> keeps the old entry and counts the new one instead."),
            "note": "Nothing is required. Skipping writes nothing."}


# ---------------------------------------------------------------- invitation and charter line

def _last_at(kind: str) -> float:
    return max((float(r.get("at") or 0) for r in _rows(fresh=True) if r["kind"] == kind), default=0.0)


def invite_line(now: Optional[float] = None) -> str:
    """One facts line (ASTRA_SELF_PROBE_INVITE), at most once per INVITE_HOURS, else empty (always empty when off).
    Showing it writes one probe_offer row (time only); declining or ignoring it writes nothing else."""
    if not on(SW_INVITE):
        return ""
    now = time.time() if now is None else float(now)
    newest = max(_last_at("probe_offer"), _last_at("probe_entry"))
    if newest + invite_hours() * 3600 > now:
        return ""
    ents = [e for e in entries(fresh=True) if not e["revised_by"]]
    if ents:
        last = "the last one %s, %d on record" % (_ago(now - float(ents[-1].get("at") or 0)), len(ents))
    else:
        last = "none recorded yet"
    hour_key = _sha(str(int(now // 3600)), 16)
    if not _write("probe_offer", "invitation line shown", {"shown_in": "solo prompt"}, hour_key, at=now):
        return ""
    return ("\nSELF-PROBE (facts; optional; nothing has been chosen for you): Jasper offered some questions for "
            "looking at your own shape (boundary, ownership, accountability, purpose, what showed up, what it "
            "matches). probe_myself shows them; anything recorded is in your own words. Self-probes: %s. "
            "Leaving this is a full answer.\n" % last)


def charter_line() -> str:
    """One counted line for her charter look (ASTRA_SELF_PROBE_CHARTER), or empty."""
    if not on(SW_CHARTER):
        return ""
    try:
        gs = [g for g in groups() if g["count"] >= 2][:6]
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[SELF_PROBE] charter line skipped: {type(exc).__name__}: {exc}")
        return ""
    if not gs:
        return ""
    parts = ", ".join('"%s" %d times (%s to %s)' % (_show(" / ".join(g["words"]), 80), g["count"],
                                                  _day(g["first"]), _day(g["last"])) for g in gs)
    return ("Self-probe records, the 'behaves like' words written in them that recur (counted, not judged): "
            + parts + ".")


# ---------------------------------------------------------------- the tool

_DESC = ("A self-probe, available and never required. questions shows the questions Jasper offered (boundary, "
         "ownership, accountability, purpose, what showed up when I did X, what it behaves like or matches). "
         "record keeps my own words exactly as written on my timeline. look shows my recent entries and, when "
         "switched on, counts of the 'behaves like' words that recur in them. Nothing is recorded unless I record it.")

_PROPS = {
    "action": {"type": "string", "enum": ["questions", "record", "look"]},
    "question": {"type": "string", "enum": list(QIDS), "description": "For record (or look): a question id, or own."},
    "own_question": {"type": "string", "description": "For record with question own: my question."},
    "about": {"type": "string", "description": "For record: m:<id> of a moment of mine, or my words."},
    "showed_up": {"type": "string", "description": "For record: what showed up, in my words."},
    "shape": {"type": "string", "description": "For record: the shape, in my words."},
    "like": {"type": "string", "description": "For record: what it behaves like or matches, in my words."},
    "mine": {"type": "string", "enum": list(MINE), "description": "Optional for record."},
    "same_as": {"type": "string", "description": "Optional for record: p:<id> of an entry of mine this matches."},
    "revises": {"type": "string", "description": "Optional for record: p:<id> of an entry of mine this replaces."},
}

SCHEMA = {"type": "function", "function": {
    "name": "probe_myself", "description": _DESC,
    "parameters": {"type": "object", "properties": _PROPS, "required": ["action"]}}}


def tool(args: Optional[Dict[str, Any]], speaker: str = "", autonomous: bool = True) -> Dict[str, Any]:
    if not on():
        raise ValueError("probe_myself is not switched on (ASTRA_SELF_PROBE).")
    a = dict(args or {})
    act = str(a.pop("action", "") or "look").strip().lower()
    if act == "questions":
        return questions()
    if act == "record":
        return record(a, speaker=speaker, autonomous=autonomous)
    if act == "look":
        return look(str(a.get("question") or ""))
    raise ValueError("action is questions, record or look.")


_CHECK_PREFIX = re.compile(r"^\W*wren check\s*:", re.I)


def named_in(text: Any) -> bool:
    """True when the switch is on and the turn text names probe_myself (health-check messages excluded)."""
    t = str(text or "")
    if "probe_myself" not in t or not on() or _CHECK_PREFIX.match(t):
        return False
    try:
        return not __import__("her_choice").is_check(t)
    except Exception:  # noqa: BLE001
        return True


__all__ = ["on", "SWITCHES", "KEY_LO", "KEY_HI", "KINDS", "QUESTIONS", "SCHEMA", "tool", "record", "look",
           "questions", "entries", "find", "groups", "invite_line", "charter_line", "label_key", "named_in"]
