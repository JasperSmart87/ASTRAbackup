"""
identity.py — Multi-timescale identity drift (RFE-Core2 "Witness" inspired).

ASTRA's persona traits decay/reinforce on a single timescale, so there is no
signal for "am I drifting from who I have been?" — the question manipulation,
long sessions, or a runaway dream loop should make answerable. The RFE Witness
keeps short/mid/long EMA anchors and reads drift as the gap between the fastest
and slowest. This module does the same over a single scalar *identity fingerprint*
derived from the live trait matrix, so it needs no change to the trait schema.

    fingerprint = mean score of currently-active traits, normalised to [0,1]

Three EMAs track it at different memories:
    short  (alpha 0.50) — who I am this hour
    mid    (alpha 0.15) — this week
    long   (alpha 0.03) — my settled self

    drift() = |short - long|   in [0,1] — high = I am diverging from my baseline self

Pure math + atomic JSON persistence (mirrors affect.py); fully unit-testable
without a model, DB, or network.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, Optional
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

try:  # prefer the v3 logger; fall back so the file runs standalone / under test
    from log import get_logger  # type: ignore

    log = get_logger("IDENTITY")
except Exception:  # noqa: BLE001
    import logging

    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("IDENTITY")
    if not hasattr(log, "warn"):
        log.warn = log.warning  # type: ignore[attr-defined]


_ALPHA_SHORT = 0.50
_ALPHA_MID = 0.15
_ALPHA_LONG = 0.03
# A drift this large is worth flagging — short-term self has pulled well away
# from the long-term anchor. Tunable; consumed by anything that wants the tell.
_DRIFT_FLOOR = 0.25


def _atomic_write_json(path: str, data: Any) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        _durable_replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise


def fingerprint_of(traits: Dict[str, Dict[str, Any]],
                   core_floor: float = 0.0, transient_floor: float = 0.0) -> float:
    """Collapse the trait matrix to one scalar in [0,1]: the mean score (0-100
    convention in this codebase) of traits currently above their activity floor,
    rescaled to [0,1]. Empty / no-active → 0.5 (neutral, maximally open)."""
    scores = []
    for d in (traits or {}).values():
        try:
            score = float(d.get("score", 0.0))
        except (TypeError, ValueError):
            continue
        floor = core_floor if d.get("type") == "core" else transient_floor
        if score > floor:
            scores.append(score)
    if not scores:
        return 0.5
    mean = sum(scores) / len(scores)
    # trait scores in this codebase live on a 0-100 scale; normalise.
    return max(0.0, min(1.0, mean / 100.0))


class IdentityDrift:
    """Short/mid/long EMA anchors over the identity fingerprint, with a drift read."""

    def __init__(self, state_path: str = "identity.json"):
        self.state_path = state_path
        self._lock = threading.RLock()
        self._s: Dict[str, Any] = self._load()

    def _load(self) -> Dict[str, Any]:
        if os.path.exists(self.state_path):
            try:
                with open(self.state_path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                for k in ("short", "mid", "long"):
                    d.setdefault(k, None)
                d.setdefault("samples", 0)
                return d
            except Exception as e:  # noqa: BLE001
                log.warn(f"Could not load identity state: {e}")
        return {"short": None, "mid": None, "long": None, "samples": 0}

    def _persist(self) -> None:
        try:
            _atomic_write_json(self.state_path, self._s)
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not persist identity state: {e}")

    @staticmethod
    def _ema(prev: Optional[float], x: float, alpha: float) -> float:
        return x if prev is None else (1.0 - alpha) * prev + alpha * x

    def observe(self, traits: Dict[str, Dict[str, Any]]) -> float:
        """Fold the current trait matrix into the three EMAs. Returns the new fingerprint."""
        fp = fingerprint_of(traits)
        with self._lock:
            self._s["short"] = round(self._ema(self._s["short"], fp, _ALPHA_SHORT), 5)
            self._s["mid"] = round(self._ema(self._s["mid"], fp, _ALPHA_MID), 5)
            self._s["long"] = round(self._ema(self._s["long"], fp, _ALPHA_LONG), 5)
            self._s["samples"] = int(self._s.get("samples", 0)) + 1
            self._s["ts"] = time.time()
            self._persist()
        return fp

    def drift(self) -> float:
        """|short - long| in [0,1]. 0 until both anchors exist."""
        with self._lock:
            s, l = self._s.get("short"), self._s.get("long")
        if s is None or l is None:
            return 0.0
        return round(abs(s - l), 5)

    def is_drifting(self, floor: float = _DRIFT_FLOOR) -> bool:
        """True once enough samples have accrued AND drift clears the floor."""
        with self._lock:
            samples = int(self._s.get("samples", 0))
        return samples >= 10 and self.drift() >= floor

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "short": self._s.get("short"),
                "mid": self._s.get("mid"),
                "long": self._s.get("long"),
                "drift": self.drift(),
                "is_drifting": self.is_drifting(),
                "samples": int(self._s.get("samples", 0)),
            }

    def describe(self) -> str:
        """One-line self-narrative for a prompt header / dashboard."""
        d = self.drift()
        if self._s.get("long") is None or int(self._s.get("samples", 0)) < 10:
            return "Identity continuity: still settling."
        if d >= _DRIFT_FLOOR:
            return (f"Identity continuity: DRIFTING (Δ={d:.2f}) — my recent self has "
                    f"pulled away from my settled baseline.")
        return f"Identity continuity: stable (Δ={d:.2f})."


__all__ = ["IdentityDrift", "fingerprint_of"]
