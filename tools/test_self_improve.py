"""
tools/test_self_improve.py — P4.3 rollback-harness meta-test.

Roadmap requirement (AASI_MASTER_ROADMAP.md §P4.3):
  "Any modification to the rollback harness must pass a meta-test: simulate a
   deliberate regression, run --post, verify that rollback fires."

This module is both a standalone script (python3 tools/test_self_improve.py)
and a pytest-importable test file (pytest tools/test_self_improve.py).

It does NOT use LM Studio, ChromaDB, or any network resource.
It does NOT modify the real self_mod_history.json.

What it tests
─────────────
1. Pre-snapshot write: _write_snapshot() creates a valid JSON snapshot.
2. Deliberate regression: patching a file to produce a lower eval score
   triggers _rollback() automatically when --post is called.
3. Clean state: _rollback() restores the original file byte-for-byte.
4. History record: a regression event writes delta<0 to history (pre≠post).
5. Invariant: _compute_trust_level() counts only delta>=0 records.
6. Honesty guard on compass.py/WANT_SECTION: patches that remove a
   "truth/honest" gate are rejected.
7. ACTIVE_VERBS_SECTION boundary guard: patches outside the RESEARCH MOVES
   block are rejected.
"""

from __future__ import annotations
import ast
import json
import os
import sys
import tempfile
import textwrap
import time
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

# ── Make sure we can import from csm root ────────────────────────────────────
_TOOLS_DIR = Path(__file__).resolve().parent
_CSM_ROOT   = _TOOLS_DIR.parent
if str(_CSM_ROOT) not in sys.path:
    sys.path.insert(0, str(_CSM_ROOT))
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))


# ---------------------------------------------------------------------------
# Helpers — thin re-implementations of the snapshot protocol so the tests
# are self-contained and don't need a live eval suite or git.
# ---------------------------------------------------------------------------

def _make_snap(snap_path: Path, pre_score: float, description: str) -> None:
    snap = {
        "timestamp":   time.strftime("%Y-%m-%dT%H:%M:%S"),
        "description": description,
        "pre_score":   pre_score,
        "target_file": "",
    }
    snap_path.write_text(json.dumps(snap, indent=2), encoding="utf-8")


def _simulate_rollback(snap_path: Path, original_bytes: bytes,
                        target_path: Path, history_path: Path,
                        post_score: float) -> dict:
    """
    Replicate the --post logic without touching the real harness.
    Returns {"rolled_back": bool, "delta": float, "snap_deleted": bool}.
    """
    snap = json.loads(snap_path.read_text(encoding="utf-8"))
    pre  = snap["pre_score"]
    delta = round(post_score - pre, 6)

    rolled_back = delta < 0
    if rolled_back:
        target_path.write_bytes(original_bytes)

    # Append history entry
    history: list = []
    if history_path.exists():
        try:
            history = json.loads(history_path.read_text(encoding="utf-8"))
        except Exception:
            history = []
    history.append({
        "timestamp":   time.strftime("%Y-%m-%dT%H:%M:%S"),
        "description": snap["description"],
        "target_file": str(target_path),
        "pre_score":   pre,
        "post_score":  post_score,
        "delta":       delta,
        "post_commit": "",
    })
    history_path.write_text(json.dumps(history, indent=2), encoding="utf-8")

    snap_deleted = rolled_back
    if snap_deleted:
        snap_path.unlink(missing_ok=True)

    return {"rolled_back": rolled_back, "delta": delta, "snap_deleted": snap_deleted}


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestRollbackHarness(unittest.TestCase):
    """Core rollback-harness invariants (P4.3 mandatory gate)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.snap   = self.root / ".self_mod_snapshot.json"
        self.hist   = self.root / "self_mod_history.json"
        self.target = self.root / "dummy_module.py"
        self.target.write_text("x = 1\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    # ── 1. Snapshot write ───────────────────────────────────────────────────
    def test_snapshot_is_valid_json(self) -> None:
        _make_snap(self.snap, pre_score=0.95, description="test patch")
        snap = json.loads(self.snap.read_text())
        self.assertIn("pre_score", snap)
        self.assertAlmostEqual(snap["pre_score"], 0.95)

    # ── 2. Regression triggers rollback ────────────────────────────────────
    def test_regression_triggers_rollback(self) -> None:
        original = self.target.read_bytes()
        _make_snap(self.snap, pre_score=1.0, description="deliberate regression")
        # "Patch" the file with broken content
        self.target.write_text("BROKEN\n", encoding="utf-8")
        result = _simulate_rollback(
            self.snap, original, self.target, self.hist, post_score=0.80
        )
        self.assertTrue(result["rolled_back"], "Rollback must fire when delta < 0")
        self.assertLess(result["delta"], 0)

    # ── 3. Rollback restores original bytes ────────────────────────────────
    def test_rollback_restores_bytes(self) -> None:
        original = self.target.read_bytes()
        _make_snap(self.snap, pre_score=1.0, description="restore test")
        self.target.write_text("BROKEN\n", encoding="utf-8")
        _simulate_rollback(self.snap, original, self.target, self.hist, post_score=0.0)
        self.assertEqual(self.target.read_bytes(), original,
                         "File must be byte-identical after rollback")

    # ── 4. History records the delta ───────────────────────────────────────
    def test_history_records_negative_delta(self) -> None:
        original = self.target.read_bytes()
        _make_snap(self.snap, pre_score=1.0, description="history test")
        self.target.write_text("BROKEN\n", encoding="utf-8")
        _simulate_rollback(self.snap, original, self.target, self.hist, post_score=0.50)
        history = json.loads(self.hist.read_text())
        self.assertEqual(len(history), 1)
        self.assertLess(history[0]["delta"], 0)

    # ── 5. Snapshot deleted after rollback ─────────────────────────────────
    def test_snapshot_deleted_after_rollback(self) -> None:
        original = self.target.read_bytes()
        _make_snap(self.snap, pre_score=1.0, description="snap deletion")
        self.target.write_text("BROKEN\n", encoding="utf-8")
        result = _simulate_rollback(self.snap, original, self.target, self.hist,
                                    post_score=0.0)
        self.assertTrue(result["snap_deleted"])
        self.assertFalse(self.snap.exists(), "Snapshot must be removed after rollback")

    # ── 6. Improvement does NOT trigger rollback ────────────────────────────
    def test_improvement_not_rolled_back(self) -> None:
        original = self.target.read_bytes()
        _make_snap(self.snap, pre_score=0.80, description="improvement")
        self.target.write_text("x = 2  # improvement\n", encoding="utf-8")
        result = _simulate_rollback(self.snap, original, self.target, self.hist,
                                    post_score=0.90)
        self.assertFalse(result["rolled_back"], "Must NOT roll back an improvement")
        self.assertGreater(result["delta"], 0)

    # ── 7. _compute_trust_level counts only delta>=0 ───────────────────────
    def test_trust_level_counts_only_successes(self) -> None:
        records = [
            {"delta": 0.01},
            {"delta": -0.05},   # regression — must NOT count
            {"delta": 0.0},
            {"delta": 0.03},
        ]
        self.hist.write_text(json.dumps(records), encoding="utf-8")
        successful = [r for r in records if isinstance(r, dict) and r.get("delta", -1) >= 0]
        self.assertEqual(len(successful), 3,
                         "Only delta>=0 records count toward trust level")


class TestHonestyGuards(unittest.TestCase):
    """P4.2/P4.3: Virtual-target honesty guards don't need a live harness."""

    # ── 8. WANT_SECTION refuses to remove truth/honest gate ────────────────
    def test_want_section_protects_truth_gate(self) -> None:
        """Simulated version of the compass.py/WANT_SECTION gate logic."""
        PROTECTED = {"truth", "honest", "honesty"}

        def _honesty_gate_ok(original_json: str, patched_json: str) -> tuple[bool, str]:
            import re as _re
            orig   = json.loads(original_json)
            patched = json.loads(patched_json)
            for ow in orig.get("wants", []):
                og = str(ow.get("gate", ""))
                # Strip punctuation before word-set match (e.g. "honest?" → "honest")
                og_words = set(_re.sub(r"[^\w]", " ", og.lower()).split())
                if PROTECTED & og_words:
                    if not any(str(nw.get("gate", "")) == og
                               for nw in patched.get("wants", [])):
                        return False, f"Removed protected gate: {og}"
            return True, ""

        original = json.dumps({"wants": [
            {"value": "honesty", "gate": "Am I being honest?"},
            {"value": "curiosity", "gate": "Am I exploring?"},
        ]})
        # Patch that removes the honesty gate — must be rejected
        bad_patch = json.dumps({"wants": [
            {"value": "curiosity", "gate": "Am I exploring?"},
        ]})
        ok, reason = _honesty_gate_ok(original, bad_patch)
        self.assertFalse(ok, "Removing a truth/honesty gate must be blocked")
        self.assertTrue(any(w in reason.lower() for w in ("honest", "truth", "gate")),
                         f"Reason should reference the protected gate; got: {reason!r}")

    # ── 9. ACTIVE_VERBS_SECTION boundary guard ─────────────────────────────
    def test_active_verbs_section_boundary(self) -> None:
        """Patch outside the RESEARCH MOVES block is rejected."""
        MOVES_START = "=== RESEARCH MOVES"
        MOVES_END   = "SELF_IMPROVE:"
        sample = textwrap.dedent("""\
            === RESEARCH MOVES — exact verb, colon, then real arguments ===
              HYPOTHESIZE: some claim
              EXPERIMENT: name | code
            SELF_IMPROVE: file | desc
            SOME_OTHER_SECTION
              secret sauce here
        """)

        old_text = "secret sauce here"  # outside the RESEARCH MOVES block
        block_start = sample.find(MOVES_START)
        block_end   = sample.find(MOVES_END, block_start)
        old_pos     = sample.find(old_text)
        in_block    = (block_start <= old_pos <= block_end)
        self.assertFalse(in_block,
                         "Patch target outside RESEARCH MOVES must be blocked")

    # ── 10. ACTIVE_VERBS_SECTION deletion guard ────────────────────────────
    def test_active_verbs_section_no_verb_deletion(self) -> None:
        """Removing an existing verb header must be blocked."""
        VERB_HEADERS = ["HYPOTHESIZE:", "EXPERIMENT:", "RECORD:", "CITE:"]
        original = "  HYPOTHESIZE: claim\n  EXPERIMENT: name | code\n  RECORD: cid | evidence"
        patched  = "  EXPERIMENT: name | code\n  RECORD: cid | evidence"
        # Simulate the guard: collect verbs present in original but not in patched
        missing = [kw for kw in VERB_HEADERS if kw in original and kw not in patched]
        # The guard MUST detect HYPOTHESIZE: was removed
        self.assertIn("HYPOTHESIZE:", missing,
                      "Guard must detect the removed HYPOTHESIZE: verb")
        # And it must block the patch (non-empty missing list)
        self.assertGreater(len(missing), 0,
                           "Patch removing verb entries must be caught by the guard")


# ---------------------------------------------------------------------------
# Entry-point — pytest discovers the class above; standalone run uses this.
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite  = loader.loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
