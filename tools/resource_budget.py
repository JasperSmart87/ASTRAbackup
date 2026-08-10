#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
resource_budget.py — Beyond X4: hard ceilings (wall-clock / disk).

ASTRA cannot SI this file. Budgets are env-overridable; defaults are conservative.
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

_TOOLS = Path(__file__).resolve().parent
PROJECT = _TOOLS.parent


def _float_env(key: str, default: float) -> float:
    try:
        return float(os.environ.get(key, str(default)))
    except ValueError:
        return default


def limits() -> Dict[str, float]:
    return {
        # Max seconds for a single self-eval / capability run gate
        "eval_timeout_sec": _float_env("ASTRA_BUDGET_EVAL_SEC", 600.0),
        # Max seconds for one SI arc (pre → post)
        "si_arc_sec": _float_env("ASTRA_BUDGET_SI_ARC_SEC", 1800.0),
        # Max MB growth under tools/ during an arc (soft report)
        "tools_disk_mb": _float_env("ASTRA_BUDGET_TOOLS_MB", 500.0),
    }


class ArcTimer:
    """Simple wall-clock budget for one SI arc."""

    def __init__(self, budget_sec: Optional[float] = None):
        self.budget = float(
            budget_sec if budget_sec is not None else limits()["si_arc_sec"]
        )
        self.t0 = time.monotonic()

    def elapsed(self) -> float:
        return time.monotonic() - self.t0

    def remaining(self) -> float:
        return self.budget - self.elapsed()

    def exceeded(self) -> bool:
        return self.elapsed() > self.budget

    def check(self) -> None:
        if self.exceeded():
            raise TimeoutError(
                f"resource_budget: SI arc exceeded {self.budget:.0f}s "
                f"(elapsed {self.elapsed():.0f}s)"
            )


def tools_disk_mb() -> float:
    total = 0
    try:
        for p in _TOOLS.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError as _e:
                    print(f"[resource_budget.py] suppressed: {_e}", flush=True)
    except OSError:
        return 0.0
    return total / (1024 * 1024)


def report() -> Dict[str, Any]:
    lim = limits()
    disk = tools_disk_mb()
    return {
        "limits": lim,
        "tools_disk_mb": round(disk, 2),
        "disk_ok": disk <= lim["tools_disk_mb"],
    }


def main() -> int:
    import json
    print(json.dumps(report(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
