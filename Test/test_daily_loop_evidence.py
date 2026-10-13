import tempfile
import unittest
from pathlib import Path

from tools.verify_daily_loop import assert_isolated, build_report, classify_action, native_preflight


class DailyLoopEvidenceTests(unittest.TestCase):
    def test_runner_rejects_production_state_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaises(ValueError):
                assert_isolated(str(root), str(Path.cwd() / "people.json"))

    def test_prose_without_tool_call_is_not_action_success(self):
        self.assertEqual(classify_action(tool_calls=0, receipt_count=0,
                                         artifact_changed=False), "not_reached")

    def test_receipt_requires_independent_artifact_confirmation(self):
        self.assertEqual(classify_action(tool_calls=1, receipt_count=1,
                                         artifact_changed=False), "unverified")

    def test_report_keeps_unknown_identity_and_unverified_verdict(self):
        report = build_report(run_id="test-1", identity="unknown", stages={
            "inspect": {"status": "observed", "native": True},
            "act": {"status": "unverified", "native": True},
        })
        self.assertFalse(report["identity"]["biometric_accessed"])
        self.assertEqual(report["verdict"], "unverified")
        self.assertFalse(report["native_evidence"])

    def test_native_preflight_does_not_import_or_start_services(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            report = native_preflight(isolated_root=str(root),
                                      model_path=str(root / "missing-model"),
                                      output_path=str(root / "run.json"))
            self.assertEqual(report["native_execution"], "blocked")
            self.assertEqual(report["reason"], "model path unavailable")


if __name__ == "__main__":
    unittest.main()
