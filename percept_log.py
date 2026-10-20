"""percept_log -- history for two streams that only ever had a 'now'.

ASTRA_AFFECT_HISTORY (default 1): affect_log.jsonl, one row when valence,
arousal or curiosity moved >= 0.05, or at least once a minute while affect
is being persisted. ASTRA_CAMERA_LOG (default 1): camera_log.jsonl, one
summary per presence observation that CHANGED (who, how many, looking), plus
a once-a-minute heartbeat while unchanged. No images, no frames, no
embeddings -- names and counts only. Both trim to ASTRA_PERCEPT_KEEP_DAYS
(default 14) hourly, by atomic rewrite. 0 = not written at all (old state).
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Dict, List, Optional

_ROOT = os.environ.get("ASTRA_PERCEPT_ROOT") or os.path.dirname(os.path.abspath(__file__))
AFFECT_PATH = os.path.join(_ROOT, "affect_log.jsonl")
CAMERA_PATH = os.path.join(_ROOT, "camera_log.jsonl")
_LOCK = threading.Lock()
_last: Dict[str, Any] = {"affect": None, "affect_t": 0.0, "camera": None, "camera_t": 0.0}
_last_trim: Dict[str, float] = {}


def _on(n: str) -> bool:
    return os.environ.get(n, "1") == "1"


def _keep_s() -> float:
    try:
        return float(os.environ.get("ASTRA_PERCEPT_KEEP_DAYS", "14")) * 86400.0
    except ValueError:
        return 14 * 86400.0


def _append(path: str, row: Dict[str, Any]) -> None:
    with _LOCK:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=True, allow_nan=False) + "\n")
        _trim_locked(path, row["ts"])


def _trim_locked(path: str, now: float) -> None:
    if now - _last_trim.get(path, 0.0) < 3600.0:
        return
    _last_trim[path] = now
    cut = now - _keep_s()
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.readlines()
    except OSError:
        return
    keep: List[str] = []
    for ln in lines:
        try:
            if float(json.loads(ln).get("ts") or 0) >= cut:
                keep.append(ln)
        except (ValueError, AttributeError):
            continue
    if len(keep) == len(lines):
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.writelines(keep)
        fh.flush(); os.fsync(fh.fileno())
    os.replace(tmp, path)


def note_affect(state: Dict[str, Any], now: Optional[float] = None) -> bool:
    if not _on("ASTRA_AFFECT_HISTORY") or not isinstance(state, dict):
        return False
    now = time.time() if now is None else float(now)
    cur = {k: round(float(state[k]), 4) for k in ("valence", "arousal", "curiosity")
           if isinstance(state.get(k), (int, float)) and not isinstance(state.get(k), bool)}
    if not cur:
        return False
    prev = _last["affect"]
    moved = prev is None or any(abs(cur.get(k, 0) - prev.get(k, 0)) >= 0.05 for k in cur)
    if not moved and now - _last["affect_t"] < 60.0:
        return False
    _append(AFFECT_PATH, dict(ts=round(now, 3), **cur))
    _last["affect"], _last["affect_t"] = cur, now
    return True


def note_camera(record: Dict[str, Any], camera_ok: bool = True, source: str = "presence_poll") -> bool:
    if not _on("ASTRA_CAMERA_LOG") or not isinstance(record, dict):
        return False
    now = float(record.get("at") or time.time())
    names = [str(n) for n in (record.get("names") or [])]
    looking = [str(n) for n in (record.get("looking_names") or [])]
    summary = {
        "names": sorted(n for n in names if "unfamiliar" not in n.lower()),
        "unfamiliar": sum(1 for n in names if "unfamiliar" in n.lower()),
        "faces": len(names),
        "looking": sorted(looking),
        "camera_ok": bool(camera_ok),
    }
    changed = summary != _last["camera"]
    if not changed and now - _last["camera_t"] < 60.0:
        return False
    row = dict(ts=round(now, 3), source=source, changed=changed, **summary)
    if record.get("speaker"):
        row["speaker"] = str(record["speaker"]); row["speaker_how"] = str(record.get("speaker_how") or "")
    # identify() returns (name, looking) only: no per-face confidence exists to log.
    row["confidence"] = None
    _append(CAMERA_PATH, row)
    _last["camera"], _last["camera_t"] = summary, now
    return True
