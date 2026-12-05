"""decide_calib.py -- calibration for decide.py's raw P(yes) (Wren, 27 Oct 2026). Pure Python, no numpy.

Methods, chosen per kind by 5-fold cross-validated Brier score:
  identity      p
  contextual    Zhao et al. 2021 (arXiv 2102.09690): divide by the model's P(yes) on content-free
                inputs ("N/A", "", "[MASK]") for the same question, renormalise
  temperature   sigmoid(logit(p) / T)
  platt         sigmoid(a * logit(p) + b)
  ctx+platt     platt on the contextual value
A kind PASSES only with n >= MIN_N labels, CV Brier below the base-rate Brier (predict the training
mean), and CV ECE (10 bins) <= MAX_ECE. calibrated() returns None for a kind that has not passed,
so nothing downstream can use an uncalibrated number.

  python decide_calib.py contextual     ask her server the content-free inputs (needs it up, pin + shadow on)
  python decide_calib.py fit            fit from logs/decide/labels.jsonl -> logs/decide/calibration.json
  python decide_calib.py report         print the table
"""
from __future__ import annotations

import json
import math
import os
import random
import sys
import threading
from typing import Any, Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(ROOT, "logs", "decide")
LABELS = os.path.join(LOG_DIR, "labels.jsonl")
CALIB = os.path.join(LOG_DIR, "calibration.json")
CONTENT_FREE = ("N/A", "", "[MASK]")
MIN_N = 100
MAX_ECE = 0.10
FOLDS = 5
EPS = 1e-6

_cache: Dict[str, Any] = {"mtime": None, "data": {}}
_lock = threading.Lock()


# ------------------------------------------------------------------ maths
def _clip(p):
    return min(1.0 - EPS, max(EPS, float(p)))


def logit(p):
    p = _clip(p)
    return math.log(p / (1.0 - p))


def sigmoid(z):
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def brier(ps, ys):
    return sum((p - y) ** 2 for p, y in zip(ps, ys)) / max(1, len(ps))


def ece(ps, ys, bins=10):
    n = len(ps)
    if not n:
        return 0.0
    tot = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, p in enumerate(ps) if (lo <= p < hi) or (b == bins - 1 and p == 1.0)]
        if idx:
            conf = sum(ps[i] for i in idx) / len(idx)
            acc = sum(ys[i] for i in idx) / len(idx)
            tot += len(idx) / n * abs(conf - acc)
    return tot


def contextual(p, p_cf):
    """Binary contextual calibration: W = diag(1/p_cf), then renormalise."""
    if p_cf is None:
        return p
    a = _clip(p) / _clip(p_cf)
    b = (1.0 - _clip(p)) / (1.0 - _clip(p_cf))
    return a / (a + b)


def fit_platt(xs, ys, iters=100, l2=1e-3):
    """Logistic regression on one feature (Newton). Returns (a, b)."""
    a, b = 1.0, 0.0
    for _ in range(iters):
        ga = gb = haa = hab = hbb = 0.0
        for x, y in zip(xs, ys):
            p = sigmoid(a * x + b)
            r = p - y
            w = max(p * (1 - p), 1e-9)
            ga += r * x; gb += r
            haa += w * x * x; hab += w * x; hbb += w
        ga += l2 * a; haa += l2; hbb += l2
        det = haa * hbb - hab * hab
        if abs(det) < 1e-12:
            break
        da = (hbb * ga - hab * gb) / det
        db = (haa * gb - hab * ga) / det
        a, b = a - da, b - db
        if abs(da) < 1e-9 and abs(db) < 1e-9:
            break
    return a, b


def fit_temperature(xs, ys):
    """sigmoid(x / T): golden-section on log T in [-3, 3]."""
    def nll(lt):
        t = math.exp(lt)
        return -sum(y * math.log(_clip(sigmoid(x / t))) + (1 - y) * math.log(_clip(1 - sigmoid(x / t)))
                    for x, y in zip(xs, ys))
    lo, hi = -3.0, 3.0
    g = (math.sqrt(5) - 1) / 2
    c, d = hi - g * (hi - lo), lo + g * (hi - lo)
    for _ in range(80):
        if nll(c) < nll(d):
            hi = d
        else:
            lo = c
        c, d = hi - g * (hi - lo), lo + g * (hi - lo)
    return math.exp((lo + hi) / 2)


METHODS = ("identity", "contextual", "temperature", "platt", "ctx+platt")


def _train(method, ps, ys, p_cf):
    if method == "identity":
        return {}
    if method == "contextual":
        return {"p_cf": p_cf}
    if method == "temperature":
        return {"T": fit_temperature([logit(p) for p in ps], ys)}
    if method == "platt":
        a, b = fit_platt([logit(p) for p in ps], ys)
        return {"a": a, "b": b}
    if method == "ctx+platt":
        a, b = fit_platt([logit(contextual(p, p_cf)) for p in ps], ys)
        return {"p_cf": p_cf, "a": a, "b": b}
    raise ValueError(method)


def apply(method, params, p):
    if p is None:
        return None
    if method == "identity":
        return float(p)
    if method == "contextual":
        return contextual(p, params.get("p_cf"))
    if method == "temperature":
        return sigmoid(logit(p) / params["T"])
    if method == "platt":
        return sigmoid(params["a"] * logit(p) + params["b"])
    if method == "ctx+platt":
        return sigmoid(params["a"] * logit(contextual(p, params.get("p_cf"))) + params["b"])
    raise ValueError(method)


def cross_validate(method, ps, ys, p_cf, folds=FOLDS, seed=0):
    idx = list(range(len(ps)))
    random.Random(seed).shuffle(idx)
    out_p, out_y, base_p = [], [], []
    for k in range(folds):
        test = idx[k::folds]
        tset = set(test)
        train = [i for i in idx if i not in tset]
        if not train or not test:
            continue
        tp, ty = [ps[i] for i in train], [ys[i] for i in train]
        prm = _train(method, tp, ty, p_cf)
        mean = sum(ty) / len(ty)
        for i in test:
            out_p.append(apply(method, prm, ps[i])); out_y.append(ys[i]); base_p.append(mean)
    return {"brier": brier(out_p, out_y), "ece": ece(out_p, out_y), "base_brier": brier(base_p, out_y)}


# ------------------------------------------------------------------ kinds and data
def kind_of(kind, question):
    if kind == "tool":
        try:
            import decide  # noqa: PLC0415
            for g, what in decide.TOOL_QUESTIONS.items():
                if decide.Q_TOOL.format(what=what) == question:
                    return "tool:" + g
        except Exception:  # noqa: BLE001
            pass
        return "tool:?"
    return str(kind)


def load_labels(path=None) -> Dict[str, List[Tuple[float, int]]]:
    path = path or LABELS
    by: Dict[str, List[Tuple[float, int]]] = {}
    if not os.path.exists(path):
        return by
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                d = json.loads(line)
                if d.get("p") is None or d.get("label") not in (0, 1):
                    continue
                by.setdefault(kind_of(d.get("kind"), d.get("question")), []).append((float(d["p"]), int(d["label"])))
            except (ValueError, KeyError, TypeError):
                continue
    return by


def fit_all(labels, content_free=None) -> Dict[str, Any]:
    content_free = content_free or {}
    out: Dict[str, Any] = {}
    for kind, rows in sorted(labels.items()):
        ps, ys = [r[0] for r in rows], [r[1] for r in rows]
        n = len(ps)
        p_cf = content_free.get(kind)
        res = {"n": n, "positives": sum(ys), "pass": False, "method": None, "params": None, "cv": {}}
        if n >= 10 and 0 < sum(ys) < n:
            for m in METHODS:
                if m in ("contextual", "ctx+platt") and p_cf is None:
                    continue
                res["cv"][m] = cross_validate(m, ps, ys, p_cf)
            best = min(res["cv"], key=lambda m: res["cv"][m]["brier"])
            cv = res["cv"][best]
            res["method"] = best
            res["params"] = _train(best, ps, ys, p_cf)
            res["pass"] = bool(n >= MIN_N and cv["brier"] < cv["base_brier"] and cv["ece"] <= MAX_ECE)
            res["why"] = ("ok" if res["pass"] else
                          "n %d < %d" % (n, MIN_N) if n < MIN_N else
                          "not better than the base rate" if cv["brier"] >= cv["base_brier"] else
                          "ECE %.3f > %.2f" % (cv["ece"], MAX_ECE))
        else:
            res["why"] = "too few labels, or only one class"
        out[kind] = res
    return out


def _load():
    try:
        m = os.path.getmtime(CALIB)
    except OSError:
        return {}
    with _lock:
        if _cache["mtime"] != m:
            try:
                with open(CALIB, encoding="utf-8") as fh:
                    _cache["data"] = json.load(fh).get("kinds", {})
            except (OSError, ValueError):
                _cache["data"] = {}
            _cache["mtime"] = m
        return _cache["data"]


def calibrated(kind, p) -> Optional[float]:
    """The calibrated value for a kind that PASSED, else None. Never raises."""
    try:
        if p is None:
            return None
        k = _load().get(kind)
        if not k or not k.get("pass"):
            return None
        return float(apply(k["method"], k["params"] or {}, float(p)))
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ CLI
def _content_free_now():
    import decide  # noqa: PLC0415
    qs = {"web": decide.Q_WEB, "paper": decide.Q_PAPER, "receipt": decide.Q_RECEIPT,
          "addr": decide.Q_ADDR.format(name="Astra")}
    for g, what in decide.TOOL_QUESTIONS.items():
        qs["tool:" + g] = decide.Q_TOOL.format(what=what)
    out = {}
    for kind, q in qs.items():
        vals = [decide.ask(cf, q, timeout=30.0) for cf in CONTENT_FREE]
        vals = [v for v in vals if v is not None]
        out[kind] = sum(vals) / len(vals) if vals else None
    return out


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "report"
    os.makedirs(LOG_DIR, exist_ok=True)
    prev = {}
    if os.path.exists(CALIB):
        with open(CALIB, encoding="utf-8") as fh:
            prev = json.load(fh)
    if cmd == "contextual":
        prev["content_free"] = _content_free_now()
    elif cmd == "fit":
        prev["kinds"] = fit_all(load_labels(), prev.get("content_free"))
    elif cmd != "report":
        print(__doc__); return 2
    if cmd != "report":
        tmp = CALIB + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(prev, fh, indent=1)
        os.replace(tmp, CALIB)
    for kind, r in sorted((prev.get("kinds") or {}).items()):
        cv = (r.get("cv") or {}).get(r.get("method") or "", {})
        print("%-16s n=%-4d %-5s %-12s brier=%s base=%s ece=%s  %s" % (
            kind, r["n"], "PASS" if r["pass"] else "no", r.get("method"),
            "%.3f" % cv["brier"] if cv else "-", "%.3f" % cv["base_brier"] if cv else "-",
            "%.3f" % cv["ece"] if cv else "-", r.get("why", "")))
    if prev.get("content_free"):
        print("content-free P(yes):", json.dumps(prev["content_free"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
