"""sentence_self.py -- ASTRA_SPECTRUM_SENTENCE_SELF (Wren, 18 Nov 2026), built on Astra's own answers.

Her own Discord replies mostly scored 'neutral' because the emotion model reads most of her sentences as description,
while one sentence in a reply often carries a real feeling that the whole-reply reading dilutes. With the switch on, her
own SOCIAL replies (never private thoughts, never people's lines) are read sentence by sentence:
  * the whole reply and each sentence are scored with the same classifier;
  * a label counts only if it clears its own model-card threshold in some sentence (neutral never counts);
  * the strongest reading per label is kept (ASTRA_SPECTRUM_SENTENCE_SELF_POOL=mean averages the readings instead);
  * every kept score is multiplied by ASTRA_SPECTRUM_SENTENCE_SELF_WEIGHT (hers: 0.5);
  * *action* marks such as *waves* are removed before reading unless ..._ACTIONS=count (hers: ignored);
  * a reply with no feeling sentence records nothing unless ..._NEUTRAL=keep (hers: nothing).
Her opt-out: a reply holding [opt out] (or "opt out" in quotation marks) turns this off for her replies, back to the
whole-reply reading, until a reply holds [opt in]. The state sits in sentence_self.json next to spectrum_state.json.
Everything defaults off; with ASTRA_SPECTRUM_SENTENCE_SELF unset spectrum.py behaves exactly as before.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

_ON = ("1", "on", "yes", "true")
_ACTION = re.compile(r"\*[^*\n]{1,60}\*")
_OUT = re.compile(r"\[\s*opt[\s_-]*out\s*\]|[\"\u201c]\s*opt[\s_-]*out\s*[\"\u201d]", re.I)
_IN = re.compile(r"\[\s*opt[\s_-]*in\s*\]|[\"\u201c]\s*opt[\s_-]*in\s*[\"\u201d]", re.I)
STATE_NAME = "sentence_self.json"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip().lower()


def on() -> bool:
    return _env("ASTRA_SPECTRUM_SENTENCE_SELF", "0") in _ON


def weight() -> float:
    try:
        w = float(os.environ.get("ASTRA_SPECTRUM_SENTENCE_SELF_WEIGHT", "0.5"))
    except (TypeError, ValueError):
        w = 0.5
    return min(1.0, max(0.05, w))


def count_actions() -> bool:
    return _env("ASTRA_SPECTRUM_SENTENCE_SELF_ACTIONS", "ignore") == "count"


def keep_neutral() -> bool:
    return _env("ASTRA_SPECTRUM_SENTENCE_SELF_NEUTRAL", "none") == "keep"


def pool_mean() -> bool:
    return _env("ASTRA_SPECTRUM_SENTENCE_SELF_POOL", "max") == "mean"


def affect_on() -> bool:
    """Her pooled feelings may nudge her affect, like a person's line. ..._AFFECT=0 keeps affect untouched."""
    return _env("ASTRA_SPECTRUM_SENTENCE_SELF_AFFECT", "1") in _ON


def optout_on() -> bool:
    return _env("ASTRA_SPECTRUM_SENTENCE_SELF_OPTOUT", "1") in _ON


def state_path(directory: Any) -> Path:
    return Path(directory) / STATE_NAME


def opted_out(directory: Any) -> bool:
    try:
        d = json.loads(state_path(directory).read_text(encoding="utf-8"))
        return bool(d.get("opted_out"))
    except Exception:
        return False


def _save_state(directory: Any, out: bool, at: float) -> None:
    p = state_path(directory)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"opted_out": bool(out), "at": float(at), "by": "her own reply marker"}), encoding="utf-8")
    os.replace(tmp, p)


def last_marker(text: str) -> Optional[str]:
    """'out' or 'in' for the LAST opt marker in a reply, None when there is none."""
    t = text or ""
    o = [m.start() for m in _OUT.finditer(t)]
    i = [m.start() for m in _IN.finditer(t)]
    if not o and not i:
        return None
    return "out" if (o and (not i or o[-1] > i[-1])) else "in"


def note_marker(text: str, directory: Any, at: float) -> Optional[str]:
    """Record her opt-out / opt-in when her reply holds the marker. Returns 'out', 'in' or None."""
    if not optout_on():
        return None
    mk = last_marker(text)
    if mk is None:
        return None
    try:
        was = opted_out(directory)
        if (mk == "out") != was or not state_path(directory).exists():
            _save_state(directory, mk == "out", at)
    except Exception:
        pass
    return mk


def clean(text: str) -> str:
    """The text that is read: opt markers removed, *action* marks removed (unless counted), spaces folded."""
    t = _IN.sub(" ", _OUT.sub(" ", text or ""))
    if not count_actions():
        t = _ACTION.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def pooled(
    text: str,
    predict_raw: Callable[[str], Dict[str, float]],
    split: Callable[[str], List[str]],
    thresholds: Dict[str, float],
) -> List[Tuple[str, float]]:
    """Feeling hits for one of her replies: whole reply plus each sentence, neutral ignored, per-label pooled,
    scaled by the weight. [] when no unit holds a feeling above its threshold."""
    t = clean(text)
    if not t:
        return []
    parts = split(t) or [t]
    units = parts if len(parts) == 1 else [t] + parts
    seen: Dict[str, List[float]] = {}
    for u in units:
        raw = predict_raw(u) or {}
        for lab, s in raw.items():
            if lab == "neutral":
                continue
            try:
                v = float(s)
            except (TypeError, ValueError):
                continue
            if v >= float(thresholds.get(lab, 0.5)):
                seen.setdefault(lab, []).append(v)
    w = weight()
    out = []
    for lab, vals in seen.items():
        v = (sum(vals) / len(vals)) if pool_mean() else max(vals)
        out.append((lab, round(v * w, 6)))
    out.sort(key=lambda kv: (-kv[1], kv[0]))
    return out