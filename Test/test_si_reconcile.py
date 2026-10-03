"""
test_si_reconcile.py -- pins E-P3-18: in-flight SELF_IMPROVE snapshots are
revalidated (and quarantined if stale) at every SI touchpoint.

Live evidence 2026-07-09 04:06 (ASTRA's SECOND natural SELF_IMPROVE
election): a long-running instance whose code predated the E-P3-17
snapshot-time gate took a snapshot for 'astra_v4/compass.py' -- a phantom
path neither whitelisted nor on disk. The orphan survived the session:
nothing at boot or at the SI touchpoints re-checked it, so it (a) would
reroute later whitelisted PATCHes through the SI direct-patch path under a
wrong description, and (b) carried a pre_commit that a casual
SELF_IMPROVE: --rollback would hard-reset the whole tree to.

Pinned behaviours:
  1. --rollback with a phantom in-flight snapshot refuses, archives the
     orphan (rename -- this mount forbids deletes), and teaches fresh-start;
  2. a phantom snapshot does NOT reroute a whitelisted PATCH through the SI
     direct-patch path -- the patch goes to the artificer, the quarantine
     note rides along, and the real root file is untouched;
  3. a VALID in-flight snapshot is preserved and --status reports it
     (wake-up awareness across restarts);
  4. --rollback with no snapshot at all refuses cleanly without invoking
     the checkpoint tool.
"""
from __future__ import annotations
def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


import glob
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from dream_exec import ChainExecutorMixin  # noqa: E402



DUMMY_CKPT = (
    "#!/usr/bin/env python3\n"
    "import sys\n"
    "print('[dummy-checkpoint]', ' '.join(sys.argv[1:]))\n"
    "sys.exit(0)\n"
)

# The REAL orphan shape from the 2026-07-09 04:06 live ignition.
PHANTOM_SNAP = {
    "description": "add defensive guard for unrecognized command verbs",
    "target_file": "astra_v4/compass.py",
    "pre_score": 1.0,
    "pre_commit": "63c3c34f1b2a2d418c3c1b2891768756fdd204b6",
    "use_git": True,
    "timestamp": "2026-07-09T04:06:03",
}


def _make_exec(root):
    class _T(ChainExecutorMixin):
        pass
    t = _T.__new__(_T)
    t._root = root
    t.brain = MagicMock()
    t.brain.artificer.patch_document.return_value = "SUCCESS: patched via artificer"
    return t


class SelfImproveInflightReconcile(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "tools"))
        with open(os.path.join(self.td, "tools", "self_checkpoint.py"), "w",
                  encoding="utf-8") as fh:
            fh.write(DUMMY_CKPT)
        self.snap = os.path.join(self.td, "tools", ".self_mod_snapshot.json")

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _write_phantom_snap(self):
        with open(self.snap, "w", encoding="utf-8") as fh:
            json.dump(PHANTOM_SNAP, fh)

    def _stale_files(self):
        return glob.glob(os.path.join(self.td, "tools",
                                      ".self_mod_snapshot.stale-*.json"))

    def test_rollback_on_phantom_snapshot_refuses_and_quarantines(self):
        self._write_phantom_snap()
        t = _make_exec(self.td)
        out = t._execute_architect_command("SELF_IMPROVE: --rollback")
        self.assertTrue(out.startswith("ERROR"), out)
        self.assertIn("nothing to roll back", out)
        self.assertIn("archived", out)
        self.assertIn("astra_v4/compass.py", out)
        # Teaching: the fresh-start syntax is in the refusal.
        self.assertIn("SELF_IMPROVE: <whitelisted_target> | <description>", out)
        # The orphan is archived by rename, never deleted (evidence preserved).
        self.assertFalse(os.path.exists(self.snap))
        stales = self._stale_files()
        self.assertEqual(len(stales), 1, stales)
        with open(stales[0], encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["pre_commit"],
                             PHANTOM_SNAP["pre_commit"])

    def test_phantom_snapshot_does_not_reroute_whitelisted_patch(self):
        self._write_phantom_snap()
        # A real whitelisted file exists in this root -- pre-E-P3-18 code
        # would have patched it directly under the orphan's description.
        root_file = os.path.join(self.td, "continuity.py")
        with open(root_file, "w", encoding="utf-8") as fh:
            fh.write("# live module\nOLD_LINE = 1\n")
        t = _make_exec(self.td)
        out = t._execute_architect_command(
            "PATCH: continuity.py | OLD_LINE = 1 | OLD_LINE = 2")
        # Routed to the artificer (workspace), NOT the SI direct-patch path.
        t.brain.artificer.patch_document.assert_called_once()
        self.assertIn("patched via artificer", out)
        # The quarantine note rides along so the refusal teaches.
        self.assertIn("archived", out)
        # The real root file is untouched.
        with open(root_file, encoding="utf-8") as fh:
            self.assertIn("OLD_LINE = 1", fh.read())
        self.assertFalse(os.path.exists(self.snap))
        self.assertEqual(len(self._stale_files()), 1)

    def test_valid_inflight_snapshot_preserved_and_status_reports_it(self):
        with open(os.path.join(self.td, "continuity.py"), "w",
                  encoding="utf-8") as fh:
            fh.write("# live module\n")
        valid = dict(PHANTOM_SNAP, target_file="continuity.py",
                     description="fix loop",
                     timestamp=__import__("datetime").datetime.now().isoformat(timespec="seconds"))
        with open(self.snap, "w", encoding="utf-8") as fh:
            json.dump(valid, fh)
        t = _make_exec(self.td)
        out = t._execute_architect_command("SELF_IMPROVE: --status")
        self.assertTrue(out.startswith("SUCCESS"), out)
        self.assertIn("IN FLIGHT", out)
        self.assertIn("continuity.py", out)
        self.assertIn("SELF_IMPROVE: --post", out)
        # Snapshot untouched: session survives restarts.
        self.assertTrue(os.path.exists(self.snap))
        self.assertEqual(self._stale_files(), [])

    def test_rollback_with_no_snapshot_refuses_cleanly(self):
        t = _make_exec(self.td)
        out = t._execute_architect_command("SELF_IMPROVE: --rollback")
        self.assertTrue(out.startswith("ERROR"), out)
        self.assertIn("nothing to roll back", out)
        # The dummy tool was never invoked (its echo line is absent).
        self.assertNotIn("[dummy-checkpoint]", out)


class StuckArcAutoRollback(unittest.TestCase):
    """2026-07-26: K consecutive zero-byte SI failures → auto --rollback."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "tools"))
        # Dummy checkpoint that unlinks the snapshot on --rollback
        with open(os.path.join(self.td, "tools", "self_checkpoint.py"), "w",
                  encoding="utf-8") as fh:
            fh.write(
                "#!/usr/bin/env python3\n"
                "import os, sys\n"
                "from pathlib import Path\n"
                "snap = Path(__file__).resolve().parent / '.self_mod_snapshot.json'\n"
                "print('[dummy-checkpoint]', ' '.join(sys.argv[1:]))\n"
                "if '--rollback' in sys.argv and snap.exists():\n"
                "    snap.unlink()\n"
                "sys.exit(0)\n"
            )
        self.snap = os.path.join(self.td, "tools", ".self_mod_snapshot.json")
        with open(os.path.join(self.td, "continuity.py"), "w",
                  encoding="utf-8") as fh:
            fh.write("# live module\nOLD = 1\n")
        os.environ["ASTRA_SI_STUCK_K"] = "3"

    def tearDown(self):
        os.environ.pop("ASTRA_SI_STUCK_K", None)
        os.environ.pop("ASTRA_SI_INFLIGHT_MAX_ATTEMPTS", None)
        shutil.rmtree(self.td, ignore_errors=True)

    def _write_valid_snap(self, **extra):
        import datetime as _dt
        data = {
            "description": "vague stuck wish",
            "target_file": "continuity.py",
            "pre_score": 1.0,
            "pre_commit": "abc123",
            "use_git": False,
            "timestamp": _dt.datetime.now().isoformat(timespec="seconds"),
            "task_id": "T-STUCK",
            "task_old_text": "OLD = 1",
            "task_instruction": "replace OLD",
            "zero_byte_fails": 0,
        }
        data.update(extra)
        with open(self.snap, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        return data

    def test_stuck_arc_auto_rolls_back_after_k_failures(self):
        self._write_valid_snap(zero_byte_fails=0)
        t = _make_exec(self.td)
        # Three zero-byte fails → abandon
        self.assertIsNone(t._si_note_zero_byte_fail("fail-1"))
        self.assertTrue(os.path.exists(self.snap))
        with open(self.snap, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["zero_byte_fails"], 1)

        self.assertIsNone(t._si_note_zero_byte_fail("fail-2"))
        with open(self.snap, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["zero_byte_fails"], 2)

        msg = t._si_note_zero_byte_fail("fail-3-placeholder")
        self.assertIsNotNone(msg)
        self.assertIn("ABANDONED", msg)
        self.assertIn("zero-byte", msg.lower())
        self.assertIn("rollback", msg.lower())
        # Snapshot cleared (unlinked by dummy or archived)
        self.assertFalse(os.path.exists(self.snap), "snapshot must not remain")
        # Reconcile reports free (no inflight)
        snap2, note2 = t._si_reconcile_inflight()
        self.assertIsNone(snap2)

    def test_placeholder_patch_counts_toward_stuck_and_abandons(self):
        self._write_valid_snap(zero_byte_fails=2)
        t = _make_exec(self.td)
        out = t._execute_architect_command(
            "PATCH: continuity.py | <exact old text> | <new bytes>")
        self.assertTrue(
            out.startswith("ABANDONED") or "placeholder" in out.lower()
            or "ERROR" in out,
            out,
        )
        # After K (already 2 + this fail), snap must be gone
        self.assertFalse(os.path.exists(self.snap), out)

    def test_reconcile_auto_abandons_when_counter_already_at_k(self):
        self._write_valid_snap(zero_byte_fails=3,
                               last_zero_byte_reason="prior thrash")
        t = _make_exec(self.td)
        snap, note = t._si_reconcile_inflight()
        self.assertIsNone(snap)
        self.assertIn("ABANDONED", note)
        self.assertFalse(os.path.exists(self.snap))

    def test_ensure_task_old_text_populates_real_bytes(self):
        self._write_valid_snap(task_old_text="", task_id=None)
        # strip empty old so ensure must read region
        with open(self.snap, encoding="utf-8") as fh:
            data = json.load(fh)
        data.pop("task_old_text", None)
        data.pop("task_id", None)
        with open(self.snap, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        t = _make_exec(self.td)
        snap, note = t._si_reconcile_inflight()
        self.assertIsNotNone(snap, note)
        self.assertTrue(snap.get("task_old_text"))
        self.assertFalse(t._si_looks_like_placeholder(snap["task_old_text"]))
        self.assertIn("OLD = 1", open(
            os.path.join(self.td, "continuity.py"), encoding="utf-8").read())
        self.assertIn(snap["task_old_text"],
                      open(os.path.join(self.td, "continuity.py"),
                           encoding="utf-8").read())

    def test_attempts_ceiling_auto_abandons_stuck_arc(self):
        """attempts>=MAX without applied edit → quarantine, mode unlocks."""
        self._write_valid_snap(attempts=3)
        os.environ["ASTRA_SI_INFLIGHT_MAX_ATTEMPTS"] = "3"
        t = _make_exec(self.td)
        result, note = t._si_reconcile_inflight()
        self.assertIsNone(result)
        self.assertIn("auto-abandoned", note)
        self.assertFalse(os.path.exists(self.snap))

    def test_attempts_below_ceiling_stays_valid(self):
        self._write_valid_snap(attempts=1)
        os.environ["ASTRA_SI_INFLIGHT_MAX_ATTEMPTS"] = "3"
        t = _make_exec(self.td)
        self.assertIsNotNone(t._si_reconcile_inflight()[0])
        self.assertTrue(os.path.exists(self.snap))

    def test_bump_increments_and_signals_ceiling(self):
        self._write_valid_snap(attempts=2)
        os.environ["ASTRA_SI_INFLIGHT_MAX_ATTEMPTS"] = "3"
        t = _make_exec(self.td)
        self.assertTrue(t._si_bump_attempts())  # 2 -> 3
        with open(self.snap, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["attempts"], 3)

    def test_bump_exempts_already_applied_edit(self):
        # Edit already on disk: OLD gone, NEW present (finished-but-unclosed)
        with open(os.path.join(self.td, "continuity.py"), "w",
                  encoding="utf-8") as fh:
            fh.write("# live module\nNEW = 2\n")
        self._write_valid_snap(
            attempts=9,
            task_old_text="OLD = 1",
            task_instruction="replace with exactly this line: NEW = 2",
        )
        t = _make_exec(self.td)
        self.assertTrue(t._si_task_edit_applied(t._si_load_raw_snap()))
        self.assertFalse(t._si_bump_attempts())  # never killed
        with open(self.snap, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["attempts"], 9)


if __name__ == "__main__":
    unittest.main()


class InflightExpiry(unittest.TestCase):
    """Run 31: a valid session un-patched past TTL expires honestly --
    archived with teaching, banner clears, no zombie obligation."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "tools"))
        self.snap = os.path.join(self.td, "tools", ".self_mod_snapshot.json")
        with open(os.path.join(self.td, "continuity.py"), "w", encoding="utf-8") as fh:
            fh.write("# live\n")

    def tearDown(self):
        os.environ.pop("ASTRA_SI_INFLIGHT_TTL", None)
        shutil.rmtree(self.td, ignore_errors=True)

    def _write(self, ts):
        with open(self.snap, "w", encoding="utf-8") as fh:
            json.dump({"description": "vague wish", "target_file": "continuity.py",
                       "pre_score": 1.0, "pre_commit": "abc", "timestamp": ts}, fh)

    def test_fresh_session_survives(self):
        import datetime as _dt
        self._write(_dt.datetime.now().isoformat(timespec="seconds"))
        t = _make_exec(self.td)
        snap, note = t._si_reconcile_inflight()
        self.assertIsNotNone(snap)
        self.assertTrue(os.path.exists(self.snap))

    def test_stale_session_expires_with_teaching(self):
        import datetime as _dt
        old = (_dt.datetime.now() - _dt.timedelta(hours=3)).isoformat(timespec="seconds")
        self._write(old)
        t = _make_exec(self.td)
        snap, note = t._si_reconcile_inflight()
        self.assertIsNone(snap)
        self.assertIn("expired un-patched", note)
        self.assertIn("exact PATCH", note)
        self.assertFalse(os.path.exists(self.snap))  # archived by rename
