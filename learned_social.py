"""learned_social.py -- shadow-mode scores from two small learned helpers (Wren, 19 Nov 2026; Jasper t1591u).

  ASTRA_ADDRESSEE_LEARNED_SHADOW  a truthy value (1/on/yes/true) turns it on: for a line that has her name in plain text (or an
                                  @mention of her), log how likely a small model thinks the line is TO her, next to
                                  what the current rule decided.
  ASTRA_SPEAK_LEARNED_SHADOW      a truthy value (1/on/yes/true) turns it on: for a line NOT said to her, log how likely a small
                                  model thinks it invites an answer from the room, next to what group_social.classify
                                  decided.

Both are SHADOW ONLY. Nothing here changes a return value, a prompt, a reply, a cap or a timing: the functions return
None and write one JSON line (numbers only, never the text) to logs/social_ml/shadow-YYYYMMDD.jsonl. Off (anything but
"1") = nothing is imported, read or written. Never raises into a turn.

Astra's own limits (19 Nov, ASTRA_ANSWER.md in the staging folder), built in:
  - the "who" model scores only a line with her name in it as a word, or an @mention of her; no other line;
  - it reads the text of the line only: no timing, history or tone (social_features.addressee_features);
  - the "when" model may never raise her speaking caps (the once-per-gap Gate stays) and may never act on its own;
    INFLUENCE_CAP_FRACTION is the ceiling she named (30% of her join-in window) for a future live step that only
    she may opt in to; no code here uses it to change anything;
  - every hard rule (DM, @mention, reply to her, her silence token) stays as it is.

A model is a JSON file in learned_social_models/ (addressee.json, speak.json), used only if PIN.json holds that
file's sha256 (written by the fold-in step after the nightly gate passed). Without a model the log still records the
rule's decision and the feature numbers (p = null), which is the data the nightly trainer learns from.
Pure Python inference (logistic regression, or a few small boosted trees); stdlib only.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
from typing import Any, Dict, List, Optional

from env_switch import switch_on

ROOT = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(ROOT, "learned_social_models")
LOG_DIR = os.path.join(ROOT, "logs", "social_ml")
ADDRESSEE_SWITCH = "ASTRA_ADDRESSEE_LEARNED_SHADOW"
SPEAK_SWITCH = "ASTRA_SPEAK_LEARNED_SHADOW"
INFLUENCE_CAP_FRACTION = 0.30        # Astra, 19 Nov: at most 30% of her current 10-minute window; not wired to anything
_LOCK = threading.Lock()
_models: Dict[str, Any] = {}


def addressee_on() -> bool:
    return switch_on(ADDRESSEE_SWITCH)


def speak_on() -> bool:
    return switch_on(SPEAK_SWITCH)


def max_gap_change_s(window_s: float) -> float:
    """The most a learned score could ever move her join-in window, if she opts in to that later: 30% of it."""
    return max(0.0, float(window_s)) * INFLUENCE_CAP_FRACTION


# ------------------------------------------------------------------ model files
def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def predict(model: Dict[str, Any], feats: Dict[str, float]) -> float:
    """P(yes) from a model dict (see social_train.export_*). Unknown features count as 0."""
    names = model["feature_names"]
    x = [float(feats.get(n, 0.0) or 0.0) for n in names]
    if model["kind"] == "logreg":
        z = float(model["intercept"])
        for xi, mu, sd, w in zip(x, model["mean"], model["scale"], model["coef"]):
            z += w * ((xi - mu) / (sd if sd else 1.0))
    elif model["kind"] == "gbdt":
        z = float(model["init"])
        lr = float(model["learning_rate"])
        for t in model["trees"]:
            i = 0
            left, right, feat, thr, val = t["left"], t["right"], t["feature"], t["threshold"], t["value"]
            while left[i] != -1:
                i = left[i] if x[feat[i]] <= thr[i] else right[i]
            z += lr * val[i]
    else:
        raise ValueError("unknown model kind")
    pl = model.get("platt")
    if pl:
        z = float(pl["a"]) * z + float(pl["b"])
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


def load_model(name: str, model_dir: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The pinned model for 'addressee' or 'speak', or None (no file, no pin, pin does not match, any error)."""
    d = model_dir or MODEL_DIR
    key = (d, name)
    with _LOCK:
        if key in _models:
            return _models[key]
        m = None
        try:
            path = os.path.join(d, name + ".json")
            pins = json.load(open(os.path.join(d, "PIN.json"), encoding="utf-8"))
            if os.path.isfile(path) and pins.get(name + ".json") == _sha256_file(path):
                m = json.load(open(path, encoding="utf-8"))
                if m.get("name") != name or m.get("kind") not in ("logreg", "gbdt"):
                    m = None
        except Exception:  # noqa: BLE001
            m = None
        _models[key] = m
        return m


def _reset_cache() -> None:
    with _LOCK:
        _models.clear()


# ------------------------------------------------------------------ the log
def _id_hash(s: Any) -> str:
    return hashlib.sha1(str(s or "").encode("utf-8")).hexdigest()[:12]


def _write(rec: Dict[str, Any], log_dir: Optional[str] = None) -> None:
    d = log_dir or LOG_DIR
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "shadow-%s.jsonl" % time.strftime("%Y%m%d", time.localtime(rec["at"])))
    line = json.dumps(rec, separators=(",", ":"), sort_keys=True) + "\n"
    with _LOCK:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line)


def shadow_addressee(kind: str, text: Any, msg_id: Any, chan: Any, rule_to_her: Any, rule_why: str = "",
                     mentions_me: bool = False, names=("astra",), log_dir: Optional[str] = None,
                     model_dir: Optional[str] = None, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Log one 'who' score. kind: 'text' or 'voice'. Only for a line with her name as a word, or an @mention of her.
    Returns the record (tests read it); callers ignore it. Never raises."""
    try:
        if not addressee_on():
            return None
        import social_features as sf  # noqa: PLC0415
        f = sf.addressee_features(text, names)
        if f is None and not mentions_me:
            return None                      # her name is not in the line: never scored
        if f is None:
            f = {}                           # an @mention with no plain-text name: numbers unavailable, rule only
        m = load_model("addressee", model_dir) if f else None
        p = round(predict(m, f), 4) if m is not None else None
        rec = {"at": float(now if now is not None else time.time()), "kind": "addressee_" + str(kind),
               "id": _id_hash(msg_id), "chan": _id_hash(chan)[:8], "rule": (None if rule_to_her is None else bool(rule_to_her)),
               "why": str(rule_why or "")[:40], "mention": bool(mentions_me), "p": p,
               "model": (m or {}).get("sha8"), "f": {k: round(v, 4) for k, v in f.items()}}
        _write(rec, log_dir)
        return rec
    except Exception:  # noqa: BLE001
        return None


def shadow_speak(kind: str, text: Any, msg_id: Any, chan: Any, rule_reason: str, ctx: Optional[Dict[str, Any]] = None,
                 log_dir: Optional[str] = None, model_dir: Optional[str] = None,
                 now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """Log one 'when' score for a line that was NOT said to her. rule_reason is group_social.classify(text) ('' if
    none). Never raises; changes nothing."""
    try:
        if not speak_on():
            return None
        import social_features as sf  # noqa: PLC0415
        f = sf.speak_features(text, ctx)
        m = load_model("speak", model_dir)
        p = round(predict(m, f), 4) if m is not None else None
        rec = {"at": float(now if now is not None else time.time()), "kind": "speak_" + str(kind),
               "id": _id_hash(msg_id), "chan": _id_hash(chan)[:8], "rule": str(rule_reason or ""), "p": p,
               "model": (m or {}).get("sha8"), "f": {k: round(v, 4) for k, v in f.items()}}
        _write(rec, log_dir)
        return rec
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ context from her own state files (text bridge)
def text_context(row: Dict[str, Any], inbox_rows: List[Dict[str, Any]], outbox_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Timing numbers for the speak model from the mirrored rows already in memory. Pure."""
    chan = str(row.get("channel_id") or "")
    t = float(row.get("ts") or 0.0)
    author = str(row.get("author_id") or "")
    last_her = None
    for r in outbox_rows:
        if str(r.get("channel_id") or "") == chan and r.get("kind") in ("reply", "post") and r.get("status") != "failed":
            ts = float(r.get("ts") or 0.0)
            if ts <= t and (last_her is None or ts > last_her):
                last_her = ts
    prev = None
    authors = set()
    n = 0
    for r in inbox_rows:
        if str(r.get("channel_id") or "") != chan or r.get("is_bot") or str(r.get("id")) == str(row.get("id")):
            continue
        ts = float(r.get("ts") or 0.0)
        if ts > t:
            continue
        if t - ts <= 600.0:
            n += 1
            authors.add(str(r.get("author_id") or ""))
        if prev is None or ts > float(prev.get("ts") or 0.0):
            prev = r
    gap_her = None if last_her is None else t - last_her
    last_is_her = last_her is not None and (prev is None or last_her >= float(prev.get("ts") or 0.0))
    return {"gap_her_s": gap_her, "last_author_is_her": last_is_her, "n_authors_10m": len(authors - {author}) + 1,
            "n_msgs_10m": n, "gap_prev_s": (None if prev is None else t - float(prev.get("ts") or 0.0)),
            "prev_same_author": bool(prev is not None and str(prev.get("author_id") or "") == author)}
