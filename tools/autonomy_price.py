#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
autonomy_price.py — Beyond X4: risk-priced autonomy for an edit.

autonomy(edit) = f(blast_radius, reversibility, verification_strength, calibration)

High autonomy (≥ threshold) → unsupervised SI allowed even off whitelist growth.
Low autonomy → require a contract (X2) or human.

ASTRA cannot SI this file.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

_TOOLS = Path(__file__).resolve().parent
PROJECT = _TOOLS.parent

# Below this → require_contract
DEFAULT_THRESHOLD = float(os.environ.get("ASTRA_AUTONOMY_THRESHOLD", "0.45"))


def reversibility(target_file: str) -> Dict[str, Any]:
    """1.0 = clean source-only revert; low = state/json/schema risk."""
    rel = str(target_file or "").replace("\\", "/")
    score = 1.0
    reasons = []
    low_markers = (
        ".json", ".jsonl", ".db", ".sqlite", "migration", "schema",
        "baseline", "history", "ledger", "whitelist",
    )
    for m in low_markers:
        if m in rel.lower():
            score = min(score, 0.25)
            reasons.append(f"state-ish path contains {m!r}")
    if rel.endswith(".py"):
        score = max(score, 0.55 if reasons else 1.0)
    else:
        score = min(score, 0.4)
        reasons.append("non-py target")
    return {"reversibility": round(score, 4), "reasons": reasons}


def verification_strength(target_file: str) -> Dict[str, Any]:
    """How many contracts + capability checkers mention this path/symbol."""
    rel = str(target_file or "").replace("\\", "/")
    base = Path(rel).stem
    n_contracts = 0
    contracts_dir = _TOOLS / "contracts"
    if contracts_dir.is_dir():
        for p in contracts_dir.glob("*.py"):
            if p.name.startswith("_"):
                continue
            try:
                t = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if rel in t or base in t:
                n_contracts += 1
    n_bench = 0
    try:
        bench = _TOOLS / "capability_bench.py"
        if bench.is_file():
            t = bench.read_text(encoding="utf-8", errors="replace")
            # crude: target mentioned in checkers
            if base in t or rel in t:
                n_bench = 1
    except OSError as _e:
        print(f"[autonomy_price.py] suppressed: {_e}", flush=True)
    # registry of accepted contracts
    n_reg = 0
    reg = _TOOLS / "contracts" / "registry.json"
    if reg.is_file():
        try:
            data = json.loads(reg.read_text(encoding="utf-8"))
            for item in data if isinstance(data, list) else data.get("contracts") or []:
                if not isinstance(item, dict):
                    continue
                if rel in str(item.get("target_file") or "") or base in str(
                    item.get("claim") or ""
                ):
                    n_reg += 1
        except (OSError, json.JSONDecodeError) as _e:
            print(f"[autonomy_price.py] suppressed: {_e}", flush=True)
    # map counts → [0,1]
    raw = n_contracts + n_reg + n_bench
    strength = min(1.0, raw / 4.0)
    return {
        "verification_strength": round(strength, 4),
        "n_contracts": n_contracts + n_reg,
        "n_bench_hits": n_bench,
    }


# --- edit_ledger acceptance-rate window ------------------------------------
# The ledger fallback scores the last _CAL_WINDOW *real* graded rows. It looks
# no further back than _CAL_MAX_SCAN raw lines, so the metric stays recent, and
# a burst of unreal rows cannot flush the window: it only makes the scan reach
# a little further for genuine evidence. (2026-09-01: 66 of the last 80 rows
# were multi_shadow self-test rows against a fixture that is deleted at
# teardown, which pinned this metric at 0.0125 on debris.)
_CAL_WINDOW = 80
_CAL_MAX_SCAN = 800
_CAL_MIN_ROWS = 5

# Substrings that mark a throwaway test fixture rather than a real edit target.
# Test/test_multi_shadow.py writes tools/_ms_selftest_target.py (and a
# pid-suffixed variant) and removes it at teardown.
_FIXTURE_MARKERS = (
    "_ms_selftest",
    "_selftest_target",
    "/pytest-of-",
    "/pytest_",
)


def _ledger_path() -> Path:
    """Live ledger path, honouring the same override edit_ledger.py uses."""
    env = os.environ.get("ASTRA_EDIT_LEDGER_PATH", "").strip()
    if env:
        return Path(env)
    return _TOOLS / "edit_ledger.jsonl"


def is_real_edit_row(row: Any) -> bool:
    """True if a ledger row is usable evidence about a real edit.

    A row only counts when it graded a real, still-present source file. We do
    NOT filter on source/author: multi_shadow and self_checkpoint both produce
    genuine accept/reject evidence, and dropping a producer wholesale would
    discard real rejections. The disqualifiers are all about the target:

      * no accepted verdict          -> nothing to count
      * empty target_file            -> no file, so no verifiable claim
      * fixture-marked target        -> throwaway test scaffolding
      * target absent from disk      -> the claim can no longer be checked
    """
    if not isinstance(row, dict):
        return False
    if row.get("accepted") not in (True, False):
        return False
    rel = str(row.get("target_file") or "").replace("\\", "/").strip()
    if not rel:
        return False
    low = rel.lower()
    if any(m in low for m in _FIXTURE_MARKERS):
        return False
    p = Path(rel)
    if not p.is_absolute():
        p = PROJECT / rel
    try:
        return p.is_file()
    except OSError:
        return False


def calibration() -> Dict[str, Any]:
    """Recent edit ACCEPTANCE RATE in [0,1]. Default neutral 0.5.

    Caveat, deliberately left in place rather than silently redesigned: an
    acceptance rate is not a calibration score. A critic that correctly
    rejects bad edits scores LOW here, and a rubber stamp scores 1.0. The
    scalar_forecast branch below is the real calibration measure (a Brier
    score), but it is currently unreachable -- see the comment there.
    """
    # Prefer scalar_forecast state if present.
    #
    # NOTE (2026-09-01): this branch never fires. scalar_forecast.py writes
    # tools/scalar_forecast_state.json with {"verbs": ..., "global": ...} and
    # exposes the mean only through skill_summary(), whose key is
    # "mean_brier_success" -- there is no top-level "mean_brier" or "brier".
    # Pointing this at the real key would swap the metric that drives 15% of
    # autonomy and would raise the score sharply, so it is a scoring decision
    # for a human, not a silent bug fix. Left as-is on purpose.
    try:
        state = _TOOLS / "scalar_forecast_state.json"
        if state.is_file():
            data = json.loads(state.read_text(encoding="utf-8"))
            # lower brier → higher calibration
            brier = data.get("mean_brier") or data.get("brier")
            if isinstance(brier, (int, float)):
                # Brier 0 → 1.0, Brier 0.5 → ~0
                cal = max(0.0, min(1.0, 1.0 - float(brier) * 2.0))
                return {"calibration": round(cal, 4), "source": "scalar_forecast"}
    except Exception as _e:
        print(f"[autonomy_price.py] suppressed: {_e}", flush=True)
    ledger = _ledger_path()
    if ledger.is_file():
        kept = []
        skipped = 0
        try:
            lines = ledger.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as _e:
            print(f"[autonomy_price.py] suppressed: {_e}", flush=True)
            lines = []
        for line in lines[-_CAL_MAX_SCAN:]:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if is_real_edit_row(row):
                kept.append(row)
            else:
                skipped += 1
        kept = kept[-_CAL_WINDOW:]
        acc = sum(1 for r in kept if r.get("accepted") is True)
        rej = sum(1 for r in kept if r.get("accepted") is False)
        total = acc + rej
        if total >= _CAL_MIN_ROWS:
            return {
                "calibration": round(acc / total, 4),
                "source": "edit_ledger",
                "n": total,
                "accepted": acc,
                "rejected": rej,
                "skipped_unreal": skipped,
            }
        # Too little real evidence to say anything. Neutral 0.5 is a shrug,
        # not a reward -- note it sits ABOVE her observed rate, so this branch
        # must stay hard to reach or ledger noise would pay.
        return {
            "calibration": 0.5,
            "source": "default_neutral",
            "n": total,
            "skipped_unreal": skipped,
            "reason": (
                f"fewer than {_CAL_MIN_ROWS} real graded rows "
                f"in last {_CAL_MAX_SCAN} ledger lines"
            ),
        }
    return {"calibration": 0.5, "source": "default_neutral", "reason": "no ledger"}


def price(
    target_file: str,
    *,
    symbol: str = "",
    threshold: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute autonomy price and whether a contract is required."""
    thr = float(threshold if threshold is not None else DEFAULT_THRESHOLD)
    try:
        from blast_radius import score as blast_score
        b = blast_score(target_file, symbol=symbol)
    except Exception as e:
        b = {"blast_radius": 0.7, "error": str(e)}
    rev = reversibility(target_file)
    ver = verification_strength(target_file)
    cal = calibration()

    blast = float(b.get("blast_radius") or 0.5)
    revers = float(rev.get("reversibility") or 0.5)
    verify = float(ver.get("verification_strength") or 0.0)
    calib = float(cal.get("calibration") or 0.5)

    # Low blast, high reverse/verify/calib → high autonomy
    # Weights: blast hurts; others help
    autonomy = (
        (1.0 - blast) * 0.35
        + revers * 0.25
        + verify * 0.25
        + calib * 0.15
    )
    autonomy = round(max(0.0, min(1.0, autonomy)), 4)
    require_contract = autonomy < thr
    # Immutable / kill always require halt not contract
    require_halt = False
    try:
        from kill_switch import is_tripped
        if is_tripped():
            require_halt = True
    except Exception as _e:
        print(f"[autonomy_price.py] suppressed: {_e}", flush=True)

    return {
        "target_file": str(target_file).replace("\\", "/"),
        "symbol": symbol or "",
        "autonomy": autonomy,
        "threshold": thr,
        "require_contract": bool(require_contract) and not require_halt,
        "require_halt": require_halt,
        "components": {
            "blast_radius": blast,
            "reversibility": revers,
            "verification_strength": verify,
            "calibration": calib,
        },
        "blast": b,
        "reversibility_detail": rev,
        "verification_detail": ver,
        "calibration_detail": cal,
    }


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Price autonomy for an edit target")
    ap.add_argument("target", help="repo-relative file")
    ap.add_argument("--symbol", default="")
    ap.add_argument("--threshold", type=float, default=None)
    args = ap.parse_args()
    print(json.dumps(price(args.target, symbol=args.symbol, threshold=args.threshold), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
