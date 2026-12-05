"""learned_eot.py -- shadow-only end-of-turn scorer (Wren, 23 Nov 2026; Jasper t1629u).

  ASTRA_EOT_LEARNED_SHADOW   default off; 1/on/yes/true (env_switch.switch_on) turns
                             logging on. A small model estimates P(the speaker has
                             finished). Predictions and a confidence score are logged
                             only. Nothing here changes hangover, coalescing, when she
                             replies, or whether a cut is held open.
  ASTRA_EOT_SHADOW_CUE       a *separate* default-off switch. If later turned on, a
                             short text marker can be offered for her context, and a
                             subtle tone spec can be offered. Neither is enabled in
                             this package; both stay off unless Jasper later says yes.

Never raises into a turn. The archive and the shadow log hold numbers only (ids
hashed, no transcript, no raw audio). Without a pinned model the log still records
the rule's cut and the feature numbers (p = null), which is what the nightly
trainer learns from. Pure Python inference via learned_social.predict.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from typing import Any, Dict, Iterable, Optional

from env_switch import switch_on
import eot_features as ef
import learned_social as ls

ROOT = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(ROOT, "learned_eot_models")
LOG_DIR = os.path.join(ROOT, "logs", "eot_ml")
EOT_SWITCH = "ASTRA_EOT_LEARNED_SHADOW"
CUE_SWITCH = "ASTRA_EOT_SHADOW_CUE"
_LOCK = threading.Lock()
_models: Dict[Any, Any] = {}


def eot_on(environ=None) -> bool:
    return switch_on(EOT_SWITCH, environ=environ)


def cue_on(environ=None) -> bool:
    return switch_on(CUE_SWITCH, environ=environ)


def _reset_cache() -> None:
    with _LOCK:
        _models.clear()


def confidence(p: Optional[float]) -> Optional[float]:
    """How sure the scorer is: max(p, 1-p), in [0.5, 1], or None if no p."""
    if p is None:
        return None
    try:
        x = float(p)
    except (TypeError, ValueError):
        return None
    x = max(0.0, min(1.0, x))
    return max(x, 1.0 - x)


def load_model(model_dir: Optional[str] = None) -> Optional[Dict[str, Any]]:
    d = model_dir or MODEL_DIR
    key = (d, "eot")
    with _LOCK:
        if key in _models:
            return _models[key]
        m = None
        try:
            path = os.path.join(d, "eot.json")
            pins = json.load(open(os.path.join(d, "PIN.json"), encoding="utf-8"))
            if os.path.isfile(path) and pins.get("eot.json") == ls._sha256_file(path):
                m = json.load(open(path, encoding="utf-8"))
                if m.get("name") != "eot" or m.get("kind") not in ("logreg", "gbdt"):
                    m = None
        except Exception:  # noqa: BLE001
            m = None
        _models[key] = m
        return m


def cue_text(p: Optional[float], conf: Optional[float]) -> str:
    """A short text marker for her context. Not inserted unless cue_on()."""
    if p is None:
        return "[eot p=null]"
    c = conf if conf is not None else confidence(p)
    return "[eot p=%.2f conf=%.2f]" % (float(p), float(c if c is not None else 0.0))


def cue_tone_spec() -> Dict[str, Any]:
    """A quiet, short tone. Not played unless cue_on() and a later apply wires it."""
    return {"kind": "tone", "freq_hz": 880, "ms": 40, "gain": 0.05}


def maybe_cue(p: Optional[float], conf: Optional[float], environ=None) -> Optional[Dict[str, Any]]:
    """None when the cue switch is off (the default). Never changes turn-taking."""
    if not cue_on(environ):
        return None
    return {"text": cue_text(p, conf), "tone": cue_tone_spec()}


def _write(rec: Dict[str, Any], log_dir: Optional[str] = None) -> None:
    d = log_dir or LOG_DIR
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "shadow-%s.jsonl" % time.strftime("%Y%m%d", time.localtime(rec["at"])))
    line = json.dumps(rec, separators=(",", ":"), sort_keys=True) + "\n"
    with _LOCK:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line)


def shadow_eot(row: Dict[str, Any], prior: Optional[Iterable[Dict[str, Any]]] = None,
               rule_action: str = "cut", *,
               log_dir: Optional[str] = None, model_dir: Optional[str] = None,
               now: Optional[float] = None, environ=None) -> Optional[Dict[str, Any]]:
    """Log one P(complete) and a confidence score. Returns the record for tests.
    Callers ignore the return. Never raises. Changes nothing about the call."""
    try:
        if not eot_on(environ):
            return None
        feats = ef.eot_features(row, prior)
        model = load_model(model_dir)
        p = None
        if model is not None:
            try:
                p = float(ls.predict(model, feats))
            except Exception:  # noqa: BLE001
                p = None
        conf = confidence(p)
        rec = {
            "kind": "eot",
            "at": float(now if now is not None else time.time()),
            "id": ls._id_hash("%s:%s" % (row.get("call"), row.get("seq"))),
            "spk": ls._id_hash(row.get("user_id")),
            "p": p,
            "confidence": conf,
            "rule": 1,
            "rule_action": str(rule_action or "cut")[:40],
            "f": feats,
        }
        cue = maybe_cue(p, conf, environ=environ)
        if cue is not None:
            rec["cue"] = "offered"
            rec["cue_text"] = cue["text"]
        _write(rec, log_dir=log_dir)
        # Attach a cue payload only for the caller to ignore-or-use; this module
        # never plays a tone and never edits her prompt itself.
        rec["_cue"] = cue
        return rec
    except Exception:  # noqa: BLE001
        return None
