# -*- coding: utf-8 -*-
"""Beyond X1: curriculum seed, solvability, difficulty band proposer."""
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


class CurriculumX1(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.tasks = Path(self.td) / "curriculum_tasks.json"
        self.attempts = Path(self.td) / "curriculum_attempts.jsonl"
        self.state = Path(self.td) / "curriculum_state.json"
        self.lessons = Path(self.td) / "lessons_learned.txt"
        self.lessons.write_text(
            "When encountering an ImportError related to a missing module, fix imports.\n"
            "Replace placeholder text with real arguments before running commands.\n"
            "RECORD must contain concrete evidence.\n",
            encoding="utf-8",
        )
        self._p = [
            mock.patch.object(cu, "TASKS_PATH", self.tasks),
            mock.patch.object(cu, "ATTEMPTS_PATH", self.attempts),
            mock.patch.object(cu, "STATE_PATH", self.state),
            mock.patch.object(cu, "LESSONS", self.lessons),
            mock.patch.object(cu, "PROJECT", Path(self.td)),
        ]
        for p in self._p:
            p.start()

    def tearDown(self):
        for p in self._p:
            p.stop()

    def test_seed_only_solvable(self):
        summary = cu.seed_tasks(force=True)
        self.assertGreater(summary["open"], 0)
        tasks = cu.load_tasks()
        open_t = [t for t in tasks if t.get("status") == "open"]
        self.assertTrue(open_t)
        for t in open_t:
            self.assertTrue(t.get("solvable"), msg=t)
            self.assertTrue(t.get("reference_pass"), msg=t)
            # every open task has a real checker
            self.assertIn(t.get("checker"), cu.CHECKERS)

    def test_reject_unknown_checker_unsolvable(self):
        # direct run_checker on bad task
        ok, _ = cu.run_checker({"checker": "no_such", "payload": {}})
        self.assertFalse(ok)

    def test_propose_ranks(self):
        cu.seed_tasks(force=True)
        items = cu.propose(top_n=3)
        self.assertGreaterEqual(len(items), 1)
        self.assertIn("proposer_score", items[0])

    def test_solve_records_attempts(self):
        cu.seed_tasks(force=True)
        summary = cu.solve_all(limit=5)
        self.assertGreater(summary["ran"], 0)
        rep = cu.report()
        self.assertGreaterEqual(rep["total_attempts"], summary["ran"])

    def test_difficulty_band_constants(self):
        self.assertLess(cu.DIFFICULTY_LO, cu.DIFFICULTY_HI)

    def test_format_prompt_block(self):
        cu.seed_tasks(force=True)
        text = cu.format_prompt_block()
        self.assertIn("CURRICULUM", text)
        self.assertIn("X1", text)

    def test_lint_tautology_checker(self):
        ok, detail = cu.CHECKERS["contract_lint_tautology"](
            {"source": "assert True\n", "target_file": "continuity.py"}
        )
        self.assertTrue(ok, msg=detail)


if __name__ == "__main__":
    unittest.main()
