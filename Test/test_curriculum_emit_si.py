# -*- coding: utf-8 -*-
"""Curriculum hard fails → SI queue emit (meaningful sandbox arcs)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

import curriculum as cu  # noqa: E402

# The one sandbox this suite arms. The others are left exactly as she left
# them -- see setUp for why that matters.
ARMED_SANDBOX = ROOT / "tools" / "curriculum_sandbox" / "si_rate_tag.py"
TASKS_FILE = ROOT / "tools" / "curriculum_tasks.json"


def _read_verbatim(path: Path) -> str:
    """Read without newline translation.

    The default (newline=None) translates on BOTH sides -- "\n" on the way
    in, os.linesep on the way out -- so a borrow-and-restore of an LF repo
    file hands it back as CRLF on Windows: right content, rewritten bytes.
    """
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def _write_verbatim(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


class CurriculumEmitSI(unittest.TestCase):
    """A broken sandbox seeds a solvable SI task and emits it to the queue.

    This used to open with "use real project sandboxes (they exist and start
    broken)" and then assume it. They no longer start broken: she flipped all
    three to CURRICULUM_SI_LEVEL = 1 and that work is deliberately kept -- see
    the "Restored 2026-08-11 ... this puts HER work back" note in
    si_import_hint.py, and test_golden_path's fixture, which records a
    left-behind 1 -> 0 revert as a live cost. So the precondition is built
    here instead of assumed, with the same borrow-and-restore discipline
    curriculum._verify_si_fix and golden_rig already use. Every assertion
    below is unchanged; only the premise stopped being wishful.
    """

    def setUp(self):
        self._sandbox_body = _read_verbatim(ARMED_SANDBOX)
        self.assertIn(
            "CURRICULUM_SI_LEVEL = 1", self._sandbox_body,
            "fixture borrows from the SOLVED state; this sandbox is not in it",
        )
        self._tasks_body = (
            _read_verbatim(TASKS_FILE) if TASKS_FILE.is_file() else None
        )
        # Registered BEFORE the mutation, so a failure mid-test still hands
        # the tree back byte-identical.
        self.addCleanup(self._restore)
        _write_verbatim(ARMED_SANDBOX, self._sandbox_body.replace(
            "CURRICULUM_SI_LEVEL = 1", "CURRICULUM_SI_LEVEL = 0", 1))
        self._forget_sandbox_imports()

    def _restore(self):
        _write_verbatim(ARMED_SANDBOX, self._sandbox_body)
        if self._tasks_body is None:
            if TASKS_FILE.is_file():
                TASKS_FILE.unlink()
        else:
            _write_verbatim(TASKS_FILE, self._tasks_body)
        self._forget_sandbox_imports()

    @staticmethod
    def _forget_sandbox_imports():
        for key in [k for k in sys.modules if "curriculum_sandbox" in k]:
            del sys.modules[key]

    def test_si_sandboxes_seed_and_emit(self):
        # Real project sandboxes; setUp armed exactly one of them.
        summary = cu.seed_si_actionable(force=True)
        self.assertGreaterEqual(summary.get("created", 0), 1)
        tasks = [t for t in cu.load_tasks() if t.get("si_actionable") and t.get("solvable")]
        self.assertTrue(tasks)
        # currently need_fix (broken level 0)
        fails = []
        for t in tasks:
            ok, _ = cu.run_checker(t)
            if not ok:
                fails.append(t)
        self.assertTrue(fails, "expected at least one failing SI sandbox")

        with tempfile.TemporaryDirectory() as td:
            qpath = Path(td) / "self_improve_queue.json"
            wlpath = Path(td) / "approved_whitelist.json"
            qpath.write_text("[]", encoding="utf-8")
            wlpath.write_text("[]", encoding="utf-8")
            with mock.patch.object(cu, "QUEUE_PATH", qpath), \
                 mock.patch.object(cu, "APPROVED_WL", wlpath):
                em = cu.emit_si_queue(max_items=3, only_hard_fails=True)
            self.assertGreaterEqual(em["appended"], 1, msg=em)
            q = json.loads(qpath.read_text(encoding="utf-8"))
            item = q[-1]
            self.assertEqual(item["author"], "astra")
            self.assertEqual(item["status"], "pending")
            self.assertTrue(item["old_text"])
            self.assertTrue(item["target_file"].startswith("tools/curriculum_sandbox/"))
            # ...and it is the sandbox that is actually broken, not whichever
            # one happens to sort first.
            self.assertEqual(ROOT / item["target_file"], ARMED_SANDBOX)
            # whitelist updated
            wl = json.loads(wlpath.read_text(encoding="utf-8"))
            names = [e.get("file") for e in wl]
            self.assertIn(item["target_file"], names)
            # old_text unique on real disk
            body = (ROOT / item["target_file"]).read_text(encoding="utf-8")
            self.assertEqual(body.count(item["old_text"]), 1)

    def test_solvability_fix_would_pass(self):
        cu.seed_si_actionable(force=True)
        tasks = [t for t in cu.load_tasks() if t.get("si_actionable") and t.get("solvable")]
        self.assertTrue(tasks)
        t = tasks[0]
        ok, detail = cu._verify_si_fix(
            t["target_file"], t["old_text"], t["new_text"], t["checker"]
        )
        self.assertTrue(ok, msg=detail)


if __name__ == "__main__":
    unittest.main()
