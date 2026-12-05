"""Pitch, pace, energy from the speech itself. No extra model.

Used while she hears a Watch sitting. Piper cannot copy a singer;
it can lean faster/slower and we can *name* the tone she heard.
"""
from __future__ import annotations

import json
import copy
import math
import os
import tempfile
import threading
import time
from typing import Any, Dict, Optional

try:
    import numpy as np
    HAS_NP = True
except ImportError:
    HAS_NP = False
    np = None  # type: ignore

from log import get_logger

log = get_logger("TONE")

_ROOT = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(_ROOT, "tone_memory.json")
_LOCK = threading.Lock()
_learned: Dict[str, Any] = {"n": 0, "hz": 180.0, "wps": 2.4, "rms": 0.04}


def _load() -> None:
    global _learned
    try:
        with open(PATH, encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict) and d.get("n"):
            _learned.update(d)
    except (OSError, ValueError):
        pass


_load()


def f0_hz(pcm, rate: int = 16000) -> Optional[float]:
    """F0 estimate from at most five short periodic windows, never a whole clip."""
    x = _audio(pcm, rate)
    if x is None or x.size < int(rate * 0.08):
        return None
    width = int(rate * .08)
    stride = max(1, int(math.ceil(width / 2048)))
    effective_rate = rate / stride
    lo, hi = max(1, int(effective_rate / 400)), int(effective_rate / 70)
    estimates = []
    for start in np.unique(np.linspace(0, x.size - width, min(5, 1 + x.size // width), dtype=int)):
        frame = x[start:start + width:stride].astype(np.float64)
        frame -= frame.mean()
        power = float(np.dot(frame, frame))
        if power <= 1e-8 or hi >= frame.size or hi <= lo:
            continue
        c = np.correlate(frame, frame, mode="full")[frame.size - 1:]
        lag = int(np.argmax(c[lo:hi + 1])) + lo
        # Random noise has no stable period. Silence has no energy; neither
        # may become a fabricated low/high voice in the learned profile.
        if float(c[lag]) / power < .6:
            continue
        hz = effective_rate / lag
        if 70 <= hz <= 400:
            estimates.append(hz)
    return float(np.median(estimates)) if estimates else None


def _audio(pcm, rate):
    if not HAS_NP or pcm is None or isinstance(rate, bool):
        return None
    try:
        if not math.isfinite(float(rate)) or rate < 1000:
            return None
        x = np.asarray(pcm, dtype=np.float32)
    except (TypeError, ValueError, OverflowError):
        return None
    return x if x.ndim == 1 and np.isfinite(x).all() else None


def measure(pcm, rate: int = 16000, text: str = "") -> Dict[str, Any]:
    """One heard utterance: Hz, words/s, energy, a short label."""
    out = {"hz": None, "wps": None, "rms": None, "label": "", "n_words": 0}
    x = _audio(pcm, rate)
    if x is None:
        return out
    if x.size < 16:
        return out
    dur = float(x.size) / float(max(1, rate))
    energy = x.astype(np.float64)
    rms = float(np.sqrt(np.mean(energy * energy)))
    out["rms"] = round(rms, 4)
    hz = f0_hz(x, rate)
    if hz:
        out["hz"] = round(hz, 1)
    words = [w for w in str(text or "").split() if w]
    out["n_words"] = len(words)
    if dur > 0.12 and words:
        out["wps"] = round(len(words) / dur, 2)
    bits = []
    if hz:
        if hz >= 240:
            bits.append("high")
        elif hz <= 150:
            bits.append("low")
        else:
            bits.append("mid")
    wps = out.get("wps")
    if wps:
        if wps >= 3.2:
            bits.append("fast")
        elif wps <= 1.7:
            bits.append("slow")
    if rms >= 0.08:
        bits.append("strong")
    elif rms <= 0.02:
        bits.append("soft")
    out["label"] = " ".join(bits)
    return out


def _ema_into(d: Dict[str, Any], sample: Dict[str, Any]) -> bool:
    values = {}
    for key in ('hz', 'wps', 'rms'):
        value = sample.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            if ((key == 'hz' and 70 <= value <= 400) or (key == 'wps' and value > 0)
                    or (key == 'rms' and value >= 0)):
                values[key] = float(value)
    if not values:
        return False
    n = int(d.get("n") or 0) + 1
    a = 0.12 if n > 8 else 0.35
    for key, value in values.items():
        previous = d.get(key)
        if not isinstance(previous, (int, float)) or not math.isfinite(previous):
            previous = {'hz': 180., 'wps': 2.4, 'rms': .04}[key]
        d[key] = (1 - a) * previous + a * value
    d["n"] = n
    d["updated"] = time.time()
    d["last_label"] = str(sample.get("label") or "")
    return True


def learn(sample: Dict[str, Any], speaker: str = "") -> Dict[str, Any]:
    """Running mean of heard speech. Fade-not-forget via EMA.

    The GLOBAL baseline learns from everyone -- relative words like
    "high" need a crowd to be relative to. When `speaker` names a known
    person, their own block learns too (P4->profiles, 2026-08-24):
    what THEY sound like, kept beside the baseline, uncapped.
    """
    with _LOCK:
        if not _ema_into(_learned, sample):
            return copy.deepcopy(_learned)
        who = str(speaker or "").strip().lower()
        if who:
            people = _learned.setdefault("people", {})
            _ema_into(people.setdefault(who, {}), sample)
        try:
            fd, tmp = tempfile.mkstemp(dir=_ROOT, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(_learned, fh)
            os.replace(tmp, PATH)
        except OSError:
            pass
        return copy.deepcopy(_learned)


def piper_length_scale() -> Optional[float]:
    """Map heard words/s to Piper length_scale. 1.0 = her default."""
    with _LOCK:
        wps = float(_learned.get("wps") or 0)
        n = int(_learned.get("n") or 0)
    if n < 3 or wps <= 0:
        return None
    # Her default ~2.4 wps. Faster speech -> smaller length_scale (quicker).
    ls = 2.4 / max(1.2, min(4.0, wps))
    ls = max(0.85, min(1.22, ls))
    if abs(ls - 1.0) < 0.03:
        return None
    return round(ls, 3)


def snapshot() -> Dict[str, Any]:
    with _LOCK:
        return copy.deepcopy(_learned)


def describe(name: str) -> str:
    """How this person sounds TO HER, relative to everyone she hears.
    Empty until at least three attributed utterances -- no invented ears."""
    who = str(name or "").strip().lower()
    with _LOCK:
        p = (_learned.get("people") or {}).get(who) or {}
        if int(p.get("n") or 0) < 3:
            return ""
        bits = []
        g_hz = float(_learned.get("hz") or 180)
        g_wps = float(_learned.get("wps") or 2.4)
        baseline_rms = _learned.get("rms")
        g_rms = float(baseline_rms if baseline_rms is not None else 0.04)
        hz, wps, rms = p.get("hz"), p.get("wps"), p.get("rms")
        if hz:
            if hz > g_hz * 1.08:
                bits.append("high")
            elif hz < g_hz * 0.92:
                bits.append("low")
        if wps:
            if wps > g_wps * 1.15:
                bits.append("quick")
            elif wps < g_wps * 0.85:
                bits.append("slow")
        if rms is not None:
            if rms > g_rms * 1.3:
                bits.append("strong")
            elif rms < g_rms * 0.7:
                bits.append("soft")
        return ", ".join(bits) if bits else "even"
