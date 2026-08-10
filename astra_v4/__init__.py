"""
astra_v4 — the v4 cognitive core.

A focused refactor of the cognitive LAW layer (what is required / allowed each
cycle), built after the 2026-06-10 live run exposed five structural diseases the
v3 guard-stack could not fix:

  1. Contradictory enforcement: repair vs gather-evidence obligations were
     derived independently each cycle, so PATCH was forbidden one cycle and
     mandatory the next (log 20:49 vs 20:51). v4 has ONE Arbiter; the directive
     the Architect READS in her prompt is the same object the executor ENFORCES.
  2. Circular experiments: scripts that hard-code the hypothesized curve and
     then "confirm" it were recorded as experimental evidence. v4 detects and
     tags them as demonstrations worth ~0 confidence — and tells her why.
  3. Research treadmill: ~25 consecutive RESEARCH moves with zero paper growth.
     v4 budgets research; exhaustion forces synthesis from what she has.
  4. PATCH mismatch loops: she could never quote the file she wasn't allowed to
     READ. v4 makes diagnostics (READ/DEBUG/DOCS/INSTALL) universally legal and
     embeds the verbatim failing lines, fresh from disk, in the repair prompt.
  5. Model junk: gemma emits <unused56>-style tokens and literal \n text that
     became syntax errors. v4 sanitizes every command before execution.

Everything else — vessel, omega, oracle, calibration, efficacy, paper, affect,
persona, loom, counterfactual, curator, coping, the artificer write-hardening —
is REUSED from the parent folder unchanged. The root csm/ files are the backup;
nothing in this folder modifies them on disk.

Run:  python astra_v4/app.py   (dashboard, same contract as root app.py)
"""
from __future__ import annotations

import os
import sys

_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)
