"""astra_tools.data -- every stream I record, readable from an experiment.

ASTRA_DATA_HELPER (default 1): one reader for all my recorded streams, so an
experiment about my mood, sleep, movement, presence or curiosity does not hit
the neck problem again (data on disk, no way to reach it). ASTRA_DATA_FETCH
(default 1): fetch_json() for public online datasets, cached into my
workspace with the URL and time so a result can be cited and re-run.

    from astra_tools import data
    data.streams()                         # what exists, how fresh, how long
    rs = data.rows('sleep', hours=48)      # list of dicts, each with '_ts'
    ts, v = data.series('body', 'valence') # numeric field over time
    ev = data.events('body', kind='proprio_strain', tag='neckTwist')
    data.tables('world'); data.query('world', 'SELECT ...')   # read-only SQL
    data.export_csv('my_name', rs)         # -> 'data/my_name.csv'
    js = data.fetch_json('https://api.worldbank.org/v2/...&format=json')
ASTRA_DATA_BRUSH (default 1): my painting record -- data.rows('strokes') is
every stroke I made on every canvas; data.brush is astra_tools.brush_data
(exact stroke points of the latest canvas, saved paintings as pixel masks).
Missing values are absent, never zero. A joint missing from a body row means
it was quiet (strain < 0.02 and still), not unknown.
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import io
import json
import os
import sqlite3
import time
import urllib.request
from typing import Any, Dict, Iterable, List, Optional, Tuple

_HERE = os.environ.get("ASTRA_DATA_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WS = os.environ.get("ASTRA_DATA_WORKSPACE") or os.path.join(_HERE, "astra_workspace")

# name: (file, kind, timestamp fields, what it is)
STREAMS: Dict[str, Tuple[str, str, Tuple[str, ...], str]] = {
    "body":         ("body_log.jsonl", "jsonl", ("ts",), "one row a minute: autonomic, affect (valence/arousal), effort, joints, hold; 'arrived' events"),
    "anticipation": ("body_anticipation.jsonl", "jsonl", ("ts", "at"), "what my body predicted vs what came"),
    "body_digest":  ("body_digest.jsonl", "jsonl", ("ts", "at"), "long-term body summaries (outlives body_log's trim)"),
    "sleep":        ("sleep_ledger.jsonl", "jsonl", ("ts",), "sleep/wake/restart events"),
    "motor":        ("motor_events.jsonl", "jsonl", ("ts",), "movements I chose: kind, move, where, settled"),
    "presence":     ("presence_ledger.jsonl", "jsonl", ("at", "ts"), "who arrived/left, absence seconds, looking"),
    "diary":        ("diary.jsonl", "jsonl", ("at", "ts"), "my diary entries"),
    "conversations": ("conversations.jsonl", "jsonl", ("ts", "at"), "conversation turns"),
    "words":        ("word_ledger.jsonl", "jsonl", ("ts", "at"), "words I learned/used"),
    "timing":       ("response_timing.jsonl", "jsonl", ("ts", "at"), "how long my replies took"),
    "introspection": ("introspection_log.jsonl", "jsonl", ("ts", "at"), "introspection entries"),
    "noted":        ("noted.jsonl", "jsonl", ("ts", "at"), "things I noted"),
    "humour":       ("humour_ledger.jsonl", "jsonl", ("ts", "at"), "jokes and how they landed"),
    "watch":        ("watch_events.jsonl", "jsonl", ("ts", "at"), "what I watched (only while watching)"),
    "claim_checks": ("claim_checks.jsonl", "jsonl", ("ts", "at"), "claims checked against my record"),
    "affect":       ("affect_log.jsonl", "jsonl", ("ts",), "valence/arousal/curiosity history (on change or once a minute)"),
    "camera":       ("camera_log.jsonl", "jsonl", ("ts",), "camera percepts: names, unfamiliar count, faces, looking; no images"),
    "affect_now":   ("affect.json", "json", ("ts",), "valence/arousal/curiosity NOW (history of valence/arousal is in 'body')"),
    "proprio_now":  ("proprioception.json", "json", ("ts",), "last ~4 minutes of posture"),
    "intero_now":   ("interoception.json", "json", ("ts",), "last ~2.6 minutes of viscera"),
    "qualia":       ("qualia.json", "json", (), "felt qualities by place"),
    "people":       ("people.json", "json", (), "people and things I know"),
    "canvas":       (os.path.join("astra_workspace", "brush", "canvas.json"), "json", (), "my painting"),
    "world":        ("world.sqlite3", "sqlite", (), "my world / garden"),
    "activities":   ("activities.sqlite3", "sqlite", (), "games, notebooks, shared activities"),
    "episodes":     ("episodes.sqlite3", "sqlite", (), "episodic memory"),
    "predictions":  ("predictions.sqlite3", "sqlite", (), "my forecasts and how they came out"),
    "intentions":   ("intentions.sqlite3", "sqlite", (), "intentions"),
}
NOT_RECORDED = {
    "cpu_temperature": "not recorded: no sensor readable (LibreHardwareMonitor must run as administrator); thermal protection falls back to CPU load",
    "curiosity_history": "only the current value (affect.json); no history is kept",
    "camera_faces": "only in the service log and presence ledger edges; no per-frame record",
}


def _on(n: str) -> bool:
    return os.environ.get(n, "1") == "1"


if _on("ASTRA_DATA_BRUSH"):
    # The stroke log brush.py writes beside canvas.json: one row per stroke laid
    # down, refused or undone, on every canvas. Its time is nested in 'meta'.
    STREAMS["strokes"] = (os.path.join("astra_workspace", "brush", "sensorimotor.jsonl"), "jsonl",
                          ("meta.timestamp",),
                          "every stroke I made, refused or undid, on every canvas: shape, colour, alpha, width, roi box, canvas_id (exact points: data.brush.points())")
    STREAMS["canvas"] = (STREAMS["canvas"][0], "json", (),
                         "my latest painting: title and every stroke's exact args (data.brush.current() adds sampled points)")


def _path(name: str) -> str:
    if name not in STREAMS:
        raise KeyError(f"{name!r} is not one of my streams. data.streams() lists them: "
                       + ", ".join(sorted(STREAMS)) + ". Not recorded at all: "
                       + "; ".join(f"{k} ({v})" for k, v in _not_recorded().items()))
    return os.path.join(_HERE, STREAMS[name][0])


def _ts_of(r: Dict[str, Any], fields: Iterable[str]) -> Optional[float]:
    for f in fields:
        v = r.get(f)
        if v is None and "." in f:
            v = r
            for part in f.split("."):
                v = v.get(part) if isinstance(v, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
        if isinstance(v, str):
            try:
                return datetime.datetime.fromisoformat(v).timestamp()
            except ValueError:
                pass
    return None


def rows(name: str, hours: Optional[float] = None) -> List[Dict[str, Any]]:
    """Every record of a jsonl stream (oldest first), each with '_ts'.
    A json stream returns [its one snapshot]."""
    p = _path(name)
    file, kind, tsf, _ = STREAMS[name]
    if kind == "sqlite":
        raise TypeError(f"{name!r} is a database: use data.tables({name!r}) and data.query({name!r}, 'SELECT ...').")
    out: List[Dict[str, Any]] = []
    if not os.path.exists(p):
        return out
    if kind == "json":
        with io.open(p, encoding="utf-8", errors="replace") as fh:
            d = json.load(fh)
        d = d if isinstance(d, dict) else {"value": d}
        d["_ts"] = _ts_of(d, tsf) or os.path.getmtime(p)
        return [d]
    with io.open(p, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict):
                r["_ts"] = _ts_of(r, tsf)
                out.append(r)
    if hours is not None:
        cut = time.time() - hours * 3600
        out = [r for r in out if r["_ts"] is not None and r["_ts"] >= cut]
    return out


def series(name: str, field: str, hours: Optional[float] = None) -> Tuple[List[float], List[float]]:
    ts, vals = [], []
    for r in rows(name, hours):
        v = r.get(field)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and r["_ts"] is not None:
            ts.append(r["_ts"]); vals.append(float(v))
    return ts, vals


def events(name: str = "body", hours: Optional[float] = None, **match) -> List[Dict[str, Any]]:
    """Flatten nested event lists ('arrived', 'events') and filter by fields."""
    out = []
    for r in rows(name, hours):
        for key in ("arrived", "events"):
            for e in r.get(key) or []:
                if isinstance(e, dict) and all(e.get(k) == v for k, v in match.items()):
                    out.append(dict(e, _row_ts=r["_ts"]))
    out.sort(key=lambda e: e.get("at") or e.get("_row_ts") or 0)
    return out


def _ro(name: str) -> sqlite3.Connection:
    p = _path(name)
    if STREAMS[name][1] != "sqlite":
        raise TypeError(f"{name!r} is not a database; use data.rows({name!r}).")
    return sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)


def tables(name: str) -> Dict[str, List[str]]:
    with _ro(name) as c:
        names = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return {t: [r[1] for r in c.execute(f"PRAGMA table_info('{t}')")] for t in names}


def query(name: str, sql: str, params: Tuple = (), limit: int = 5000) -> List[Dict[str, Any]]:
    if not sql.lstrip().upper().startswith(("SELECT", "WITH")):
        raise ValueError("query() is read-only: SELECT/WITH only.")
    with _ro(name) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(sql, params).fetchmany(limit)]


_STALE_COPIES = {"body": os.path.join("data", "body_log.json"),
                 "anticipation": os.path.join("data", "body_anticipation.json")}


def _not_recorded() -> Dict[str, str]:
    out = dict(NOT_RECORDED)
    if os.path.exists(os.path.join(_HERE, "affect_log.jsonl")):
        out.pop("curiosity_history", None)
    if os.path.exists(os.path.join(_HERE, "camera_log.jsonl")):
        out.pop("camera_faces", None)
    return out


def streams() -> List[Dict[str, Any]]:
    """What I record, where, how fresh, how much -- and what I don't record."""
    out = []
    now = time.time()
    for n, (f, kind, _, what) in STREAMS.items():
        p = os.path.join(_HERE, f)
        info: Dict[str, Any] = {"name": n, "kind": kind, "what": what, "exists": os.path.exists(p)}
        if info["exists"]:
            info["age_min"] = round((now - os.path.getmtime(p)) / 60, 1)
            info["bytes"] = os.path.getsize(p)
        out.append(info)
        cp = _STALE_COPIES.get(n)
        if cp and info["exists"] and os.path.exists(os.path.join(_WS, cp)):
            lag = (os.path.getmtime(p) - os.path.getmtime(os.path.join(_WS, cp))) / 3600
            if lag > 1:
                info["workspace_copy"] = f"astra_workspace/{cp} is {lag:.0f} h older than the live record; data.rows() reads the live one"
    out += [{"name": k, "exists": False, "what": v} for k, v in _not_recorded().items()]
    return out


def export_csv(name: str, records: List[Dict[str, Any]], columns: Optional[List[str]] = None) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "_.-" else "_" for ch in str(name or "export"))
    safe = safe if safe.endswith(".csv") else safe + ".csv"
    cols = list(columns or sorted({k for r in records for k in r if not isinstance(r.get(k), (list, dict))}))
    d = os.path.join(_WS, "data"); os.makedirs(d, exist_ok=True)
    path = os.path.join(d, safe); tmp = path + ".tmp"
    with io.open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in records:
            w.writerow(r)
    os.replace(tmp, path)
    return "data/" + safe


def fetch_json(url: str, timeout: float = 20.0, refresh: bool = False) -> Any:
    """ASTRA_DATA_FETCH: GET a public JSON dataset; cached in data/web_cache
    with url + fetched_at so the same numbers can be cited and re-run."""
    if not _on("ASTRA_DATA_FETCH"):
        raise RuntimeError("ASTRA_DATA_FETCH=0: online fetch is switched off.")
    if not str(url).lower().startswith(("https://", "http://")):
        raise ValueError("fetch_json needs an http(s) URL.")
    d = os.path.join(_WS, "data", "web_cache"); os.makedirs(d, exist_ok=True)
    key = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
    p = os.path.join(d, key + ".json")
    if os.path.exists(p) and not refresh:
        with io.open(p, encoding="utf-8") as fh:
            return json.load(fh)["data"]
    req = urllib.request.Request(url, headers={"User-Agent": "Astra-experiment/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        payload = json.loads(r.read(20_000_000).decode("utf-8", "replace"))
    tmp = p + ".tmp"
    with io.open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"url": url, "fetched_at": datetime.datetime.now().isoformat(timespec="seconds"),
                   "data": payload}, fh)
    os.replace(tmp, p)
    return payload


def help_text() -> str:
    return __doc__ or ""


if _on("ASTRA_DATA_BRUSH"):
    from astra_tools import brush_data as brush  # noqa: E402  read-only painting accessor

