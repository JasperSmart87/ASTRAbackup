"""
Phase D (D4): a lightweight type-check gate.

Runs mypy (non-strict) over a curated set of core modules that are currently
type-clean, and fails if any new type error appears. This catches a whole class
of bugs ASTRA's own patches could introduce (calling None, wrong arg types,
bad returns) BEFORE they reach the eval.

Design choices that keep it safe as a gate:
  * It SKIPS silently if mypy isn't installed, so it never breaks the gate on a
    machine without mypy (e.g. the default Windows venv).
  * It runs only over a CURATED clean list, not the whole tree — the rest of the
    codebase is untyped and would flood. Modules graduate onto this list as they
    are cleaned (a natural ASTRA self-improvement target).
  * Non-strict + --follow-imports=skip: we check each module's own correctness,
    not its dependencies'.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys

import pytest


def _repo_root():
    """Repo root, regardless of where this test file lives.

    The suite moved from the repo root into Test/ on 2026-08-03, so
    dirname(__file__) is no longer the root. pytest.ini marks it.
    """
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)

# Curated set: every module here passes mypy clean as of audit pass-2 (2026-06-28).
# Add a module once `python -m mypy --ignore-missing-imports --follow-imports=skip
# --no-site-packages <module>` reports 0 errors.
TYPED_MODULES = [
    "command_model.py",
    "self_knowledge.py",
    "affect.py",
    "honesty.py",
    "outcome.py",
    "state.py",
    "log.py",
    "thought_frame.py",
    "mirror.py",
    "omega.py",
    # added 2026-06-28 (U8 expansion) — all verified 0 mypy errors:
    "curator.py",
    "directives.py",
    "goal_stack.py",
    "llm.py",
    "participant.py",
    "sanitizer.py",
    "v4_state.py",
]

_MYPY_MISSING = importlib.util.find_spec("mypy") is None


@pytest.mark.skipif(_MYPY_MISSING, reason="mypy not installed; type gate is optional")
def test_curated_core_modules_typecheck_clean():
    paths = [os.path.join(HERE, m) for m in TYPED_MODULES]
    proc = subprocess.run(
        [sys.executable, "-m", "mypy",
         "--ignore-missing-imports",
         "--follow-imports=skip",
         "--no-site-packages",
         "--no-error-summary",
         *paths],
        cwd=HERE,
        capture_output=True,
        text=True,
    )
    errors = [ln for ln in proc.stdout.splitlines() if ": error:" in ln]
    assert not errors, (
        "mypy type errors in curated core modules:\n" + "\n".join(errors)
    )


def test_typed_module_list_is_present_on_disk():
    # Cheap, always-runs guard: the curated list must not rot (renamed/deleted files).
    missing = [m for m in TYPED_MODULES if not os.path.exists(os.path.join(HERE, m))]
    assert not missing, f"curated typed modules missing from disk: {missing}"
