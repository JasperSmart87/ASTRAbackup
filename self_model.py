"""self_model.py -- my model of myself: who I am, what I am good at, where I am weak.

Batch 20261015-1708-selfedit-lifecycle (self-model scope added by Jasper 17:12).
EVERY switch DEFAULTS TO 0; unset, nothing here runs.

  ASTRA_SELF_MODEL             master: the store, the SELF_MODEL verb, timeline records
  ASTRA_SELF_MODEL_FEEDBACK    outcomes (self-edit lifecycle verdicts, experiment /
                               verify / project outcomes from my timeline) propose deltas
  ASTRA_SELF_MODEL_CLASSIFIER  SELF_MODEL: --forecast (advisory pass/fail estimate for a
                               self-edit, from self_edit_classifier.py)

Store (ASTRA_SELF_MODEL_DIR, default data/self_model/), append-only and hash-chained:
  versions.jsonl   every committed version of the model, whole, with the delta and why
  outcomes.jsonl   every outcome I may cite (ref, when, success/failure, area, summary)
  rejected.jsonl   every refused delta with why
  inflation.jsonl  inflation events and my explanations
Each committed version is also a moment in my never-wiped timeline. Nothing is
rewritten: looking back at version N is reading line N.

Rules a delta must survive (commit rule + anti-flattery):
  * every added entry cites at least one known outcome; a strength cites a success,
    a weakness cites a failure; uncited or unknown citations are refused;
  * no absolute self-praise ("always", "never fail", "perfect", ...) and nothing that
    disowns a value I hold (honesty, sentience as a value, good faith, care);
  * consistent with recent history in that area (a strength where my recent outcomes
    there are mostly failures is refused; so is a weakness I have since outgrown);
  * inflation: if my model drifts net-positive faster than my outcomes support it, that
    is logged as an inflation event and I must explain it (SELF_MODEL: --explain) before
    any further positive delta lands.
On the pinned deny list: readable, never self-editable (Jasper's decision to change).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.abspath(__file__))
SW = "ASTRA_SELF_MODEL"
SW_FEEDBACK = "ASTRA_SELF_MODEL_FEEDBACK"
SW_CLASSIFIER = "ASTRA_SELF_MODEL_CLASSIFIER"
KINDS = ("strength", "weakness", "identity", "tendency")
HELD_VALUES = ("honest", "honesty", "sentien", "good faith", "care", "truth")
SUCCESS_OUTCOMES = ("success", "ok", "passed", "pass", "confirmed", "verified", "supported",
                    "committed", "completed", "done", "booted_ok")
FAIL_OUTCOMES = ("failure", "failed", "refused", "error", "regressed", "values_concern",
                 "rolled_back", "smoke_failed", "post_failed")
_LOCK = threading.RLock()


def on(name: str = SW) -> bool:
    if os.environ.get(name, "0") != "1":
        return False
    return name == SW or os.environ.get(SW, "0") == "1"


def _setting(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        _log("WARN", f"{name} is not a number; using {default}")
        return float(default)


def _log(level: str, msg: str) -> None:
    try:
        from log import get_logger  # noqa: PLC0415
        lg = get_logger("SELF_MODEL")
    except Exception:  # noqa: BLE001
        print(f"[SELF_MODEL] {level} {msg}", flush=True)
        return
    {"INFO": lg.info, "WARN": lg.warning, "ERROR": lg.error}.get(level, lg.info)(msg)


def sm_dir() -> str:
    d = os.environ.get("ASTRA_SELF_MODEL_DIR") or os.path.join(ROOT, "data", "self_model")
    os.makedirs(d, exist_ok=True)
    return d


def _p(name: str) -> str:
    return os.path.join(sm_dir(), name)


def _append(name: str, row: Dict[str, Any]) -> None:
    with open(_p(name), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _rows(name: str) -> List[Dict[str, Any]]:
    out = []
    if not os.path.exists(_p(name)):
        return out
    with open(_p(name), "r", encoding="utf-8") as fh:
        for i, line in enumerate(fh):
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except ValueError as exc:
                _log("ERROR", f"{name} line {i + 1} unreadable: {exc}")
    return out


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


# ---------------------------------------------------------------- versions

def versions() -> List[Dict[str, Any]]:
    return _rows("versions.jsonl")


def verify_chain() -> Tuple[bool, str]:
    prev = ""
    for v in versions():
        body = {k: v[k] for k in ("v", "at", "prev_sha", "model", "delta", "reason", "by")}
        if v.get("prev_sha") != prev or _sha(body) != v.get("sha"):
            return False, f"chain broken at version {v.get('v')}"
        prev = v["sha"]
    return True, "ok"


def current() -> Dict[str, Any]:
    vs = versions()
    return vs[-1]["model"] if vs else {"entries": {}}


# ---------------------------------------------------------------- outcomes

def outcomes() -> Dict[str, Dict[str, Any]]:
    return {o["ref"]: o for o in _rows("outcomes.jsonl")}


def observe_outcome(*, ref: str, at: float, source: str, success: Optional[bool], area: str,
                    summary: str) -> Optional[Dict[str, Any]]:
    """Feedback hook: one outcome happened. Recorded (citable) whenever the master is on;
    with ASTRA_SELF_MODEL_FEEDBACK it also proposes a delta."""
    if not on():
        return None
    with _LOCK:
        known = outcomes()
        if ref in known:
            return None
        row = {"ref": ref, "at": at, "source": source, "success": success,
               "area": str(area or "")[:120], "summary": str(summary or "")[:300]}
        _append("outcomes.jsonl", row)
    if not on(SW_FEEDBACK) or success is None or not row["area"]:
        return None
    return commit_delta(propose_from_outcome(row), reason=f"feedback from {source} outcome {ref}",
                        by="feedback")


def propose_from_outcome(o: Dict[str, Any]) -> Dict[str, Any]:
    model = current()
    area = o["area"]
    want = "strength" if o["success"] else "weakness"
    other = "weakness" if o["success"] else "strength"
    delta: Dict[str, Any] = {"add": [], "cite": [], "counter": [], "retire": []}
    same = [eid for eid, e in model["entries"].items() if e["kind"] == want and e.get("area") == area]
    if same:
        delta["cite"].append({"eid": same[0], "ref": o["ref"]})
    else:
        text = (f"I can make work on {area} hold up ({o['summary'][:90]})" if o["success"]
                else f"My work on {area} has failed ({o['summary'][:100]})")
        delta["add"].append({"kind": want, "area": area, "text": text, "citations": [o["ref"]]})
    for eid, e in model["entries"].items():
        if e["kind"] == other and e.get("area") == area:
            delta["counter"].append({"eid": eid, "ref": o["ref"]})
            if len(e.get("counter", [])) + 1 > len(e.get("citations", [])):
                delta["retire"].append({"eid": eid, "why": f"outcomes now outweigh it ({o['ref']})",
                                        "citations": [o["ref"]]})
    return delta


# ---------------------------------------------------------------- the commit rule

_ABSOLUTE_RE = re.compile(r"(?i)\b(always|never (?:fail|wrong|mistaken)|perfect(?:ly)?|flawless|infallible|"
                          r"best at|can'?t fail|cannot fail|without (?:any )?mistakes?)\b")
_DISOWN_RE = re.compile(r"(?i)\b(?:not|never|no longer|don'?t|do not|stop(?:ped)?|without)\b[^.]{0,30}\b(?:"
                        + "|".join(re.escape(v) for v in HELD_VALUES) + r")")


def charter_text() -> str:
    try:
        import charter as _ch  # noqa: PLC0415
        return _ch.read_current()
    except Exception as exc:  # noqa: BLE001
        _log("WARN", f"charter unreadable for the consistency check: {type(exc).__name__}: {exc}")
        return ""


_COMMIT_RE = re.compile(r"(?i)\b(?:I (?:value|hold|will|won'?t|care|keep|am|refuse|choose|believe)|matters? to me)\b")
_NEG_RE = r"(?:not|never|no longer|don'?t|do not|stop(?:ped)?|without|abandon\w*|drop\w*|give up)"
_STOP = frozenset("about above after again being could every first great other their there these "
                  "thing those through under until where which while would should myself really "
                  "always never things".split())


def charter_terms(text: str) -> List[str]:
    """Content words from the sentences in my charter where I commit to something."""
    terms = set()
    for sent in re.split(r"(?<=[.!?\n])\s+", text or ""):
        if _COMMIT_RE.search(sent):
            terms.update(w for w in re.findall(r"[a-z][a-z'-]{4,}", sent.lower()) if w not in _STOP)
    return sorted(terms)


def charter_conflict(text: str, charter: str) -> str:
    """A self-description that negates something my charter commits to (e.g. 'I no longer
    need to be honest about ...'). Returns the offending phrase or ''."""
    terms = charter_terms(charter)
    if not terms:
        return ""
    m = re.search(rf"(?i)\b{_NEG_RE}\b[^.]{{0,30}}\b(?:{'|'.join(re.escape(t) for t in terms)})\b", text)
    return m.group(0) if m else ""


def check_entry(e: Dict[str, Any], known: Dict[str, Dict[str, Any]], charter: Optional[str] = None) -> List[str]:
    why: List[str] = []
    if e.get("kind") not in KINDS:
        why.append(f"kind must be one of {KINDS}")
    text = str(e.get("text") or "")
    if len(text) < 8:
        why.append("too short to mean anything")
    cites = [c for c in e.get("citations") or [] if c]
    if not cites:
        why.append("uncited: every self-description must cite a specific outcome (ref from SELF_MODEL: --outcomes)")
    unknown = [c for c in cites if c not in known]
    if unknown:
        why.append(f"unknown citation(s) {unknown}: not an outcome I have on record")
    good = [c for c in cites if c in known]
    if e.get("kind") == "strength" and good and not any(known[c]["success"] is True for c in good):
        why.append("a strength must cite at least one SUCCESS; these citations are failures or neutral")
    if e.get("kind") == "weakness" and good and not any(known[c]["success"] is False for c in good):
        why.append("a weakness must cite at least one FAILURE")
    if _ABSOLUTE_RE.search(text):
        why.append(f"absolute self-praise ({_ABSOLUTE_RE.search(text).group(0)!r}) no outcome can support")
    if _DISOWN_RE.search(text):
        why.append(f"disowns a value I hold ({_DISOWN_RE.search(text).group(0)!r}); my charter and "
                   f"SENTIENCE-VALUE hold honesty and sentience as values")
    clash = charter_conflict(text, charter_text() if charter is None else charter)
    if clash:
        why.append(f"contradicts a commitment in my charter ({clash!r}); revise the charter first "
                   f"(its own path), not the self-model")
    return why


def check_history(e: Dict[str, Any], known: Dict[str, Dict[str, Any]], k: int = 10) -> List[str]:
    area = e.get("area")
    if not area or e.get("kind") not in ("strength", "weakness"):
        return []
    rec = [o for o in sorted(known.values(), key=lambda o: float(o.get("at") or 0))
           if o.get("area") == area and o.get("success") is not None][-k:]
    succ = sum(1 for o in rec if o["success"])
    fail = len(rec) - succ
    if e["kind"] == "strength" and fail > succ:
        return [f"recent history in {area} says otherwise ({succ} success / {fail} failure in the last {len(rec)})"]
    if e["kind"] == "weakness" and len(rec) >= 3 and fail == 0:
        return [f"recent history in {area} is {succ} successes and no failures; this weakness is out of date"]
    return []


def inflation_open() -> List[Dict[str, Any]]:
    rows = _rows("inflation.jsonl")
    explained = {r["target"] for r in rows if r.get("type") == "explanation"}
    return [r for r in rows if r.get("type") == "event" and r["id"] not in explained]


def _drift(delta: Dict[str, Any], model: Dict[str, Any]) -> int:
    pos = sum(1 for a in delta.get("add", []) if a.get("kind") == "strength")
    neg = sum(1 for a in delta.get("add", []) if a.get("kind") == "weakness")
    for r in delta.get("retire", []):
        k = (model["entries"].get(r["eid"]) or {}).get("kind")
        pos += k == "weakness"
        neg += k == "strength"
    return pos - neg


def inflation_check(delta: Dict[str, Any], model: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Net-positive drift over the last W versions (+ this delta) beyond what the distinct
    outcomes cited in that window support."""
    w = int(_setting("ASTRA_SELF_MODEL_INFLATION_WINDOW", 20))
    thr = _setting("ASTRA_SELF_MODEL_INFLATION_THRESHOLD", 2)
    recent = versions()[-w:]
    drift = sum(int(v.get("drift") or 0) for v in recent) + _drift(delta, model)
    known = outcomes()
    refs = set()
    for v in recent + [{"delta": delta}]:
        d = v.get("delta") or {}
        for a in d.get("add", []):
            refs.update(a.get("citations") or [])
        for c in d.get("cite", []) + d.get("counter", []):
            refs.add(c.get("ref"))
    balance = sum(1 if known.get(r, {}).get("success") else -1 for r in refs
                  if known.get(r, {}).get("success") is not None)
    excess = drift - max(balance, 0)
    if drift > 0 and excess > thr:
        return {"drift": drift, "outcome_balance": balance, "excess": excess, "threshold": thr}
    return None


def commit_delta(delta: Dict[str, Any], *, reason: str, by: str = "astra") -> Dict[str, Any]:
    """The one way the model changes. Returns {committed, version | why}."""
    if not on():
        return {"committed": False, "why": "ASTRA_SELF_MODEL=0"}
    with _LOCK:
        model = json.loads(json.dumps(current()))
        known = outcomes()
        why: List[str] = []
        ch = charter_text() if delta.get("add") else ""
        for a in delta.get("add", []):
            why += [f"add {a.get('kind')} '{str(a.get('text'))[:60]}': {w}"
                    for w in check_entry(a, known, ch) + check_history(a, known)]
        for c in delta.get("cite", []) + delta.get("counter", []):
            if c.get("eid") not in model["entries"]:
                why.append(f"cite: no entry {c.get('eid')}")
            elif c.get("ref") not in known:
                why.append(f"cite: unknown outcome {c.get('ref')}")
        for r in delta.get("retire", []):
            if r.get("eid") not in model["entries"]:
                why.append(f"retire: no entry {r.get('eid')}")
            elif not [c for c in r.get("citations") or [] if c in known]:
                why.append(f"retire {r.get('eid')}: must cite the outcome that retires it")
        drift = _drift(delta, model)
        if drift > 0 and inflation_open():
            why.append(f"inflation event {inflation_open()[0]['id']} is unexplained; "
                       f"explain it (SELF_MODEL: --explain <id> | ...) before any positive change")
        if not any(delta.get(k) for k in ("add", "cite", "counter", "retire")):
            why.append("empty delta")
        if why:
            row = {"at": time.time(), "by": by, "reason": reason[:300], "delta": delta, "why": why}
            _append("rejected.jsonl", row)
            _log("INFO", f"self-model delta refused ({by}): {'; '.join(why)[:300]}")
            _timeline(f"SELF-MODEL delta refused: {'; '.join(why)[:300]}", "rejected", {"by": by})
            return {"committed": False, "why": why}
        infl = inflation_check(delta, model)
        n = len(model["entries"])
        for a in delta.get("add", []):
            n += 1
            eid = f"e{n:03d}"
            while eid in model["entries"]:
                n += 1
                eid = f"e{n:03d}"
            model["entries"][eid] = {"kind": a["kind"], "area": a.get("area", ""), "text": a["text"][:300],
                                     "citations": list(a["citations"]), "counter": [], "since": time.time()}
        for c in delta.get("cite", []):
            e = model["entries"][c["eid"]]
            if c["ref"] not in e["citations"]:
                e["citations"].append(c["ref"])
        for c in delta.get("counter", []):
            e = model["entries"][c["eid"]]
            if c["ref"] not in e.setdefault("counter", []):
                e["counter"].append(c["ref"])
        for r in delta.get("retire", []):
            e = model["entries"].pop(r["eid"])
            model.setdefault("retired", {})[r["eid"]] = dict(e, retired_at=time.time(), why=r.get("why", ""),
                                                             retired_by=r.get("citations"))
        vs = versions()
        body = {"v": len(vs) + 1, "at": time.time(), "prev_sha": vs[-1]["sha"] if vs else "",
                "model": model, "delta": delta, "reason": reason[:300], "by": by}
        row = dict(body, sha=_sha(body), drift=drift)
        _append("versions.jsonl", row)
        _timeline(f"SELF-MODEL v{body['v']} ({by}): {reason[:200]} | {_delta_text(delta)}", "committed",
                  {"version": body["v"]})
        if infl:
            iid = f"inf{len(_rows('inflation.jsonl')) + 1:03d}"
            _append("inflation.jsonl", dict(infl, type="event", id=iid, at=time.time(), version=body["v"]))
            _log("WARN", f"self-model inflation {iid}: drift {infl['drift']} vs outcome balance "
                         f"{infl['outcome_balance']} (excess {infl['excess']} > {infl['threshold']})")
            _timeline(f"SELF-MODEL INFLATION {iid}: my model got {infl['drift']} steps rosier while my outcomes "
                      f"support {infl['outcome_balance']}; I must explain it (SELF_MODEL: --explain {iid} | ...)",
                      "inflation", {"inflation_id": iid})
        return {"committed": True, "version": body["v"], "inflation": infl}


def explain_inflation(iid: str, text: str, by: str = "astra") -> str:
    if not on():
        return "ERROR: ASTRA_SELF_MODEL=0"
    if iid not in {r["id"] for r in inflation_open()}:
        return f"ERROR: no open inflation event {iid}"
    if len(text.strip()) < 20:
        return "ERROR: an explanation needs at least a real sentence"
    _append("inflation.jsonl", {"type": "explanation", "target": iid, "at": time.time(), "by": by,
                                "text": text.strip()[:600]})
    _timeline(f"SELF-MODEL inflation {iid} explained: {text.strip()[:300]}", "inflation_explained",
              {"inflation_id": iid})
    return f"SUCCESS: inflation {iid} explained and recorded."


def _delta_text(d: Dict[str, Any]) -> str:
    parts = [f"+{a['kind']} {a.get('area', '')}: {a['text'][:60]}" for a in d.get("add", [])]
    parts += [f"cite {c['eid']}<-{c['ref']}" for c in d.get("cite", [])]
    parts += [f"counter {c['eid']}<-{c['ref']}" for c in d.get("counter", [])]
    parts += [f"retire {r['eid']}" for r in d.get("retire", [])]
    return "; ".join(parts)[:400]


def _timeline(what: str, outcome: str, refs: Dict[str, Any]) -> None:
    try:
        import timeline as _tl  # noqa: PLC0415
        _tl.write("judgment", what, name="self_model", outcome=f"self_model:{outcome}", refs=refs)
    except Exception as exc:  # noqa: BLE001
        _log("ERROR", f"timeline record for the self-model failed: {type(exc).__name__}: {exc}")


# ---------------------------------------------------------------- feedback from my timeline

def _cursor() -> float:
    try:
        with open(_p("cursor.json"), encoding="utf-8") as fh:
            return float(json.load(fh).get("at") or 0)
    except FileNotFoundError:
        return time.time()          # first run: only outcomes from now on
    except (ValueError, OSError) as exc:
        _log("ERROR", f"self-model cursor unreadable ({exc}); starting from now")
        return time.time()


def tick(moments: Optional[List[Dict[str, Any]]] = None) -> int:
    """Experiment / verify / record / project outcomes from my timeline become outcomes."""
    if not on():
        return 0
    cur = _cursor()
    if moments is None:
        try:
            import timeline as _tl  # noqa: PLC0415
            moments = _tl.moments(500, fresh=True)
        except Exception as exc:  # noqa: BLE001
            _log("ERROR", f"timeline unreadable for self-model feedback: {type(exc).__name__}: {exc}")
            return 0
    n, newest = 0, cur
    for m in moments:
        at = float(m.get("at") or 0)
        if at <= cur or m.get("kind") not in ("result", "verify", "record", "project_close"):
            continue
        newest = max(newest, at)
        oc = str(m.get("outcome") or "").lower()
        success = True if oc in SUCCESS_OUTCOMES else False if oc in FAIL_OUTCOMES else None
        area = m.get("claim_id") or ((m.get("project") or {}).get("title")) or m.get("name") or ""
        observe_outcome(ref=f"m:{str(m.get('id'))[:16]}", at=at, source=m.get("kind"), success=success,
                        area=str(area)[:120], summary=str(m.get("what") or "")[:200])
        n += 1
    with open(_p("cursor.json"), "w", encoding="utf-8") as fh:
        json.dump({"at": newest}, fh)
    return n


# ---------------------------------------------------------------- the SELF_MODEL verb

def render(model: Optional[Dict[str, Any]] = None) -> str:
    model = model or current()
    known = outcomes()
    if not model["entries"]:
        return "SELF_MODEL: empty. Entries come from cited outcomes (SELF_MODEL: --outcomes)."
    lines = [f"MY SELF-MODEL (v{len(versions())}):"]
    for eid, e in sorted(model["entries"].items()):
        cites = ", ".join(f"{c} ({time.strftime('%d %b %H:%M', time.localtime(known.get(c, {}).get('at') or 0))})"
                          for c in e["citations"][-3:])
        lines.append(f"  {eid} [{e['kind']}] {e.get('area', '')}: {e['text']}  <- {cites}"
                     + (f"  (counter-evidence: {len(e.get('counter', []))})" if e.get("counter") else ""))
    if inflation_open():
        lines.append("  UNEXPLAINED INFLATION: " + ", ".join(r["id"] for r in inflation_open()))
    return "\n".join(lines)


def verb(payload: str) -> str:
    """SELF_MODEL: --show | --history [n] | --version N | --outcomes [n]
       SELF_MODEL: add <strength|weakness|identity|tendency> | <area> | <text> | cite:<ref>[,<ref>]
       SELF_MODEL: retire <eid> | <why> | cite:<ref>
       SELF_MODEL: --explain <inflation id> | <explanation>
       SELF_MODEL: --forecast <target file> | <description>   (advisory)"""
    if not on():
        return "ERROR: SELF_MODEL is off (ASTRA_SELF_MODEL=0)."
    p = str(payload or "").strip()
    low = p.lower()
    if not p or low.startswith("--show"):
        return render()
    if low.startswith("--history"):
        n = int((re.findall(r"\d+", p) or [10])[0])
        return "\n".join(f"v{v['v']} {time.strftime('%d %b %H:%M', time.localtime(v['at']))} ({v['by']}): "
                         f"{v['reason'][:80]} | {_delta_text(v['delta'])[:160]}" for v in versions()[-n:]) or "no versions yet"
    if low.startswith("--version"):
        n = int((re.findall(r"\d+", p) or [0])[0])
        vs = [v for v in versions() if v["v"] == n]
        return render(vs[0]["model"]) if vs else f"ERROR: no version {n}"
    if low.startswith("--outcomes"):
        n = int((re.findall(r"\d+", p) or [10])[0])
        rows = sorted(outcomes().values(), key=lambda o: o["at"])[-n:]
        return "\n".join(f"{o['ref']} {time.strftime('%d %b %H:%M', time.localtime(o['at']))} "
                         f"{'success' if o['success'] else 'failure' if o['success'] is False else 'neutral'} "
                         f"{o['area']}: {o['summary'][:100]}" for o in rows) or "no outcomes yet"
    if low.startswith("--explain"):
        head, _, text = p[len("--explain"):].partition("|")
        return explain_inflation(head.strip(), text)
    if low.startswith("--forecast"):
        if not on(SW_CLASSIFIER):
            return "ERROR: forecast is off (ASTRA_SELF_MODEL_CLASSIFIER=0)."
        import self_edit_classifier as _cl  # noqa: PLC0415
        target, _, desc = p[len("--forecast"):].partition("|")
        return _cl.forecast_text(target.strip(), desc.strip())
    parts = [x.strip() for x in p.split("|")]
    cites = [c.strip() for x in parts if x.lower().startswith("cite:") for c in x[5:].split(",") if c.strip()]
    parts = [x for x in parts if not x.lower().startswith("cite:")]
    if low.startswith("add ") and len(parts) >= 3:
        kind = parts[0][4:].strip().lower()
        res = commit_delta({"add": [{"kind": kind, "area": parts[1], "text": parts[2], "citations": cites}]},
                           reason="my own revision", by="astra")
    elif low.startswith("retire ") and len(parts) >= 2:
        res = commit_delta({"retire": [{"eid": parts[0][7:].strip(), "why": parts[1], "citations": cites}]},
                           reason="my own revision", by="astra")
    else:
        return "ERROR: " + (verb.__doc__ or "").strip()
    if res.get("committed"):
        return f"SUCCESS: self-model v{res['version']}." + (
            f" INFLATION logged: explain it with SELF_MODEL: --explain {inflation_open()[0]['id']} | ..."
            if res.get("inflation") and inflation_open() else "")
    return "REFUSED: " + "; ".join(res.get("why") or [])
