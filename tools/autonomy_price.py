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


def calibration() -> Dict[str, Any]:
    """Recent scalar / critic skill proxy in [0,1]. Default neutral 0.5."""
    # Prefer scalar_forecast state if present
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
    ledger = _TOOLS / "edit_ledger.jsonl"
    if ledger.is_file():
        acc = rej = 0
        try:
            for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines()[-80:]:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("accepted") is True:
                    acc += 1
                elif row.get("accepted") is False:
                    rej += 1
            total = acc + rej
            if total >= 5:
                rate = acc / total
                return {"calibration": round(rate, 4), "source": "edit_ledger"}
        except OSError as _e:
            print(f"[autonomy_price.py] suppressed: {_e}", flush=True)
    return {"calibration": 0.5, "source": "default_neutral"}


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
