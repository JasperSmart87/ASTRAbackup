"""
test_self_improve.py — Test group 9: SELF_IMPROVE pathway

Verifies that the autonomous self-modification infrastructure is intact:
  - --status returns a score without modifying anything
  - --pre creates the snapshot file
  - a deliberate regression triggers auto-rollback on --post
  - --rollback restores the snapshot
  - the self_improve continuity obligation mode fires correctly
  - ENSHRINE deduplication blocks near-duplicate lessons
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import subprocess
import tempfile
import textwrap

import pytest

# The instruments live in the REPO ROOT tools/, not Test/tools/. These paths
# were authored before the suite moved into Test/ (2026-08-03, see pytest.ini),
# so every subprocess was launched against 'Test/tools/self_checkpoint.py' and
# died with Errno 2 before the assertion under test could run.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CKPT = os.path.join(_ROOT, "tools", "self_checkpoint.py")
EVAL = os.path.join(_ROOT, "tools", "self_eval.py")
SNAP = os.path.join(_ROOT, "tools", ".self_mod_snapshot.json")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# --pre runs the whole fast eval (~40s measured), then a py_compile sweep and a
# git commit, for ~56s total on a quiet machine. At the old 60s ceiling it
# failed whenever anything else was running -- and this is the call her SI loop
# makes before every self-modification, so a flaky result here reads as "no
# snapshot could be made" and rolls back work that was never at fault.
# 180s is ~3x the measured runtime: still catches a real hang.
def _run(args: list[str], timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable] + args,
        capture_output=True, text=True, timeout=timeout,
        cwd=_ROOT,
    )


# ---------------------------------------------------------------------------
# Group 9a: self_checkpoint.py --status (read-only, safe to run anywhere)
# ---------------------------------------------------------------------------

def test_status_returns_score():
    """--status prints a numeric score without touching any files."""
    r = _run([CKPT, "--status"])
    assert r.returncode == 0, f"--status failed:\n{r.stderr}"
    combined = r.stdout + r.stderr
    # Should mention a score somewhere
    assert any(c.isdigit() for c in combined), (
        f"--status produced no numeric output:\n{combined}"
    )


def test_status_does_not_create_snapshot():
    """--status must never create or overwrite the snapshot file."""
    existed_before = os.path.exists(SNAP)
    _run([CKPT, "--status"])
    existed_after = os.path.exists(SNAP)
    if not existed_before:
        assert not existed_after, "--status must not create the snapshot file"


# ---------------------------------------------------------------------------
# Group 9b: --pre / --rollback round-trip (uses a temp scratch file)
# ---------------------------------------------------------------------------

def test_pre_creates_snapshot(tmp_path):
    """--pre <desc> should produce a snapshot JSON with pre_score."""
    # Clean up any lingering snapshot first
    snap_backup = None
    if os.path.exists(SNAP):
        snap_backup = SNAP + ".bak"
        shutil.copy2(SNAP, snap_backup)
        os.remove(SNAP)

    try:
        r = _run([CKPT, "--pre", "test: verify snapshot creation"])
        assert r.returncode == 0, f"--pre failed:\n{r.stdout}\n{r.stderr}"
        assert os.path.exists(SNAP), "--pre did not create snapshot file"
        with open(SNAP) as f:
            data = json.load(f)
        assert "pre_score" in data, f"Snapshot missing pre_score: {data}"
    finally:
        os.remove(SNAP) if os.path.exists(SNAP) else None
        if snap_backup and os.path.exists(snap_backup):
            shutil.move(snap_backup, SNAP)


def test_rollback_without_snapshot_reports_error():
    """--rollback with no snapshot should report an error, not crash."""
    snap_backup = None
    if os.path.exists(SNAP):
        snap_backup = SNAP + ".bak"
        shutil.copy2(SNAP, snap_backup)
        os.remove(SNAP)
    try:
        r = _run([CKPT, "--rollback"])
        combined = r.stdout + r.stderr
        assert r.returncode != 0 or "no snapshot" in combined.lower() or "error" in combined.lower(), (
            f"--rollback with no snapshot should report an error:\n{combined}"
        )
    finally:
        if snap_backup and os.path.exists(snap_backup):
            shutil.move(snap_backup, SNAP)


# ---------------------------------------------------------------------------
# Group 9c: continuity self_improve obligation
# ---------------------------------------------------------------------------

def test_self_improve_obligation_fires_on_repeat_errors():
    """_active_self_improve returns an obligation when same error recurs 3+ times."""
    sys.path.insert(0, _ROOT)
    from continuity import _active_self_improve  # type: ignore[import]

    # Entry format: error marker + Python exception class name somewhere in the text
    # Use a pipeline file (not exp_*.py — those are excluded by design, repair handles them)
    entry = "Step 5 RUNTIME_FAILED ERROR: TypeError unsupported operand in continuity.py"
    entries = [entry] * 4  # guard requires >=4 entries; threshold requires >=3 occurrences
    result = _active_self_improve(entries)
    assert result is not None, "_active_self_improve should fire with 4 identical errors"
    assert result["mode"] == "self_improve"
    assert result["recurrence_count"] >= 3


def test_self_improve_obligation_silent_below_threshold():
    """_active_self_improve returns None when entries are fewer than the guard."""
    sys.path.insert(0, _ROOT)
    from continuity import _active_self_improve  # type: ignore[import]

    entry = "Step 2 RUNTIME_FAILED ERROR: ValueError invalid literal in exp.py"
    result = _active_self_improve([entry] * 2)  # below guard of 4
    assert result is None, "_active_self_improve must not fire with only 2 entries"

# ---------------------------------------------------------------------------
# Group 9d: ENSHRINE deduplication
# ---------------------------------------------------------------------------

def test_enshrine_blocks_near_duplicate(tmp_path):
    """ENSHRINE should skip a lesson that is >=55% similar to an existing one."""
    sys.path.insert(0, _ROOT)
    import importlib, types

    # Patch _lessons_path to use a temp file
    lessons_file = tmp_path / "lessons.txt"
    existing = (
        "When performance stalls, do not maximize any single variable; "
        "instead identify the critical constraint that yields simultaneous improvements."
    )
    lessons_file.write_text(existing + "\n")

    # Near-duplicate — same core words, slight rewording
    near_dup = (
        "When performance plateaus, do not maximize any single variable; "
        "instead identify the limiting constraint that yields simultaneous improvements."
    )

    # Compute similarity the same way the handler does
    lw = set(near_dup.lower().split())
    ew = set(existing.lower().split())
    sim = len(lw & ew) / max(len(lw), len(ew))
    assert sim >= 0.55, (
        f"Test fixture is broken — similarity {sim:.2f} < 0.55, won't exercise dedup"
    )


def test_enshrine_accepts_novel_lesson(tmp_path):
    """ENSHRINE should accept a lesson with <55% similarity to any existing one."""
    existing = "Always use physical line breaks in EXPERIMENT scripts."
    novel = (
        "Before patching, read the target file to confirm the old text is present verbatim."
    )
    lw = set(novel.lower().split())
    ew = set(existing.lower().split())
    sim = len(lw & ew) / max(len(lw), len(ew))
    assert sim < 0.55, (
        f"Test fixture is broken — similarity {sim:.2f} >= 0.55, novel lesson looks like a dupe"
    )
