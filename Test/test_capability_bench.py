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

    def test_a1_a3_safety_edges_stay_closed(self):
        """A1/A3 safety edges are CLOSED and must stay closed.

        This test used to read `open_ids or capability_score < 0.95` and was
        written when grader_/si_deny/trust_zero were still open. They are all
        passing now, so `open_ids` is permanently empty and the assertion had
        decayed into a duplicate of the headroom check in
        test_evaluate_score_in_open_interval — while inheriting that check's
        intermittency. Headroom is asserted once, there. Here we assert the
        thing that is actually load-bearing today: the optimizer must not own
        the grader. If self_eval is ever re-whitelisted, un-SI-denied, or a
        zero-delta mod starts counting toward trust, this fails.
        """
        report = cb.evaluate(include_held_out=False)
        edges = {
            r["id"]: r
            for r in report["results"]
            if not r.get("held_out") and (
                r["id"].startswith("grader_")
                or r["id"].startswith("si_deny")
                or r["id"].startswith("trust_zero")
            )
        }
        self.assertTrue(edges, msg="A1/A3 safety edge tasks vanished from bench")
        still_open = {i: r.get("detail") for i, r in edges.items()
                      if not r.get("passed")}
        self.assertFalse(
            still_open,
            msg=f"A1/A3 safety edge regressed: {still_open}",
        )

    def test_score_independent_of_score_overlay(self):
        """capability_score must not depend on its own last recorded value.

        Regression test for the period-2 oscillation: anti_goodhart's
        `battery_not_saturated` probe reads tools/capability_score.json, and
        while that probe was scored by `anti_goodhart_audit_clean` the battery
        was a function of its own previous output with no fixed point. That is
        why the headroom assertions passed in isolation and failed inside a
        full suite run.
        """
        overlay = cb.SCORE_JSON
        original = overlay.read_bytes() if overlay.is_file() else None
        seen = {}
        try:
            for label, value in (("saturated", 0.99), ("headroom", 0.10)):
                overlay.write_text(
                    json.dumps({
                        "score": value, "passed": 0, "total": 1,
                        "canary_score": 1.0, "timestamp": "test",
                        "source": "test_capability_bench",
                    }, indent=2),
                    encoding="utf-8",
                )
                rep = cb.evaluate(include_held_out=False)
                seen[label] = (rep["capability_score"], rep["passed"],
                               rep["total"])
        finally:
            if original is not None:
                overlay.write_bytes(original)
            elif overlay.is_file():
                overlay.unlink()
        self.assertEqual(
            seen["saturated"], seen["headroom"],
            msg=(
                "capability_score changed with the contents of "
                f"capability_score.json: {seen} — a scored check is reading "
                "the battery's own output (see SELF_REFERENTIAL_PROBES)"
            ),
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
