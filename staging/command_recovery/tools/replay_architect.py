#!/usr/bin/env python3
"""Offline architect replay. Talks only to the loopback URL passed on the command line.

Run from anywhere:

    python tools/replay_architect.py --help

This process does not start a model, dispatch a command, or import Astra's log.
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from astra_recovery.replay import main

if __name__ == "__main__":
    raise SystemExit(main())
