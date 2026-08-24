"""Pitch, pace, energy from the speech itself. No extra model.

Used while she hears a Watch sitting. Piper cannot copy a singer;
it can lean faster/slower and we can *name* the tone she heard.
"""
from __future__ import annotations

import json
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
    """Cheap autocorrelation F0. Voiced speech only."""
    if not HAS_NP or pcm is None:
        return None
    x = np.asarray(pcm, dtype=np.float32)
    if x.size < int(rate * 0.08):
        return None
    x = x - float(x.mean())
    lo = int(rate / 400.0)
    hi = int(rate / 70.0)
    if hi <= lo or hi >= x.size:
        return None
    c = np.correlate(x, x, mode="full")
    mid = c.size // 2
    slice_c = c[mid + lo: mid + hi]
    if slice_c.size < 4:
        return None
    lag = int(np.argmax(slice_c)) + lo
    if lag <= 0:
        return None
    hz = float(rate) / float(lag)
    if hz < 70.0 or hz > 400.0:
        return None
    return hz


def measure(pcm, rate: int = 16000, text: str = "") -> Dict[str, Any]:
    """One heard utterance: Hz, words/s, energy, a short label."""
    out = {"hz": None, "wps": None, "rms": None, "label": "", "n_words": 0}
    if not HAS_NP or pcm is None:
        return out
    x = np.asarray(pcm, dtype=np.float32)
    if x.size < 16:
        return out
    dur = float(x.size) / float(max(1, rate))
    rms = float(np.sqrt(np.mean(x * x)))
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


def _ema_into(d: Dict[str, Any], sample: Dict[str, Any]) -> None:
    n = int(d.get("n") or 0) + 1
    a = 0.12 if n > 8 else 0.35
    if sample.get("hz"):
        d["hz"] = (1 - a) * float(d.get("hz") or 180) + a * float(sample["hz"])
    if sample.get("wps"):
        d["wps"] = (1 - a) * float(d.get("wps") or 2.4) + a * float(sample["wps"])
    if sample.get("rms") is not None:
        d["rms"] = (1 - a) * float(d.get("rms") or 0.04) + a * float(sample["rms"])
    d["n"] = n
    d["updated"] = time.time()
    d["last_label"] = str(sample.get("label") or "")


def learn(sample: Dict[str, Any], speaker: str = "") -> Dict[str, Any]:
    """Running mean of heard speech. Fade-not-forget via EMA.

    The GLOBAL baseline learns from everyone -- relative words like
    "high" need a crowd to be relative to. When `speaker` names a known
    person, their own block learns too (P4->profiles, 2026-08-24):
    what THEY sound like, kept beside the baseline, uncapped.
    """
    with _LOCK:
        _ema_into(_learned, sample)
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
        return dict(_learned)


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
        return dict(_learned)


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
        g_rms = float(_learned.get("rms") or 0.04)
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
