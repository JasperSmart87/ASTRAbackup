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


class CurriculumEmitSI(unittest.TestCase):
    def test_si_sandboxes_seed_and_emit(self):
        # Use real project sandboxes (they exist and start broken)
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
