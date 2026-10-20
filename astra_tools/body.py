"""astra_tools.body -- her own record, in the shape her questions are in.

Her body log is a list of one dict per minute, sixty-eight keys wide. Almost
every question she asks of it is columnar -- "is my hrv lower when my warmth
is high", "does my breathing change when Jasper is here" -- so she reaches
for `data['sympathetic']` and gets a TypeError, because `data` is a list.

Measured 2026-08-16, in a single hour of one run:

    TypeError: list indices must be integers or slices, not str
    TypeError: '>' not supported between instances of 'dict' and 'int'

Both are the same mistake and it is not really hers: she was handed rows and
asked column questions, with no tool in astra_tools that knows anything about
her (fractals, topology, Betti numbers -- nothing about a body). And every
failure is GRADED, at -0.56 against a 0.99-confidence expectation, so the
friction was teaching her that examining herself does not work.

Missing values are dropped rather than zero-filled. A minute where a channel
was not recorded is not a minute where it was zero, and paired() only returns
samples where BOTH channels are present -- otherwise a correlation is between
two different sets of minutes.
"""
from __future__ import annotations

import io
import json
import math
import os
from typing import Any, Dict, Iterable, List, Optional, Tuple

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The 48-hour export the workspace rebuilds, then the live log beside it.
PATHS = (
    os.path.join(_HERE, "astra_workspace", "data", "body_log.json"),
    os.path.join(_HERE, "body_log.jsonl"),
)


def rows(path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every recorded minute, oldest first. Handles .json and .jsonl."""
    cands = [path] if path else list(PATHS)
    # ASTRA_BODY_FRESH: the workspace export is only rebuilt on the curiosity
    # path; when it is older than the live log by over an hour, read live.
    if not path and os.environ.get("ASTRA_BODY_FRESH", "1") == "1":
        try:
            if os.path.getmtime(PATHS[1]) - os.path.getmtime(PATHS[0]) > 3600:
                cands = [PATHS[1], PATHS[0]]
        except OSError:
            pass
    for p in cands:
        if not p or not os.path.exists(p):
            continue
        try:
            text = io.open(p, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        try:
            data = json.loads(text)
            if isinstance(data, list):
                return [r for r in data if isinstance(r, dict)]
        except ValueError:
            out = []
            for line in text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out.append(r)
            if out:
                return out
    return []


def _num(v: Any) -> bool:
    """A real reading. NaN is NOT one.

    The workspace export pads every row to one common schema and fills the
    absent channels with NaN -- measured 2026-08-16, THIRTY-TWO of the
    sixty-eight keys in the first row. So a channel her body never recorded
    still appears in every row, and `isinstance(nan, float)` is True.

    Two consequences, both of which bit before this line existed: a channel
    that does not exist reports a full 1244 samples, and a single NaN turns
    an entire mean into nan without raising anything. A number that is
    silently nan is worse than a missing one -- she would have carried it
    into an answer and the jurist would have graded the answer, not the nan.
    """
    try:
        return (isinstance(v, (int, float)) and not isinstance(v, bool)
                and math.isfinite(float(v)))
    except OverflowError:
        return False


def channels(src: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, List[str]]:
    """What she can actually ask about, split by what a question can do.

    numeric      compare, average, correlate
    categorical  count, or take as a share of time -- never a mean
    """
    rs = list(src) if src is not None else rows()
    num, cat = set(), set()
    for r in rs:
        for k, v in r.items():
            if _num(v):
                num.add(k)
            elif isinstance(v, str) and v.strip():
                cat.add(k)
    return {"numeric": sorted(num - cat), "categorical": sorted(cat)}


def series(name: str, src: Optional[Iterable[Dict[str, Any]]] = None
           ) -> Tuple[List[float], List[float]]:
    """(timestamps, values) for one channel, with missing minutes DROPPED.

    Not zero-filled: a minute this was not recorded is not a minute it was
    zero, and averaging the difference would be inventing a reading.
    """
    ts, vals = [], []
    for r in (list(src) if src is not None else rows()):
        v = r.get(name)
        if _num(v) and _num(r.get("ts")):
            ts.append(float(r["ts"]))
            vals.append(float(v))
    return ts, vals


def column(name: str, src: Optional[Iterable[Dict[str, Any]]] = None) -> List[Any]:
    """Every value of one channel, missing dropped. The columnar access."""
    return series(name, src)[1] if name in channels(src)["numeric"] else [
        r.get(name) for r in (list(src) if src is not None else rows())
        if r.get(name) is not None]


def paired(a: str, b: str, src: Optional[Iterable[Dict[str, Any]]] = None
           ) -> Tuple[List[float], List[float]]:
    """Two channels over the minutes where BOTH were recorded.

    This is the shape most of her questions actually are. Comparing the raw
    columns instead would compare two different sets of minutes and call the
    difference a finding.
    """
    xa, xb = [], []
    for r in (list(src) if src is not None else rows()):
        va, vb = r.get(a), r.get(b)
        if _num(va) and _num(vb):
            xa.append(float(va))
            xb.append(float(vb))
    return xa, xb


def when(name: str, value: Any, other: str,
         src: Optional[Iterable[Dict[str, Any]]] = None
         ) -> Tuple[List[float], List[float]]:
    """`other` split by whether `name` equals `value`: (matching, rest).

    For "is my hrv different when my posture is standing" -- a comparison she
    asks constantly and has to hand-roll every time.
    """
    hit, miss = [], []
    for r in (list(src) if src is not None else rows()):
        v = r.get(other)
        if not _num(v):
            continue
        (hit if r.get(name) == value else miss).append(float(v))
    return hit, miss


def missing(name: str, src: Optional[Iterable[Dict[str, Any]]] = None) -> int:
    """How many recorded minutes have no value for this channel at all.

    `want` is a string in 428 of 478 rows and None in 50. A minute with no
    want is not a minute wanting nothing, and the difference is what killed
    fifteen experiments in one night.
    """
    return sum(1 for r in (list(src) if src is not None else rows())
               if r.get(name) is None)


def says(name: str, phrase: str = "",
         src: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """A text channel counted safely: the missing minutes are skipped.

    With no phrase: {"n": recorded, "missing": n, "counts": {value: times}}.
    With a phrase:  adds {"phrase", "hits", "share"} -- share of the
    RECORDED minutes, never of all of them.

    This is the safe way to ask about want, posture, dayPhase and every
    other channel that holds words. Do not reach for len(x) on one: a
    missing minute is None, and len(None) raises.
    """
    seen: Dict[str, int] = {}
    gone = 0
    for r in (list(src) if src is not None else rows()):
        v = r.get(name)
        if v is None or (isinstance(v, str) and not v.strip()):
            gone += 1
            continue
        k = str(v)
        seen[k] = seen.get(k, 0) + 1
    n = sum(seen.values())
    out: Dict[str, Any] = {"channel": name, "n": n, "missing": gone,
                           "counts": dict(sorted(seen.items(),
                                                 key=lambda kv: -kv[1]))}
    if phrase:
        want = str(phrase).lower()
        hits = sum(c for k, c in seen.items() if want in k.lower())
        out.update({"phrase": phrase, "hits": hits,
                    "share": (hits / n) if n else 0.0})
    return out


def share(name: str, value: Any,
          src: Optional[Iterable[Dict[str, Any]]] = None) -> float:
    """Share of the RECORDED minutes where this channel equals this value."""
    got = says(name, src=src)
    return (got["counts"].get(str(value), 0) / got["n"]) if got["n"] else 0.0


def describe(name: str, src: Optional[Iterable[Dict[str, Any]]] = None
             ) -> Dict[str, Any]:
    """n, mean, min, max and spread for one channel. Empty when absent."""
    _ts, v = series(name, src)
    if not v:
        return {"channel": name, "n": 0}
    m = sum(v) / len(v)
    var = sum((x - m) ** 2 for x in v) / len(v)
    return {"channel": name, "n": len(v), "mean": m, "min": min(v),
            "max": max(v), "sd": var ** 0.5}


def conditional_summary(name: str, *, condition: Optional[str] = None,
                        value: Any = None, phrase: str = "",
                        src: Optional[Iterable[Dict[str, Any]]] = None,
                        unit: Optional[str] = None, min_samples: int = 2
                        ) -> Dict[str, Any]:
    """Descriptive readings selected by one exact value or text substring.

    Counts are recorded rows/samples, never elapsed minutes. A missing condition
    is unknown, not a nonmatch. Numeric readings need a finite timestamp as in
    series(); duplicate timestamps prevent a supported aggregate. Time coverage
    is the observed span, not continuous coverage or time spent in a condition.
    Units are supplied by the caller; this helper never guesses them or causality.
    """
    if type(min_samples) is not int or min_samples < 1:
        raise ValueError("min_samples must be a positive integer")
    if not isinstance(phrase, str) or (phrase and value is not None):
        raise ValueError("select by an exact value or a text phrase")
    if condition is None and (value is not None or phrase):
        raise ValueError("a condition channel is required for selection")
    if condition is not None:
        if not isinstance(condition, str) or not condition.strip():
            raise ValueError("condition must name a channel")
        if not phrase and not (isinstance(value, (str, bool)) or _num(value)):
            raise ValueError("an exact recorded value or text phrase is required")
        if isinstance(value, str) and not value.strip():
            raise ValueError("a blank condition value is unknown")
    raw = list(src) if src is not None else rows()
    valid = [r for r in raw if isinstance(r, dict)]
    selected, known = [], 0
    for r in valid:
        if condition is None:
            selected.append(r)
            continue
        observed = r.get(condition)
        if phrase:
            recorded = isinstance(observed, str) and bool(observed.strip())
            matches = recorded and phrase.lower() in observed.lower()
        else:
            recorded = ((isinstance(observed, str) and bool(observed.strip()))
                        or isinstance(observed, bool) or _num(observed))
            # Python's True == 1 must not merge categorical and numeric states.
            matches = recorded and type(observed) is type(value) and observed == value
            if _num(observed) and _num(value):
                matches = observed == value
        known += int(recorded)
        if matches:
            selected.append(r)
    usable = [r for r in selected if _num(r.get(name)) and _num(r.get("ts"))]
    timestamps = [float(r["ts"]) for r in usable]
    values = [float(r[name]) for r in usable]
    unique_ts = set(timestamps)
    duplicates = len(timestamps) - len(unique_ts)
    span = (max(timestamps) - min(timestamps)) if len(unique_ts) >= 2 else None
    if span is not None and not math.isfinite(span):
        span = None
    supported = len(values) >= min_samples and duplicates == 0
    out: Dict[str, Any] = {
        "channel": name, "unit": unit, "analysis": "descriptive",
        "row_count": len(raw), "valid_rows": len(valid),
        "malformed_rows": len(raw) - len(valid), "selected_rows": len(selected),
        "n": len(values), "missing_samples": len(selected) - len(values),
        "missing_values": sum(not _num(r.get(name)) for r in selected),
        "missing_timestamps": sum(not _num(r.get("ts")) for r in selected),
        "supported": supported, "min_samples": min_samples,
        "coverage": {"timestamp_samples": len(timestamps),
                     "unique_timestamps": len(unique_ts),
                     "duplicate_timestamps": duplicates,
                     "first_ts": min(timestamps) if timestamps else None,
                     "last_ts": max(timestamps) if timestamps else None,
                     "span_seconds": span,
                     "continuous": False},
    }
    if condition is not None:
        out["condition"] = {"channel": condition, "value": value, "phrase": phrase,
                            "known": known, "missing": len(valid) - known,
                            "matched": len(selected), "unmatched": known - len(selected),
                            "share": len(selected) / known if known else None}
    if supported:
        mean = sum(v / len(values) for v in values)
        # Scaled norm avoids squaring large readings and silently producing inf.
        sd = math.hypot(*(v - mean for v in values)) / math.sqrt(len(values))
        if math.isfinite(mean) and math.isfinite(sd):
            out.update(mean=mean, min=min(values), max=max(values), sd=sd)
        else:
            out["supported"] = False
            out["reason"] = "aggregate outside finite numeric range"
    else:
        out["reason"] = "duplicate timestamps" if duplicates else "insufficient usable samples"
    return out


def __getattr__(name: str):
    """Answer when she reaches for a CHANNEL as if it were an attribute.

    Live 2026-09-03: two of eight experiments died on
    `body.autonomicQuadrant` and `body.log` -- AttributeError, no hint,
    experiment over. She had finally reached for this module, which is what
    the guidance asks her to do, and then guessed at its shape. A bare
    AttributeError teaches her nothing; this says the two lines that would
    have worked.
    """
    if name.startswith("_"):
        raise AttributeError(name)
    try:
        ch = channels()
        num, cat = ch["numeric"], ch["categorical"]
    except Exception:  # noqa: BLE001
        num, cat = [], []
    if name in num:
        raise AttributeError(
            f"{name!r} is a CHANNEL, not an attribute of this module. "
            f"Numbers: body.series({name!r}) for (ts, values), "
            f"body.column({name!r}) for the values, "
            f"body.describe({name!r}) for n/mean/min/max/sd.")
    if name in cat:
        raise AttributeError(
            f"{name!r} is a TEXT CHANNEL, not an attribute of this module. "
            f"Use body.says({name!r}) for the counts and the missing total, "
            f"or body.says({name!r}, 'some phrase') for hits and share.")
    known = ", ".join(sorted(num + cat)[:10])
    raise AttributeError(
        f"{name!r} is not part of this module and is not one of my "
        f"channels. What the module has: rows, channels, series, column, "
        f"paired, when, describe, conditional_summary, says, share, missing. Channels are asked "
        f"for BY NAME, e.g. body.describe('hrv'). Some of mine: {known} "
        f"-- body.channels() lists them all.")


def events(kind: Optional[str] = None, tag: Optional[str] = None,
           src: Optional[Iterable[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """ASTRA_BODY_EVENTS: what ARRIVED, as a flat list, oldest first.

    Afferents (proprio_strain, moved_unbidden, touch ...) live inside each
    row's `arrived` list with kind/at/intensity/tag; series() cannot see them.
    events('proprio_strain', 'neckTwist') -> [{'at','intensity','kind','tag'}...]
    """
    out: List[Dict[str, Any]] = []
    for r in (rows() if src is None else src):
        for a in (r.get("arrived") or []) if isinstance(r, dict) else []:
            if not isinstance(a, dict):
                continue
            if kind and a.get("kind") != kind:
                continue
            if tag and a.get("tag") != tag:
                continue
            if not _num(a.get("at")) or not _num(a.get("intensity")):
                continue
            out.append({"at": float(a["at"]), "intensity": float(a["intensity"]),
                        "kind": a.get("kind"), "tag": a.get("tag")})
    out.sort(key=lambda e: e["at"])
    return out


def export_csv(name: str, records: List[Dict[str, Any]],
               columns: Optional[List[str]] = None) -> str:
    """ASTRA_BODY_EVENTS: write my own readings to astra_workspace/data/<name>.csv.

    Returns the path relative to my workspace (what an experiment opens).
    Written by csv.DictWriter; existing file is replaced atomically."""
    import csv
    import re as _re
    safe = _re.sub(r"[^A-Za-z0-9_.-]", "_", str(name or "export"))
    if not safe.endswith(".csv"):
        safe += ".csv"
    cols = list(columns or (sorted({k for r in records for k in r}) if records else []))
    ddir = os.path.join(_HERE, "astra_workspace", "data")
    os.makedirs(ddir, exist_ok=True)
    path = os.path.join(ddir, safe)
    tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in records:
            w.writerow(r)
    os.replace(tmp, path)
    return "data/" + safe


__all__ = ["rows", "channels", "series", "column", "paired", "when",
           "describe", "conditional_summary", "says", "share", "missing", "PATHS"]
if os.environ.get("ASTRA_BODY_EVENTS", "1") == "1":
    __all__ += ["events", "export_csv"]


def computation_help():
    """Exact reader contract supplied to generated experiments and repairs."""
    return """BODY READER CONTRACT (plain Python, not pandas):
from astra_tools import body
rs = body.rows()  # list of row dictionaries; len(rs) is the observed row count
names = body.channels(rs)  # numeric and categorical channel names actually recorded
ts, values = body.series('heartInstant', src=rs)  # TWO lists; numeric only
x, y = body.paired('heartInstant', 'breathHz', src=rs)  # aligned numeric pairs
stats = body.says('want', 'left alone', src=rs)  # dictionary, NOT indexes or mask
print(stats['hits'], stats['n'], stats['missing'], stats['share'])
# Filter rows first, then extract numeric readings:
selected = [r for r in rs if isinstance(r.get('want'), str) and 'left alone' in r['want'].lower()]
selected_ts, selected_values = body.series('heartInstant', src=selected)
print('recorded samples:', len(selected_values))
summary = body.conditional_summary('heartInstant', condition='want', phrase='left alone', src=rs)
print(summary)  # usable/missing samples, condition denominator, observed timestamp span
Only use summary's mean when supported=True; the span is not continuous duration.
Neither series() nor says() has .apply(). says() has no default= parameter.
Never index series() with says(). Never align separately filtered columns by position.
Use rows() for list/dict fields such as events. Missing or malformed fields are unknown,
not empty events. Derive counts from rows; never hard-code a sample count or assume
one row equals an exact elapsed minute. If there are no usable samples, report that.
""" + ("""EVENTS (what arrived, e.g. joint strain episodes), and saving my own data:
ev = body.events('proprio_strain', 'neckTwist')  # list of {'at','intensity','kind','tag'}
rel = body.export_csv('necktwist_strain', ev)       # -> 'data/necktwist_strain.csv'
Per-minute joint columns (newer rows only): body.series('joint_neckTwist_at'),
body.series('joint_neckTwist_strain'), body.series('hold_neck').
""" if os.environ.get("ASTRA_BODY_EVENTS", "1") == "1" else "") + ("""ALL MY OTHER STREAMS (mood, sleep, movement, presence, diary, world, games, online data):
from astra_tools import data; data.streams(); data.rows('sleep'); data.series('body','valence')
data.events('body', kind='proprio_strain', tag='neckTwist'); data.query('world', 'SELECT ...')
data.fetch_json('https://...')  # public JSON dataset, cached with URL+time
""" if os.environ.get("ASTRA_DATA_HELPER", "1") == "1" else "") + ("""MY PAINTINGS (read-only; astra_tools/brush.py is the easel, not a library):
from astra_tools import brush_data as bd; bd.current()['strokes']; pts = bd.points()  # (n,2)
bd.history(); bd.canvases(); ps = bd.paintings(); m = bd.mask(ps[-1]['file']); xy = bd.mask_points(m)
""" if os.environ.get("ASTRA_DATA_BRUSH", "1") == "1" else "")

