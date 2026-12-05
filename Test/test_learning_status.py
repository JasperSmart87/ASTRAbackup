"""Isolated saved-evidence tests. Every state fixture is a temporary scratch book."""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import types
import unittest
from unittest import mock

import learning_status as status


class LearningStatusTests(unittest.TestCase):
    def setUp(self):
        scratch = os.environ.get("ASTRA_LEARNING_TEST_SCRATCH")
        if scratch:
            Path(scratch).mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.outer = Path(self.temp.name)
        self.root = self.outer / "repo"
        self.root.mkdir()
        (self.root / "adapters").mkdir()
        self.now = time.time() + 10
        self.name = "adaptive_stage3_20260928_035858_b0b6c1"
        self.path = self.root / "adapters" / self.name
        self.path.mkdir()

    def take(self, **kw):
        return status.snapshot(root=self.root, environ={}, now=self.now, **kw)

    def ledger(self, rows):
        path = self.root / "adapter_ledger.json"
        path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
        return path

    def row(self, **kw):
        return {"adapter": str(self.path), "category": "adaptive_stage3", "ts": self.now - 100, **kw}

    def report(self, data=None, filename="three_axis_evaluation_v2.json", path=None, age=20):
        if data is None:
            data = {
                "status": "complete", "finished_at": self.now - age,
                "verdict": {"automatic_passed": False,
                            "reasons": ["fresh logic transfer did not clear 75% and attainable gain",
                                        "persona grounding has hard failures"]},
                "scores": {"base": {"logic": {"n": 16, "accuracy": 0.0}},
                           "candidate": {"logic": {"n": 16, "accuracy": 0.25},
                             "persona": {"models": {"candidate": {"passed": 5, "n": 7,
                               "hard_failures": ["SECRET_CASE_ID"],
                               "cases": [{"id": "SECRET_CASE_ID", "answer": "PRIVATE_MODEL_PROSE"}]}}}}},
            }
        target = (path or self.path) / filename
        target.write_text(json.dumps(data), encoding="utf-8")
        os.utime(target, (self.now - age, self.now - age))
        return target

    def native_ledger(self):
        """Compile the existing native read methods, excluding every mutation."""
        path = Path(status.__file__).parent / "adapter_ledger_io.py"
        source = ast.parse(path.read_text(encoding="utf-8"))
        original = next(n for n in source.body if isinstance(n, ast.ClassDef) and n.name == "AdapterLedger")
        methods = [n for n in original.body if isinstance(n, ast.FunctionDef)
                   and n.name in ("_iter", "list_trusted", "latest_pending")]
        for node in methods:
            node.returns = None
            for arg in node.args.args:
                arg.annotation = None
        cls = ast.ClassDef(name="NativeReads", bases=[], keywords=[], body=methods, decorator_list=[])
        module = ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[]))
        space = {"json": json, "os": os}
        exec(compile(module, str(path), "exec"), space)
        native = space["NativeReads"]()
        native.path = str(self.root / "adapter_ledger.json")
        return native

    def test_missing_evidence_is_unknown(self):
        found = self.take()
        self.assertEqual(found["ledger"]["status"], "missing")
        self.assertIsNone(found["ledger"]["rows"])
        self.assertIsNone(found["ledger"]["effective_trusted"])
        self.assertEqual(found["runtime"], {"adapter_loaded": "unknown", "training_active": "unknown"})

    def test_empty_complete_ledger_is_known_empty(self):
        self.ledger([])
        found = self.take()["ledger"]
        self.assertEqual(found["rows"], 0)
        self.assertTrue(found["history_complete"])
        self.assertEqual(found["effective_trusted"], [])

    def test_saved_failure_is_not_live_state(self):
        self.ledger([self.row(kept=False, pending=False)])
        self.report()
        found = self.take()
        latest = found["latest_complete_report"]
        self.assertEqual(latest["result"], "failed")
        self.assertEqual(latest["qualification"], "saved_historical")
        self.assertEqual(latest["failed_components"], ["logic_transfer", "persona_grounding"])
        self.assertEqual(latest["metrics"]["candidate"]["logic"]["accuracy"], 0.25)
        self.assertEqual(found["candidates"][0]["ledger_state"], "rejected")
        self.assertEqual(found["runtime"]["adapter_loaded"], "unknown")

    def test_private_prose_and_heldout_ids_never_cross_boundary(self):
        self.report()
        raw = json.loads((self.path / "three_axis_evaluation_v2.json").read_text())
        raw.update(identity="PRIVATE_IDENTITY", corpus="PRIVATE_CORPUS", adapter_loaded=True)
        raw["verdict"]["reasons"].append("PRIVATE_REASON")
        self.report(raw)
        public = json.dumps(self.take())
        for secret in ("PRIVATE_MODEL_PROSE", "SECRET_CASE_ID", "PRIVATE_IDENTITY", "PRIVATE_CORPUS", "PRIVATE_REASON", str(self.root)):
            self.assertNotIn(secret, public)
        self.assertIn("unclassified_failure", public)

    def test_partial_report_does_not_claim_gate_pass(self):
        self.report({"status": "scoring", "verdict": {"automatic_passed": True}, "scores": {}})
        latest = self.take()["latest_report"]
        self.assertEqual(latest["status"], "partial")
        self.assertEqual(latest["result"], "unknown")

    def test_no_verdict_is_partial_not_failed(self):
        self.report({"status": "scoring", "scores": {}})
        self.assertEqual(self.take()["latest_report"]["result"], "unknown")

    def test_error_status_cannot_be_completed_by_saved_boolean(self):
        self.report({"status": "error", "verdict": {"automatic_passed": True}})
        result = self.take()
        self.assertEqual(result["latest_report"]["status"], "partial")
        self.assertEqual(result["latest_report"]["result"], "unknown")
        self.assertIsNone(result["latest_complete_report"])

    def test_legacy_report_shape(self):
        self.report({"verdict": {"passed": False, "reasons": ["behavior persona_drift regressed from stage2"]},
                     "parent": {"behavior": {"persona_drift": 0.3}},
                     "candidate": {"behavior": {"persona_drift": 0.4}}}, "stage3_evaluation.json")
        latest = self.take()["latest_complete_report"]
        self.assertEqual(latest["status"], "complete")
        self.assertEqual(latest["failed_components"], ["persona_similarity"])
        self.assertEqual(latest["metrics"]["parent"]["behavior"]["persona_drift"], 0.3)

    def test_latest_report_orders_saved_timestamps(self):
        self.report(age=100)
        self.report({"status": "scoring"}, "three_axis_evaluation.json", age=10)
        self.assertEqual(self.take()["latest_report"]["kind"], "three_axis")

    def test_corrupt_report_has_explicit_unknown(self):
        path = self.report()
        path.write_bytes(b"{broken")
        latest = self.take()["latest_report"]
        self.assertEqual(latest["status"], "corrupt")
        self.assertEqual(latest["result"], "unknown")
        self.assertIsNone(self.take()["latest_complete_report"])

    def test_invalid_top_level_report_has_explicit_unknown(self):
        path = self.report()
        path.write_text("[]")
        self.assertEqual(self.take()["latest_report"]["status"], "corrupt")

    def test_nonfinite_json_is_corrupt(self):
        path = self.report()
        path.write_text('{"verdict":{"automatic_passed":true},"bad":NaN}')
        self.assertEqual(self.take()["latest_report"]["status"], "corrupt")

    def test_metrics_reject_bools_strings_and_out_of_range(self):
        data = {"status": "complete", "verdict": {"automatic_passed": True}, "scores": {
            "candidate": {"logic": {"accuracy": True, "n": "16"},
                          "native_tools": {"pass_rate": 1.2, "cases": -1}}}}
        self.report(data)
        metrics = self.take()["latest_complete_report"]["metrics"]["candidate"]
        self.assertIsNone(metrics["logic"]["accuracy"])
        self.assertIsNone(metrics["logic"]["n"])
        self.assertIsNone(metrics["native_tools"]["pass_rate"])

    def test_huge_integer_aggregate_is_unknown(self):
        self.report({"verdict": {"automatic_passed": True}, "scores": {
            "candidate": {"logic": {"accuracy": 10**400, "n": 10**400}}}})
        metrics = self.take()["latest_complete_report"]["metrics"]["candidate"]["logic"]
        self.assertIsNone(metrics["accuracy"])
        self.assertIsNone(metrics["n"])

    def test_huge_integer_ledger_timestamp_is_unknown_policy(self):
        self.ledger([self.row(kept=True, signed_off=True, ts=10**400)])
        result = self.take()["ledger"]
        self.assertEqual(result["status"], "corrupt")
        self.assertIsNone(result["effective_trusted"])

    def test_huge_integer_clock_uses_finite_current_time(self):
        result = status.snapshot(root=self.root, environ={}, now=10**400)
        self.assertLess(result["observed_at"], 10**20)
        self.assertEqual(result["ledger"]["status"], "missing")

    def test_unreadable_report_stays_unknown(self):
        path = self.report()
        original = Path.open
        def opened(instance, *args, **kw):
            if instance == path:
                raise PermissionError("PRIVATE_ERROR")
            return original(instance, *args, **kw)
        with mock.patch.object(Path, "open", opened):
            latest = self.take()["latest_report"]
        self.assertEqual(latest["status"], "unavailable")
        self.assertEqual(latest["result"], "unknown")

    def test_malformed_ledger_does_not_infer_trust(self):
        path = self.ledger([self.row(kept=True, signed_off=True)])
        path.write_text(path.read_text() + "\n[not-json")
        found = self.take()
        self.assertEqual(found["ledger"]["status"], "corrupt")
        self.assertIsNone(found["ledger"]["effective_trusted"])
        self.assertEqual(found["candidates"][0]["ledger_state"], "unknown")

    def test_missing_adapter_excluded_without_corrupting_native_history(self):
        removed = self.root / "adapters/reasoning_20260101_000000_abcdef"
        self.ledger([self.row(adapter=str(removed), kept=True, signed_off=True)])
        found = self.take()["ledger"]
        self.assertTrue(found["history_complete"])
        self.assertEqual(found["effective_trusted"], [])

    def test_native_revoke_then_retrust_fold(self):
        self.ledger([self.row(kept=True, signed_off=True), self.row(revoked=True, ts=self.now-80)])
        native = self.native_ledger()
        self.assertEqual(self.take()["ledger"]["effective_trusted"], [Path(p).name for p,_ in native.list_trusted()])
        self.ledger([self.row(revoked=True), self.row(kept=True, signed_off=True, ts=self.now-80)])
        self.assertEqual(self.take()["ledger"]["effective_trusted"], [Path(p).name for p,_ in native.list_trusted()])

    def test_rejection_does_not_revoke_native_trust(self):
        self.ledger([self.row(kept=True, signed_off=True), self.row(kept=False, pending=False, ts=self.now-80)])
        native = self.native_ledger()
        self.assertEqual(self.take()["ledger"]["effective_trusted"], [Path(p).name for p,_ in native.list_trusted()])
        self.assertEqual(self.take()["candidates"][0]["ledger_state"], "trusted")

    def test_pending_after_revocation_does_not_reopen_native_pending(self):
        self.ledger([self.row(pending=True, kept=False), self.row(revoked=True), self.row(pending=True, kept=False)])
        self.assertIsNone(self.native_ledger().latest_pending())
        self.assertEqual(self.take()["ledger"]["effective_pending"], [])

    def test_pending_promotion_is_not_pending(self):
        self.ledger([self.row(pending=True, kept=False), self.row(kept=True, signed_off=True), self.row(pending=True)])
        self.assertIsNone(self.native_ledger().latest_pending())
        self.assertEqual(self.take()["ledger"]["effective_pending"], [])

    def test_pending_unresolved_is_native_pending(self):
        self.ledger([self.row(pending=True, kept=False, signed_off=False)])
        self.assertEqual(self.take()["ledger"]["effective_pending"], [Path(self.native_ledger().latest_pending()).name])

    def test_trust_order_uses_decision_time_not_rejected_time(self):
        other = self.root / "adapters/reasoning_20260101_000000_abcdef"
        other.mkdir()
        self.ledger([self.row(kept=True, signed_off=True, ts=self.now-200),
                     self.row(adapter=str(other), kept=True, signed_off=True, ts=self.now-100),
                     self.row(kept=False, ts=self.now-10)])
        expected = [Path(p).name for p,_ in self.native_ledger().list_trusted()]
        self.assertEqual(self.take()["ledger"]["effective_trusted"], expected)

    def test_alias_path_strings_are_policy_unknown(self):
        self.ledger([self.row(kept=True, signed_off=True),
                     self.row(adapter="adapters/"+self.name, revoked=True)])
        self.assertIsNone(self.take()["ledger"]["effective_trusted"])

    def test_invalid_boolean_policy_is_unknown(self):
        self.ledger([self.row(kept=1, signed_off="yes")])
        self.assertEqual(self.take()["ledger"]["status"], "corrupt")

    def test_unknown_category_does_not_echo_arbitrary_json(self):
        self.ledger([self.row(kept=False, category={"SECRET": True})])
        self.assertEqual(self.take()["candidates"][0]["category"], "unknown")

    def test_native_nested_host_is_bounded_and_opaque(self):
        host = self.root / "adapters/private-model-host"
        host.mkdir()
        nested = host / self.name
        nested.mkdir()
        self.ledger([self.row(adapter=str(nested), kept=True, signed_off=True)])
        self.report(path=nested)
        found = self.take()
        public = json.dumps(found)
        self.assertNotIn("private-model-host", public)
        self.assertEqual(len(found["ledger"]["effective_trusted"]), 1)
        self.assertNotEqual(found["ledger"]["effective_trusted"][0], self.name)

    def test_deeper_host_path_is_not_admitted(self):
        path = self.root / "adapters/host/deeper" / self.name
        path.mkdir(parents=True)
        self.ledger([self.row(adapter=str(path), kept=True, signed_off=True)])
        self.report(path=path)
        self.assertEqual(self.take()["ledger"]["status"], "corrupt")
        self.assertIsNone(self.take()["latest_report"])

    def test_arbitrary_directory_labels_are_not_public_candidates(self):
        secret = self.root / "adapters/PRIVATE_HUMAN_TEXT"
        secret.mkdir()
        self.report(path=secret)
        self.assertNotIn("PRIVATE_HUMAN_TEXT", json.dumps(self.take()))

    def test_unknown_report_filename_is_not_read(self):
        self.report({"SECRET": "PROSE"}, "user-private-notes.json")
        with mock.patch.object(Path, "open", side_effect=AssertionError("unexpected open")):
            self.assertIsNone(self.take()["latest_report"])

    def test_outside_ledger_path_is_unknown_not_trusted(self):
        outside = self.outer / self.name
        outside.mkdir()
        self.ledger([self.row(adapter=str(outside), kept=True, signed_off=True)])
        self.assertEqual(self.take()["ledger"]["status"], "corrupt")

    def make_link(self, source, target, directory=False):
        try:
            source.symlink_to(target, target_is_directory=directory)
        except OSError:
            # Windows disallows unprivileged file symlinks on some hosts.
            # Exercise the actual reader against the OS resolver's escaped
            # result without pretending a native link was created.
            if directory:
                source.mkdir()
            else:
                source.touch()
            original = Path.resolve
            def resolved(instance, *args, **kw):
                if instance == source:
                    return target
                if instance.is_relative_to(source):
                    return target / instance.relative_to(source)
                return original(instance, *args, **kw)
            patch = mock.patch.object(Path, "resolve", resolved)
            patch.start()
            self.addCleanup(patch.stop)

    def test_escaped_candidate_symlink_is_never_read(self):
        other = self.outer / "outside"
        other.mkdir()
        self.report(path=other)
        self.path.rmdir()
        self.make_link(self.path, other, True)
        with mock.patch.object(Path, "open", side_effect=AssertionError("escaped read")):
            self.assertIsNone(self.take()["latest_report"])

    def test_escaped_report_symlink_is_blocked(self):
        other = self.outer / "private-report.json"
        other.write_text('{"PRIVATE":"SECRET"}')
        self.make_link(self.path / "stage3_evaluation.json", other)
        with mock.patch.object(Path, "open", side_effect=AssertionError("escaped read")):
            latest = self.take()["latest_report"]
        self.assertEqual(latest["status"], "blocked")

    def test_escaped_ledger_symlink_is_blocked(self):
        other = self.outer / "private-ledger.json"
        other.write_text("PRIVATE")
        self.make_link(self.root / "adapter_ledger.json", other)
        with mock.patch.object(Path, "open", side_effect=AssertionError("escaped read")):
            self.assertEqual(self.take()["ledger"]["status"], "blocked")

    def test_escaped_adapters_symlink_is_blocked(self):
        self.path.rmdir()
        (self.root / "adapters").rmdir()
        outside = self.outer / "outside"
        outside.mkdir()
        self.make_link(self.root / "adapters", outside, True)
        self.assertEqual(self.take()["candidates_status"], "blocked")

    def test_source_pin_comparison_only_reads_allowed_code(self):
        code = self.root / "config.py"
        code.write_text("# harmless fixture\n")
        digest = hashlib.sha256(code.read_bytes()).hexdigest()
        self.report({"status": "complete", "verdict": {"automatic_passed": False},
            "inputs": {"source_hashes": {str(code): digest,
                       str(self.outer / "private.py"): "a"*64}}})
        pins = self.take()["latest_complete_report"]["source_pins"]
        self.assertEqual(pins["checked"], 1)
        self.assertEqual(pins["matched"], 1)
        self.assertEqual(pins["status"], "unknown")
        self.assertEqual(pins["unknown"], 1)

    def test_matching_complete_source_pins(self):
        code = self.root / "config.py"
        code.write_text("# source\n")
        digest = hashlib.sha256(code.read_bytes()).hexdigest()
        self.report({"verdict": {"automatic_passed": True},
                     "inputs": {"source_hashes": {str(code): digest}}})
        self.assertEqual(self.take()["latest_complete_report"]["source_pins"]["status"], "match")

    def test_mismatched_source_pins_remain_historical(self):
        (self.root / "config.py").write_text("# changed source\n")
        self.report({"verdict": {"automatic_passed": True},
                     "inputs": {"source_hashes": {str(self.root / 'config.py'): "a"*64}}})
        latest = self.take()["latest_complete_report"]
        self.assertEqual(latest["source_pins"]["status"], "mismatch")
        self.assertEqual(latest["source_pins"]["mismatched"], ["config.py"])
        self.assertEqual(latest["qualification"], "saved_historical")

    def test_escaped_source_symlink_is_not_hashed(self):
        other = self.outer / "private-source.py"
        other.write_text("PRIVATE")
        self.make_link(self.root / "config.py", other)
        self.report({"verdict": {"automatic_passed": False},
                     "inputs": {"source_hashes": {str(self.root / 'config.py'): "a"*64}}})
        pins = self.take()["latest_complete_report"]["source_pins"]
        self.assertEqual(pins["checked"], 0)
        self.assertEqual(pins["unknown"], 1)

    def test_caller_flags_are_not_defaulted_or_mutated(self):
        env = {"ASTRA_ADAPTER_TRAINING": "1", "ASTRA_ADAPTER_LOAD": "0", "ASTRA_ADAPTER_SLEEP_TRAIN": "PRIVATE"}
        before = env.copy()
        result = status.snapshot(root=self.root, environ=env, now=self.now)
        self.assertEqual(env, before)
        self.assertEqual(result["flags"]["provenance"], "supplied_environment")
        self.assertTrue(result["flags"]["values"]["ASTRA_ADAPTER_TRAINING"])
        self.assertFalse(result["flags"]["values"]["ASTRA_ADAPTER_LOAD"])
        self.assertIsNone(result["flags"]["values"]["ASTRA_ADAPTER_SLEEP_TRAIN"])
        self.assertEqual(result["runtime"]["training_active"], "unknown")

    def test_actual_process_environment_provenance(self):
        with mock.patch.dict(os.environ, {"ASTRA_ADAPTER_LOAD": "1"}):
            result = status.snapshot(root=self.root, now=self.now)
        self.assertEqual(result["flags"]["provenance"], "process_environment")
        self.assertTrue(result["flags"]["values"]["ASTRA_ADAPTER_LOAD"])

    def test_default_root_is_module_directory(self):
        with mock.patch.object(status, "__file__", str(self.root / "learning_status.py")):
            result = status.snapshot(environ={}, now=self.now)
        self.assertEqual(result["ledger"]["status"], "missing")

    def test_report_byte_limit_cannot_publish_a_pass(self):
        self.report()
        with mock.patch.object(status, "MAX_REPORT_BYTES", 10):
            latest = self.take()["latest_report"]
        self.assertEqual(latest["status"], "limited")
        self.assertEqual(latest["result"], "unknown")

    def test_ledger_byte_limit_cannot_infer_trust(self):
        self.ledger([self.row(kept=True, signed_off=True)])
        with mock.patch.object(status, "MAX_LEDGER_BYTES", 10):
            result = self.take()["ledger"]
        self.assertEqual(result["status"], "limited")
        self.assertIsNone(result["effective_trusted"])

    def test_ledger_row_limit_is_explicit(self):
        self.ledger([self.row(kept=True, signed_off=True), self.row(revoked=True)])
        with mock.patch.object(status, "MAX_LEDGER_ROWS", 1):
            self.assertEqual(self.take()["ledger"]["status"], "limited")

    def test_total_report_budget_is_explicit(self):
        self.report()
        with mock.patch.object(status, "MAX_TOTAL_REPORT_BYTES", 10):
            result = self.take()
        self.assertEqual(result["candidates_status"], "limited")
        self.assertEqual(result["latest_report"]["result"], "unknown")

    def test_directory_enumeration_has_hard_entry_bound(self):
        for i in range(5):
            (self.root / "adapters" / ("not-candidate-"+str(i))).write_text("ignored")
        with mock.patch.object(status, "MAX_DIRECTORY_ENTRIES", 2):
            self.assertEqual(self.take()["candidates_status"], "limited")

    def test_only_latest_five_candidates_are_public(self):
        for i in range(7):
            path = self.root / "adapters" / f"reasoning_20260101_00000{i}_abcdef"
            path.mkdir()
            self.report(path=path, age=100-i)
        result = self.take()
        self.assertEqual(len(result["candidates"]), 5)
        self.assertLess(len(json.dumps(result)), 8000)

    def test_reader_never_writes_or_loads_models(self):
        self.ledger([self.row(kept=False)])
        self.report()
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        source = ast.parse(Path(status.__file__).read_text())
        imports = {n.names[0].name.split('.')[0] for n in source.body if isinstance(n, ast.Import)}
        self.assertLessEqual(imports, {"hashlib", "json", "math", "os", "pathlib", "re", "time"})
        self.take()
        after = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_newer_partial_preserves_latest_complete_gate(self):
        self.report(age=100)
        self.report({"status": "scoring"}, "three_axis_evaluation.json", age=10)
        found = self.take()
        self.assertEqual(found["latest_report"]["status"], "partial")
        self.assertEqual(found["latest_complete_report"]["kind"], "three_axis_v2")
        self.assertEqual(found["latest_complete_report"]["result"], "failed")

    def test_newer_corrupt_preserves_latest_complete_gate(self):
        self.report(age=100)
        path = self.report({}, "three_axis_evaluation.json", age=10)
        path.write_bytes(b"{broken")
        found = self.take()
        self.assertEqual(found["latest_report"]["status"], "corrupt")
        self.assertEqual(found["latest_complete_report"]["result"], "failed")


if __name__ == "__main__":
    unittest.main()
