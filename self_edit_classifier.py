"""self_edit_classifier.py -- advisory: will this self-edit pass review?

Batch 20261015-1708-selfedit-lifecycle (ASTRA_SELF_MODEL_CLASSIFIER, default 0).
A small naive-Bayes model (pure Python, a few hundred lines of counting) trained on
my own self-edit history. It never touches my language-model weights and nothing is
fine-tuned. ADVISORY ONLY: it tells me an estimate and how much data stands behind
it; I decide.

Data it reads (read only):
  tools/edit_ledger.jsonl        every --post outcome (status, accepted) + shadow evaluations
  tools/self_mod_history.json    accepted self-modifications
  lifecycle records              data/self_edit_lifecycle/records/*.json (verdicts)
Label: passed (committed / confirmed) vs not. Features: target file, its folder,
module class, edit kind, author/source, and words of the description.
It says "insufficient" unless there are at least ASTRA_CLASSIFIER_MIN_CLASS (10)
examples of each label AND 5-fold balanced accuracy beats chance by 0.05.
"""
from __future__ import annotations

import json
import math
import os
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.abspath(__file__))
_WORD = re.compile(r"[a-z_]{3,}")
_STOP = frozenset("the and for with that this from into when then than not are was has have".split())


def features(target: str, description: str = "", *, module_class: str = "", edit_kind: str = "",
             source: str = "") -> List[str]:
    t = str(target or "").replace("\\", "/").lower()
    f = [f"t={t}", f"dir={t.rsplit('/', 1)[0] if '/' in t else '.'}"]
    if module_class:
        f.append(f"mc={module_class}")
    if edit_kind:
        f.append(f"ek={edit_kind}")
    if source:
        f.append(f"src={source}")
    words = [w for w in _WORD.findall(str(description or "").lower()) if w not in _STOP]
    f += sorted({f"w={w}" for w in words})[:40]
    return f


UNREADABLE: Dict[str, int] = {}


def load_history(root: str = ROOT, lifecycle_dir: Optional[str] = None) -> List[Tuple[List[str], int, str]]:
    """[(features, label 1=passed, source)]."""
    UNREADABLE.clear()
    rows: List[Tuple[List[str], int, str]] = []
    led = os.path.join(root, "tools", "edit_ledger.jsonl")
    if os.path.isfile(led):
        with open(led, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    UNREADABLE["edit_ledger"] = UNREADABLE.get("edit_ledger", 0) + 1   # reported, not hidden
                    continue
                acc = str(r.get("accepted")).lower() == "true"
                src = str(r.get("source") or r.get("author") or "")
                rows.append((features(r.get("target_file"), r.get("description"),
                                      module_class=str(r.get("module_class") or ""),
                                      edit_kind=str(r.get("edit_kind") or ""), source=src),
                             1 if acc else 0, src or "edit_ledger"))
    hist = os.path.join(root, "tools", "self_mod_history.json")
    if os.path.isfile(hist):
        with open(hist, encoding="utf-8") as fh:
            h = json.load(fh)
        for r in h if isinstance(h, list) else []:
            if isinstance(r, dict) and r.get("target_file"):
                rows.append((features(r["target_file"], r.get("description"), source="history"), 1,
                             "self_mod_history"))
    lcd = lifecycle_dir or os.environ.get("ASTRA_LIFECYCLE_DIR") or os.path.join(root, "data", "self_edit_lifecycle")
    rd = os.path.join(lcd, "records")
    if os.path.isdir(rd):
        for name in sorted(os.listdir(rd)):
            if not name.endswith(".json") or name.endswith(".watchdog.json"):
                continue
            with open(os.path.join(rd, name), encoding="utf-8") as fh:
                rec = json.load(fh)
            verdict = (rec.get("analysis") or {}).get("verdict") or rec.get("stage")
            if verdict in ("confirmed", "booted_ok", "not_confirmed"):
                label = 1
            elif verdict in ("smoke_failed", "post_failed", "rolled_back", "rolled_back_ok", "regressed",
                             "values_concern", "review_refused", "rollback_boot_failed"):
                label = 0
            else:
                continue
            rows.append((features(rec.get("target"), rec.get("why"), source="lifecycle"), label, "lifecycle"))
    return rows


class NaiveBayes:
    def __init__(self, alpha: float = 1.0):
        self.alpha = alpha
        self.n = Counter()
        self.f = {0: Counter(), 1: Counter()}
        self.vocab: set = set()

    def fit(self, rows):
        for feats, y, _src in rows:
            self.n[y] += 1
            for x in set(feats):
                self.f[y][x] += 1
                self.vocab.add(x)
        return self

    def p_pass(self, feats: List[str]) -> float:
        tot = self.n[0] + self.n[1]
        if not tot:
            return 0.5
        lp = {}
        for y in (0, 1):
            lp[y] = math.log((self.n[y] + self.alpha) / (tot + 2 * self.alpha))
            for x in set(feats):
                if x in self.vocab:     # Bernoulli NB over seen features only
                    lp[y] += math.log((self.f[y][x] + self.alpha) / (self.n[y] + 2 * self.alpha))
        m = max(lp.values())
        e = {y: math.exp(v - m) for y, v in lp.items()}
        return e[1] / (e[0] + e[1])


def cross_val(rows, k: int = 5) -> Optional[float]:
    """Balanced accuracy, k-fold (deterministic folds)."""
    if len(rows) < k * 2:
        return None
    tp = tn = fp = fn = 0
    for i in range(k):
        train = [r for j, r in enumerate(rows) if j % k != i]
        test = [r for j, r in enumerate(rows) if j % k == i]
        nb = NaiveBayes().fit(train)
        for feats, y, _ in test:
            yhat = 1 if nb.p_pass(feats) >= 0.5 else 0
            tp += y == 1 and yhat == 1
            tn += y == 0 and yhat == 0
            fp += y == 0 and yhat == 1
            fn += y == 1 and yhat == 0
    if not (tp + fn) or not (tn + fp):
        return None
    return round(0.5 * (tp / (tp + fn) + tn / (tn + fp)), 3)


def report(root: str = ROOT, lifecycle_dir: Optional[str] = None) -> Dict[str, Any]:
    rows = load_history(root, lifecycle_dir)
    by_src = Counter(s for _, _, s in rows)
    pos = sum(y for _, y, _ in rows)
    neg = len(rows) - pos
    minc = int(float(os.environ.get("ASTRA_CLASSIFIER_MIN_CLASS", "") or 10))
    bacc = cross_val(rows)
    sufficient = pos >= minc and neg >= minc and bacc is not None and bacc >= 0.55
    return {"rows": len(rows), "unreadable_rows": dict(UNREADABLE), "passed": pos, "not_passed": neg, "by_source": dict(by_src),
            "balanced_accuracy_5fold": bacc, "sufficient": sufficient, "min_per_class": minc}


def forecast(target: str, description: str, root: str = ROOT, lifecycle_dir: Optional[str] = None) -> Dict[str, Any]:
    rows = load_history(root, lifecycle_dir)
    rep = report(root, lifecycle_dir)
    nb = NaiveBayes().fit(rows)
    t = f"t={str(target or '').replace(chr(92), '/').lower()}"
    same = [y for f, y, _ in rows if t in f]
    return dict(rep, target=target, p_pass=round(nb.p_pass(features(target, description)), 3),
                target_history={"attempts": len(same), "passed": sum(same)})


def forecast_text(target: str, description: str) -> str:
    r = forecast(target, description)
    th = r["target_history"]
    head = (f"FORECAST (advisory; I decide): p(pass)={r['p_pass']} for {target}. "
            f"{target}: {th['passed']} of {th['attempts']} past attempts passed. ")
    if not r["sufficient"]:
        return head + (f"INSUFFICIENT DATA: {r['passed']} passed / {r['not_passed']} not, "
                       f"5-fold balanced accuracy {r['balanced_accuracy_5fold']}; treat the number as a base rate, "
                       f"not a prediction.")
    return head + f"Model: {r['rows']} examples, balanced accuracy {r['balanced_accuracy_5fold']}."


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
