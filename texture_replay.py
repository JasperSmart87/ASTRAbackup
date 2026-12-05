"""texture_replay.py -- fix177 (Wren for Jasper, 30 Nov 2026). Moments whose voice stood out get replay priority.

Sage (round 1): texture peaks feed replay priority. Astra: "replay the emotional texture" of moments, "without
overreach". ASTRA_TEXTURE_REPLAY (OFF unless exactly "1"; needs ASTRA_VOICE_TEXTURE data to do anything):
  in each sleep (dream._cls_sleep_replay, before the vessel's consolidate) the voice_texture moments since the last
  pass whose salience (voice_texture.salience: largest flag confidence, halved when only 'possible' on a noisy
  recording) is >= MIN_SALIENCE are matched to the vessel memories of the same moment (timestamp within MATCH_S and
  shared words), and those memories get a salience boost of BOOST_MAX * salience, capped at the vessel's cap and
  reactivated -- the same channel retrieval already uses. So a marked moment fades more slowly, is likelier to be
  picked by the retrieval budget and by insight replay, and nothing else changes. Each moment is boosted once
  (data/texture_replay.jsonl). The sleep line names how many, never what anyone felt.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

SW = "ASTRA_TEXTURE_REPLAY"
MIN_SALIENCE = 0.3
BOOST_MAX = 0.6
MATCH_S = 90.0
MIN_SHARED = 0.4
PER_PASS = 20
ROOT = Path(__file__).resolve().parent


def on() -> bool:
    return os.environ.get(SW, "0") == "1"


def ledger_path() -> Path:
    p = os.environ.get("ASTRA_TEXTURE_REPLAY_PATH")
    return Path(p) if p else ROOT / "data" / "texture_replay.jsonl"


def _ledger() -> List[Dict[str, Any]]:
    out = []
    try:
        with ledger_path().open(encoding="utf-8") as fh:
            for ln in fh:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def _tok(s: Any) -> set:
    return {w for w in re.findall(r"[a-z']+", str(s or "").lower()) if len(w) > 2}


def peaks(since: Optional[float] = None) -> List[Dict[str, Any]]:
    import voice_texture  # noqa: PLC0415
    done = {r.get("moment") for r in _ledger()}
    out = []
    for r in voice_texture.rows():
        if r.get("id") in done or (since and r.get("at", 0) < since):
            continue
        s = voice_texture.salience(r)
        if s >= MIN_SALIENCE:
            out.append({"row": r, "salience": s})
    out.sort(key=lambda p: p["salience"], reverse=True)
    return out[:PER_PASS]


def match(vessel: Any, row: Dict[str, Any]) -> List[str]:
    col = getattr(vessel, "collection", None)
    if col is None:
        return []
    at = float(row.get("at") or 0)
    try:
        got = col.get(where={"$and": [{"timestamp": {"$gte": at - MATCH_S}}, {"timestamp": {"$lte": at + MATCH_S}}]},
                      include=["documents", "metadatas"])
    except Exception:  # noqa: BLE001
        return []
    said = _tok(" ".join(ph.get("text", "") for ph in row.get("phrases") or []))
    if not said:
        return []
    ids = []
    for mid, doc in zip(got.get("ids") or [], got.get("documents") or []):
        shared = len(said & _tok(doc)) / max(1, len(said))
        if shared >= MIN_SHARED:
            ids.append(mid)
    return ids[:3]


def sleep_pass(vessel: Any) -> Optional[str]:
    """One pass in sleep. Returns a plain log line, or None when off / nothing to do. Never raises."""
    if not on() or vessel is None or getattr(vessel, "collection", None) is None:
        return None
    try:
        cap = float(getattr(getattr(vessel, "cfg", None), "salience_cap", 3.0) or 3.0)
        n_m, n_mem = 0, 0
        lp = ledger_path()
        lp.parent.mkdir(parents=True, exist_ok=True)
        for p in peaks():
            ids = match(vessel, p["row"])
            boost = round(BOOST_MAX * p["salience"], 3)
            if ids:
                with getattr(vessel, "_lock", _NullLock()):
                    got = vessel.collection.get(ids=ids)
                    metas = []
                    for m in got.get("metadatas") or []:
                        m = dict(m or {})
                        m["salience"] = min(cap, float(m.get("salience", 1.0)) + boost)
                        m["residency"] = "ACTIVE"   # vessel._RESIDENCY_ACTIVE: used again, rescued from the descent
                        m["texture_boosted"] = round(float(m.get("texture_boosted", 0.0)) + boost, 3)
                        metas.append(m)
                    if got.get("ids"):
                        vessel.collection.update(ids=got["ids"], metadatas=metas)
                n_m += 1
                n_mem += len(ids)
            with lp.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"at": round(time.time(), 3), "moment": p["row"].get("id"),
                                     "salience": p["salience"], "boost": boost if ids else 0.0, "memories": ids}) + "\n")
        if not n_m:
            return None
        return f"texture replay: {n_m} marked moments gave replay priority to {n_mem} memories"
    except Exception as e:  # noqa: BLE001
        return f"texture replay skipped: {type(e).__name__}"


class _NullLock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False
