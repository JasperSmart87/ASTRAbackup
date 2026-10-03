# -*- coding: utf-8 -*-
"""Gradient C3: ratchet bare `except ...: pass` budget (only decreases)."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent

# Ratchet: must never increase. Lower this when you clean more files.
BARE_EXCEPT_PASS_BUDGET_REPO = 150  # ratchet down as more files are cleaned
BARE_EXCEPT_PASS_BUDGET_TRUST_GATE = 0
BARE_EXCEPT_PASS_BUDGET_TOOLS = 0


def _count_bare_except_pass(path: Path) -> int:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return 0
    n = 0
    for i, line in enumerate(lines):
        if not re.match(r"\s*except\b", line):
            continue
        if not line.rstrip().endswith(":"):
            continue
        for j in range(i + 1, min(i + 5, len(lines))):
            s = lines[j].strip()
            if not s:
                continue
            # bare pass only (not pass after logging block)
            if s == "pass" or s.startswith("pass "):
                # If previous non-empty in block was logging, still counts as
                # residual pass in nested except Exception: pass — count those too
                n += 1
            break
    return n


def _iter_py() -> list[Path]:
    out = []
    for p in ROOT.rglob("*.py"):
        if any(x in p.parts for x in (
            ".venv", "venv", "__pycache__", "adapters", "site-packages",
        )):
            continue
        # skip one-off patch scripts
        if p.name.startswith("_phase_") or p.name.startswith("_fix_") or p.name.startswith("_inj_") or p.name.startswith("_finish_"):
            continue
        out.append(p)
    return out


class BareExceptBudget(unittest.TestCase):
    def test_trust_gate_budget(self):
        n = _count_bare_except_pass(ROOT / "trust_gate.py")
        self.assertLessEqual(
            n, BARE_EXCEPT_PASS_BUDGET_TRUST_GATE,
            msg=f"trust_gate.py bare except-pass={n}",
        )

    def test_tools_budget(self):
        total = sum(
            _count_bare_except_pass(p)
            for p in (ROOT / "tools").glob("*.py")
        )
        self.assertLessEqual(
            total, BARE_EXCEPT_PASS_BUDGET_TOOLS,
            msg=f"tools/*.py bare except-pass={total}",
        )

    def test_repo_budget(self):
        total = sum(_count_bare_except_pass(p) for p in _iter_py())
        self.assertLessEqual(
            total, BARE_EXCEPT_PASS_BUDGET_REPO,
            msg=f"repo bare except-pass={total} (budget {BARE_EXCEPT_PASS_BUDGET_REPO})",
        )


if __name__ == "__main__":
    unittest.main()
