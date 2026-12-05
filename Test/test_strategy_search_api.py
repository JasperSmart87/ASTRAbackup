"""Native controller/routes exercised only with scratch stores and test providers."""
from __future__ import annotations

import copy
from contextlib import redirect_stdout
import io
import inspect
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from flask import Flask
import strategy_api
from strategy_workflow import BASELINE
from tools import strategy_search as search
from tools import strategy_evaluation as evaluation
from tools.strategy_archive import StrategyArchive, evaluation_pins


SPECS = [dict(BASELINE, planning="goal_evidence", evidence_check="receipt_check"),
         dict(BASELINE, planning="stepwise", tool_order="reads_first")]


def proposal(spec=SPECS[0], *, reason="Hypothesis to measure", extra=None):
    args = {k: v for k, v in spec.items() if k != "version"}
    args["reason"] = reason
    args.update(extra or {})
    return "", [{"type": "function", "function": {"name": "propose_strategy", "arguments": json.dumps(args)}}]


class ProviderFixture:
    """An injected mechanics fixture; actual evaluator cannot adopt its scores."""
    outputs = []
    requests = []
    def __init__(self, llm, *, cancelled=None):
        self._llm = llm
        self._attempts = 0
        self._completed = 0
        self._cancelled = cancelled
        self.provider_pin = {"model": "fixture", "base_url": "http://fixture.invalid", "kind": "injected"}
    def __call__(self, request, **kwargs):
        if self._cancelled and self._cancelled():
            raise evaluation.EvaluationRefused("fixture cancelled")
        self._attempts += 1
        self._completed += 1
        type(self).requests.append({"request": request, **copy.deepcopy(kwargs)})
        if type(self).outputs:
            output = type(self).outputs.pop(0)
            if isinstance(output, Exception):
                raise output
            return output
        return "", []


class SearchTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "archive.sqlite3"
        ProviderFixture.outputs, ProviderFixture.requests = [], []

    def patches(self):
        return patch.multiple(search, RuntimeGenerationProvider=ProviderFixture,
                              bounded_client=lambda llm: llm)

    def test_closed_proposal_contract_accepts_sdk_dump_shape(self):
        content, calls = proposal()
        class SDKCall:
            def model_dump(self):
                return calls[0]
        spec, reason = search.decode_proposal((content, [SDKCall()]))
        self.assertEqual(spec, SPECS[0])
        self.assertEqual(reason, "Hypothesis to measure")

    def test_duplicate_fields_free_code_and_mixed_prose_refuse(self):
        content, calls = proposal()
        arguments = calls[0]["function"]["arguments"]
        duplicates = arguments[:-1] + ',"planning":"stepwise"}'
        bad = [proposal(extra={"code": "exec('free code')"}), ("I recommend", calls),
               (content, calls + calls), (content, []), (content, [{"function": {"name": "propose_strategy", "arguments": duplicates}}]),
               proposal(reason=""), proposal(reason="x" * 801), proposal(dict(BASELINE, planning="custom"))]
        for output in bad:
            with self.subTest(output=str(output)[:80]), self.assertRaises(ValueError):
                search.decode_proposal(output)

    def test_malformed_function_envelopes_refuse_without_attribute_errors(self):
        for function in (None, "text", [], 1):
            with self.subTest(function=function), self.assertRaises(search.SearchRefused):
                search.decode_proposal(("", [{"function": function}]))

    def test_bounds_refuse_before_provider_or_archive_creation(self):
        for count in (True, False, 0, 3, 1.0, "1"):
            with patch.object(search, "RuntimeGenerationProvider") as provider:
                with self.assertRaises(search.SearchRefused):
                    search.search(object(), archive_path=self.path, max_candidates=count)
                provider.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_unavailable_provider_refuses_before_archive_creation(self):
        with patch.object(search, "bounded_client", side_effect=evaluation.EvaluationRefused("offline")):
            with self.assertRaises(evaluation.EvaluationRefused):
                search.search(object(), archive_path=self.path)
        self.assertFalse(self.path.exists())

    def test_bounded_client_copies_timeout_options_without_model_calls(self):
        class SDKFixture:
            def with_options(self, **kwargs):
                self.options = kwargs
                return object()
        class ClientFixture:
            pass
        llm = ClientFixture()
        llm.cfg, llm._client = object(), SDKFixture()
        with patch.object(search, "RuntimeGenerationProvider", ProviderFixture):
            bounded = search.bounded_client(llm)
        self.assertIsNot(bounded, llm)
        self.assertIs(bounded.cfg, llm.cfg)
        self.assertEqual(llm._client.options["max_retries"], 0)
        self.assertEqual(llm._client.options["timeout"].connect, 3.0)
        self.assertEqual(llm._client.options["timeout"].read, 60.0)

    def test_evaluator_accepts_controller_progress_interface(self):
        self.assertIn("progress", inspect.signature(evaluation.evaluate_pair).parameters)

    def test_all_candidates_frozen_before_actual_test_evaluations_and_no_activation(self):
        ProviderFixture.outputs = [proposal(SPECS[0]), proposal(SPECS[1])]
        actual = evaluation.evaluate_pair
        seen = []
        def compare(base, candidate, provider, **kwargs):
            self.assertEqual(len(StrategyArchive(self.path).list_candidates()), 2)
            self.assertEqual(len(ProviderFixture.requests), 2)
            self.assertEqual(kwargs["max_calls"], 64)
            seen.append(candidate)
            # Real native scoring/storage, explicitly injected model responses.
            return actual(base, candidate, lambda **kw: "", work_dir=kwargs["work_dir"],
                          seed=kwargs["seed"], baseline_version=kwargs["baseline_version"], max_calls=1)
        with self.patches(), patch.object(search, "evaluate_pair", side_effect=compare):
            result = search.search(object(), archive_path=self.path)
        self.assertEqual(seen, SPECS)
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["auto_adopt"])
        store = StrategyArchive(self.path)
        self.assertEqual(store.baseline()["spec"], BASELINE)
        self.assertEqual(store.baseline()["version"], 0)
        self.assertEqual(len(store.list_evaluations()), 2)
        self.assertTrue(all(not row["eligible"] for row in store.list_evaluations()))
        campaigns = list((self.root / "campaigns").glob("*.json"))
        self.assertEqual(len(campaigns), 1)
        self.assertEqual(json.loads(campaigns[0].read_text())["status"], "completed")

    def test_duplicate_proposal_is_refused_without_hidden_comparison_feedback(self):
        ProviderFixture.outputs = [proposal(BASELINE), proposal(SPECS[1])]
        actual = evaluation.evaluate_pair
        def compare(base, candidate, provider, **kwargs):
            self.assertEqual(len(ProviderFixture.requests), 2)
            return actual(base, candidate, lambda **kw: "", work_dir=kwargs["work_dir"],
                          seed=kwargs["seed"], baseline_version=0, max_calls=1)
        with self.patches(), patch.object(search, "evaluate_pair", side_effect=compare):
            result = search.search(object(), archive_path=self.path)
        self.assertEqual(len(result["candidates"]), 1)
        self.assertIn("repeats", result["notes"][0]["refused"])

    def test_proposer_receives_only_development_feedback(self):
        store = StrategyArchive(self.path, create=True)
        store.initialize_baseline(BASELINE, pins={})
        candidate = store.create_candidate(SPECS[0])
        receipt = evaluation.evaluate_pair(BASELINE, SPECS[0], lambda **kw: "",
            work_dir=self.root / "old-runs", seed=67831, baseline_version=0, max_calls=1)
        report = evaluation.receipt_report(receipt)
        store.record_evaluation(candidate["id"], receipt)
        feedback = search._public_feedback(store)
        text = json.dumps(feedback)
        self.assertTrue(feedback[0]["development"])
        for secret in (str(report["evaluation_seed"]), report["suite_fingerprint"], report["coverage_fingerprint"]):
            self.assertNotIn(secret, text)
        for row in report["rows"]:
            self.assertNotIn(row["id"], text)
            self.assertNotIn(row["subject"], text)
        self.assertNotIn('"gate"', text)
        self.assertNotIn('"eligible"', text)

    def test_cancellation_after_proposals_keeps_archive_without_comparisons(self):
        ProviderFixture.outputs = [proposal(SPECS[0]), proposal(SPECS[1])]
        cancelled = threading.Event()
        def progress(state):
            if state["phase"] == "propose" and state["candidate_number"] == 2:
                cancelled.set()
        with self.patches(), patch.object(search, "evaluate_pair") as compare:
            with self.assertRaises(search.SearchRefused):
                search.search(object(), archive_path=self.path, cancelled=cancelled.is_set, progress=progress)
            compare.assert_not_called()
        store = StrategyArchive(self.path)
        self.assertEqual(len(store.list_candidates()), 1)
        self.assertEqual(store.list_evaluations(), [])
        self.assertEqual(store.baseline()["version"], 0)
        outcome = json.loads(next((self.root / "campaigns").glob("*.json")).read_text())
        self.assertEqual(outcome["status"], "cancelled")

    def test_actual_controller_cannot_adopt_raw_json_success(self):
        store = StrategyArchive(self.path, create=True)
        store.initialize_baseline(BASELINE, pins={})
        candidate = store.create_candidate(SPECS[0])
        receipt = evaluation.evaluate_pair(BASELINE, SPECS[0], lambda **kw: "",
            work_dir=self.root / "forgery-run", seed=9812, baseline_version=0, max_calls=1)
        report = evaluation.receipt_report(receipt)
        report["provider_verified"] = report["eligible"] = report["gate"]["passed"] = True
        result = store.record_evaluation(candidate["id"], report)
        self.assertFalse(result["eligible"])
        pins = evaluation_pins(report)
        with patch.object(search, "RuntimeGenerationProvider", ProviderFixture), patch.object(search, "current_receipt_pins", return_value=pins):
            with self.assertRaises(ValueError):
                search.adopt(object(), candidate["id"], result["id"], archive_path=self.path, expected_version=0)
        self.assertEqual(store.baseline()["version"], 0)

    def test_stale_effective_baseline_refuses_before_any_model_call_and_retains_failure(self):
        ProviderFixture.outputs = [proposal()]
        with self.patches(), patch.object(search, "load_snapshot", return_value={"fallback_reason": "source/provider drift"}), patch.object(search, "evaluate_pair") as compare:
            with self.assertRaises(search.SearchRefused):
                search.search(object(), archive_path=self.path)
            compare.assert_not_called()
        self.assertEqual(ProviderFixture.requests, [])
        store = StrategyArchive(self.path)
        self.assertEqual(store.baseline()["version"], 0)
        self.assertEqual(store.list_candidates(), [])
        outcome = json.loads(next((self.root / "campaigns").glob("*.json")).read_text())
        self.assertEqual(outcome["status"], "failed")
        self.assertIn("drift", outcome["error"])

    def test_cancelled_finished_comparison_cannot_be_archived_or_activated(self):
        ProviderFixture.outputs = [proposal()]
        cancelled = threading.Event()
        def compare(base, candidate, provider, **kwargs):
            receipt = evaluation.evaluate_pair(base, candidate, lambda **kw: "", work_dir=kwargs["work_dir"],
                seed=kwargs["seed"], baseline_version=kwargs["baseline_version"], max_calls=1)
            cancelled.set()
            return receipt
        with self.patches(), patch.object(search, "evaluate_pair", side_effect=compare):
            with self.assertRaises(search.SearchRefused):
                search.search(object(), archive_path=self.path, max_candidates=1, cancelled=cancelled.is_set)
        store = StrategyArchive(self.path)
        self.assertEqual(len(store.list_candidates()), 1)
        self.assertEqual(store.list_evaluations(), [])
        self.assertEqual(store.baseline()["spec"], BASELINE)


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "archive.sqlite3"
        self.app = Flask(__name__)
        self.app.config.update(TESTING=True)
        self.release = threading.Event()
        self.started = threading.Event()
        self.finished = threading.Event()
        self.addCleanup(self.release.set)

    def register(self, search_fn=None, getter=lambda: object()):
        if search_fn is None:
            search_fn = lambda *args, **kwargs: {"status": "completed", "auto_adopt": False}
        self.control = strategy_api.register(self.app, getter, archive_path=self.path, search_fn=search_fn)
        self.client = self.app.test_client()

    def ready(self):
        return patch.object(strategy_api, "RuntimeGenerationProvider", ProviderFixture)

    def blocking(self, llm, *, cancelled, progress, **kwargs):
        self.started.set()
        progress({"phase": "evaluate", "candidate_number": 2})
        try:
            if not self.release.wait(2):
                raise RuntimeError("fixture release timeout")
            return {"status": "cancelled" if cancelled() else "completed", "auto_adopt": False}
        finally:
            self.finished.set()

    def wait_job(self, status):
        until = time.monotonic() + 2
        while time.monotonic() < until:
            with self.control["lock"]:
                if self.control["job"]["status"] == status:
                    return
            self.finished.wait(.005)
        self.fail("job did not reach " + status)

    def test_state_is_readonly_missing_archive_and_unavailable_backend(self):
        self.register(getter=lambda: None)
        response = self.client.get("/api/strategy/state")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data["ok"])
        self.assertFalse(data["backend"]["ready"])
        self.assertEqual(data["active"]["spec"], BASELINE)
        self.assertFalse(self.path.exists())
        response = self.client.post("/api/strategy/search", json={})
        self.assertEqual(response.status_code, 503)
        self.assertFalse(self.path.exists())

    def test_registration_has_no_getter_side_effect_and_namespaces_are_app_scoped(self):
        def forbidden_getter():
            self.fail("registration invoked the backend")
        self.register(getter=forbidden_getter)
        another = Flask(__name__ + "_second")
        other_control = strategy_api.register(another, forbidden_getter,
            archive_path=self.path.parent / "second.sqlite3", search_fn=lambda *a, **k: {})
        self.assertEqual(self.control["job"]["status"], "idle")
        self.assertEqual(other_control["job"]["status"], "idle")
        self.assertIsNot(self.control["job"], other_control["job"])
        self.assertEqual(len([r for r in self.app.url_map.iter_rules() if r.rule.startswith('/api/strategy/')]), 5)
        self.assertEqual(len([r for r in another.url_map.iter_rules() if r.rule.startswith('/api/strategy/')]), 5)
        self.assertFalse(self.path.exists())

    def test_getter_startup_error_is_reported_as_unavailable_without_500(self):
        def getter():
            raise RuntimeError("backend starting")
        self.register(getter=getter)
        response = self.client.get("/api/strategy/state")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get_json()["backend"]["ready"])
        self.assertFalse(self.path.exists())

    def test_get_masks_stale_eligibility_and_preserves_archive_bytes(self):
        store = StrategyArchive(self.path, create=True)
        store.initialize_baseline(BASELINE, pins={})
        candidate = store.create_candidate(SPECS[0])
        receipt = evaluation.evaluate_pair(BASELINE, SPECS[0], lambda **kw: "",
            work_dir=self.path.parent / "stale-fixture", seed=777, baseline_version=0, max_calls=1)
        report = evaluation.receipt_report(receipt)
        report["provider_verified"] = report["eligible"] = report["gate"]["passed"] = True
        # Storage/admission mechanics control; never real provider evidence.
        with patch.object(evaluation, "validate_receipt", return_value=copy.deepcopy(report)):
            result = store.record_evaluation(candidate["id"], report)
        self.assertTrue(result["eligible"])
        before = self.path.read_bytes()
        self.register()
        pins = evaluation_pins(report)
        with self.ready(), patch.object(strategy_api, "current_receipt_pins", return_value=pins):
            fresh = self.client.get("/api/strategy/state").get_json()
            self.assertTrue(fresh["archive"]["evaluations"][0]["eligible"])
        changed = dict(pins, source_hashes={"changed": "d" * 64})
        with self.ready(), patch.object(strategy_api, "current_receipt_pins", return_value=changed), patch.object(
                strategy_api.strategy_runtime, "load_snapshot", return_value={"fallback_reason": "source changed"}):
            response = self.client.get("/api/strategy/state")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        visible = data["archive"]["evaluations"][0]
        self.assertFalse(visible["eligible"])
        self.assertIn("pins changed", visible["current_eligibility_refusal"])
        self.assertNotIn("report", visible)
        self.assertNotIn("pins", visible)
        self.assertFalse(data["active"]["runtime_compatible"])
        self.assertTrue(store.get_evaluation(result["id"])["eligible"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_bounds_bools_and_unknown_fields_refuse(self):
        self.register()
        with self.ready():
            for body in ({"max_candidates": True}, {"max_candidates": False}, {"max_candidates": 0},
                         {"max_candidates": 3}, {"max_candidates": 1.0}, {"code": "run"}):
                with self.subTest(body=body):
                    self.assertEqual(self.client.post("/api/strategy/search", json=body).status_code, 400)
        self.assertFalse(self.path.exists())

    def test_async_busy_cancel_and_no_activation(self):
        self.register(self.blocking)
        with self.ready():
            response = self.client.post("/api/strategy/search", json={"max_candidates": 1})
            self.assertEqual(response.status_code, 202)
            self.assertFalse(response.get_json()["auto_adopt"])
            self.assertTrue(self.started.wait(1))
            self.assertEqual(self.client.post("/api/strategy/search", json={}).status_code, 409)
            self.assertEqual(self.client.post("/api/strategy/adopt", json={"candidate_id": "c", "evaluation_id": "e", "expected_version": 0}).status_code, 409)
            self.assertEqual(self.client.post("/api/strategy/rollback", json={"expected_version": 0, "reason": "explicit"}).status_code, 409)
            self.assertTrue(self.client.post("/api/strategy/cancel", json={}).get_json()["cancellation_requested"])
            self.release.set()
            self.wait_job("cancelled")
            state = self.client.get("/api/strategy/state").get_json()
            self.assertEqual(state["job"]["status"], "cancelled")
            self.assertEqual(state["active"]["spec"], BASELINE)
            self.assertFalse(self.path.exists())

    def test_failed_worker_is_honest_and_not_busy(self):
        def failed(*args, **kwargs):
            raise RuntimeError("fixture failure")
        self.register(failed)
        with self.ready():
            self.assertEqual(self.client.post("/api/strategy/search", json={}).status_code, 202)
            self.wait_job("failed")
            state = self.client.get("/api/strategy/state").get_json()
            self.assertIn("fixture failure", state["job"]["error"])
            self.assertIsNotNone(state["job"]["finished_at"])
            self.assertFalse(self.client.post("/api/strategy/cancel", json={}).get_json()["cancellation_requested"])

    def test_cancel_accepted_between_final_status_read_and_commit_is_not_lost(self):
        self.register()
        original = self.control["cancel"].is_set
        reads = []
        accepted = []
        def interleaved_read():
            observed = original()
            reads.append(observed)
            if len(reads) == 2:
                # Native worker has sampled the final flag but has not committed
                # status. Another request now accepts cancellation under its lock.
                with self.app.test_client() as client:
                    accepted.append(client.post("/api/strategy/cancel", json={}).get_json())
            return observed
        with self.ready(), patch.object(self.control["cancel"], "is_set", side_effect=interleaved_read):
            self.assertEqual(self.client.post("/api/strategy/search", json={}).status_code, 202)
            until = time.monotonic() + 2
            while time.monotonic() < until:
                with self.control["lock"]:
                    status = self.control["job"]["status"]
                if status in {"cancelled", "completed", "failed"}:
                    break
                self.finished.wait(.005)
        self.assertTrue(accepted[0]["cancellation_requested"])
        self.assertTrue(original())
        self.assertEqual(status, "cancelled", "accepted cancellation was overwritten during final commit")

    def test_thread_start_failure_releases_busy_state(self):
        self.register()
        with self.ready(), patch.object(strategy_api.threading.Thread, "start", side_effect=RuntimeError("no thread resources")):
            self.assertEqual(self.client.post("/api/strategy/search", json={}).status_code, 400)
            self.assertEqual(self.control["job"]["status"], "failed")
        with self.ready():
            self.assertEqual(self.client.post("/api/strategy/search", json={}).status_code, 202)
            self.wait_job("completed")

    def test_new_job_clears_prior_progress(self):
        self.register(self.blocking)
        with self.ready():
            self.client.post("/api/strategy/search", json={})
            self.assertTrue(self.started.wait(1))
            self.release.set()
            self.wait_job("completed")
            self.control["job"]["progress"] = {"phase": "old", "candidate_number": 99}
            with patch.object(strategy_api.threading.Thread, "start", return_value=None):
                self.assertEqual(self.client.post("/api/strategy/search", json={}).status_code, 202)
                self.assertIsNone(self.control["job"].get("progress"))

    def test_adopt_rollback_validation_and_conflict_response(self):
        self.register()
        with self.ready():
            for body in ({"candidate_id": "c", "evaluation_id": "e", "expected_version": True},
                         {"candidate_id": "c", "evaluation_id": "e", "expected_version": 0, "force": True}):
                self.assertEqual(self.client.post("/api/strategy/adopt", json=body).status_code, 400)
            self.assertEqual(self.client.post("/api/strategy/rollback", json={"expected_version": False, "reason": "explicit"}).status_code, 400)
            self.assertEqual(self.client.post("/api/strategy/rollback", json={"expected_version": 0, "reason": "explicit", "target": "force"}).status_code, 400)
            from tools.strategy_archive import BaselineConflict
            with patch.object(search, "adopt", side_effect=BaselineConflict("stale")):
                self.assertEqual(self.client.post("/api/strategy/adopt", json={"candidate_id": "c", "evaluation_id": "e", "expected_version": 0}).status_code, 409)
        self.assertFalse(self.path.exists())

    def test_builtin_recovery_api_and_cli_never_construct_or_resolve_a_model(self):
        store = StrategyArchive(self.path, create=True)
        store.initialize_baseline(BASELINE, pins={})
        candidate = store.create_candidate(SPECS[0])
        def forbidden_getter():
            self.fail("builtin recovery resolved a model")
        self.register(getter=forbidden_getter)
        response = self.client.post("/api/strategy/rollback", json={"expected_version": 0,
            "reason": "Explicit native recovery", "target": "builtin"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["active"]["version"], 1)
        self.assertEqual(store.get_candidate(candidate["id"])["spec"], SPECS[0])
        self.assertEqual(self.client.post("/api/strategy/rollback", json={"expected_version": 0,
            "reason": "Stale native recovery", "target": "builtin"}).status_code, 409)
        with patch.object(search, "local_client") as local, redirect_stdout(io.StringIO()):
            search.main(["rollback", "--archive", str(self.path), "--expected-version", "1",
                         "--reason", "Explicit CLI recovery", "--target", "builtin"])
            local.assert_not_called()
        self.assertEqual(store.baseline()["version"], 2)
        self.assertEqual(store.history()[-1]["action"], "restore_builtin")


if __name__ == "__main__":
    unittest.main()
