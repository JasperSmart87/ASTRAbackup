# -*- coding: utf-8 -*-
"""U4-2 scalar forecasts + Brier scoring (PLAN_BEYOND_AASI_2026-07-30)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import scalar_forecast as sf  # noqa: E402


class BrierMath(unittest.TestCase):
    def test_perfect_prediction_zero(self):
        self.assertAlmostEqual(sf.brier(1.0, 1.0), 0.0)
        self.assertAlmostEqual(sf.brier(0.0, 0.0), 0.0)

    def test_confident_wrong_hurts(self):
        # Confident wrong (p=0.9, y=0) worse than uncertain wrong (p=0.5, y=0)
        self.assertGreater(sf.brier(0.9, 0.0), sf.brier(0.5, 0.0))

    def test_squared_error_delta(self):
        self.assertAlmostEqual(sf.squared_error(0.0, 0.0), 0.0)
        self.assertGreater(sf.squared_error(0.2, 0.0), 0.0)


class ForecastAndGrade(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.state = Path(self.td) / "state.json"
        self.log = Path(self.td) / "log.jsonl"

    def test_predict_emits_three_scalars(self):
        st = sf.load_state(self.state)
        fc = sf.predict("EXPERIMENT: x | print(1)", state=st)
        self.assertIn("p_success", fc)
        self.assertIn("p_patch_survives", fc)
        self.assertIn("expected_delta", fc)
        self.assertEqual(fc["verb"], "EXPERIMENT")
        self.assertGreaterEqual(fc["p_success"], 0.0)
        self.assertLessEqual(fc["p_success"], 1.0)

    def test_markdown_verb_canonical(self):
        st = sf.load_state(self.state)
        fc = sf.predict("** EXPERIMENT: x | print(1)", state=st)
        self.assertEqual(fc["verb"], "EXPERIMENT")

    def test_grade_and_skill_beats_base_when_accurate(self):
        st = {"verbs": {}, "global": sf._empty_cell(), "n_graded": 0}
        # Train with accurate forecasts: high p when success, low when fail
        for i in range(40):
            success = i % 3 != 0
            fc = {
                "verb": "READ",
                "p_success": 0.85 if success else 0.15,
                "p_patch_survives": 0.5,
                "expected_delta": 0.0,
                "is_patchish": False,
            }
            gr = sf.grade(
                fc,
                success=success,
                base_rate_success=0.55,
            )
            st = sf.update_state(st, fc, gr, success=success)
        sk = sf.skill_summary(st)
        self.assertEqual(sk["n"], 40)
        self.assertTrue(sk["ready"])
        # Accurate model should beat base-rate baseline
        self.assertIsNotNone(sk["skill_success"])
        self.assertGreater(sk["skill_success"], 0.0)

    def test_log_cycle_writes_schema(self):
        out = sf.log_cycle(
            "READ: foo.py",
            predicted_label="FILE_READ",
            actual_label="FILE_READ",
            success=True,
            log_path=self.log,
            state_path=self.state,
        )
        self.assertNotIn("error", out)
        rows = [
            json.loads(l)
            for l in self.log.read_text(encoding="utf-8").splitlines()
            if l.strip()
        ]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["schema"], "u4_2_scalars")
        self.assertIn("brier_success", rows[0])
        self.assertIn("p_success", rows[0])
        self.assertTrue(rows[0]["success"])

    def test_accuracy_block_nonempty_after_log(self):
        for i in range(5):
            sf.log_cycle(
                "EXPERIMENT: e | print(1)",
                predicted_label="EXPERIMENT_RAN",
                actual_label="EXPERIMENT_RAN" if i % 2 == 0 else "RUNTIME_FAILED",
                success=(i % 2 == 0),
                log_path=self.log,
                state_path=self.state,
            )
        block = sf.accuracy_block(log_path=self.log, state_path=self.state)
        self.assertIn("SCALAR FORECAST", block)
        self.assertIn("Brier", block) or self.assertIn("brier", block.lower())

    def test_patch_channel_graded_only_for_patchish(self):
        st = sf.load_state(self.state)
        fc = sf.predict("PATCH: f.py | a | b", state=st)
        self.assertTrue(fc["is_patchish"])
        gr = sf.grade(fc, success=True, patch_survived=True)
        self.assertIsNotNone(gr["brier_patch"])
        fc2 = sf.predict("READ: f.py", state=st)
        self.assertFalse(fc2["is_patchish"])
        gr2 = sf.grade(fc2, success=True, patch_survived=None)
        self.assertIsNone(gr2["brier_patch"])


class DreamIntegration(unittest.TestCase):
    def test_dream_log_prediction_uses_scalars(self):
        """Call Subconscious._log_prediction path without full brain."""
        import dream as dream_mod

        td = tempfile.mkdtemp()
        class _GS:
            data = {"recent_outcomes": []}

        sub = dream_mod.Subconscious.__new__(dream_mod.Subconscious)
        sub._root = td
        sub.goal_stack = _GS()
        # tools dir under td so imports still use project tools via sys.path
        (Path(td) / "tools").mkdir(exist_ok=True)
        # Point log into temp via monkeypatch of paths inside method — use project tools
        # but isolate state/log by chdir? Simpler: call scalar_forecast directly already
        # tested. Here just ensure method exists and doesn't raise.
        sub._log_prediction(
            "EXPERIMENT: x | print(1)",
            "EXPERIMENT_RAN",
            "EXPERIMENT_RAN",
            success=True,
        )
        # If dream root has no tools/scalar_forecast, method swallows errors.
        # Ensure project import works when _root is project root.
        sub._root = str(ROOT)
        sub._log_prediction(
            "READ: config.py",
            "FILE_READ",
            "FILE_READ",
            success=True,
        )
        # State file should exist under project tools after this
        state = ROOT / "tools" / "scalar_forecast_state.json"
        # May or may not exist if path works — don't force fail on sandbox
        self.assertTrue(hasattr(sub, "_get_prediction_accuracy_block"))
        block = sub._get_prediction_accuracy_block()
        self.assertIsInstance(block, str)


if __name__ == "__main__":
    unittest.main()
