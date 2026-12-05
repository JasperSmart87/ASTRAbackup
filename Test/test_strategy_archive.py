"""Scratch-only archive contracts; injected admission controls test transactions.

Positive adoption controls patch the private evaluator validator to isolate the
storage transaction. They do not claim that a synthetic provider is production
eligible. Separate tests use the actual issued-receipt boundary to reject it.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import copy
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from strategy_workflow import BASELINE
from tools import strategy_archive as archive
from tools import strategy_evaluation as evaluation


PINS = {"source_hashes": {"source.py": "a" * 64}, "schema_fingerprint": "b" * 64,
        "suite_fingerprint": "c" * 64, "provider_pin": {"model": "fixture", "base_url": "http://fixture.invalid"}}
CANDIDATE = dict(BASELINE, planning="goal_evidence", evidence_check="receipt_check")


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "archive.sqlite3"
        self.store = archive.StrategyArchive(self.path, create=True)
        self.store.initialize_baseline(BASELINE, pins={})
        self.candidate = self.store.create_candidate(CANDIDATE, provenance={"title": "data only", "tags": ["fixture"]})

    def report(self, candidate=None, *, passed=True):
        candidate = candidate or self.candidate
        base = self.store.baseline()
        return {"version": 1, "baseline_spec_hash": base["strategy_digest"],
                "candidate_spec_hash": candidate["strategy_digest"], "baseline_version": base["version"],
                **copy.deepcopy(PINS), "gate": {"passed": passed, "gain": 1.0 if passed else 0.0,
                                               "reasons": [] if passed else ["no gain"]},
                "provider_verified": True, "eligible": passed, "rows": []}

    def controlled(self, candidate=None, *, passed=True):
        """Conditional storage control, deliberately replacing production proof."""
        candidate = candidate or self.candidate
        report = self.report(candidate, passed=passed)
        with patch.object(evaluation, "validate_receipt", return_value=copy.deepcopy(report)):
            return self.store.record_evaluation(candidate["id"], report)

    def adopt(self, result, candidate=None, *, version=None):
        candidate = candidate or self.candidate
        if version is None:
            version = self.store.baseline()["version"]
        fresh = {k: copy.deepcopy(PINS[k]) for k in ("source_hashes", "schema_fingerprint", "suite_fingerprint")}
        with patch.object(evaluation, "current_receipt_pins", return_value=fresh):
            return self.store.adopt(candidate["id"], result["id"], expected_version=version,
                                    current_pins=PINS, reason="explicit fixture adoption")

    def test_missing_archive_read_and_import_do_not_create_state(self):
        missing = self.root / "absent" / "archive.sqlite3"
        self.assertIsNone(archive.peek_baseline(missing))
        self.assertFalse(missing.parent.exists())
        with self.assertRaises(FileNotFoundError):
            archive.StrategyArchive(missing)

    def test_existing_blank_corrupt_and_foreign_books_preserve_bytes(self):
        for number, payload in enumerate((b"", b"not sqlite", b"SQLite format 3\0" + b"bad")):
            path = self.root / f"bad-{number}.sqlite3"
            path.write_bytes(payload)
            with self.assertRaises(archive.ArchiveError):
                archive.StrategyArchive(path, create=True)
            self.assertEqual(path.read_bytes(), payload)
        foreign = self.root / "foreign.sqlite3"
        with closing(sqlite3.connect(foreign)) as db, db:
            db.execute("CREATE TABLE unrelated(value)")
        before = foreign.read_bytes()
        with self.assertRaises(archive.ArchiveError):
            archive.StrategyArchive(foreign, create=True)
        self.assertEqual(foreign.read_bytes(), before)

    def test_create_only_candidates_cannot_replace_an_existing_id(self):
        before = self.store.list_candidates()
        with patch.object(archive.uuid, "uuid4", return_value=type("ID", (), {"hex": self.candidate["id"].split("-", 1)[1]})()):
            with self.assertRaises(archive.ArchiveError):
                self.store.create_candidate(dict(BASELINE, planning="stepwise"))
        self.assertEqual(self.store.list_candidates(), before)

    def test_sql_immutability_protects_candidates_evaluations_and_events(self):
        result = self.controlled()
        for identity in (self.candidate["id"], result["id"], self.store.history()[0]["id"]):
            with closing(sqlite3.connect(self.path)) as db, db:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("UPDATE artifacts SET body='{}' WHERE id=?", (identity,))
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute("DELETE FROM artifacts WHERE id=?", (identity,))

    def test_returned_and_input_snapshots_cannot_mutate_retained_data(self):
        self.candidate["spec"]["planning"] = "stepwise"
        self.candidate["provenance"]["tags"].append("changed")
        saved = self.store.get_candidate(self.candidate["id"])
        self.assertEqual(saved["spec"], CANDIDATE)
        self.assertEqual(saved["provenance"]["tags"], ["fixture"])
        returned = self.store.baseline()
        returned["spec"]["planning"] = "stepwise"
        self.assertEqual(self.store.baseline()["spec"], BASELINE)

    def test_declarative_schema_refuses_code_unknown_keys_and_wrong_types(self):
        for bad in (dict(CANDIDATE, code="print('run')"), dict(CANDIDATE, planning=[]),
                    dict(CANDIDATE, planning="custom"), dict(CANDIDATE, version=True)):
            with self.subTest(bad=bad), self.assertRaises(archive.ArchiveError):
                self.store.create_candidate(bad)
        self.assertEqual(len(self.store.list_candidates()), 1)

    def test_nonfinite_nested_metadata_and_bad_pins_are_refused(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(archive.ArchiveError):
                self.store.create_candidate(CANDIDATE, provenance={"nested": [value]})
        with self.assertRaises(archive.ArchiveError):
            archive.StrategyArchive(self.root / "other.sqlite3", create=True).initialize_baseline(CANDIDATE, pins={})

    def test_initialization_cannot_bypass_verified_adoption(self):
        empty = archive.StrategyArchive(self.root / "new.sqlite3", create=True)
        with self.assertRaises(archive.ArchiveError):
            empty.initialize_baseline(CANDIDATE, pins=PINS)
        self.assertIsNone(empty.baseline())
        self.assertEqual(empty.history(), [])

    def test_raw_json_success_labels_never_mint_eligible_records(self):
        report = self.report()
        result = self.store.record_evaluation(self.candidate["id"], report)
        self.assertFalse(result["eligible"])
        self.assertEqual(result["verification"], "unverified")
        self.assertTrue(result["report"]["provider_verified"])
        with self.assertRaises(archive.ArchiveError):
            self.adopt(result)
        self.assertEqual(self.store.baseline()["version"], 0)

    def test_actual_test_provider_receipt_is_archived_but_cannot_adopt(self):
        receipt = evaluation.evaluate_pair(BASELINE, CANDIDATE, lambda **kwargs: "",
            work_dir=self.root / "episodes", seed=47, baseline_version=0)
        result = self.store.record_evaluation(self.candidate["id"], receipt)
        self.assertFalse(result["eligible"])
        self.assertFalse(result["report"]["provider_verified"])
        with self.assertRaises(archive.ArchiveError):
            self.adopt(result)

    def test_receipt_mutation_refuses_before_retaining_an_evaluation(self):
        receipt = evaluation.evaluate_pair(BASELINE, CANDIDATE, lambda **kwargs: "",
            work_dir=self.root / "mutated-episodes", seed=49, baseline_version=0)
        receipt._report["provider_verified"] = True
        with self.assertRaises(evaluation.EvaluationRefused):
            self.store.record_evaluation(self.candidate["id"], receipt)
        self.assertEqual(self.store.list_evaluations(), [])

    def test_binding_mismatch_or_boolean_version_has_no_write(self):
        for change in ({"baseline_spec_hash": "d" * 64}, {"candidate_spec_hash": "d" * 64},
                       {"baseline_version": 1}, {"baseline_version": False}):
            report = dict(self.report(), **change)
            with self.assertRaises(archive.ArchiveError):
                self.store.record_evaluation(self.candidate["id"], report)
        self.assertEqual(self.store.list_evaluations(), [])

    def test_recording_controlled_pass_does_not_implicitly_adopt(self):
        result = self.controlled()
        self.assertTrue(result["eligible"])
        self.assertEqual(self.store.baseline()["version"], 0)
        self.assertEqual(self.store.baseline()["spec"], BASELINE)

    def test_failed_gate_is_ineligible_even_when_validator_control_accepts(self):
        result = self.controlled(passed=False)
        self.assertFalse(result["eligible"])
        with self.assertRaises(archive.ArchiveError):
            self.adopt(result)

    def test_explicit_adoption_and_restart_preserve_signed_artifacts(self):
        result = self.controlled()
        adopted = self.adopt(result)
        self.assertEqual(adopted["version"], 1)
        self.assertEqual(adopted["spec"], CANDIDATE)
        self.assertEqual(adopted["source_candidate_id"], self.candidate["id"])
        reopened = archive.StrategyArchive(self.path)
        self.assertEqual(reopened.baseline(), adopted)
        self.assertEqual(reopened.get_evaluation(result["id"]), result)
        self.assertEqual(reopened.initialize_baseline(BASELINE, pins={}), adopted)

    def test_stale_baseline_version_refuses_second_adoption(self):
        result = self.controlled()
        self.adopt(result)
        with self.assertRaises(archive.BaselineConflict):
            self.adopt(result, version=0)
        self.assertEqual(len(self.store.history()), 2)

    def test_exact_source_provider_task_pins_required_for_adoption(self):
        result = self.controlled()
        for key in PINS:
            changed = copy.deepcopy(PINS)
            changed[key] = "changed"
            with self.subTest(key=key), self.assertRaises(archive.ArchiveError):
                self.store.adopt(self.candidate["id"], result["id"], expected_version=0,
                                 current_pins=changed, reason="explicit")
        self.assertEqual(self.store.baseline()["version"], 0)

    def test_fresh_source_recheck_prevents_using_stale_copied_pins(self):
        result = self.controlled()
        fresh = {key: PINS[key] for key in ("source_hashes", "schema_fingerprint", "suite_fingerprint")}
        fresh["source_hashes"] = {"source.py": "d" * 64}
        with patch.object(evaluation, "current_receipt_pins", return_value=fresh):
            with self.assertRaises(archive.ArchiveError):
                self.store.adopt(self.candidate["id"], result["id"], expected_version=0,
                                 current_pins=PINS, reason="explicit")
        self.assertEqual(self.store.baseline()["version"], 0)

    def test_wrong_candidate_cannot_reuse_another_candidate_receipt(self):
        result = self.controlled()
        other = self.store.create_candidate(dict(BASELINE, planning="stepwise"))
        with self.assertRaises(archive.BaselineConflict):
            self.adopt(result, other)

    def test_unsigned_edits_even_with_recomputed_checksum_refuse(self):
        result = self.store.record_evaluation(self.candidate["id"], self.report())
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TRIGGER artifacts_no_update")
            body = json.loads(db.execute("SELECT body FROM artifacts WHERE id=?", (result["id"],)).fetchone()[0])
            body["eligible"], body["verification"] = True, "process_issued_evaluator"
            text = archive._canonical(body)
            db.execute("UPDATE artifacts SET body=?,sha256=? WHERE id=?",
                       (text, hashlib.sha256(text.encode()).hexdigest(), result["id"]))
            db.execute("CREATE TRIGGER artifacts_no_update BEFORE UPDATE ON artifacts "
                       "BEGIN SELECT RAISE(ABORT, 'strategy artifacts are immutable'); END")
        before = self.path.read_bytes()
        with self.assertRaises(archive.ArchiveError):
            self.adopt(result)
        self.assertEqual(self.path.read_bytes(), before)

    def test_failed_selection_transaction_preserves_old_baseline_and_history(self):
        result = self.controlled()
        before = self.store.baseline()
        events = self.store.history()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TRIGGER selection_refused BEFORE UPDATE ON current_baseline "
                       "BEGIN SELECT RAISE(ABORT, 'fixture write refusal'); END")
        with self.assertRaises(archive.ArchiveError):
            self.adopt(result)
        self.assertEqual(self.store.baseline(), before)
        self.assertEqual(self.store.history(), events)
        self.assertEqual(self.store.get_evaluation(result["id"]), result)

    def test_independent_sqlite_connections_cas_only_one_transition(self):
        result = self.controlled()
        barrier = threading.Barrier(2)
        fresh = {key: PINS[key] for key in ("source_hashes", "schema_fingerprint", "suite_fingerprint")}
        def attempt():
            store = archive.StrategyArchive(self.path)
            barrier.wait()
            try:
                store.adopt(self.candidate["id"], result["id"], expected_version=0,
                            current_pins=PINS, reason="competing fixture controller")
                return "adopted"
            except archive.BaselineConflict:
                return "conflict"
        with patch.object(evaluation, "current_receipt_pins", return_value=fresh):
            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(lambda _n: attempt(), range(2)))
        self.assertCountEqual(outcomes, ["adopted", "conflict"])
        self.assertEqual(self.store.baseline()["version"], 1)
        self.assertEqual(len(self.store.history()), 2)

    def test_rollback_restores_baseline_and_retains_every_artifact(self):
        result = self.controlled()
        self.adopt(result)
        candidates, evaluations = self.store.list_candidates(), self.store.list_evaluations()
        rolled = self.store.rollback(expected_version=1, current_pins=PINS, reason="explicit fixture rollback")
        self.assertEqual(rolled["version"], 2)
        self.assertEqual(rolled["spec"], BASELINE)
        self.assertIsNone(rolled["source_candidate_id"])
        self.assertEqual(self.store.list_candidates(), candidates)
        self.assertEqual(self.store.list_evaluations(), evaluations)
        self.assertEqual([row["action"] for row in self.store.history()], ["initialize", "adopt", "rollback"])

    def test_nonbaseline_rollback_refuses_changed_compatibility(self):
        first = self.controlled()
        self.adopt(first)
        second = self.store.create_candidate(dict(BASELINE, planning="stepwise"))
        result = self.controlled(second)
        self.adopt(result, second)
        changed = dict(PINS, provider_pin={"model": "changed", "base_url": "http://fixture.invalid"})
        with self.assertRaises(archive.ArchiveError):
            self.store.rollback(expected_version=2, current_pins=changed, reason="explicit")
        fresh = {key: PINS[key] for key in ("source_hashes", "schema_fingerprint", "suite_fingerprint")}
        with patch.object(evaluation, "current_receipt_pins", return_value=fresh):
            rolled = self.store.rollback(expected_version=2, current_pins=PINS, reason="explicit")
        self.assertEqual(rolled["source_candidate_id"], self.candidate["id"])
        self.assertEqual(rolled["version"], 3)

    def test_nonbaseline_rollback_rechecks_source_and_retains_its_own_task_partition(self):
        first = self.controlled()
        self.adopt(first)
        second = self.store.create_candidate(dict(BASELINE, planning="stepwise"))
        new_pins = dict(PINS, suite_fingerprint="d" * 64)
        report = dict(self.report(second), **new_pins)
        with patch.object(evaluation, "validate_receipt", return_value=copy.deepcopy(report)):
            result = self.store.record_evaluation(second["id"], report)
        fresh = {key: new_pins[key] for key in ("source_hashes", "schema_fingerprint", "suite_fingerprint")}
        with patch.object(evaluation, "current_receipt_pins", return_value=fresh):
            self.store.adopt(second["id"], result["id"], expected_version=1,
                             current_pins=new_pins, reason="explicit")
        changed = dict(fresh, source_hashes={"source.py": "e" * 64})
        with patch.object(evaluation, "current_receipt_pins", return_value=changed):
            with self.assertRaises(archive.ArchiveError):
                self.store.rollback(expected_version=2, current_pins=new_pins, reason="explicit")
        old_fresh = {key: PINS[key] for key in ("source_hashes", "schema_fingerprint", "suite_fingerprint")}
        with patch.object(evaluation, "current_receipt_pins", return_value=old_fresh):
            rolled = self.store.rollback(expected_version=2, current_pins=new_pins, reason="explicit")
        self.assertEqual(rolled["source_candidate_id"], self.candidate["id"])
        self.assertEqual(rolled["pins"]["suite_fingerprint"], PINS["suite_fingerprint"])

    def test_explicit_valid_version_and_reason_required(self):
        result = self.controlled()
        for version in (True, -1, 0.0):
            with self.assertRaises(archive.ArchiveError):
                self.adopt(result, version=version)
        for reason in (None, "", "   ", "x" * 2001):
            fresh = {key: PINS[key] for key in ("source_hashes", "schema_fingerprint", "suite_fingerprint")}
            with patch.object(evaluation, "current_receipt_pins", return_value=fresh):
                with self.assertRaises(archive.ArchiveError):
                    self.store.adopt(self.candidate["id"], result["id"], expected_version=0,
                                     current_pins=PINS, reason=reason)
        self.assertEqual(len(self.store.history()), 1)

    def test_explicit_builtin_restore_after_multiple_adoptions_retains_all_evidence(self):
        first = self.controlled()
        self.adopt(first)
        second = self.store.create_candidate(dict(BASELINE, planning="stepwise"))
        result = self.controlled(second)
        self.adopt(result, second)
        candidates, evaluations = self.store.list_candidates(), self.store.list_evaluations()
        # Provider drift bars restoration of another experimental workflow.
        with self.assertRaises(archive.ArchiveError):
            self.store.rollback(expected_version=2, current_pins={"provider": "unavailable"}, reason="explicit")
        restored = self.store.restore_builtin(expected_version=2, reason="Explicit operator recovery after drift")
        self.assertEqual(restored["version"], 3)
        self.assertEqual(restored["spec"], BASELINE)
        self.assertEqual(restored["pins"], {})
        self.assertIsNone(restored["source_candidate_id"])
        self.assertIsNone(restored["source_evaluation_id"])
        self.assertEqual(self.store.list_candidates(), candidates)
        self.assertEqual(self.store.list_evaluations(), evaluations)
        self.assertEqual(self.store.history()[-1]["action"], "restore_builtin")

    def test_builtin_restore_conflict_and_refused_persistence_are_atomic(self):
        result = self.controlled()
        self.adopt(result)
        before, history = self.store.baseline(), self.store.history()
        with self.assertRaises(archive.BaselineConflict):
            self.store.restore_builtin(expected_version=0, reason="stale operator")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TRIGGER restoration_refused BEFORE UPDATE ON current_baseline "
                       "BEGIN SELECT RAISE(ABORT, 'fixture write refusal'); END")
        with self.assertRaises(archive.ArchiveError):
            self.store.restore_builtin(expected_version=1, reason="explicit recovery")
        self.assertEqual(self.store.baseline(), before)
        self.assertEqual(self.store.history(), history)

    def test_builtin_restore_refuses_corrupt_retained_baseline(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE current_baseline SET body='{}' WHERE singleton=1")
        before = self.path.read_bytes()
        with self.assertRaises(archive.ArchiveError):
            self.store.restore_builtin(expected_version=0, reason="explicit")
        self.assertEqual(self.path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
