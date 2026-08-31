# -*- coding: utf-8 -*-
"""Beyond X3: rate metrics from arc log."""
from __future__ import annotations

import json
import sys
import tempfile
import time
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

import rate_metrics as rm  # noqa: E402


class RateMetrics(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.log = Path(self.td) / "rate_metrics.jsonl"
        self.state = Path(self.td) / "rate_metrics_state.json"
        self._old_log = rm.LOG_PATH
        self._old_state = rm.STATE_PATH
        rm.LOG_PATH = self.log
        rm.STATE_PATH = self.state

    def tearDown(self):
        rm.LOG_PATH = self._old_log
        rm.STATE_PATH = self._old_state

    def test_arc_open_close_yield_and_cycle_cost(self):
        rm.record_arc_open(target_file="a.py", pre_score=1.0)
        time.sleep(0.05)
        rm.record_arc_close(
            target_file="a.py", accepted=True, delta=0.01,
            pre_score=1.0, post_score=1.01, duration_sec=12.0, status="committed",
        )
        rm.record_arc_open(target_file="b.py", pre_score=1.0)
        rm.record_arc_close(
            target_file="b.py", accepted=False, delta=-0.02,
            duration_sec=20.0, status="rolled_back",
        )
        rep = rm.compute(min_window=1)
        self.assertEqual(rep["n_arcs"], 2)
        self.assertEqual(rep["n_positive"], 1)
        self.assertAlmostEqual(rep["yield"], 0.5)
        self.assertIsNotNone(rep["cycle_cost_sec"])
        self.assertGreaterEqual(rep["cycle_cost_sec"], 12.0)

    def test_cap_rate_from_samples(self):
        t0 = time.time() - 7200
        # two samples 2h apart, +0.1 score → 0.05 per hour
        with self.log.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "event": "capability_sample", "ts": t0,
                "capability_score": 0.5,
            }) + "\n")
            fh.write(json.dumps({
                "event": "capability_sample", "ts": t0 + 7200,
                "capability_score": 0.6,
            }) + "\n")
        rep = rm.compute(min_window=999)
        self.assertIsNotNone(rep["cap_rate"])
        self.assertAlmostEqual(rep["cap_rate"], 0.05, places=3)
        self.assertFalse(rep["ready"])  # n_arcs 0 < 999

    def test_cap_accel_never_gates_without_window(self):
        rep = rm.compute(min_window=50)
        self.assertFalse(rep["ready"])
        self.assertIsNone(rep["compounding"])


if __name__ == "__main__":
    unittest.main()
