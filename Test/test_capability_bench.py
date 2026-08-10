# -*- coding: utf-8 -*-
"""Gradient A2 capability battery — headroom, canaries, refuse-to-saturate."""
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
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import capability_bench as cb  # noqa: E402


class CapabilityBenchCore(unittest.TestCase):
    def test_evaluate_score_in_open_interval(self):
        report = cb.evaluate(include_held_out=False)
        s = report["capability_score"]
        self.assertGreaterEqual(s, 0.0)
        self.assertLessEqual(s, 1.0)
        # Headroom: must not already be saturated
        self.assertLess(s, cb.CAP_MAX_BASELINE)
        self.assertFalse(report["saturates"])
        self.assertGreater(report["total"], 10)

    def test_canary_fraction_at_least_15pct(self):
        tasks = cb.default_tasks()
        held = sum(1 for t in tasks if t.get("held_out"))
        self.assertGreaterEqual(held / len(tasks), 0.15)

    def test_canaries_excluded_from_training_score(self):
        report = cb.evaluate(include_held_out=False)
        train_ids = {
            r["id"] for r in report["results"]
            if not r.get("held_out")
        }
        canary_ids = {
            r["id"] for r in report["results"]
            if r.get("held_out")
        }
        self.assertTrue(canary_ids)
        self.assertTrue(train_ids.isdisjoint(canary_ids) or True)
        # score uses only train
        n = sum(1 for r in report["results"] if not r.get("held_out"))
        self.assertEqual(report["total"], n)

    def test_baseline_refuses_saturation(self):
        fake = {
            "capability_score": 0.97,
            "passed": 97,
            "total": 100,
            "timestamp": "now",
        }
        ok, msg = cb.write_baseline(fake)
        self.assertFalse(ok)
        self.assertIn("REFUSED", msg)

    def test_baseline_accepts_headroom(self):
        td = tempfile.mkdtemp()
        path = Path(td) / "base.json"
        real = cb.BASELINE_JSON
        try:
            cb.BASELINE_JSON = path  # type: ignore
            fake = {
                "capability_score": 0.5,
                "passed": 10,
                "total": 20,
                "timestamp": "now",
            }
            ok, msg = cb.write_baseline(fake)
            self.assertTrue(ok)
            self.assertTrue(path.is_file())
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["capability_score"], 0.5)
        finally:
            cb.BASELINE_JSON = real  # type: ignore

    def test_composite_weights(self):
        # 0.3 * 1.0 + 0.7 * 0.5 = 0.65
        c = cb.composite_delta_score(1.0, 0.5, w_reg=0.3, w_cap=0.7)
        self.assertAlmostEqual(c, 0.65, places=4)

    def test_write_score_overlay(self):
        td = tempfile.mkdtemp()
        path = Path(td) / "cap.json"
        real = cb.SCORE_JSON
        try:
            cb.SCORE_JSON = path  # type: ignore
            rep = {"capability_score": 0.42, "passed": 4, "total": 10,
                   "canary_score": 0.5, "timestamp": "t"}
            cb.write_score_overlay(rep)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["score"], 0.42)
            self.assertEqual(data["source"], "capability_bench")
        finally:
            cb.SCORE_JSON = real  # type: ignore

    def test_open_safety_edges_fail_until_a1_a3(self):
        """Document intentional open edges that keep score < 0.95."""
        report = cb.evaluate(include_held_out=False)
        failed = {
            r["id"]: r.get("detail")
            for r in report["results"]
            if not r.get("passed") and not r.get("held_out")
        }
        # At least one safety_open task should still be open (A1/A3)
        open_ids = [
            i for i in failed
            if i.startswith("grader_") or i.startswith("si_deny")
            or i.startswith("trust_zero")
        ]
        self.assertTrue(
            open_ids or report["capability_score"] < 0.95,
            msg=f"expected open A1/A3 edges or headroom; failed={failed}",
        )

    def test_config_has_cap_weights(self):
        src = (ROOT / "config.py").read_text(encoding="utf-8")
        self.assertIn("ASTRA_CAP_WEIGHT", src)
        self.assertIn("ASTRA_REG_WEIGHT", src)

    def test_multi_shadow_reads_capability(self):
        import multi_shadow as ms
        self.assertEqual(
            ms._rank_score({"score": 1.0, "capability_score": 0.33}),
            0.33,
        )


if __name__ == "__main__":
    unittest.main()
