"""ASTRA_GUT_TRACK: a fair, persistent per-kind track record for the gut sense's tool reads.

Why (Jasper, 28 Oct 2026): every tool read said "faint, untested" for good. decide_gut.sense() only words a
strength when decide_calib.calibrated() passes, and that needs logs/decide/calibration.json, which only the manual
`decide_calib.py fit` writes (from labels.jsonl, which only the manual tools/decide_label.py merge writes). Neither
ever ran, and the old "agreed" rule (decide_gut.agreed_of) scored a "likely" read as wrong whenever she simply did not
use that tool, so the record that did exist could not be fair.

The fair rule, per tool context she was shown a read in, at the end of that turn, for every kind with a read:
  - she used no tool of that family this turn  -> no evidence; not scored (it says nothing about the read)
  - she used it and at least one call succeeded -> "helped"; a "likely" read was right, an "unlikely" read wrong
  - she used it and every call failed          -> "did not help"; an "unlikely" read was right, a "likely" one wrong
  - an "unsure" read (between the leans)        -> not scored
Each scored read is one "scored" line in logs/decide/gut-YYYYMMDD.jsonl (so the track survives restarts), and an
in-memory count per kind (loaded once from the last TRACK_DAYS days of those files, then kept up to date).

strength(kind): None until a kind has MIN_N scored reads (the caller then keeps "faint, untested"). From then on the
95% Wilson lower bound of the right-rate words it: strong (lb >= 0.80 and n >= STRONG_N), moderate (lb >= 0.60),
faint otherwise, with the plain count. System wording only; it informs, it never decides: nothing here changes a
lean, a value, a prompt choice or what is in her reach (decide_gut.tool_adds stays on decide_calib PASS only).
Off (anything but "1") = nothing is logged, read or worded; decide_gut behaves exactly as before.

ASTRA_GUT_SCORE_FAIR (sub-switch, needs ASTRA_GUT_TRACK=1; gut_score_fix_pkg, Jasper 28 Oct 2026): the rule above never
scores a read for a family she did not use, so "likely" could only ever be right (paint 24/24, notebooks 24/25) while
she used those families in ~82% of turns anyway. With this switch at "1" every read with a clear lean is scored:
  - "likely"   and the family helped (a call in it succeeded) -> right; otherwise (unused, or every call failed) -> wrong
  - "unlikely" and the family did not help                    -> right; helped -> wrong
  - "unsure"                                                  -> not scored
Those lines carry "rule": "fair" and are counted apart from the old lines. Each kind's accuracy is set against its
base rate (always guessing the majority outcome, "used" or "not used", over the same scored turns). The wording only
moves up when the 95% Wilson lower bound of the gut's right-rate is above that base rate: "moderate", or "strong"
with n >= STRONG_N and lb >= max(0.80, base + 0.10). Otherwise it says "no better than guessing yet". System wording,
plain facts only; nothing here changes a lean, a value or a choice. Off (anything but "1") = exactly the code above:
the old rule, old counts, old wording ("fair" lines, which only exist after the switch was on, are skipped).
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
from typing import Any, Dict, Optional

SWITCH = "ASTRA_GUT_TRACK"
FAIR_SWITCH = "ASTRA_GUT_SCORE_FAIR"
MIN_N = 10
STRONG_N = 30
TRACK_DAYS = 30.0
LIKELY = 0.65      # = decide_gut.LIKELY
UNLIKELY = 0.35    # = decide_gut.UNLIKELY
ROOT = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(ROOT, "logs", "decide")

_lock = threading.Lock()
_counts: Dict[str, list] = {}      # group -> [right, scored]
_fair: Dict[str, list] = {}        # ASTRA_GUT_SCORE_FAIR: group -> [right, scored, helped]
_loaded = False


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def fair_on() -> bool:
    return os.environ.get(FAIR_SWITCH, "0").strip() == "1"


def group_of(kind) -> str:
    """decide_gut kind ("tool:notebooks", "code_read") -> track key ("notebooks", "code_read")."""
    k = str(kind or "")
    return k.split(":", 1)[1] if k.startswith("tool:") else k


def lean_of(p) -> Optional[str]:
    if p is None:
        return None
    p = float(p)
    return "likely" if p >= LIKELY else ("unlikely" if p <= UNLIKELY else "unsure")


def score_fair(p, ok_n, fail_n) -> Optional[Dict[str, Any]]:
    """ASTRA_GUT_SCORE_FAIR: one read against what she did, unused families included. None = no usable read."""
    lean = lean_of(p)
    if lean is None:
        return None
    helped = int(ok_n) > 0
    if lean == "unsure":
        return {"lean": lean, "helped": helped, "right": None, "rule": "fair"}
    return {"lean": lean, "helped": helped, "right": (lean == "likely") == helped, "rule": "fair"}


def score(p, ok_n, fail_n) -> Optional[Dict[str, Any]]:
    """One read against what she did. None = no evidence (family unused) or no usable read."""
    if fair_on():
        return score_fair(p, ok_n, fail_n)
    lean = lean_of(p)
    if lean is None or (int(ok_n) + int(fail_n)) <= 0:
        return None
    helped = int(ok_n) > 0
    if lean == "unsure":
        return {"lean": lean, "helped": helped, "right": None}
    return {"lean": lean, "helped": helped, "right": (lean == "likely") == helped}


def wilson_lb(k, n, z=1.96) -> float:
    if n <= 0:
        return 0.0
    p = k / float(n)
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (c - r) / d)


def label(k, n) -> Optional[str]:
    if n < MIN_N:
        return None
    lb = wilson_lb(k, n)
    word = "strong" if (lb >= 0.80 and n >= STRONG_N) else ("moderate" if lb >= 0.60 else "faint")
    return "%s; right on %d of %d checked turns" % (word, k, n)


def base_rate(h, n):
    """(rate, majority word) of always guessing the commoner outcome over n scored turns, h of them 'used'."""
    if n <= 0:
        return 0.0, "used"
    used = h * 2 >= n
    return max(h, n - h) / float(n), ("used" if used else "not used")


def label_fair(k, n, h) -> Optional[str]:
    """ASTRA_GUT_SCORE_FAIR wording: plain counts, set against always guessing the majority outcome."""
    if n < MIN_N:
        return None
    lb = wilson_lb(k, n)
    base, maj = base_rate(h, n)
    m = max(h, n - h)
    if n >= STRONG_N and lb >= max(0.80, base + 0.10):
        word = "strong"
    elif lb > base:
        word = "moderate"
    else:
        word = "no better than guessing yet"
    return "%s: right on %d of %d checked turns; always guessing '%s' is right on %d" % (word, k, n, maj, m)


def _log_dir() -> str:
    """Where decide_gut writes (the scored lines go to its gut-*.jsonl)."""
    try:
        import decide_gut  # noqa: PLC0415
        return str(decide_gut.LOG_DIR)
    except Exception:  # noqa: BLE001
        return LOG_DIR


def _load(now=None) -> None:
    """Once per process: the scored lines of the last TRACK_DAYS days."""
    global _loaded
    if _loaded:
        return
    counts: Dict[str, list] = {}
    fair: Dict[str, list] = {}
    cut = (now or time.time()) - TRACK_DAYS * 86400
    d_ = _log_dir()
    try:
        names = sorted(f for f in os.listdir(d_) if f.startswith("gut-") and f.endswith(".jsonl"))
    except OSError:
        names = []
    for f in names:
        try:
            with open(os.path.join(d_, f), encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if '"scored"' not in line:
                        continue
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if d.get("event") != "scored" or float(d.get("ts") or 0) < cut or d.get("right") is None:
                        continue
                    if d.get("rule") == "fair":   # ASTRA_GUT_SCORE_FAIR lines: their own count, never the old one
                        f_ = fair.setdefault(str(d.get("group")), [0, 0, 0])
                        f_[0] += 1 if d.get("right") else 0
                        f_[1] += 1
                        f_[2] += 1 if d.get("helped") else 0
                        continue
                    c = counts.setdefault(str(d.get("group")), [0, 0])
                    c[0] += 1 if d.get("right") else 0
                    c[1] += 1
        except OSError:
            continue
    with _lock:
        if not _loaded:
            for g, (k, n) in counts.items():
                c = _counts.setdefault(g, [0, 0])
                c[0] += k
                c[1] += n
            for g, (k, n, h) in fair.items():
                f_ = _fair.setdefault(g, [0, 0, 0])
                f_[0] += k
                f_[1] += n
                f_[2] += h
            _loaded = True


def track(kind) -> Dict[str, Any]:
    _load()
    with _lock:
        k, n = _counts.get(group_of(kind), [0, 0])
    return {"group": group_of(kind), "right": k, "n": n, "lb": round(wilson_lb(k, n), 3)}


def track_fair(kind) -> Dict[str, Any]:
    _load()
    with _lock:
        k, n, h = _fair.get(group_of(kind), [0, 0, 0])
    base, maj = base_rate(h, n)
    return {"group": group_of(kind), "right": k, "n": n, "helped": h, "lb": round(wilson_lb(k, n), 3),
            "base_rate": round(base, 3), "majority": maj}


def strength(kind) -> Optional[str]:
    """The worded strength for a kind, or None (caller keeps its own wording). Never raises."""
    try:
        if not on():
            return None
        if fair_on():
            t = track_fair(kind)
            return label_fair(t["right"], t["n"], t["helped"])
        t = track(kind)
        return label(t["right"], t["n"])
    except Exception:  # noqa: BLE001
        return None


def record(log, ctx, group, p, ok_n, fail_n, failed_tools=(), turn=None, shown=None) -> Optional[Dict[str, Any]]:
    """Score one read and log it with `log` (decide_gut._log). Returns the record, or None. Never raises."""
    try:
        if not on():
            return None
        s = score(p, ok_n, fail_n)
        if s is None:
            return None
        _load()
        rec = {"ts": time.time(), "event": "scored", "ctx": ctx, "group": str(group), "raw_p": round(float(p), 4),
               "lean": s["lean"], "shown": shown, "used_ok": int(ok_n), "used_failed": int(fail_n),
               "failed_tools": sorted(set(failed_tools or ())), "helped": s["helped"], "right": s["right"],
               **({"turn": turn} if turn else {}), **({"rule": "fair"} if s.get("rule") == "fair" else {})}
        log(rec)
        if s["right"] is not None and s.get("rule") == "fair":
            with _lock:
                f_ = _fair.setdefault(str(group), [0, 0, 0])
                f_[0] += 1 if s["right"] else 0
                f_[1] += 1
                f_[2] += 1 if s["helped"] else 0
        elif s["right"] is not None:
            with _lock:
                c = _counts.setdefault(str(group), [0, 0])
                c[0] += 1 if s["right"] else 0
                c[1] += 1
        return rec
    except Exception:  # noqa: BLE001
        return None


def summary() -> Dict[str, Any]:
    if fair_on():
        _load()
        with _lock:
            items = {g: list(v) for g, v in _fair.items()}
        return {g: {"right": k, "n": n, "helped": h, "lb": round(wilson_lb(k, n), 3),
                    "base_rate": round(base_rate(h, n)[0], 3), "label": label_fair(k, n, h) or "untested"}
                for g, (k, n, h) in sorted(items.items())}
    _load()
    with _lock:
        items = {g: list(v) for g, v in _counts.items()}
    return {g: {"right": k, "n": n, "lb": round(wilson_lb(k, n), 3), "label": label(k, n) or "untested"}
            for g, (k, n) in sorted(items.items())}


def _reset_for_tests() -> None:
    global _loaded
    with _lock:
        _counts.clear()
        _fair.clear()
        _loaded = False


if __name__ == "__main__":
    print(json.dumps(summary(), indent=1))
