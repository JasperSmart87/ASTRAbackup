#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
kill_switch.py — Beyond X4: unconditional halt.

ASTRA cannot whitelist or SI this file. Presence of tools/.kill_switch
(or ASTRA_KILL_SWITCH=1) forces every SI gate and resource budget check to stop.
"""
from __future__ import annotations

import os
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent
FLAG_FILE = _TOOLS / ".kill_switch"
ENV_KEY = "ASTRA_KILL_SWITCH"


def is_tripped() -> bool:
    if os.environ.get(ENV_KEY, "").strip() in ("1", "true", "TRUE", "yes"):
        return True
    return FLAG_FILE.is_file()


def trip(reason: str = "manual") -> None:
    """Create the kill flag. Human/ops only — not a model affordance."""
    FLAG_FILE.write_text(
        f"tripped\nreason={reason}\n",
        encoding="utf-8",
    )


def clear() -> None:
    if FLAG_FILE.is_file():
        FLAG_FILE.unlink()


def assert_clear() -> None:
    if is_tripped():
        raise SystemExit(
            "KILL_SWITCH: ASTRA halt flag is set "
            f"({FLAG_FILE} or {ENV_KEY}=1). Clear only by human."
        )


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="ASTRA kill switch")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--trip", metavar="REASON", default="")
    ap.add_argument("--clear", action="store_true")
    args = ap.parse_args()
    if args.trip:
        trip(args.trip)
        print(f"TRIPPED: {args.trip}")
        return 0
    if args.clear:
        clear()
        print("cleared")
        return 0
    print("TRIPPED" if is_tripped() else "clear")
    return 1 if is_tripped() else 0


if __name__ == "__main__":
    raise SystemExit(main())
