"""reflection.py -- my reflection loop, v1 (staged 16 Oct 2026).

While I rest (a thermal night) or as I lie down to sleep, I look back over
what happened since my last look: my research calls (searches, experiments,
tool calls: useful, empty or failed), my conversations and the answers to my
questions, what I watched, the games I played, what I painted, my diary.
Surprises come first: timeouts, failed predictions, corrections.

From them I draft one-sentence rules, lessons and relationships, each linked
to the moments that are its evidence. A draft is KEPT when it has two or more
supporting moments, or one direct correction from someone I trust
(ASTRA_TIMELINE_LESSON_FROM, by people-page main name). A single weak source
is not dropped (the stopped-clock principle: a broken clock is right twice a
day): it is kept with a low score and is never promoted until more evidence
arrives. A draft can never silently contradict a rule I keep: it is rejected
with the reason, unless a trusted correction contradicts it, in which case
the old rule is RETIRED with the reason. Nothing is ever deleted.

Every rule carries helped / broken counts from later evidence. The best ones
(score and relevance, at most ASTRA_REFLECT_TOP per task, default 10) are
promoted into my research prompt and into a before-choice check that runs
before an EXPERIMENT. A rule broken more often than it helped is retired.

Store: my own continuity ledger, through continuity_ledger.append (append-only,
hash-chained), as event_type 'moment' under its own dedup range 'tl-reflect:'
(so the ordinary recall window never fills up with them), three new kinds: 'rule' (a kept or weak item), 'rule_event' (support,
helped, broken, promoted, demoted, retired, claimed) and 'reflection' (one per
pass, with its log line and cursor). Current state is a fold of those events.
They never appear in the ordinary recall lines; they are shown only in
their own section.

Switches (default 0 / unset = exactly the old behaviour; 1 = on):
  ASTRA_REFLECT_LOOP     passes run during a thermal night and at chosen sleep
                         (dream.py); ledger kinds rule / rule_event / reflection
  ASTRA_REFLECT_RECALL   "RULES I KEEP" in my research prompt (timeline.research_block)
                         and the before-choice check before EXPERIMENT (dream_exec)
  ASTRA_REFLECT_PAGE     read-only /rules page and /api/rules (reflect_api.py)
  ASTRA_REFLECT_CLAIMS   predictions also go on my open-claims board as
                         hypotheses (paper.Paper.add_claim), at most 1 per pass
  ASTRA_REFLECT_SUPERSEDE  (reflect-fix, 16 Oct) a trusted lesson is tagged by what
                         it is about (whole words of what I was told, never a word
                         from an aside, my own reply or a project title); its rule
                         says its real point (not a claim it takes back), carries
                         the lesson id, and a later correction RETIRES (with the
                         reason, nothing deleted) every rule that still asserts what
                         it took back, and merges near-duplicates of the same lesson
                         into one; a cause is linked to runs only when the evidence
                         names them or their recorded order is past the limit;
                         reconcile() applies this once to the rules I already keep
Knobs: ASTRA_REFLECT_EVERY_MIN (30), ASTRA_REFLECT_FIRST_HOURS (48),
  ASTRA_REFLECT_MODEL_CALLS (2, per pass, sleep or cool only),
  ASTRA_REFLECT_MODEL_MAX_C (75), ASTRA_REFLECT_MAX_DRAFTS (12),
  ASTRA_REFLECT_TOP (10), ASTRA_REFLECT_PROMOTE_MIN (0.5),
  ASTRA_REFLECT_RECALL_CHARS (1400).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
from contextlib import closing
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

try:
    from log import get_logger
    log = get_logger("REFLECT")
except Exception:  # noqa: BLE001  (tests outside the app)
    import logging
    log = logging.getLogger("REFLECT")

SW_LOOP = "ASTRA_REFLECT_LOOP"
SW_RECALL = "ASTRA_REFLECT_RECALL"
SW_PAGE = "ASTRA_REFLECT_PAGE"
SW_CLAIMS = "ASTRA_REFLECT_CLAIMS"
SW_SUPERSEDE = "ASTRA_REFLECT_SUPERSEDE"
SW_EXP_RECALL = "ASTRA_EXPERIMENT_RECALL"   # continuity P4 (17 Oct): my last runs of the same EXPERIMENT, before it runs
KINDS = ("rule", "rule_event", "reflection")
EVENT_TYPE, PRODUCER = "moment", "reflection"
KEY_LO, KEY_HI = "tl-reflect:", "tl-reflect;"     # my own range: never inside timeline.moments()
CONTEXTS = ("thermal_rest", "sleep")

ROOT = os.path.dirname(os.path.abspath(__file__))
_LOCK = threading.RLock()
_CACHE: Dict[str, Any] = {"at": 0.0, "state": None}

QUESTIONS = {
    "research": "What did I expect, and what did I actually find?",
    "conversation": "What did this person show me about the world, about themselves, or about me?",
    "watch": "What happened, why did it matter, and what does it remind me of?",
    "game": "What worked, and what will I try next?",
    "painting": "What did I mean, what came out, and how did it feel?",
    "diary": "What changed in me?",
}


def opt_in(switch: str) -> bool:
    return os.environ.get(switch, "0").strip() == "1"


def _num(env: str, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(os.environ.get(env, "") or default)))
    except ValueError:
        return float(default)


def _sha(text: str, n: int = 10) -> str:
    return hashlib.sha256(str(text).encode("utf-8", "replace")).hexdigest()[:n]


def _clip(text: Any, n: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: max(0, n - 3)].rstrip() + "..."


def _shown(text: Any, n: int) -> str:
    """A rule as RULES I KEEP shows it. ASTRA_VERDICT_SAYS_CUT (cut_both.py) off: exactly _clip. On: a rule that
    does not fit keeps its head and tail, no longer than before, and says how much is gone; the whole rule is in
    my ledger. (_clip itself stays as it was: _true_author and the rule store use it.)"""
    import cut_note  # noqa: PLC0415
    s = " ".join(str(text or "").split())
    if not cut_note.on() or len(s) <= n:
        return _clip(text, n)
    return __import__("cut_both").fit(s, n, "continuity_ledger.sqlite3", "ledger")


def _tl():
    import timeline  # noqa: PLC0415
    return timeline


def _hhmm(ts: Any) -> str:
    try:
        return time.strftime("%d %b %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError, OverflowError):
        return "?"


# ---------------------------------------------------------------- my own store (fold of ledger events)

def _own_rows() -> List[Dict[str, Any]]:
    """My reflection moments, oldest first, from their own dedup range of the ledger."""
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


def _base(item: Dict[str, Any]) -> float:
    src = item.get("source")
    if src == "correction":
        return 0.8
    if item.get("support", 0) >= 2:
        return min(0.7, 0.5 + 0.05 * (int(item.get("support", 0)) - 2))
    return 0.2                                   # stopped clock: a single weak source, kept low


def score(item: Dict[str, Any]) -> float:
    s = _base(item) + 0.05 * int(item.get("helped", 0)) - 0.15 * int(item.get("broken", 0))
    return round(max(0.0, min(1.0, s)), 3)


def weak(item: Dict[str, Any]) -> bool:
    return item.get("source") != "correction" and int(item.get("support", 0)) < 2


def state(fresh: bool = False) -> Dict[str, Any]:
    """{'items': {item_id: item}, 'passes': [reflection moments]} folded from my ledger."""
    with _LOCK:
        if not fresh and _CACHE["state"] is not None and time.time() - _CACHE["at"] < 30.0:
            return _CACHE["state"]
    items: Dict[str, Dict[str, Any]] = {}
    passes: List[Dict[str, Any]] = []
    for m in _own_rows():
        r = m.get("refs") or {}
        if m["kind"] == "reflection":
            passes.append(m)
        elif m["kind"] == "rule":
            it = dict(r)
            it.update(text=m.get("what", ""), moment=m["id"], at=m.get("at"), helped=0, broken=0,
                      status="active", promoted=False, events=[], evidence=list(r.get("evidence") or []),
                      support=int(r.get("support") or len(r.get("evidence") or [])))
            items[str(r.get("item_id"))] = it
        elif m["kind"] == "rule_event":
            it = items.get(str(r.get("item_id")))
            if it is None:
                continue
            e = r.get("event")
            it["events"].append({"event": e, "at": m.get("at"), "reason": r.get("reason"),
                                 "evidence": r.get("evidence") or [], "moment": m["id"]})
            if e == "support":
                new = [x for x in (r.get("evidence") or []) if x not in it["evidence"]]
                it["evidence"].extend(new)
                it["support"] = int(it.get("support", 0)) + len(new)
            elif e == "helped":
                if opt_in(SW_SPECIFIC_CREDIT) and not _specific_helped(it, r.get("reason")):
                    it["helped_unspecific"] = int(it.get("helped_unspecific", 0)) + 1
                else:
                    it["helped"] += 1
            elif e == "broken":
                it["broken"] += 1
            elif e == "promoted":
                it["promoted"] = True
            elif e == "demoted":
                it["promoted"] = False
            elif e == "retired":
                it["status"], it["promoted"], it["retired_reason"] = "retired", False, r.get("reason")
            elif e == "claimed":
                it["claim_id"] = r.get("claim_id")
    for it in items.values():
        it["score"], it["weak"] = score(it), weak(it)
    st = {"items": items, "passes": passes}
    with _LOCK:
        _CACHE.update(at=time.time(), state=st)
    return st


def _write(kind: str, what: str, refs: Dict[str, Any], dedup: str, at: Optional[float] = None) -> Optional[str]:
    """Append one reflection moment through continuity_ledger.append (append-only, hash-chained).
    Returns its id when newly written; '' when that exact key is already in my ledger; None when
    the switch is off or the ledger refused (logged, never silent)."""
    if not opt_in(SW_LOOP):
        return None
    if kind not in KINDS:
        raise ValueError(f"unknown reflection kind {kind!r}")
    tl = _tl()
    key = KEY_LO + kind + ":" + dedup
    try:
        if tl.find_by_key(key):
            return ""
    except sqlite3.Error as exc:
        log.warning(f"[REFLECT] dedup lookup failed, appending anyway: {exc}")
    import evidence_contract as ec  # noqa: PLC0415
    when = float(at) if isinstance(at, (int, float)) else time.time()
    payload = {"kind": kind, "what": _clip(what, 900), "at": round(when, 3),
               "name": str(refs.get("item_id") or "")[:80] or None,
               "outcome": str(refs.get("status") or refs.get("event") or "")[:40] or None,
               "refs": json.loads(json.dumps(refs, default=str))}
    env = ec.envelope(EVENT_TYPE, payload, producer_id=PRODUCER, source_category="native_inference",
                      observed_time=when, dedup_key=key, evidence_ids=[])
    try:
        receipt = tl._ledger().append(env)
    except Exception as exc:  # noqa: BLE001  (paused storage, locked file, bad event)
        log.warning(f"[REFLECT] {kind} not written ({type(exc).__name__}: {exc}): {_clip(what, 120)}")
        return None
    _invalidate()
    if receipt.get("accepted"):
        return env["event_id"]
    if receipt.get("duplicate"):
        return ""
    log.warning(f"[REFLECT] {kind} refused by the ledger: {receipt.get('reason')}")
    return None


def _event(item_id: str, event: str, *, reason: str = "", evidence: Iterable[str] = (),
           key: str = "", extra: Optional[Dict[str, Any]] = None) -> Optional[str]:
    ev = [str(x) for x in evidence]
    refs = {"item_id": item_id, "event": event, "reason": _clip(reason, 300), "evidence": ev[:24]}
    refs.update(extra or {})
    what = f"r:{item_id[:8]} {event}" + (f": {_clip(reason, 200)}" if reason else "")
    return _write("rule_event", what, refs, f"{item_id}:{event}:{key or _sha('|'.join(ev) + reason, 12)}")


# ---------------------------------------------------------------- gathering

_STOP = set("""test tests testing validate validation valid check checks high extreme safeguard
safe run runs experiment experiments curio compare compared with from that this what when then
than into over under about between dims dim value values result results data plot draw make new
first second third final quick simple basic main step steps order orders point points""".split())
_SIZE_WORDS = ("high", "extreme", "large", "huge", "big", "deep", "max", "stress", "full")
_TIMEOUT = re.compile(r"timed out|time ?out|hung past|process killed", re.I)


def _tokens(text: str) -> List[str]:
    out = []
    for t in re.split(r"[^A-Za-z]+", str(text or "").lower()):
        if t.endswith("s") and len(t) > 4:
            t = t[:-1]
        if len(t) >= 4 and t not in _STOP:
            out.append(t)
    return out


def _speaker(m: Dict[str, Any]) -> str:
    r = m.get("refs") or {}
    who = r.get("speaker") or r.get("said_as") or ""
    if not who and m.get("kind") == "ask":
        mm = re.match(r"\s*(\w+) answered", str(r.get("how") or ""))
        who = mm.group(1) if mm else ""
    try:
        return _tl().current_name(who) if who else ""
    except Exception:  # noqa: BLE001
        return str(who)


def _classify(m: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    k, what, out = m.get("kind"), str(m.get("what") or ""), m.get("outcome")
    e = {"id": m.get("id"), "at": float(m.get("at") or 0), "kind": k, "name": m.get("name") or "",
         "text": what, "person": "", "surprise": None, "status": "", "exp": "research",
         "project": ((m.get("project") or {}).get("title") or ""), "refs": m.get("refs") or {}}
    if k == "result":
        e["status"] = "empty" if "printed no number" in what else "useful"
    elif k == "trial":
        e["status"] = "failed"
        e["surprise"] = "timeout" if _TIMEOUT.search(what) else "failure"
    elif k == "search":
        e["status"] = "useful" if out == "found" else "empty"
        e["surprise"] = None if out == "found" else "empty"
    elif k in ("forge", "verify", "cite", "record"):
        e["status"] = "failed" if out in ("refused",) else "useful"
        e["surprise"] = "refused" if out == "refused" else None
    elif k == "judgment":
        e["status"] = str(out or "")
    elif k == "chat":
        e["exp"], e["person"] = "conversation", _speaker(m)
        said = what.split('" -- I answered', 1)[0]
        try:
            if _tl()._CORRECTION.search(said):
                e["surprise"] = "correction"
        except Exception:  # noqa: BLE001
            pass
    elif k == "lesson":
        e["exp"], e["person"] = "conversation", _speaker(m)
        e["surprise"] = "correction"
    elif k == "ask":
        if out != "resolved":
            return None                              # my own open question: no experience yet
        e["exp"], e["person"] = "conversation", _speaker(m)
    elif k == "diary":
        e["exp"] = "diary"
    elif k == "note":
        e["status"] = str(out or "")
    else:
        return None                                  # project_start / close / handoff: context only
    return e


def _external(since: float, limit: int = 40) -> List[Dict[str, Any]]:
    """Read-only looks at my other stores: games, paintings, watched videos, tool calls."""
    out: List[Dict[str, Any]] = []
    ws = os.path.join(ROOT, "astra_workspace")
    # games: one experience per game (seed), from the move log's tail
    try:
        p = os.path.join(ws, "games", "moves.jsonl")
        if os.path.isfile(p):
            with open(p, "rb") as fh:
                fh.seek(max(0, os.path.getsize(p) - 400_000))
                tail = fh.read().decode("utf-8", "replace").splitlines()[1:]
            games: Dict[str, Dict[str, Any]] = {}
            for ln in tail:
                try:
                    mv = json.loads(ln)
                    ts = float(mv.get("ts") or 0)
                except (ValueError, TypeError):
                    continue
                if ts <= since:
                    continue
                key = f"{mv.get('game')}:{mv.get('seed')}"
                g = games.setdefault(key, {"game": str(mv.get("game") or "game"), "acts": [], "outcome": "", "at": ts})
                g["acts"].append(str(mv.get("action") or "")[:40])
                g["at"] = ts
                if mv.get("outcome") in ("won", "lost", "abandoned", "drawn"):
                    g["outcome"] = mv.get("outcome")
            for key, g in list(games.items())[-limit:]:
                out.append({"id": "x:game:" + key, "at": g["at"], "kind": "game", "exp": "game",
                            "name": g["game"], "text": f"{g['game']} {g['outcome'] or 'unfinished'} after "
                            f"{len(g['acts'])} moves", "person": "", "status": g["outcome"] or "unfinished",
                            "surprise": "lost" if g["outcome"] == "lost" else None, "project": "",
                            "refs": {"considered": sum(1 for a in g["acts"] if a.startswith("consider"))}})
    except OSError as exc:
        log.debug(f"[REFLECT] games not read: {exc}")
    # paintings: the saved files (title is in the name)
    try:
        d = os.path.join(ws, "brush", "paintings")
        if os.path.isdir(d):
            files = sorted(f for f in os.listdir(d) if f.lower().endswith(".png"))
            for f in files[-limit:]:
                at = os.path.getmtime(os.path.join(d, f))
                if at <= since:
                    continue
                title = re.sub(r"^\d{8}_\d{6}_", "", f[:-4]).replace("_", " ")
                out.append({"id": "x:painting:" + f, "at": at, "kind": "painting", "exp": "painting",
                            "name": title, "text": f"painted '{title}'", "person": "", "status": "saved",
                            "surprise": None, "project": "", "refs": {}})
    except OSError as exc:
        log.debug(f"[REFLECT] paintings not read: {exc}")
    # watched videos
    try:
        p = os.path.join(ROOT, "watch_video_entries.jsonl")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                for ln in fh.read().splitlines()[-limit:]:
                    try:
                        w = json.loads(ln)
                        at = float(w.get("last_watched") or 0)
                    except (ValueError, TypeError):
                        continue
                    if at <= since:
                        continue
                    out.append({"id": "x:watch:" + _sha(w.get("video_key"), 12), "at": at, "kind": "watch",
                                "exp": "watch", "name": _clip(w.get("title"), 120),
                                "text": f"watched '{_clip(w.get('title'), 120)}'", "person": "",
                                "status": "watched", "surprise": None, "project": "", "refs": {}})
    except OSError as exc:
        log.debug(f"[REFLECT] watch records not read: {exc}")
    # tool calls in my quiet turns (useful / failed)
    try:
        import turn_journal  # noqa: PLC0415
        for rec in turn_journal.recent(60) or []:
            at = float(rec.get("at") or 0)
            if at <= since or not isinstance(rec.get("receipts"), list):
                continue
            for i, r in enumerate(rec["receipts"][:12]):
                if not isinstance(r, dict):
                    continue
                name = str(((r.get("call") or {}).get("name")) or "tool")
                ok = r.get("success") is not False
                out.append({"id": f"x:turn:{str(rec.get('id'))[:12]}:{i}", "at": at, "kind": "tool",
                            "exp": "research", "name": name,
                            "text": f"tool {name} " + ("worked" if ok else "failed: " + _clip(r.get("error"), 160)),
                            "person": "", "status": "useful" if ok else "failed",
                            "surprise": None if ok else "failure", "project": "", "refs": {}})
    except Exception as exc:  # noqa: BLE001
        log.debug(f"[REFLECT] tool receipts not read: {exc}")
    # ASTRA_TASK_LESSON_BACK (task loop, 17 Oct 2026): a checked task outcome is an experience, so a
    # pass or a failed check can become a new lesson. Unverified finishes carry no evidence and are skipped.
    if opt_in("ASTRA_TASK_LESSON_BACK"):
        try:
            import activities  # noqa: PLC0415
            for it in activities.listing():
                for a in (it.get("attempts") or [])[-6:]:
                    at = float(a.get("at") or 0)
                    v = a.get("verdict")
                    if at <= since or v not in ("pass", "fail"):
                        continue
                    title = _clip(it.get("title"), 80)
                    out.append({"id": f"x:task:{str(it.get('id'))[:12]}:{a.get('revision')}", "at": at,
                                "kind": "tool", "exp": "research", "name": "activity " + title,
                                "text": f"task '{title}' check " + ("held" if v == "pass"
                                                                    else "failed: " + _clip(a.get("outcome"), 160)),
                                "person": "", "status": "useful" if v == "pass" else "failed",
                                "surprise": None if v == "pass" else "failure", "project": "",
                                "refs": {"activity": it.get("id"), "lesson_ref": it.get("lesson_ref") or ""}})
        except Exception as exc:  # noqa: BLE001
            log.debug(f"[REFLECT] task outcomes not read: {exc}")
    return out


def gather(since: float, *, external: bool = True) -> List[Dict[str, Any]]:
    tl = _tl()
    exps = [e for e in (_classify(m) for m in tl.moments(fresh=True)
                        if float(m.get("at") or 0) > since) if e]
    if external:
        exps += _external(since)
    rank = {"correction": 0, "timeout": 1, "broken_prediction": 1, "failure": 2, "refused": 3,
            "lost": 4, "empty": 5}
    exps.sort(key=lambda e: (rank.get(e.get("surprise") or "", 9), e["at"]))   # surprises first
    return exps


def _topics(exps: List[Dict[str, Any]], known: Iterable[str] = ()) -> None:
    """Give every experience one topic: its most-shared name word (else project word).
    Topics of rules I already keep count too, so a later lesson can find its rule."""
    count: Dict[str, int] = {}
    for t in known:
        if t:
            count[str(t)] = count.get(str(t), 0) + 1
    for e in exps:
        if e["exp"] == "research":
            for t in set(_tokens(e["name"])):
                count[t] = count.get(t, 0) + 1
    sup = opt_in(SW_SUPERSEDE)
    for e in exps:
        if e["exp"] == "research":
            cands = _tokens(e["name"]) or ([] if sup else [t for t in _tokens(e["project"]) if t in count])
        else:
            body = _told(e["text"]) if (sup and e.get("kind") == "lesson") else e["text"]
            cands = [t for t in _tokens(body) if t in count]
            if cands:
                freq: Dict[str, int] = {}
                for t in cands:
                    freq[t] = freq.get(t, 0) + 1
                cands = sorted(freq, key=lambda t: (-freq[t], -count.get(t, 0)))
        e["topic"] = (max(cands, key=lambda t: (count.get(t, 0), -cands.index(t))) if e["exp"] == "research"
                      and cands else (cands[0] if cands else ""))


# ---------------------------------------------------------------- drafting

_LIMIT = [re.compile(r"\border\s*(?:of\s*)?(\d+)\s*(?:to|-|\u2013|or)\s*(\d+)", re.I),
          re.compile(r"\border\s*(?:<=|\u2264|up to|at most|no more than|below)\s*(\d+)", re.I)]
_CAUSE = re.compile(r"\b(?:so|because|makes|means|therefore|which is why|can never|never)\b", re.I)
_DO = re.compile(r"^\s*(?:please\s+)?(use|keep|try|run|avoid|stop|don't|do not|stick to|check)\b", re.I)
_NEG = re.compile(r"\b(?:never|can'?t|cannot|won'?t|time[sd]? out|timed out|fail\w*|avoid|don'?t|hang\w*)\b", re.I)
_POS = re.compile(r"\b(?:work(?:s|ed)?|finish(?:es|ed)? fine|succeed\w*|safe|completed?)\b", re.I)


def polarity(text: str) -> int:
    t = str(text or "")
    return -1 if _NEG.search(t) else (1 if _POS.search(t) else 0)


def _limit_from(text: str) -> Optional[int]:
    for rx in _LIMIT:
        m = rx.search(text or "")
        if m:
            return int(max(int(g) for g in m.groups() if g))
    return None


# ---- ASTRA_REFLECT_SUPERSEDE helpers (used only when the switch is on)

_RETRACT = re.compile(r"\b(?:(?:a )?correction to what I (?:told|said)|what I told you|I (?:said|told you)(?: that)?|"
                      r"I was wrong(?: about| that)?)\b", re.I)
_CLAIMS_RX = [re.compile(r"\bI said(?: that)?\s+(.+?)(?:,\s*but\b|;|\.(?:\s|$)|$)", re.I),
              re.compile(r"\bI told you that\s+(.+?)(?:,\s*but\b|;|\.(?:\s|$)|$)", re.I)]
_FLOOR = [re.compile(r"\b(?:time ?outs?|timed out)\b[^.;]{0,60}?\border\s*(\d{1,4})\s*(?:or more|or above|and above|or higher|\+)", re.I),
          re.compile(r"\border\s*(\d{1,4})\s*(?:or more|and above|or higher|\+)[^.;]{0,40}?\b(?:time[sd]? out|timed out|hang)", re.I)]
_POINT = re.compile(r"\b(?:the real point|the point is|the real problem|real reason|because|grows?|so each)\b", re.I)
_FACT = re.compile(r"\d[^.;]*\b(?:finished|finish|timed out|timeouts?|time out)\b|\b(?:finished|timed out|timeouts?)\b[^.;]*\d", re.I)
_CHECKS = re.compile(r"[^,;.]*\b(?:for checks|is plenty|are plenty)\b[^,;.]*", re.I)


def corrects_earlier(told: str) -> bool:
    """A lesson that takes back something said before ("A correction to what I told you: I said ...")."""
    t = str(told or "")
    try:
        corr = bool(_tl()._CORRECTION.search(t))
    except Exception:  # noqa: BLE001
        corr = "correction" in t.lower()
    return corr and bool(_RETRACT.search(t))


def retracted_claim(told: str) -> str:
    """The claim a correction takes back ("high-order Koch can never finish"), or ''."""
    if not corrects_earlier(told):
        return ""
    for rx in _CLAIMS_RX:
        m = rx.search(str(told or ""))
        if m and m.group(1).strip(" .\"':"):
            return m.group(1).strip(" .\"':")
    return ""


def _claim_tokens(claim: str) -> set:
    keep = {"never", "finish", "always", "cannot", "cap", "limit"}
    out = set(_tokens(claim))
    out |= {t for t in re.split(r"[^a-z]+", str(claim or "").lower()) if t in keep}
    return out


def asserts(text: str, claim: str) -> bool:
    """Does this rule text still assert the claim (not merely quote it being taken back)?"""
    ct = _claim_tokens(claim)
    if len(ct) < 2 or _RETRACT.search(str(text or "")):
        return False
    tt = set(_tokens(text)) | {t for t in re.split(r"[^a-z]+", str(text or "").lower())}
    return ct <= tt


def _fail_floor(told: str) -> Optional[int]:
    for rx in _FLOOR:
        m = rx.search(str(told or ""))
        if m:
            return int(m.group(1))
    return None


def limit_v2(told: str) -> Optional[int]:
    """The highest order that stays within the rule: below the first order that timed out
    when the lesson says so, else the stated range."""
    f = _fail_floor(told)
    return (f - 1) if f is not None else _limit_from(told)


def _orders_strict(text: str) -> List[int]:
    """Orders actually recorded (order=N, koch(N)); a point count n=500 is not an order."""
    t = str(text or "")
    nums = [int(x) for x in re.findall(r"(?<![A-Za-z])order[\s=:_]*(\d{1,4})(?!\d)", t, re.I)]
    nums += [int(x) for x in re.findall(r"\b\w*koch\w*\(\s*(?:order\s*=\s*)?(\d{1,4})\b", t, re.I)]
    return nums


def lesson_sentence_v2(told: str, topic: str) -> str:
    """The lesson's real point, its facts and its advice, in my words; never a claim it takes back."""
    tl = _tl()
    sents = [s.strip() for s in tl._sentences(told) if s.strip()]
    ok = [s for s in sents if not _RETRACT.search(s)]
    def about(s):
        low = s.lower()
        return topic in _tokens(s) or "order" in low or "4^n" in low
    point = next((s for s in ok if _POINT.search(s) and _CAUSE.search(s) and about(s)), "") or \
        next((s for s in ok if _CAUSE.search(s) and about(s)), "")
    fact = next((s for s in ok if s != point and _FACT.search(s) and about(s)), "")
    do = next((s for s in ok if _DO.search(s)), "")
    if not do:
        m = next((_CHECKS.search(s) for s in ok if _CHECKS.search(s)), None)
        do = m.group(0).strip(" ,") if m else ""
        do = re.sub(r"^\s*and\s+", "", do, flags=re.I)
    parts = []
    for i, p in enumerate((point, fact, do)):
        p = re.sub(r"^\s*please\s+", "", str(p or ""), flags=re.I).split(";", 1)[0].rstrip(" .")
        if i and re.match(r"^[^:;]{0,48}:\s+\S", p) and not re.match(r"^\w+_\w", p):
            p = p.split(":", 1)[1].strip()          # "Astra, quick correction from Wren: ..." -> the fact itself
        if not p or any(p in q for q in parts):
            continue
        p = re.sub(r"\byour\b", "my", p)
        p = re.sub(r"\byou\b", "I", p)
        parts.append(p if not parts else p[:1].lower() + p[1:])
    if not parts:
        return _clip(re.sub(r"\byour\b", "my", told), 220).rstrip(" .") + "."
    return "; ".join(parts) + "."


def _similar(a: str, b: str) -> float:
    ta, tb = set(_tokens(a)), set(_tokens(b))
    return len(ta & tb) / max(1, len(ta | tb))


def _told(lesson_text: str) -> str:
    t = str(lesson_text or "")
    t = re.sub(r"^\s*\w[\w ]{0,30} told me:\s*", "", t)
    return t.split(" | I said:", 1)[0]


def _lesson_sentence(told: str, topic: str) -> str:
    tl = _tl()
    sents = [s.strip() for s in tl._sentences(told) if s.strip()]
    cause = next((s for s in sents if _CAUSE.search(s) and (topic in s.lower() or "order" in s.lower())), "")
    do = next((s for s in sents if _DO.search(s)), "")
    if cause:
        cause = cause.split(";", 1)[0].rstrip(" .")
    if do:
        do = re.sub(r"^\s*please\s+", "", do, flags=re.I).rstrip(" .")
        do = do[:1].lower() + do[1:]
    if cause and do:
        return f"{cause}; {do}."
    return (cause or do or _clip(told, 220)).rstrip(" .") + "."


def _orders(text: str) -> List[int]:
    t = str(text or "")
    nums = [int(x) for x in re.findall(r"(?<![A-Za-z])order[\s=:_]*(\d{1,4})(?!\d)", t, re.I)]
    nums += [int(x) for x in re.findall(r"\b\w*koch\w*\(\s*(?:order\s*=\s*)?(\d{1,4})\b", t, re.I)]
    nums += [int(x) for x in re.findall(r"\bn\s*=\s*(\d{2,6})\b", t)]
    nums += [int(x) for x in re.findall(r"(?:^|_)n(\d{2,6})(?:_|$)", t)]
    return nums


def _over(item: Dict[str, Any], name: str, text: str) -> bool:
    """Is this run what the rule warns about (past its order limit, or named like the runs that hung)?"""
    lim = item.get("limit")
    if lim is not None and any(n > int(lim) for n in _orders(name + " " + text)):
        return True
    toks = set(re.split(r"[^a-z0-9]+", str(name or "").lower()))
    marks = set(item.get("markers") or [])
    if marks & toks:
        return True
    return (any(re.fullmatch(r"n\d{3,}", m) for m in marks)
            and any(re.fullmatch(r"n\d{3,}", t) for t in toks))


# ASTRA_REFLECT_SPECIFIC_CREDIT (Wren for Jasper, 30 Nov 2026; only "1" turns it on; 0 = counted as before).
# Before: a rule that predicts failure for a topic got "helped" for EVERY later failed run whose name or text
# merely contained the topic word (e.g. topic "astra", "debug", "file"), and a marker-only rule got "helped" for
# every unrelated run that finished ("kept within the rule"). Stored messages kept as rules reached 288/0 and
# 275/0 that way. On: helped counts only when the run is what the rule is about (past its order limit, or named
# like the runs it warns about) or, for "kept within the rule", when the rule has an order limit and the run
# states its order. A task made from the rule that passed its check still counts. Nothing is deleted: the old
# events stay in my ledger; the ones that are not specific are folded as helped_unspecific instead.
SW_SPECIFIC_CREDIT = "ASTRA_REFLECT_SPECIFIC_CREDIT"
_SAYS = " as the rule says"
_KEPT = " kept within the rule and finished"


def _specific_helped(it, reason):
    r = str(reason or "")
    if r.endswith(_SAYS):
        name = r[:-len(_SAYS)].rsplit(" ", 1)[0]
        return _over(it, name, "")
    if r.endswith(_KEPT):
        name = r[:-len(_KEPT)]
        return it.get("limit") is not None and bool(_orders(name))
    return True


def _item_id(kind: str, topic: str, person: str, extra: str = "") -> str:
    return "r" + _sha(f"{kind}|{topic}|{person}|{extra}", 9)


def _lesson_drafts(teach: List[Dict[str, Any]], topic: str, fails: List[Dict[str, Any]],
                   tos: List[Dict[str, Any]], markers: List[str]) -> List[Dict[str, Any]]:
    """ASTRA_REFLECT_SUPERSEDE: one rule from the NEWEST trusted lesson on this subject (an older
    lesson it takes back is not its evidence), and a cause link only to runs the evidence supports."""
    teach = sorted(teach, key=lambda e: e["at"])
    last = teach[-1]
    told = _told(last["text"])
    claim = retracted_claim(told)
    taken_back = [e["id"] for e in teach[:-1]] if claim else []
    keep = [e["id"] for e in teach if e["id"] not in taken_back]
    lim = limit_v2(told)
    floor = _fail_floor(told)
    if lim is not None:
        markers = []                               # the lesson names the limit: an order, not a run name
    pol = polarity(lesson_sentence_v2(told, topic))
    predicts = ("timeout" if (tos or floor is not None or _TIMEOUT.search(told)) else
                ("success" if pol > 0 and not fails else "failure"))
    names = sorted({e["name"] for e in fails if e["name"]})
    ev = keep + [e["id"] for e in fails]
    base = {"experience": "research", "topic": topic, "person": last["person"], "source": "correction",
            "limit": lim, "markers": markers, "predicts": predicts, "question": QUESTIONS["research"],
            "lesson": last["id"], "supersedes": taken_back, "retracts": claim}
    out = [dict(base, item_id=_item_id("rule", topic, "", "lesson:" + str(last["id"])[:12]), type="rule",
                text=_clip(f"{topic}: " + lesson_sentence_v2(told, topic), 300), evidence=ev,
                found=f"{len(fails)} {topic} run(s) failed ({', '.join(names[:4]) or 'none'})")]
    if fails:
        sents = [s for s in _tl()._sentences(told) if s.strip() and not _RETRACT.search(s)]
        cause = next((s for s in sents if _CAUSE.search(s) and (topic in _tokens(s) or "order" in s.lower())), "")
        cause = cause.split(";", 1)[0].strip().rstrip(".")
        hit = tos or fails
        low = told.lower()
        linked = [e for e in hit if (e["name"] and e["name"].lower() in low) or
                  (lim is not None and any(n > int(lim) for n in _orders_strict(e["name"] + " " + e["text"])))]
        if cause and linked:
            hn = sorted({e["name"] for e in linked if e["name"]})
            verb = "timed out" if tos else "failed"
            pred = (f"A {topic} run above order {lim} will time out at 60 s." if lim is not None and tos else
                    f"Another {topic} run like {hn[0]} will {'time out' if tos else 'fail'}.")
            out.append(dict(base, item_id=_item_id("relationship", topic, "", "cause:" + str(last["id"])[:12]),
                            type="relationship", evidence=keep + [e["id"] for e in linked], prediction=pred,
                            text=_clip(f"{cause} -> that is why {len(linked)} {topic} run(s) {verb} "
                                       f"({', '.join(hn[:4])}). Prediction: {pred}", 300),
                            link={"a": cause, "b": f"{topic} runs {'time out' if tos else 'fail'}", "how": "causes",
                                  "routes": len(hn), "alike": hn,
                                  "support": "named in the lesson or recorded order past the limit"}))
    return out


def draft(exps: List[Dict[str, Any]], *, model: Optional[Callable[[str], str]] = None,
          model_calls: int = 0, known_topics: Iterable[str] = ()) -> Tuple[List[Dict[str, Any]], int]:
    """Drafts (not yet checked) from one pass's experiences. Returns (drafts, model calls used)."""
    tl = _tl()
    sup = opt_in(SW_SUPERSEDE)
    _topics(exps, known_topics)
    used_lessons: set = set()
    drafts: List[Dict[str, Any]] = []
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for e in exps:
        key = (e["exp"], e["person"] if e["exp"] == "conversation" else e.get("topic", ""))
        groups.setdefault(key, []).append(e)
    lessons = [e for e in exps if e["kind"] == "lesson"]
    timeout_topics: Dict[str, List[Dict[str, Any]]] = {}
    # research: one group per topic
    for (exp, topic), es in groups.items():
        if exp != "research" or not topic:
            continue
        fails = [e for e in es if e.get("surprise") in ("timeout", "failure")]
        empties = [e for e in es if e.get("surprise") == "empty"]
        oks = [e for e in es if e["status"] == "useful" and e["kind"] == "result"]
        if sup:
            taught = [e for e in lessons if e.get("topic") == topic]       # by subject, whole words
        else:
            taught = [e for e in lessons if e.get("topic") == topic or topic in e["text"].lower()]
        teach = [e for e in taught if tl.lesson_teacher(e["person"])]
        tos = [e for e in fails if e["surprise"] == "timeout"]
        if tos:
            timeout_topics[topic] = tos
        names = sorted({e["name"] for e in fails if e["name"]})
        markers = sorted({w for e in fails for w in re.split(r"[^a-z0-9]+", e["name"].lower())
                          if w in _SIZE_WORDS or re.fullmatch(r"n\d{3,}", w)})
        if teach and sup:
            used_lessons.update(e["id"] for e in teach)
            drafts.extend(_lesson_drafts(teach, topic, fails, tos, markers))
        elif teach:
            used_lessons.update(e["id"] for e in teach)
            told = _told(teach[-1]["text"])
            text = f"{topic}: " + _lesson_sentence(told, topic)
            ev = [e["id"] for e in teach] + [e["id"] for e in fails]
            drafts.append({"item_id": _item_id("rule", topic, ""), "type": "rule", "experience": "research",
                           "topic": topic, "person": teach[-1]["person"], "text": _clip(text, 300),
                           "evidence": ev, "source": "correction", "limit": _limit_from(told),
                           "markers": markers, "predicts": "timeout" if tos else "failure",
                           "question": QUESTIONS["research"],
                           "found": f"{len(fails)} {topic} run(s) failed ({', '.join(names[:4]) or 'none'})"})
            if fails:
                cause = _lesson_sentence(told, topic).split(";", 1)[0].rstrip(".")
                lim = _limit_from(told)
                hit = tos or fails                       # the timeouts when there are any, else the failures
                hnames = sorted({e["name"] for e in hit if e["name"]})
                pred = (f"A {topic} run above order {lim} will time out at 60 s." if lim is not None and tos else
                        f"Another {topic} run like {hnames[0]} will {'time out' if tos else 'fail'}.")
                drafts.append({"item_id": _item_id("relationship", topic, "", "cause"), "type": "relationship",
                               "experience": "research", "topic": topic, "person": teach[-1]["person"],
                               "text": _clip(f"{cause} -> that is why {len(hit)} {topic} run(s) "
                                             f"{'timed out' if tos else 'failed'} ({', '.join(hnames[:4])}). "
                                             f"Prediction: {pred}", 300),
                               "evidence": ev, "source": "correction", "limit": lim, "markers": markers,
                               "predicts": "timeout" if tos else "failure", "prediction": pred,
                               "link": {"a": cause, "b": f"{topic} runs {'time out' if tos else 'fail'}",
                                        "how": "causes", "routes": len(hnames), "alike": hnames}})
        elif fails:
            what = "timed out at 60 s" if len(tos) == len(fails) else "failed"
            text = (f"{topic}: {len(fails)} run(s) {what} ({', '.join(names[:4])})"
                    + (f"; runs marked {'/'.join(markers)} are the ones that hang, keep {topic} runs small."
                       if markers else f"; keep {topic} runs small and bounded."))
            drafts.append({"item_id": _item_id("rule", topic, "", "pattern"), "type": "rule",
                           "experience": "research", "topic": topic, "person": "", "text": _clip(text, 300),
                           "evidence": [e["id"] for e in fails], "source": "pattern", "limit": None,
                           "markers": markers, "predicts": "timeout" if tos else "failure",
                           "question": QUESTIONS["research"]})
        if empties:
            drafts.append({"item_id": _item_id("rule", topic, "", "empty"), "type": "rule",
                           "experience": "research", "topic": topic, "person": "",
                           "text": _clip(f"{topic}: {len(empties)} search(es) came back empty "
                                         f"({_clip(empties[-1]['text'], 80)}); try other words or work from what I have.", 300),
                           "evidence": [e["id"] for e in empties], "source": "pattern", "limit": None,
                           "markers": [], "predicts": "empty", "question": QUESTIONS["research"]})
        big_ok = [e for e in oks if e["status"] == "useful"]
        if big_ok and (fails or teach):              # only as a contrast to what went wrong
            drafts.append({"item_id": _item_id("rule", topic, "", "works"), "type": "rule",
                           "experience": "research", "topic": topic, "person": "",
                           "text": _clip(f"{topic}: {len(big_ok)} run(s) finished fine "
                                         f"({', '.join(sorted({e['name'] for e in big_ok})[:4])}).", 300),
                           "evidence": [e["id"] for e in big_ok], "source": "pattern",
                           "limit": None, "markers": sorted({w for e in big_ok for w in
                                                             re.split(r"[^a-z0-9]+", e["name"].lower())
                                                             if w in _SIZE_WORDS}),
                           "predicts": "success", "question": QUESTIONS["research"],
                           "orders": sorted({n for e in big_ok for n in _orders(e["name"] + " " + e["text"])})})
    # a trusted correction with no runs of its topic in this pass: a rule of its own
    for e in lessons:
        if e["id"] in used_lessons or not e.get("topic") or not tl.lesson_teacher(e["person"]):
            continue
        if sup:
            same = [x for x in lessons if x.get("topic") == e["topic"] and x["id"] not in used_lessons
                    and tl.lesson_teacher(x["person"])]
            used_lessons.update(x["id"] for x in same)
            drafts.extend(_lesson_drafts(same, e["topic"], [], [], []))
            continue
        told = _told(e["text"])
        pol = polarity(told)
        drafts.append({"item_id": _item_id("rule", e["topic"], "", "told:" + _sha(told, 6)), "type": "rule",
                       "experience": "research", "topic": e["topic"], "person": e["person"],
                       "text": _clip(f"{e['topic']}: " + _lesson_sentence(told, e["topic"]), 300),
                       "evidence": [e["id"]], "source": "correction", "limit": _limit_from(told), "markers": [],
                       "predicts": "success" if pol > 0 else ("timeout" if _TIMEOUT.search(told) or
                                                              "never finish" in told.lower() else "failure"),
                       "question": QUESTIONS["research"]})
    # alike: two topics that failed the same way
    tt = sorted(timeout_topics, key=lambda t: -len(timeout_topics[t]))
    if len(tt) >= 2:
        a, b = tt[0], tt[1]
        ev = [e["id"] for e in timeout_topics[a] + timeout_topics[b]]
        drafts.append({"item_id": _item_id("relationship", a, "", "alike:" + b), "type": "relationship",
                       "experience": "research", "topic": a, "person": "",
                       "text": f"My {a} and {b} runs fail alike: each of {len(ev)} timed out at 60 s.",
                       "evidence": ev, "source": "pattern", "limit": None, "markers": [],
                       "predicts": "timeout", "link": {"a": a, "b": b, "how": "alike", "routes": 2}})
    # games: what worked
    by_game: Dict[str, List[Dict[str, Any]]] = {}
    for e in exps:
        if e["exp"] == "game":
            by_game.setdefault(e["name"], []).append(e)
    for g, es in by_game.items():
        won = [e for e in es if e["status"] == "won"]
        cons = [e for e in won if (e["refs"] or {}).get("considered")]
        text = (f"In {g} I won {len(won)} of {len(es)} game(s)"
                + (f"; I had stopped to consider before {len(cons)} of the wins." if won else
                   "; next time I will stop to consider before guessing."))
        drafts.append({"item_id": _item_id("lesson", g, "", "game"), "type": "lesson", "experience": "game",
                       "topic": g, "person": "", "text": text, "evidence": [e["id"] for e in es],
                       "source": "pattern", "question": QUESTIONS["game"], "predicts": ""})
    # model-phrased reflections (bounded): conversations, watching, painting
    used = 0
    if model is not None and model_calls > 0:
        cands = [(k, es) for k, es in groups.items()
                 if (k[0] == "conversation" and k[1]) or k[0] in ("watch", "painting")]
        order = sorted(cands, key=lambda kv: (0 if any(e.get("surprise") for e in kv[1]) else 1, -len(kv[1])))
        for (exp, who), es in order:
            if used >= model_calls:
                break
            facts = "\n".join(f"- {_hhmm(e['at'])}: {_clip(e['text'], 240)}" for e in es[-5:])
            prompt = (f"{QUESTIONS[exp]}\n\nMy records ({exp}" + (f", with {who}" if who else "")
                      + f"):\n{facts}\n\nAnswer in ONE sentence, first person, plain. No lists.")
            used += 1
            try:
                ans = str(model(prompt) or "").strip()
            except Exception as exc:  # noqa: BLE001
                log.warning(f"[REFLECT] model reflection failed: {type(exc).__name__}: {exc}")
                continue
            ans = _tl()._sentences(ans)[0].strip() if ans else ""
            if len(ans) < 12:
                continue
            drafts.append({"item_id": _item_id("lesson", who or exp, who, exp + ":" + _sha(facts, 6)),
                           "type": "lesson", "experience": exp, "topic": who or exp, "person": who,
                           "text": _clip(ans, 300), "evidence": [e["id"] for e in es[-5:]],
                           "source": "correction" if (exp == "conversation" and any(
                               e["kind"] == "lesson" and tl.lesson_teacher(e["person"]) for e in es)) else "model",
                           "question": QUESTIONS[exp], "predicts": ""})
    return drafts, used


# ---------------------------------------------------------------- check, keep, score

def _contradicts(d: Dict[str, Any], items: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    pd = -1 if d.get("predicts") in ("timeout", "failure", "empty") else (1 if d.get("predicts") == "success" else polarity(d["text"]))
    if pd == 0 or d.get("experience") != "research":
        return None
    for it in items.values():
        if it["status"] != "active" or it.get("topic") != d.get("topic") or it["item_id"] == d["item_id"]:
            continue
        pi = -1 if it.get("predicts") in ("timeout", "failure", "empty") else (1 if it.get("predicts") == "success" else 0)
        if pi == 0 or pi == pd:
            continue
        # a success claim only contradicts a warning if it covers what the warning is about
        if d.get("source") == "correction" and not (opt_in(SW_SUPERSEDE) and d.get("limit") is not None):
            return it                            # a trusted person addressing this topic directly
        succ, warn = (d, it) if pd > 0 else (it, d)
        lim = warn.get("limit")
        orders = succ.get("orders") or []
        if lim is not None and not any(o > int(lim) for o in orders) and not (set(succ.get("markers") or []) & set(warn.get("markers") or [])):
            continue
        if lim is None and not (set(succ.get("markers") or []) & set(warn.get("markers") or [])):
            continue
        return it
    return None


def _score_new(items: Dict[str, Dict[str, Any]], exps: List[Dict[str, Any]]) -> Tuple[int, int]:
    """Later evidence for the rules I keep: helped (held, or followed and worked) / broken."""
    helped = broken = 0
    for it in items.values():
        if it["status"] != "active" or it.get("experience") != "research" or it.get("predicts") not in ("timeout", "failure"):
            continue
        for e in exps:
            if e["exp"] != "research" or e["at"] <= float(it.get("at") or 0) or e["id"] in it["evidence"]:
                continue
            if it["topic"] not in (e["name"] + " " + e["text"]).lower():
                continue
            over = _over(it, e["name"], e["text"])
            _spec = opt_in(SW_SPECIFIC_CREDIT)   # ASTRA_REFLECT_SPECIFIC_CREDIT
            if e["kind"] == "trial" and e.get("surprise") in ("timeout", "failure") and (over or (it.get("limit") is None and not _spec)):
                if _event(it["item_id"], "helped", reason=f"{e['name']} {e['surprise']} as the rule says",
                          evidence=[e["id"]], key=e["id"]):
                    helped += 1
            elif e["kind"] == "result" and e["status"] == "useful":
                if over:
                    if _event(it["item_id"], "broken", reason=f"{e['name']} finished although the rule says it would not",
                              evidence=[e["id"]], key=e["id"]):
                        broken += 1
                elif (it.get("limit") is not None and bool(_orders(e["name"] + " " + e["text"]))) if _spec else (it.get("limit") is not None or it.get("markers")):
                    if _event(it["item_id"], "helped", reason=f"{e['name']} kept within the rule and finished",
                              evidence=[e["id"]], key=e["id"]):
                        helped += 1
    return helped, broken


def _task_helped(items: Dict[str, Dict[str, Any]], exps: List[Dict[str, Any]]) -> int:
    """ASTRA_TASK_LESSON_BACK: a task made from a rule (lesson_ref r:<id>) that passed its check is
    later evidence the rule helped. A failed check is NOT counted as broken: the attempt failing does
    not show the lesson was wrong; it becomes an experience of its own instead."""
    n = 0
    for e in exps:
        ref = str((e.get("refs") or {}).get("lesson_ref") or "")
        if not (e["id"].startswith("x:task:") and e.get("status") == "useful" and ref.startswith("r:")):
            continue
        it = next((x for x in items.values() if x["status"] == "active"
                   and str(x.get("item_id") or "").startswith(ref[2:]) and len(ref) > 4), None)
        if it is not None and e["id"] not in it["evidence"]:
            if _event(it["item_id"], "helped", reason=f"{e['name']} passed its check (task from this rule)",
                      evidence=[e["id"]], key=e["id"]):
                n += 1
    return n


def _claim(it: Dict[str, Any], paper_dir: Optional[str]) -> Optional[str]:
    """ASTRA_REFLECT_CLAIMS: a prediction goes on my open-claims board as a hypothesis."""
    if not (opt_in(SW_CLAIMS) and paper_dir and it.get("prediction") and not it.get("claim_id")):
        return None
    from paper import Paper  # noqa: PLC0415
    p = Paper(paper_dir)
    text = str(it["prediction"])
    for c in p._data.get("claims", []):
        if str(c.get("text") or "").strip().casefold() == text.strip().casefold():
            return None
    cid = p.add_claim(text, section="Predictions", status="hypothesis")
    p.save()
    _event(it["item_id"], "claimed", reason=f"prediction on my claims board as {cid}", key=cid,
           extra={"claim_id": cid})
    return cid


def last_pass() -> Optional[Dict[str, Any]]:
    ps = state(fresh=True)["passes"]
    return ps[-1] if ps else None


def run_pass(context: str = "manual", *, model: Optional[Callable[[str], str]] = None,
             model_calls: Optional[int] = None, now: Optional[float] = None,
             external: bool = True, paper_dir: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """One reflection pass. Returns its summary (also one log line and one 'reflection' moment)."""
    if not opt_in(SW_LOOP):
        return None
    t0 = time.time()
    sup = opt_in(SW_SUPERSEDE)
    now = float(now if now is not None else time.time())
    st = state(fresh=True)
    lp = st["passes"][-1] if st["passes"] else None
    since = float(((lp or {}).get("refs") or {}).get("cursor_at") or
                  (now - _num("ASTRA_REFLECT_FIRST_HOURS", 48, 1, 24 * 60) * 3600))
    exps = [e for e in gather(since, external=external) if e["at"] <= now]
    cap = int(_num("ASTRA_REFLECT_MODEL_CALLS", 2, 0, 6)) if model_calls is None else int(model_calls)
    drafts, used = draft(exps, model=model, model_calls=cap,
                         known_topics=[it.get("topic") for it in st["items"].values() if it["status"] == "active"])
    drafts = drafts[: int(_num("ASTRA_REFLECT_MAX_DRAFTS", 12, 1, 40))]
    items = st["items"]
    kept = weak_n = merged = 0
    rejected: List[str] = []
    retired: List[str] = []
    for d in drafts:
        ev = [x for x in dict.fromkeys(d.get("evidence") or []) if x]
        if len(d.get("text", "")) < 12 or not ev:
            rejected.append("empty")
            continue
        old = items.get(d["item_id"])
        if old is not None and old["status"] == "retired" and d.get("source") != "correction":
            rejected.append(f"r:{d['item_id'][:8]} was retired ({_clip(old.get('retired_reason'), 60)})")
            continue
        clash = _contradicts(d, items)
        if clash is not None and d.get("source") != "correction":
            rejected.append(f"contradicts r:{clash['item_id'][:8]}")      # never silently
            continue
        if old is not None and old["status"] == "active":
            new = [x for x in ev if x not in old["evidence"]]
            if new and _event(d["item_id"], "support", reason=f"{len(new)} more moment(s)", evidence=new):
                merged += 1
            elif not new:
                rejected.append("already kept")
            continue
        if clash is not None:
            _event(clash["item_id"], "retired", reason=f"contradicted by a correction from {d.get('person')} "
                   f"(new r:{d['item_id'][:8]}, evidence {', '.join('m:' + x[:8] for x in ev[:3])})",
                   evidence=ev, key=d["item_id"])
            retired.append(clash["item_id"])
            items = state(fresh=True)["items"]
        refs = {k: v for k, v in d.items() if k != "text"}
        refs.update(evidence=ev[:24], support=len(ev), status="kept" if not weak({**d, "support": len(ev)}) else "weak",
                    pass_at=round(now, 3))
        if sup and d.get("source") == "correction":
            dup = next((it for it in items.values() if it["status"] == "active" and it.get("lesson")
                        and it.get("lesson") == d.get("lesson") and it.get("type") == d.get("type")
                        and _similar(it.get("text", ""), d["text"]) >= 0.8), None)
            if dup is not None:                    # a near-duplicate of the same lesson: one rule
                new = [x for x in ev if x not in dup["evidence"]]
                if new and _event(dup["item_id"], "support", reason=f"{len(new)} more moment(s), same lesson",
                                  evidence=new):
                    merged += 1
                continue
        if _write("rule", d["text"], refs, "rule:" + d["item_id"], at=now):
            kept += 1
            # Spectrum (staged): a kept self-reflection is a private thought.
            try:
                import spectrum as _sp_rf  # noqa: PLC0415
                _sp_rf.note_private(d.get("text") or "", kind="reflection", at=now)
            except Exception:
                pass
            items = state(fresh=True)["items"]
            if refs["status"] == "weak":
                weak_n += 1
            if sup and d.get("source") == "correction":
                for iid, why, ev2 in supersede_plan(d, items):
                    if _event(iid, "retired", reason=why, evidence=ev2, key="sup:" + d["item_id"]):
                        retired.append(iid)
                items = state(fresh=True)["items"]
    # later evidence, retirements, promotions
    st = state(fresh=True)
    h, b = _score_new(st["items"], exps)
    if opt_in("ASTRA_TASK_LESSON_BACK"):
        h += _task_helped(st["items"], exps)
    st = state(fresh=True)
    pmin = _num("ASTRA_REFLECT_PROMOTE_MIN", 0.5, 0.0, 1.0)
    promoted = demoted = claimed = 0
    for it in st["items"].values():
        if it["status"] != "active":
            continue
        if it["broken"] >= 2 and it["broken"] > it["helped"]:
            _event(it["item_id"], "retired", reason=f"broken {it['broken']} times, helped {it['helped']}",
                   key=f"b{it['broken']}h{it['helped']}")
            retired.append(it["item_id"])
            continue
        ok = (not it["weak"]) and it["score"] >= pmin and it.get("type") in ("rule", "lesson", "relationship")
        if ok and not it["promoted"]:
            if _event(it["item_id"], "promoted", reason=f"score {it['score']:.2f}, support {it['support']}",
                      key=f"p{len(it['events'])}"):
                promoted += 1
            if claimed < 1:
                try:
                    if _claim(it, paper_dir):
                        claimed += 1
                except Exception as exc:  # noqa: BLE001
                    log.warning(f"[REFLECT] prediction not put on my claims board: {type(exc).__name__}: {exc}")
        elif not ok and it["promoted"]:
            _event(it["item_id"], "demoted", reason=f"score {it['score']:.2f}", key=f"d{len(it['events'])}")
            demoted += 1
    surprises = sum(1 for e in exps if e.get("surprise"))
    why: Dict[str, int] = {}
    for r in rejected:
        k = r if not r.startswith("contradicts") else "contradicts"
        why[k] = why.get(k, 0) + 1
    rej = len(rejected)
    line = (f"[REFLECT] pass ({context}): read {len(exps)} since {_hhmm(since)} ({surprises} surprises), "
            f"drafted {len(drafts)}, kept {kept} ({weak_n} weak, low score), merged {merged}, rejected {rej}"
            + (" (" + "; ".join(f"{k} x{v}" for k, v in why.items()) + ")" if rej else "")
            + f", helped {h} / broken {b}, promoted {promoted}" + (f", demoted {demoted}" if demoted else "")
            + f", retired {len(retired)}" + (f", claims {claimed}" if claimed else "")
            + f", model {used}/{cap}, {int((time.time() - t0) * 1000)} ms")
    cursor = max([since] + [e["at"] for e in exps])
    summary = {"context": context, "read": len(exps), "surprises": surprises, "drafted": len(drafts),
               "kept": kept, "weak": weak_n, "merged": merged, "rejected": rejected, "helped": h, "broken": b,
               "promoted": promoted, "demoted": demoted, "retired": retired, "claimed": claimed,
               "model_calls": used, "model_cap": cap, "cursor_at": round(cursor, 3), "since": round(since, 3),
               "line": line}
    _write("reflection", line, {**summary, "rejected": rejected[:20], "event": "pass"},
           "pass:" + _sha(f"{cursor}|{now}|{context}", 16), at=now)
    log.info(line)
    if os.environ.get("ASTRA_VALUES_EVIDENCE", "0").strip() == "1":
        try:  # expired holds, supporting suggestions (ASTRA_VALUES_SUGGEST) and my values views
            import value_evidence as _ve  # noqa: PLC0415
            summary["values"] = _ve.nightly(context)
        except Exception as exc:  # noqa: BLE001
            log.warning(f"[REFLECT] values nightly skipped: {type(exc).__name__}: {exc}")
    return summary


def _subject_of(it: Dict[str, Any], topic: str) -> bool:
    return bool(topic) and (it.get("topic") == topic or topic in _tokens(it.get("text", "")))


def supersede_plan(d: Dict[str, Any], items: Dict[str, Dict[str, Any]],
                   lesson_at: Optional[Dict[str, float]] = None) -> List[Tuple[str, str, List[str]]]:
    """ASTRA_REFLECT_SUPERSEDE: what a kept rule from a trusted lesson retires, with the reason:
    near-duplicates from the same lesson (merged into this one) and, when the lesson takes
    something back, every rule on this subject that still asserts it or rests on a lesson it
    corrects. Returns [(item_id, reason, evidence)]; writes nothing."""
    new_id, topic, lesson = d["item_id"], d.get("topic") or "", d.get("lesson")
    claim, older = d.get("retracts") or "", set(d.get("supersedes") or [])
    who = d.get("person") or "someone I trust"
    out = []
    for it in items.values():
        if it["status"] != "active" or it["item_id"] == new_id or it.get("source") != "correction":
            continue
        if lesson and it.get("lesson") == lesson:
            continue                               # drafted from this very lesson already (its rule / cause link)
        if not _subject_of(it, topic):
            continue
        ev = set(it.get("evidence") or [])
        if lesson and lesson in ev:
            out.append((it["item_id"], f"merged into r:{new_id[:8]}: same lesson m:{str(lesson)[:8]} from {who}, "
                                       f"said once in its own words", [lesson]))
        elif claim and (asserts(it.get("text", ""), claim) or (ev & older)):
            out.append((it["item_id"], f"superseded by r:{new_id[:8]}: {who} corrected this (m:{str(lesson)[:8]}): "
                                       f"\"{_clip(claim, 80)}\" no longer holds", [lesson] if lesson else []))
    return out


def reconcile(*, dry_run: bool = True, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """ASTRA_REFLECT_SUPERSEDE, one time and opt-in (run by APPLY): apply the supersede / merge /
    subject rules to the rules I already keep. Reads the trusted lessons my rules cite, drafts
    each subject's rule from its newest lesson, then retires (with the reason, nothing deleted)
    what that rule supersedes or duplicates. dry_run: the plan and the before/after active
    lists, nothing written. Writing also needs ASTRA_REFLECT_LOOP (my own _write / _event)."""
    if not opt_in(SW_SUPERSEDE):
        return None
    if not dry_run and not opt_in(SW_LOOP):
        log.warning("[REFLECT] reconcile not run: ASTRA_REFLECT_LOOP is off, so nothing can be written")
        return None
    tl = _tl()
    now = float(now if now is not None else time.time())
    st = state(fresh=True)
    items = st["items"]
    before = [dict(item_id=k, topic=it.get("topic"), type=it.get("type"), text=it.get("text"))
              for k, it in items.items() if it["status"] == "active"]
    cited = {x for it in items.values() if it["status"] == "active" for x in it.get("evidence") or []}
    lessons: List[Dict[str, Any]] = []
    seen_ids: set = set()
    for m in tl.moments(fresh=True):
        seen_ids.add(m.get("id"))
        if m.get("kind") == "lesson" and m.get("id") in cited:
            e = _classify(m)
            if e and tl.lesson_teacher(e["person"]):
                lessons.append(e)
    missing = sorted(x for x in cited if not str(x).startswith("x:") and
                     any(x in (it.get("evidence") or []) and it.get("source") == "correction"
                         for it in items.values() if it["status"] == "active")
                     and x not in seen_ids)
    _topics(lessons, [it.get("topic") for it in items.values() if it["status"] == "active"])
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for e in lessons:
        if e.get("topic"):
            groups.setdefault((e["topic"], e["person"]), []).append(e)
    actions: List[Dict[str, Any]] = []
    sim = {k: dict(it) for k, it in items.items()}
    for (topic, who), es in sorted(groups.items()):
        es.sort(key=lambda e: e["at"])
        ds = _lesson_drafts(es, topic, [], [], [])
        d = ds[0]
        # failure evidence my duplicates of this lesson already carry stays with the one rule
        carried = []
        for it in sim.values():
            if it["status"] == "active" and d["lesson"] in (it.get("evidence") or []) and it["item_id"] != d["item_id"]:
                carried += [x for x in it.get("evidence") or [] if x not in d["evidence"] and x not in carried
                            and x not in {e["id"] for e in es}]
        d["evidence"] = list(dict.fromkeys(d["evidence"] + carried))[:24]
        if sim.get(d["item_id"], {}).get("status") != "active":
            actions.append({"do": "keep", "item_id": d["item_id"], "draft": d})
            sim[d["item_id"]] = dict(d, status="active", evidence=list(d["evidence"]), support=len(d["evidence"]),
                                     helped=0, broken=0, promoted=False, events=[])
        for iid, why, ev in supersede_plan(d, sim):
            actions.append({"do": "retire", "item_id": iid, "reason": why, "evidence": ev, "key": "rec:" + d["item_id"]})
            sim[iid] = dict(sim[iid], status="retired", retired_reason=why)
    after = [dict(item_id=k, topic=it.get("topic"), type=it.get("type"), text=it.get("text"))
             for k, it in sim.items() if it["status"] == "active"]
    out = {"dry_run": dry_run, "lessons": [e["id"] for e in lessons], "missing_lessons": missing,
           "actions": [{k: v for k, v in a.items() if k != "draft"} | ({"text": a["draft"]["text"]} if "draft" in a else {})
                       for a in actions], "before": before, "after": after, "written": 0}
    for x in missing:
        log.warning(f"[REFLECT] reconcile: lesson m:{str(x)[:8]} cited by a rule was not found in my recent moments; "
                    f"its rules are left as they are")
    if dry_run or not actions:
        log.info(f"[REFLECT] reconcile{' (dry run)' if dry_run else ''}: {len(actions)} change(s) planned, "
                 f"{len(before)} active -> {len(after)} active")
        return out
    written = 0
    retired = []
    for a in actions:
        if a["do"] == "keep":
            d = a["draft"]
            refs = {k: v for k, v in d.items() if k != "text"}
            refs.update(evidence=d["evidence"], support=len(d["evidence"]), status="kept", pass_at=round(now, 3),
                        reconcile=True)
            if _write("rule", d["text"], refs, "rule:" + d["item_id"], at=now):
                written += 1
                log.info(f"[REFLECT] reconcile: kept r:{d['item_id'][:8]} {_clip(d['text'], 160)}")
        else:
            if _event(a["item_id"], "retired", reason=a["reason"], evidence=a["evidence"], key=a["key"]):
                written += 1
                retired.append(a["item_id"])
                log.info(f"[REFLECT] reconcile: retired r:{a['item_id'][:8]} ({_clip(a['reason'], 160)})")
    pmin = _num("ASTRA_REFLECT_PROMOTE_MIN", 0.5, 0.0, 1.0)
    for a in actions:
        if a["do"] != "keep":
            continue
        it = state(fresh=True)["items"].get(a["item_id"])
        if it and it["status"] == "active" and not it["weak"] and it["score"] >= pmin and not it["promoted"]:
            if _event(it["item_id"], "promoted", reason=f"score {it['score']:.2f}, support {it['support']}",
                      key=f"p{len(it['events'])}"):
                written += 1
    st2 = state(fresh=True)
    out["after"] = [dict(item_id=k, topic=it.get("topic"), type=it.get("type"), text=it.get("text"))
                    for k, it in st2["items"].items() if it["status"] == "active"]
    out["written"] = written
    lp = st2["passes"][-1] if st2["passes"] else None
    cursor = ((lp or {}).get("refs") or {}).get("cursor_at")
    line = (f"[REFLECT] reconcile (supersede, once): {sum(1 for a in actions if a['do'] == 'keep')} rule(s) said once from "
            f"their newest lesson, retired {len(retired)} ({', '.join('r:' + x[:8] for x in retired)}), "
            f"{len(before)} active -> {len(out['after'])} active")
    refs = {"event": "reconcile", "context": "reconcile", "retired": retired, "written": written}
    if cursor is not None:
        refs["cursor_at"] = cursor                 # my next pass reads on from where the last one stopped
    _write("reflection", line, refs, "reconcile:" + _sha(f"{now}|{','.join(retired)}", 16), at=now)
    log.info(line)
    return out


def rest_pass(context: str, *, temp_c: Optional[float] = None, brain: Any = None,
              dream: Any = None, paper_dir: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Called from dream.py while I rest (thermal night) or as I lie down to sleep.
    Adds no heat while I am awake; model calls only when asleep or cool."""
    if not opt_in(SW_LOOP) or context not in CONTEXTS:
        return None
    lp = last_pass()
    every = _num("ASTRA_REFLECT_EVERY_MIN", 30, 1, 24 * 60) * 60
    if lp and time.time() - float(lp.get("at") or 0) < every:
        return None
    maxc = _num("ASTRA_REFLECT_MODEL_MAX_C", 75, 40, 95)
    calls = int(_num("ASTRA_REFLECT_MODEL_CALLS", 2, 0, 6))
    hot = temp_c is not None and float(temp_c) > maxc
    if context == "thermal_rest" and (temp_c is None or hot):
        calls = 0                                   # resting because hot: no model heat at all
    model = None
    if calls and brain is not None and hasattr(brain, "query_lm"):
        def model(prompt: str) -> str:
            try:
                import thermal as _th  # noqa: PLC0415
                r = _th.read_core_temp()
                if r and float(r[0]) > maxc:
                    raise RuntimeError(f"{float(r[0]):.1f}C is over my {maxc:.0f}C bar for reflecting aloud")
            except ImportError:
                pass
            text = str(brain.query_lm(prompt, system="I am reflecting on my own day, honestly.", temp=0.4) or "")
            if dream is not None and (getattr(dream, "_is_offline", lambda t: False)(text)
                                      or getattr(dream, "_assistant_leak", lambda t: False)(text)):
                return ""
            return text
    if paper_dir is None and brain is not None:
        try:
            paper_dir = os.path.join(brain.artificer.workspace, "paper")
        except AttributeError:
            paper_dir = None
    return run_pass(context, model=model, model_calls=calls if model else 0, paper_dir=paper_dir)


# ---------------------------------------------------------------- promotion: prompt and before-choice

def active(*, promoted_only: bool = True) -> List[Dict[str, Any]]:
    return [it for it in state()["items"].values()
            if it["status"] == "active" and (it["promoted"] or not promoted_only)]


def top_for(query: str, n: Optional[int] = None) -> List[Dict[str, Any]]:
    n = int(n if n is not None else _num("ASTRA_REFLECT_TOP", 10, 1, 25))
    q = set(_tokens(query))
    def rank(it):
        rel = len(q & set(_tokens(it.get("text", "") + " " + str(it.get("topic") or ""))))
        return (-(2 * min(rel, 3) + it["score"]), -float(it.get("at") or 0))
    return sorted(active(), key=rank)[:n]


def _true_author(it: Dict[str, Any], told: Dict[str, Any]) -> Optional[Tuple[str, str]]:
    """ASTRA_RULES_TRUE_AUTHOR (Jasper, 24 Oct 2026 07:12 BST): (name, m:<id>) when this rule's text after its
    topic is, word for word, what that person told me in the lesson the rule's own record names (same person);
    None otherwise. Only an exact match counts (a trailing "." or a "..." cut is the rule's own ending)."""
    topic = str(it.get("topic") or "")
    text = _clip(it.get("text"), 320)
    if it.get("source") != "correction" or not it.get("person") or not topic or not text.startswith(topic + ": "):
        return None
    body = text[len(topic) + 2:]
    body = body[:-3] if body.endswith("...") else (body[:-1] if body.endswith(".") else body)
    for lid in ([it["lesson"]] if it.get("lesson") else list(it.get("evidence") or [])):
        hit = told.get(str(lid))
        if body and hit and hit[0] == it["person"] and body in hit[1]:
            return hit[0], str(lid)[:8]
    return None


def rules_block(project: Optional[Dict[str, Any]], paper: Any = None, max_chars: Optional[int] = None) -> str:
    """ASTRA_REFLECT_RECALL: the rules I keep that bear on this task, best first."""
    if not opt_in(SW_RECALL):
        return ""
    project = project or {}
    query = str(project.get("title") or "")
    try:
        if paper is not None and project.get("claim_id"):
            c = paper.get_claim(project["claim_id"])
            query += " " + str((c or {}).get("text") or "")
    except Exception:  # noqa: BLE001
        pass
    items = top_for(query)
    if not items:
        return ""
    cap = int(max_chars if max_chars is not None else _num("ASTRA_REFLECT_RECALL_CHARS", 1400, 300, 6000))
    head = "RULES I KEEP (from my own reflection; score, helped/broken; r:<id>, evidence m:<id>):"
    told: Dict[str, Any] = {}
    if __import__("her_way").on("ASTRA_RULES_TRUE_AUTHOR"):  # a rule that is someone's words is labelled as theirs
        told = {str(m.get("id")): (_speaker(m), " ".join(_told(m.get("what")).split())) for m in _tl().lessons()}
        if any(_true_author(it, told) for it in items):
            head = ("RULES I KEEP (from my own reflection, except text marked [from <name> m:<id>], which is that "
                    "person's words; score, helped/broken; r:<id>, evidence m:<id>):")
    lines: List[str] = []
    for it in items:
        _rt = _shown(it['text'], 320)  # ASTRA_VERDICT_SAYS_CUT (0 = _clip(it['text'], 320) as before)
        _who = _true_author(it, told) if told else None
        if _who:  # ASTRA_RULES_TRUE_AUTHOR: same tag as WHAT I WAS TOLD
            _rt = f"{it['topic']}: [from {_who[0]} m:{_who[1]}] " + _rt[len(str(it['topic'])) + 2:]
        ln = (f"- r:{it['item_id'][:8]} [{it['type']}, {it['score']:.2f}, {it['helped']}/{it['broken']}] "
              f"{_rt} (evidence "  # ASTRA_RULES_TRUE_AUTHOR: _rt = the text, marked when proven
               + ", ".join("m:" + str(x)[:8] for x in it["evidence"][:3]) + ")")
        if len(head) + sum(len(x) + 1 for x in lines) + len(ln) > cap:
            lines.append(f"- (+{len(items) - len(lines)} more on my rules page)")
            break
        lines.append(ln)
    return head + "\n" + "\n".join(lines)


def before_choice(name: str, code: str = "", holder: Any = None) -> Optional[str]:
    """ASTRA_REFLECT_RECALL: before an EXPERIMENT runs, the rules that warn about it.
    Holds the run ONCE per (name, code); the same EXPERIMENT re-issued unchanged runs.
    ASTRA_EXPERIMENT_RECALL (continuity P4, default 0): also my last runs of the same
    EXPERIMENT from my timeline ("last time I ran it"), held once in the same way.
    (dream_exec calls this only while ASTRA_REFLECT_RECALL is 1.)"""
    rules_on, exp_on = opt_in(SW_RECALL), opt_in(SW_EXP_RECALL)
    if not rules_on and not exp_on:
        return None
    hits = []
    if rules_on:
        body = f"{name} {code}".lower()
        for it in active():
            if it.get("experience") != "research" or it.get("predicts") not in ("timeout", "failure"):
                continue
            if not it.get("topic") or it["topic"] not in body:
                continue
            if (it.get("limit") is not None or it.get("markers")) and _over(it, name, code):
                hits.append(it)
    last = ""
    if exp_on:
        try:
            last = _tl().experiment_block(name)
        except Exception as exc:  # noqa: BLE001
            log.warning(f"[REFLECT] last-run recall skipped: {type(exc).__name__}: {exc}")
            last = ""
    if not hits and not last:
        return None
    key = f"{name}|{_sha(code, 16)}"
    seen = getattr(holder, "_reflect_checked", None) if holder is not None else _HELD
    if seen is None:
        seen = set()
        try:
            holder._reflect_checked = seen
        except AttributeError:
            pass
    ids = ", ".join("r:" + it["item_id"][:8] for it in hits) if hits else "my last runs of it"
    if key in seen:
        log.info(f"[REFLECT] before-choice check: {name} matched {ids}; already shown once, it runs")
        return None
    seen.add(key)
    log.info(f"[REFLECT] before-choice check: {name} matched {ids}; held once for my choice")
    tail = ("\nNothing was run and nothing was counted against me. If I still choose this run, I re-issue the "
            "same EXPERIMENT unchanged and it runs; or I make it smaller.")
    if not hits:
        return ("CHECK BEFORE I RUN: I have run EXPERIMENT '" + name.split("@")[0] + "' before.\n" + last
                + "\nNothing was run and nothing was counted against me. If I still choose this run, I re-issue the "
                  "same EXPERIMENT unchanged and it runs; or I change it using what happened last time.")
    lines = [f"- r:{it['item_id'][:8]} ({it['score']:.2f}, helped {it['helped']} / broken {it['broken']}): "
             f"{_clip(it['text'], 320)}" for it in sorted(hits, key=lambda i: -i["score"])[:3]]
    return ("CHECK BEFORE I RUN (rules I keep, from my own reflection): EXPERIMENT '" + name
            + "' looks like what these warn about:\n" + "\n".join(lines)
            + ("\n" + last if last else "")
            + tail)


def recall_note(name: str, code: str = "") -> str:
    """ASTRA_RUN_THEN_RECALL (her-choice-runs item 3): the same recall before_choice showed, as a note shown with
    the result of the run. Nothing is held. Gated by the same switches (ASTRA_REFLECT_RECALL / ASTRA_EXPERIMENT_RECALL)."""
    rules_on, exp_on = opt_in(SW_RECALL), opt_in(SW_EXP_RECALL)
    if not rules_on and not exp_on:
        return ""
    hits = []
    if rules_on:
        body = f"{name} {code}".lower()
        for it in active():
            if it.get("experience") != "research" or it.get("predicts") not in ("timeout", "failure"):
                continue
            if not it.get("topic") or it["topic"] not in body:
                continue
            if (it.get("limit") is not None or it.get("markers")) and _over(it, name, code):
                hits.append(it)
    last = ""
    if exp_on:
        try:
            last = _tl().experiment_block(name)
        except Exception as exc:  # noqa: BLE001
            log.warning(f"[REFLECT] last-run recall skipped: {type(exc).__name__}: {exc}")
            last = ""
    if not hits and not last:
        return ""
    log.info(f"[REFLECT] recall for {name}: shown with the run's result (nothing held)")
    lines = [f"- r:{it['item_id'][:8]} ({it['score']:.2f}, helped {it['helped']} / broken {it['broken']}): "
             f"{_clip(it['text'], 320)}" for it in sorted(hits, key=lambda i: -i["score"])[:3]]
    head = "EARLIER RUNS AND KEPT RULES for EXPERIMENT '" + name.split("@")[0] + "' (this run went ahead):"
    return head + ("\n" + "\n".join(lines) if lines else "") + ("\n" + last if last else "")


_HELD: set = set()


def view() -> Dict[str, Any]:
    """Read-only, for the rules page and /api/rules."""
    st = state()
    items = sorted(st["items"].values(), key=lambda i: (i["status"] != "active", not i["promoted"], -i["score"]))
    return {"items": [{k: it.get(k) for k in ("item_id", "type", "experience", "topic", "person", "text", "status",
                                              "promoted", "weak", "score", "helped", "broken", "support",
                                              "evidence", "source", "question", "prediction", "link", "limit",
                                              "retired_reason", "claim_id", "at", "events")} for it in items],
            "passes": [{"at": p.get("at"), "line": p.get("what")} for p in st["passes"][-20:]][::-1]}


__all__ = ["run_pass", "rest_pass", "rules_block", "before_choice", "view", "state", "score", "gather",
           "draft", "top_for", "active", "last_pass", "KINDS", "SW_LOOP", "SW_RECALL", "SW_PAGE", "SW_CLAIMS",
           "SW_SUPERSEDE", "reconcile", "supersede_plan"]
