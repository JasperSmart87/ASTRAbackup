"""Failure -> fix pairs from her own experiment runs (exp_sleep_pairs_pkg, Wren, staged 29 Oct 2026; Jasper
approved step 3 in chat pt908u). Used by tools.sleep_train_8b only when ASTRA_SLEEP_EXP_PAIRS is exactly "1".

A pair is built only from rows exp_habits kept in astra_workspace/paper/experiments/<name>.progress.jsonl:
  failed row (passed false: a crash, a timeout, or a clean run that printed nothing)
  -> the next row of the same experiment that passed, with a different script.
Both scripts are read from <name>.versions/v<n>.py and must hash to the script_sha256 the row recorded, so
every pair is a script she ran and the script she ran next that worked. Rows held by her own pre-record review
(REVISE) are left out: that reason is her judgement, not a run error. Nothing is written by this module.

  prompt      plain facts: the experiment name, the failed script, the error line the run printed
  completion  EXPERIMENT: <name> | <the script that then succeeded>     (her own command shape)
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re
from typing import Any, Dict, List, Optional

CAP_FRACTION = 0.30          # exp pairs are at most 30 % of the frozen corpus
MAX_CHARS = 3200             # prompt + completion; keeps a pair inside one 1024-token training sequence

_EXC = re.compile(r"^\s*([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt))\b.*$")
_TIMEOUT = re.compile(r"ERROR: RUN '[^']*' timed out at \d+(?:\.\d+)?s\. Process killed\.")


def _sha_text(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def error_line(row: Dict[str, Any]) -> str:
    """The error line the run printed (timeout line, else the last exception line, else the hold reason)."""
    out = str(row.get("output") or "")
    m = _TIMEOUT.search(out)
    if m:
        return m.group(0)
    exc = [ln.strip() for ln in out.splitlines() if _EXC.match(ln)]
    if exc:
        return exc[-1][:400]
    reason = str(row.get("reason") or "")
    if reason.startswith("ran cleanly (rc=0) but printed"):
        return reason.split("|", 1)[0].strip()[:300]
    return ""


def _rows(path: str) -> List[Dict[str, Any]]:
    rows = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def _script(exp_dir: str, name: str, row: Dict[str, Any]) -> Optional[str]:
    try:
        p = os.path.join(exp_dir, name + ".versions", "v%d.py" % int(row.get("script_version")))
    except (TypeError, ValueError):
        return None
    if not os.path.isfile(p):
        return None
    with open(p, encoding="utf-8") as fh:      # exp_habits wrote it in text mode; its sha is of that text
        text = fh.read()
    if _sha_text(text) != str(row.get("script_sha256") or ""):
        return None
    return text.strip()


def candidates(root: str, day_from: str = "", day_to: str = "9999") -> Dict[str, Any]:
    """Every failure -> fix pair on file whose failed row falls in [day_from, day_to] (local date of its ts)."""
    exp_dir = os.path.join(root, "astra_workspace", "paper", "experiments")
    pairs, skipped = [], {"review_hold": 0, "no_error_line": 0, "script_missing_or_changed": 0, "same_script": 0,
                          "too_long": 0, "never_fixed": 0}
    for path in sorted(glob.glob(os.path.join(exp_dir, "*.progress.jsonl"))):
        name = os.path.basename(path)[: -len(".progress.jsonl")]
        rows = _rows(path)
        for i, f in enumerate(rows):
            if f.get("passed") or not (day_from <= str(f.get("ts", ""))[:10] <= day_to):
                continue
            if str(f.get("reason") or "").startswith("my own pre-record review said REVISE"):
                skipped["review_hold"] += 1
                continue
            err = error_line(f)
            if not err:
                skipped["no_error_line"] += 1
                continue
            s = next((r for r in rows[i + 1:] if r.get("passed")), None)
            if s is None:
                skipped["never_fixed"] += 1
                continue
            failed, fixed = _script(exp_dir, name, f), _script(exp_dir, name, s)
            if failed is None or fixed is None:
                skipped["script_missing_or_changed"] += 1
                continue
            if f.get("script_sha256") == s.get("script_sha256"):
                skipped["same_script"] += 1
                continue
            prompt = ("EXPERIMENT '%s' ran this script:\n%s\nThe run printed this error:\n%s\n"
                      "Next command:" % (name, failed, err))
            completion = "EXPERIMENT: %s | %s" % (name, fixed)
            if len(prompt) + len(completion) > MAX_CHARS:
                skipped["too_long"] += 1
                continue
            pairs.append({"prompt": prompt, "completion": completion, "name": name,
                          "failed_ts": f.get("ts"), "fixed_ts": s.get("ts"),
                          "failed_version": f.get("script_version"), "fixed_version": s.get("script_version"),
                          "failed_sha256": f.get("script_sha256"), "fixed_sha256": s.get("script_sha256"),
                          "error_line": err, "pair_sha256": _sha_text(prompt + "\x00" + completion)})
    return {"pairs": pairs, "skipped": skipped}


def for_corpus(curated: List[Dict[str, str]], root: str, cap_fraction: float = CAP_FRACTION) -> Dict[str, Any]:
    """Deduped exp pairs to add to the curated pairs, newest first, capped so they are <= cap_fraction of all."""
    c = candidates(root)
    seen_pairs = {_sha_text(p.get("prompt", "") + "\x00" + p.get("completion", "")) for p in curated}
    seen_failed = set()
    uniq, dup = [], 0
    for p in sorted(c["pairs"], key=lambda p: (str(p["failed_ts"]), p["name"]), reverse=True):
        key = (p["name"], p["failed_sha256"], p["fixed_sha256"])
        if p["pair_sha256"] in seen_pairs or key in seen_failed:
            dup += 1
            continue
        seen_failed.add(key)
        seen_pairs.add(p["pair_sha256"])
        uniq.append(p)
    n = len(curated)
    cap = int((cap_fraction * n) // (1.0 - cap_fraction)) if cap_fraction < 1 else len(uniq)
    kept = uniq[:max(0, cap)]
    return {"pairs": [{"prompt": p["prompt"], "completion": p["completion"]} for p in kept],
            "receipt": {"switch": "ASTRA_SLEEP_EXP_PAIRS", "curated_pairs": n, "exp_pairs_found": len(c["pairs"]),
                        "exp_pairs_duplicates": dup, "exp_pairs_cap": cap, "cap_fraction": cap_fraction,
                        "exp_pairs_added": len(kept), "skipped": c["skipped"],
                        "added": [{k: p[k] for k in ("name", "failed_ts", "fixed_ts", "failed_version",
                                                     "fixed_version", "failed_sha256", "fixed_sha256",
                                                     "error_line", "pair_sha256")} for p in kept]}}
