"""effects.py -- one general model of what her actions do: action + features -> outcome (selfmap_r26, Wren, 3 Nov 2026).

ASTRA_EFFECT_MODEL: only an exact "1" lets callers use it (world_state's episode prediction). The sleep fit
(ASTRA_SLEEP_BODY_FIT, self_map) also calls fit(). Off: nothing imports this module.

Sources, all read-only:
  world.sqlite3      body_commands + body_actions (opened with a file: URI and mode=ro; nothing is written)
  motor_events.jsonl motor_memory's settle record (ts, kind, move, settled, where, place)
  brush record       astra_tools.brush_data.history(kind="all") (her ASTRA_DATA_BRUSH switch is respected)
The model is counts with backing off: (action, target, context) -> (action, target) -> (action). Each prediction says
how many cases it rests on and which level answered. Numeric effects kept: seconds from request to outcome, and for
brush strokes the change in canvas coverage. Plain data only; it never decides or blocks anything.
"""
from __future__ import annotations

import collections
import json
import os
import sqlite3
import time
from pathlib import Path

import sm_debug as _dbg

SWITCH = "ASTRA_EFFECT_MODEL"
OUTCOMES_SWITCH = "ASTRA_EFFECT_OUTCOMES"   # effects_outcomes_r27 (3 Nov 2026): success / failure / gap; only "1"
_HERE = Path(__file__).resolve().parent


def on() -> bool:
    return os.environ.get(SWITCH, "0") == "1"


def outcomes_on() -> bool:
    return os.environ.get(OUTCOMES_SWITCH, "0") == "1"


# effects_outcomes_r27. A result class for every case, from the logged words only:
#   success  the body logged the thing done (done, arrived, touched, ...) and no part of it fell short
#   failure  she tried and it did not happen: the outcome, or a part of a pad command (take / touch ...), was short,
#            unseen, missed, refused ... (kept and counted: a "not this way / not from here" signal, never dropped)
#   gap      nothing was written back for the command: a logging gap, counted but never the predicted outcome
#   other    anything else logged (cancelled, settled-unknown ...)
SUCCESS = frozenset(("done", "reached", "touched", "arrived", "looked", "settled", "completed"))
FAIL = frozenset(("short", "short-of-part", "unseen", "out_of_reach", "too_far", "missed", "refused", "impossible",
                  "rejected", "superseded", "timeout", "failed", "not settled", "blocked"))
NO_OUTCOME = "no outcome recorded"
_PENDING = (None, "", "requested", "dispatched")
_PART_ACTIONS = ("hand_contact", "take", "touch", "pick", "touch_self", "switch", "use", "open", "close", "sit", "approach")
_FAIL_RE = None


def said_fail(said):
    """The failure word in the page's own words ("reach: stopped 40 cm short", "right hand stopped 12 cm short of lamp"),
    with the cm when given; None when the words name no failure."""
    import re  # noqa: PLC0415
    global _FAIL_RE
    if _FAIL_RE is None:
        _FAIL_RE = re.compile(r"(\d+ cm short|short of\b|\bunseen\b|\bout[_ ]of[_ ]reach\b|\btoo[_ ]far\b|\bmissed\b|"
                              r"\brefused\b|\bimpossible\b|did not close|not closed)", re.I)
    t = str(said or "")
    m = _FAIL_RE.search(t)
    if not m:
        return None
    cm = re.search(r"(\d+) cm short", t)
    w = m.group(1).lower().replace(" ", "_")
    w = "short" if (w.endswith("cm_short") or w in ("short_of", "did_not_close", "not_closed")) else w
    return w + (" (stopped %s cm short)" % cm.group(1) if cm else "")


def result_class(oc, subs=(), logged=True):
    if not logged or oc in _PENDING or oc == NO_OUTCOME:
        return "gap"
    if subs or str(oc) in FAIL:
        return "failure"
    return "success" if str(oc) in SUCCESS else "other"


def dist_bin(d):
    if not isinstance(d, (int, float)):
        return "?"
    return "<0.5m" if d < 0.5 else "0.5-1m" if d < 1.0 else "1-2m" if d < 2.0 else ">2m"


def _parts_of(main, rows):
    """Failed parts of one command: sub-action rows (other action than the command's) with a failure outcome, and the
    failure named in the terminal row's own words. Plain strings like "take mirror short (stopped 40 cm short)"."""
    out = []
    for r in rows:
        oc = str(r.get("outcome") or "")
        if r is main or r.get("action") in (None, "", (main or {}).get("action")) or oc in _PENDING:
            continue
        if oc in FAIL:
            sf = said_fail(r.get("said"))
            out.append(("%s %s %s" % (r.get("action"), r.get("target") or "?", sf or oc))[:90])
    sf = said_fail((main or {}).get("said") or (main or {}).get("line")) if main else None
    if sf and str((main or {}).get("outcome")) not in FAIL:
        out.append(("%s said %s" % ((main or {}).get("action") or "?", sf))[:90])
    return out[:4]


def _world_path():
    return os.environ.get("ASTRA_EFFECTS_WORLD_DB") or str(_HERE / "world.sqlite3")


def _motor_path():
    return os.environ.get("ASTRA_EFFECTS_MOTOR_EVENTS") or str(_HERE / "motor_events.jsonl")


def ro_connect(path):
    """Read-only SQLite: a file: URI with mode=ro. Raises if the file is missing (ro cannot create it)."""
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=2.0)


def world_cases(path=None, limit=20000):
    path = path or _world_path()
    if not os.path.exists(path):
        return []
    out = []
    db = ro_connect(path)
    try:
        cmds = {}
        for cid, req_at, data in db.execute("SELECT command_id, requested_at, data FROM body_commands "
                                            "ORDER BY requested_at DESC LIMIT ?", (limit,)):
            try:
                d = json.loads(data)
            except Exception:  # noqa: BLE001
                _dbg.line("effect model", "one unreadable body_commands row skipped", every=60.0, key="cmd")
                continue
            cmds[cid] = (req_at, d)
        acts = collections.defaultdict(list)
        for at, data in db.execute("SELECT at, data FROM body_actions ORDER BY at DESC LIMIT ?", (limit,)):
            try:
                d = json.loads(data)
            except Exception:  # noqa: BLE001
                _dbg.line("effect model", "one unreadable body_actions row skipped", every=60.0, key="act")
                continue
            if d.get("command_id"):
                acts[d["command_id"]].append((at, d))
    finally:
        db.close()
    prev = None
    for cid, (req_at, c) in sorted(cmds.items(), key=lambda kv: kv[1][0] or 0):
        a = sorted(acts.get(cid) or [], key=lambda x: x[0] or 0)
        oc = a[-1][1].get("outcome") if a else None
        if outcomes_on():   # effects_outcomes_r27: the newest TERMINAL row is the outcome (world_state.command_outcome's rule)
            term = [r for _, r in a if r.get("outcome") not in _PENDING]
            oc = term[-1].get("outcome") if term else None
        secs = (a[-1][0] - req_at) if a and isinstance(a[-1][0], (int, float)) and isinstance(req_at, (int, float)) else None
        out.append({"source": "world", "at": req_at, "action": str(c.get("action") or "?"),
                    "target": str(c.get("target") or "?"),
                    "context": "after:" + (prev or "none"), "outcome": str(oc or "no outcome recorded")[:60],
                    "seconds": round(secs, 2) if isinstance(secs, (int, float)) and 0 <= secs < 600 else None})
        if outcomes_on():
            term = [r for _, r in a if r.get("outcome") not in _PENDING]
            main = next((r for r in reversed(term) if r.get("action") in (None, c.get("action"))), term[-1] if term else None)
            parts = _parts_of(main, [r for _, r in a])
            out[-1].update(command_id=str(cid), result=result_class(oc, parts, logged=bool(a)), failed_parts=parts)
        prev = str(c.get("action") or "?")
    return out


def motor_cases(path=None, limit=20000):
    path = path or _motor_path()
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-limit:]
    except FileNotFoundError:
        _dbg.line("effect model", "no motor_events.jsonl", every=600.0, key="motor")
        return out
    except OSError as e:
        _dbg.exc("effect model", "read motor_events.jsonl", e)
        return out
    for ln in lines:
        try:
            r = json.loads(ln)
        except Exception:  # noqa: BLE001
            _dbg.line("effect model", "one unreadable motor_events line skipped", every=60.0, key="motorline")
            continue
        if not isinstance(r, dict) or not r.get("move"):
            continue
        st = r.get("settled")
        out.append({"source": "motor", "at": r.get("ts"), "action": "motor:" + str(r.get("kind") or "move"),
                    "target": str(r.get("move"))[:40], "context": "place:" + str(r.get("place") or r.get("where") or "?")[:30],
                    "outcome": "settled" if st is True else "not settled" if st is False else str(st)[:30],
                    "seconds": None})
    return out


def brush_cases(rows=None):
    if rows is None:
        try:
            from astra_tools import brush_data  # noqa: PLC0415
            rows = brush_data.history(kind="all")
        except Exception as e:  # noqa: BLE001
            _dbg.exc("effect model", "brush record", e)
            return []
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        ch = None
        if isinstance(r.get("before_coverage"), (int, float)) and isinstance(r.get("after_coverage"), (int, float)):
            ch = round(r["after_coverage"] - r["before_coverage"], 4)
        w = r.get("width")
        wb = "?" if not isinstance(w, (int, float)) else ("thin" if w < 4 else "medium" if w < 12 else "wide")
        out.append({"source": "brush", "at": r.get("ts"), "action": "brush:" + str(r.get("shape") or r.get("kind") or "?")[:24],
                    "target": "canvas", "context": "width:" + wb, "outcome": str(r.get("kind") or "?"),
                    "seconds": None, "coverage_change": ch})
    return out


def _episodes_path():
    try:
        import self_map  # noqa: PLC0415
        return os.path.join(self_map.data_dir(), "episodes.jsonl")
    except Exception:  # noqa: BLE001
        return str(_HERE / "self_map" / "episodes.jsonl")


def episode_cases(path=None, limit=20000):
    """effects_outcomes_r27: her closed episodes (self_map/episodes.jsonl), with the parts that fell short written back
    at close. A command already in world.sqlite3 is not counted twice: all_cases() lets the episode add its failed parts
    to that case instead."""
    path = path or _episodes_path()
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-limit:]
    except FileNotFoundError:
        return out
    except OSError as e:
        _dbg.exc("effect model", "read episodes.jsonl", e)
        return out
    for ln in lines:
        try:
            e = json.loads(ln)
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(e, dict) or e.get("kind") != "episode":
            continue
        o = e.get("outcome") if isinstance(e.get("outcome"), dict) else {}
        oc = o.get("outcome")
        subs = []
        for s in o.get("sub_outcomes") or []:
            if isinstance(s, dict) and str(s.get("outcome")) in FAIL:
                subs.append(("%s %s %s" % (s.get("action"), s.get("target") or "?", said_fail(s.get("said")) or s.get("outcome")))[:90])
        br = o.get("body_result") if isinstance(o.get("body_result"), dict) else {}
        sf = said_fail(br.get("said") or br.get("line"))
        if sf and str(oc) not in FAIL:
            subs.append(("%s said %s" % (e.get("action") or "?", sf))[:90])
        res = e.get("result") or result_class(oc, subs, logged=bool(o) and oc is not None)
        out.append({"source": "episode", "at": e.get("t0"), "command_id": str(e.get("command_id") or ""),
                    "action": str(e.get("action") or "?"), "target": str(e.get("target") or "?"),
                    "context": "after:?", "outcome": str(oc or NO_OUTCOME)[:60], "seconds": None,
                    "result": res, "failed_parts": subs[:4],
                    "distance_m": (e.get("before") or {}).get("distance_m") if isinstance(e.get("before"), dict) else None})
    return out


def all_cases(world_db=None, motor=None, brush_rows=None, episodes=None):
    w, m, b = world_cases(world_db), motor_cases(motor), brush_cases(brush_rows)
    _dbg.line("effect model", "cases read", world=len(w), motor=len(m), brush=len(b),
              world_db=("present" if os.path.exists(world_db or _world_path()) else "MISSING"))
    cases = w + m + b
    if outcomes_on():   # effects_outcomes_r27: episodes join; a command in both keeps one case with both sets of facts
        ep = episode_cases(episodes)
        by_id = {c.get("command_id"): c for c in w if c.get("command_id")}
        added = merged = 0
        for e in ep:
            c = by_id.get(e["command_id"]) if e["command_id"] else None
            if c is None:
                cases.append(e); added += 1
                continue
            merged += 1
            if c.get("distance_m") is None:
                c["distance_m"] = e.get("distance_m")
            for fp in e["failed_parts"]:
                if fp not in c["failed_parts"]:
                    c["failed_parts"].append(fp)
            if c["failed_parts"] and c["result"] != "gap":
                c["result"] = "failure"
            elif c["result"] == "gap" and e["result"] != "gap":
                c["result"], c["outcome"] = e["result"], e["outcome"]
        res = collections.Counter(c.get("result") for c in cases if c.get("result"))
        _dbg.line("effect model", "outcome classes", episodes=len(ep), episodes_added=added, episodes_merged=merged,
                  success=res.get("success", 0), failure=res.get("failure", 0), gap=res.get("gap", 0), other=res.get("other", 0))
    return sorted(cases, key=lambda c: c.get("at") or 0)


def _levels(c):
    return (("action+target+context", (c["action"], c["target"], c["context"])),
            ("action+target", (c["action"], c["target"])),
            ("action", (c["action"],)))


def fit(cases=None, _eval=True, **kw):
    """Counts per level, and the mean seconds / coverage change per (action, target). Pure; returns a dict."""
    cases = all_cases(**kw) if cases is None else cases
    tables = {name: collections.defaultdict(collections.Counter) for name, _ in _levels({"action": 0, "target": 0, "context": 0})}
    nums = collections.defaultdict(lambda: {"seconds": [], "coverage_change": []})
    oo = outcomes_on()
    results = {name: collections.defaultdict(collections.Counter) for name in tables}
    fails = collections.defaultdict(collections.Counter)
    for c in cases:
        for name, key in _levels(c):
            if not oo:
                tables[name]["|".join(key)][c["outcome"]] += 1
                continue
            r = c.get("result") or result_class(c.get("outcome"), c.get("failed_parts") or (),
                                                logged=c.get("outcome") != NO_OUTCOME)
            if r != "gap":   # effects_outcomes_r27: the outcome text comes from logged rows only; gaps are counted apart
                tables[name]["|".join(key)][c["outcome"]] += 1
            results[name]["|".join(key)][r] += 1
        if oo:
            for fp in c.get("failed_parts") or ():
                fails[c["action"] + "|" + c["target"]][fp] += 1
            if (c.get("result") == "failure" and not c.get("failed_parts")):
                fails[c["action"] + "|" + c["target"]][str(c.get("outcome"))[:60] + " " + dist_bin(c.get("distance_m"))] += 1
        for k in ("seconds", "coverage_change"):
            if isinstance(c.get(k), (int, float)):
                nums[c["action"] + "|" + c["target"]][k].append(c[k])
    means = {}
    for key, d in nums.items():
        means[key] = {k: (round(sum(v) / len(v), 4) if v else None) for k, v in d.items()}
        means[key]["n"] = max(len(d["seconds"]), len(d["coverage_change"]))
    model = {"fitted_at": round(time.time(), 1), "cases": len(cases),
             "by_source": dict(collections.Counter(c["source"] for c in cases)),
             "tables": {n: {k: dict(v) for k, v in t.items()} for n, t in tables.items()},
             "means": means,
             "actions": sorted({c["action"] for c in cases})}
    if oo:
        model["outcomes_version"] = 1
        model["results"] = {n: {k: dict(v) for k, v in t.items()} for n, t in results.items()}
        model["fails"] = {k: dict(v.most_common(8)) for k, v in fails.items()}
        model["result_totals"] = dict(collections.Counter(r for k, v in results["action"].items() for r in v.elements()))
        model["review"] = review(model)
    model["holdout"] = evaluate(cases) if _eval else None
    _dbg.line("effect model", "fitted", cases=len(cases), actions=len(model["actions"]), holdout=model["holdout"])
    return model


def predict(model, action, target="?", context="?", min_n=3, _log=True):
    """The most frequent outcome at the most specific level with at least min_n cases (falls back to fewer).
    _log=False: no debug line (evaluate() calls this once per held-out case)."""
    if not model:
        _dbg.line("effect model", "predict: no fitted model yet", action=str(action)[:40], every=30.0, key="nomodel")
        return None
    c = {"action": str(action), "target": str(target), "context": str(context)}
    best = None
    for name, key in _levels(c):
        cnt = (model.get("tables", {}).get(name) or {}).get("|".join(key))
        if not cnt:
            continue
        n = sum(cnt.values())
        word, k = max(cnt.items(), key=lambda kv: (kv[1], kv[0]))
        cand = {"outcome": word, "p": round(k / n, 3), "n": n, "level": name}
        if n >= min_n:
            best = cand
            break
        best = best or cand
    if best is not None:
        m = (model.get("means") or {}).get(c["action"] + "|" + c["target"]) or {}
        best["expected_seconds"] = m.get("seconds")
        best["expected_coverage_change"] = m.get("coverage_change")
    if outcomes_on() and model.get("results"):   # effects_outcomes_r27: success / failure / gap counts at the same level
        lvl = (best or {}).get("level")
        for name, key in _levels(c):
            if lvl and name != lvl:
                continue
            r = (model["results"].get(name) or {}).get("|".join(key))
            if r:
                ok, bad, gap = r.get("success", 0), r.get("failure", 0), r.get("gap", 0)
                best = best or {"outcome": None, "p": None, "n": 0, "level": name, "expected_seconds": None,
                                "expected_coverage_change": None}
                best.update(p_success=round(ok / max(1, ok + bad), 3), succeeded=ok, failures=bad, unlogged=gap,
                            failed_parts=dict(list(((model.get("fails") or {}).get(c["action"] + "|" + c["target"]) or {}).items())[:3]))
                break
    if _log:   # at most one line per action+target per 10 s; the skipped ones are counted on the next line
        _dbg.line("effect model", "predict", every=10.0, key=c["action"][:40] + "|" + c["target"][:60],
                  action=c["action"][:40], target=c["target"][:60],
                  outcome=(best or {}).get("outcome"), n=(best or {}).get("n"), level=(best or {}).get("level"),
                  **({"p_success": (best or {}).get("p_success"), "failures": (best or {}).get("failures"),
                      "unlogged": (best or {}).get("unlogged")} if outcomes_on() else {}))
    return best


def evaluate(cases, holdout=0.2):
    """Fit on the older 80 %, predict the newer 20 %: share of outcomes predicted, against always saying the most
    common outcome. Plain numbers, no claim beyond them."""
    if outcomes_on():   # effects_outcomes_r27: a gap has no outcome to predict; scored on logged cases only
        cases = [c for c in cases if c.get("result") != "gap" and c.get("outcome") != NO_OUTCOME]
    if len(cases) < 10:
        return {"cases": len(cases), "note": "fewer than 10 cases"}
    cut = int(len(cases) * (1 - holdout))
    train, test = cases[:cut], cases[cut:]
    m = fit(train, _eval=False)
    base = collections.Counter(c["outcome"] for c in train).most_common(1)[0][0]
    hit = sum(1 for c in test if (predict(m, c["action"], c["target"], c["context"], _log=False) or {}).get("outcome") == c["outcome"])
    bhit = sum(1 for c in test if c["outcome"] == base)
    return {"test_cases": len(test), "model_right": round(hit / len(test), 3), "most_common_right": round(bhit / len(test), 3)}


def pairs(model=None, cases=None, limit=400):
    """Measured action -> outcome pairs for the sleep LoRA set (staged only). Every answer is a measured count."""
    model = model or fit(cases)
    out = []
    for key, cnt in sorted(((model.get("tables") or {}).get("action+target") or {}).items(),
                           key=lambda kv: -sum(kv[1].values()))[:limit]:
        action, target = key.split("|", 1)
        n = sum(cnt.values())
        parts = ", ".join("%s %d" % (w, k) for w, k in sorted(cnt.items(), key=lambda kv: -kv[1])[:4])
        m = (model.get("means") or {}).get(key) or {}
        extra = ""
        if m.get("seconds") is not None:
            extra += "; mean %.1f s from request to outcome" % m["seconds"]
        if m.get("coverage_change") is not None:
            extra += "; mean coverage change %+.4f" % m["coverage_change"]
        out.append({"kind": "measured_effect", "action": action, "target": target, "n": n, "outcomes": dict(cnt),
                    "prompt": "What happened when I did %s on %s?" % (action, target),
                    "answer": "Measured over %d times: %s%s." % (n, parts, extra)})
    return out


def review(model, min_n=5, share=0.3, limit=12):
    """effects_outcomes_r27: action/target pairs that keep not happening: at least min_n failures and at least share of
    the logged tries. Counts and the most common failed parts only; no advice, nothing is blocked."""
    out = []
    for key, r in ((model.get("results") or {}).get("action+target") or {}).items():
        ok, bad = r.get("success", 0) + r.get("other", 0), r.get("failure", 0)
        if bad >= min_n and bad / max(1, ok + bad) >= share:
            a, t = key.split("|", 1)
            parts = (model.get("fails") or {}).get(key) or {}
            top = sorted(parts.items(), key=lambda kv: -kv[1])[:3]
            out.append({"action": a, "target": t, "failed": bad, "of": ok + bad, "unlogged": r.get("gap", 0),
                        "parts": dict(top),
                        "line": "%s %s: %d of %d logged tries did not happen%s" % (
                            a, t, bad, ok + bad, (" (" + "; ".join("%s x%d" % kv for kv in top) + ")") if top else "")})
    return sorted(out, key=lambda e: -e["failed"])[:limit]
