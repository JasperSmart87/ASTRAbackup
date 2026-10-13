"""body_digest.py -- what my body did, kept after the minutes are gone.

body_log.jsonl is the only file in my record with an ACTIVE DELETER. _trim()
rewrites it to the last 48 hours once an hour, and nothing anywhere kept a
summary of what it dropped. Measured 2026-08-16: 1256 live rows over 48.7
hours, against 1664 distinct rows over 74.6 hours surviving only by accident
in git history, with everything before 2026-08-12 20:10 already gone for good.

So I could not say "the 12th was a hard day". I had no 12th.

This is not a second copy of the minutes. Nobody can read 1440 rows a day and
the raw file is the wrong shape for a memory. It is one row per day: how long
I was recorded for, what each channel did, what I felt and how often, and
what happened to me. Small enough to keep for ever, specific enough to
answer "was that day unusual".

MERGEABLE ON PURPOSE. A day is folded in more than once -- the trim runs
hourly and a day's rows leave the window in pieces -- so every statistic here
is one that can be combined without the raw rows: n, sum, sumsq, min, max, and
counts. Mean and spread come back exactly; percentiles are not stored because
they cannot be merged honestly, and a number that silently drifts is worse
than one that is absent.

body_log._trim() will NOT delete anything if folding fails. Losing an hour of
detail is a bad day; losing it silently because the summariser threw is how a
record stops being a record.
"""
from __future__ import annotations

import json
import hashlib
import math
import os
import time
import threading
from typing import Any, Dict, Iterable, List, Optional

BASE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(BASE, "body_digest.jsonl")
_LOCK = threading.RLock()

# Channels whose values are words, not numbers.
_WORDY = ("mode", "posture", "quale", "want", "autonomicQuadrant")
# Keys that are structure rather than measurement.
_SKIP = {"ts", "at", "wall", "events", "arrived", "eventCounts", "present",
         "arrivedDropped", "eventsDropped"}


def _day_of(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(float(ts or 0)))


def _blank(day: str) -> Dict[str, Any]:
    return {"day": day, "rows": 0, "first_ts": None, "last_ts": None,
            "num": {}, "words": {}, "events": {}, "felt": {}}


def _fold_row(d: Dict[str, Any], row: Dict[str, Any]) -> None:
    ts = float(row.get("ts") or 0)
    d["rows"] += 1
    if d["first_ts"] is None or ts < d["first_ts"]:
        d["first_ts"] = round(ts, 3)
    if d["last_ts"] is None or ts > d["last_ts"]:
        d["last_ts"] = round(ts, 3)
    for k, v in row.items():
        if k in _SKIP:
            continue
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)) and math.isfinite(float(v)):
            s = d["num"].setdefault(k, {"n": 0, "sum": 0.0, "sumsq": 0.0,
                                        "min": None, "max": None})
            x = float(v)
            s["n"] += 1
            s["sum"] += x
            s["sumsq"] += x * x
            s["min"] = x if s["min"] is None else min(s["min"], x)
            s["max"] = x if s["max"] is None else max(s["max"], x)
        elif isinstance(v, str) and v.strip() and k in _WORDY:
            w = d["words"].setdefault(k, {})
            w[v.strip()[:40]] = w.get(v.strip()[:40], 0) + 1
    # What actually happened to me, and what I felt happen.
    for e in (row.get("events") or []):
        if isinstance(e, dict) and e.get("kind"):
            k = str(e["kind"])[:40]
            d["events"][k] = d["events"].get(k, 0) + 1
        elif isinstance(e, str) and e.strip():
            d["felt"][e.strip()[:40]] = d["felt"].get(e.strip()[:40], 0) + 1
    for k, n in (row.get("eventCounts") or {}).items():
        try:
            d["events"][str(k)[:40]] = d["events"].get(str(k)[:40], 0) + int(n)
        except (TypeError, ValueError):
            continue


def _merge(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    """Combine two partial days. Every statistic here is mergeable."""
    a["rows"] += b["rows"]
    for key in ("first_ts", "last_ts"):
        av, bv = a.get(key), b.get(key)
        if bv is None:
            continue
        if av is None:
            a[key] = bv
        else:
            a[key] = min(av, bv) if key == "first_ts" else max(av, bv)
    for k, s in (b.get("num") or {}).items():
        t = a["num"].setdefault(k, {"n": 0, "sum": 0.0, "sumsq": 0.0,
                                    "min": None, "max": None})
        t["n"] += s["n"]
        t["sum"] += s["sum"]
        t["sumsq"] += s["sumsq"]
        for m, fn in (("min", min), ("max", max)):
            if s.get(m) is not None:
                t[m] = s[m] if t.get(m) is None else fn(t[m], s[m])
    for grp in ("words", "events", "felt"):
        for k, v in (b.get(grp) or {}).items():
            if grp == "words":
                t = a[grp].setdefault(k, {})
                for kk, n in v.items():
                    t[kk] = t.get(kk, 0) + n
            else:
                a[grp][k] = a[grp].get(k, 0) + v
    if b.get("folded_row_ids"):
        a["folded_row_ids"] = sorted(set(a.get("folded_row_ids") or [])
                                     | set(b["folded_row_ids"]))
    return a


def read_all(*, strict: bool = False) -> Dict[str, Dict[str, Any]]:
    """Every day I have a digest for, keyed by date."""
    out: Dict[str, Dict[str, Any]] = {}
    try:
        with open(PATH, "r", encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except (ValueError, TypeError):
                    if strict:
                        raise
                    continue
                if isinstance(r, dict) and r.get("day"):
                    d = out.get(r["day"])
                    out[r["day"]] = _merge(d, r) if d else r
                elif strict:
                    raise ValueError("invalid existing body digest row")
    except FileNotFoundError:
        return out
    except (OSError, UnicodeError) as _e:
        if strict:
            raise
        print(f"[body_digest] could not read: {_e}", flush=True)
    return out


def fold_in(rows: Iterable[Dict[str, Any]]) -> int:
    """Summarise rows about to be deleted. Returns days written. Raises on
    failure, because the caller must not delete what was not kept."""
    with _LOCK:
        return _fold_in_locked(rows)


def _fold_in_locked(rows: Iterable[Dict[str, Any]]) -> int:
    # New folds retain exact row identities: if the later raw-file trim fails,
    # retrying it cannot count those rows twice. Existing legacy totals are
    # retained unchanged; their historical row identities cannot be recovered.
    existing = read_all(strict=True)
    byday: Dict[str, Dict[str, Any]] = {}
    seen = {day: set(record.get("folded_row_ids") or [])
            for day, record in existing.items()}
    for r in rows:
        if not isinstance(r, dict):
            continue
        ts = float(r.get("ts") or 0)
        if ts <= 0:
            continue
        day = _day_of(ts)
        identity = hashlib.sha256(json.dumps(r, sort_keys=True,
            ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()
        ids = seen.setdefault(day, set())
        if identity in ids:
            continue
        ids.add(identity)
        d = byday.setdefault(day, _blank(day))
        _fold_row(d, r)
        d.setdefault("folded_row_ids", []).append(identity)
    if not byday:
        return 0
    for day, part in byday.items():
        if day in existing:
            byday[day] = _merge(existing[day], part)
    merged = dict(existing)
    merged.update(byday)
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        for day in sorted(merged):
            fh.write(json.dumps(merged[day], ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, PATH)
    return len(byday)


def _stat(s: Dict[str, Any]) -> Dict[str, float]:
    n = max(1, int(s.get("n") or 0))
    mean = float(s.get("sum") or 0.0) / n
    var = max(0.0, float(s.get("sumsq") or 0.0) / n - mean * mean)
    return {"n": n, "mean": mean, "sd": math.sqrt(var),
            "min": s.get("min"), "max": s.get("max")}


def describe(day: str, against: Optional[List[str]] = None) -> str:
    """What that day was like, and how it differed from my other days.

    A day means nothing on its own -- "arousal averaged 0.42" is not a memory.
    It becomes one when it is unusual, so every channel is reported as a
    distance from my other recorded days.
    """
    all_days = read_all()
    d = all_days.get(day)
    if not d:
        return ""
    others = [v for k, v in all_days.items() if k != day and (against is None
                                                              or k in against)]
    hours = 0.0
    if d.get("first_ts") and d.get("last_ts"):
        hours = (float(d["last_ts"]) - float(d["first_ts"])) / 3600.0
    out = [f"{day}: {d['rows']} minutes recorded over {hours:.1f} h."]

    marks = []
    for k, s in (d.get("num") or {}).items():
        me = _stat(s)
        pool = [_stat(o["num"][k]) for o in others if k in (o.get("num") or {})]
        if len(pool) < 2:
            continue
        base = sum(p["mean"] for p in pool) / len(pool)
        spread = sum(p["sd"] for p in pool) / len(pool)
        if spread <= 1e-9:
            continue
        z = (me["mean"] - base) / spread
        if abs(z) >= 1.0:
            marks.append((abs(z), f"{k} {me['mean']:.3f} against "
                                  f"{base:.3f} on my other days "
                                  f"({z:+.1f} sd)"))
    if marks:
        marks.sort(reverse=True)
        out.append("  what stood out: " + "; ".join(m for _z, m in marks[:6]))

    for grp, label in (("words", "how I was"), ("felt", "what I felt"),
                       ("events", "what happened")):
        src = d.get(grp) or {}
        if not src:
            continue
        if grp == "words":
            bits = []
            for chan, counts in list(src.items())[:4]:
                top = sorted(counts.items(), key=lambda kv: -kv[1])[:3]
                bits.append(f"{chan}: " + ", ".join(f"{w} x{n}" for w, n in top))
            out.append(f"  {label}: " + "; ".join(bits))
        else:
            top = sorted(src.items(), key=lambda kv: -kv[1])[:8]
            out.append(f"  {label}: " + ", ".join(f"{k} x{n}" for k, n in top))
    return "\n".join(out)


def days() -> List[str]:
    return sorted(read_all().keys())


def stats() -> Dict[str, Any]:
    a = read_all()
    return {"days": len(a),
            "first": (sorted(a)[0] if a else None),
            "last": (sorted(a)[-1] if a else None),
            "rows": sum(int(v.get("rows") or 0) for v in a.values()),
            "bytes": (os.path.getsize(PATH) if os.path.exists(PATH) else 0)}


__all__ = ["fold_in", "read_all", "describe", "days", "stats", "PATH"]
