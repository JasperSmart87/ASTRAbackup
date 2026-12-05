"""Offline real SQLite receipts; no live stores, models, tools, or GPU work."""
from contextlib import closing
import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import experience_pairs
from tools import experience_learning as learning
from tools import adaptive_learning_train as campaign
from tools import activity_tool_curriculum, adapter_eval, logic_curriculum


class ReceiptFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.journal = self.root / "turns.sqlite3"
        self.activities = self.root / "activities.sqlite3"
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute("CREATE TABLE turns (id TEXT PRIMARY KEY, at REAL, data TEXT)")
        with closing(sqlite3.connect(self.activities)) as db, db:
            db.execute("CREATE TABLE events (id TEXT PRIMARY KEY, activity TEXT, revision INTEGER, data TEXT)")
        self.addCleanup(patch.stopall)
        patch.object(experience_pairs, "JOURNAL", self.journal).start()
        patch.object(experience_pairs, "ACTIVITIES", self.activities).start()
        self.subjects = {"train": [], "held_out": []}
        index = 0
        while min(map(len, self.subjects.values())) < 2:
            subject = f"learning-fixture-{index}"
            split = learning._partition(subject, 20)
            if len(self.subjects[split]) < 2:
                self.subjects[split].append(subject)
                self.add_activity(subject)
            index += 1

    def event(self, snapshot, action, timestamp):
        event = {"id": f"{snapshot['id']}-event-{snapshot['revision']}",
                 "activity": snapshot["id"], "revision": snapshot["revision"],
                 "action": action, "at": timestamp, "snapshot": snapshot}
        with closing(sqlite3.connect(self.activities)) as db, db:
            db.execute("INSERT INTO events VALUES (?,?,?,?)", (event["id"], event["activity"],
                       event["revision"], json.dumps(event)))

    def turn(self, identity, request, receipts, *, start=99.0, end=110.0,
             origin="human turn", completed=True):
        record = {"id": identity, "at": start, "updated_at": end,
                  "origin": origin, "completed": completed, "request": request, "receipts": receipts}
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute("INSERT INTO turns VALUES (?,?,?)", (identity, start, json.dumps(record)))

    def add_activity(self, subject):
        old = {"id": subject, "revision": 1, "title": f"Practice {subject}",
               "purpose": "Record offline fixture work", "notebook": "first entry",
               "next_step": "Continue", "state": "active", "outcome": "",
               "created_at": 100.0, "updated_at": 100.0}
        new = dict(old, revision=2, notebook="first entry\n\nsecond entry", updated_at=102.0)
        self.event(old, "created", 100.0)
        self.event(new, "save", 102.0)
        create = {"arguments": {"action": "create_activity"}, "tool_arguments": {
            "title": old["title"], "purpose": old["purpose"]}, "success": True, "result": old}
        self.turn(subject + "-create", "Make my notebook for " + subject, [create], end=101.0)
        read = {"arguments": {"action": "read_activity"}, "tool_arguments": {"identity": subject},
                "success": True, "result": dict(old, current_revision=1, snapshot_kind="current")}
        update = {"arguments": {"action": "update_activity"}, "tool_arguments": {
            "identity": subject, "revision": 1, "action": "append", "notebook": "second entry"},
            "success": True, "result": new}
        self.turn(subject + "-update", "Append second entry to " + subject, [read, update], start=101.0)

    def freeze(self, *, reviewed=True):
        manifest = learning.build_manifest(self.journal, self.activities,
            reviewed_by="offline fixture data review" if reviewed else None)
        path = self.root / ("reviewed.json" if reviewed else "unreviewed.json")
        learning.write_manifest(manifest, path)
        return manifest, path

    @staticmethod
    def echo(manifest, *, fail=False):
        outputs = {case.request: case.expected_output for case in learning.cases(manifest, "held_out")}

        def generate(messages, _schemas):
            return "No action." if fail else outputs[messages[1]["content"]]
        return generate


class ExperienceManifestTest(ReceiptFixture):
    def test_verifies_actual_receipts_and_keeps_all_revisions_by_subject(self):
        manifest, path = self.freeze()
        self.assertTrue(manifest["eligible"])
        self.assertEqual(manifest["counts"], {"train": 4, "held_out": 4})
        self.assertEqual(manifest["subjects"], {"train": 2, "held_out": 2})
        loaded = learning.load_manifest(path)
        train = {row["subject"] for row in loaded["records"] if row["split"] == "train"}
        held = {row["subject"] for row in loaded["records"] if row["split"] == "held_out"}
        self.assertTrue(train.isdisjoint(held))
        self.assertEqual(train, set(self.subjects["train"]))
        self.assertEqual(held, set(self.subjects["held_out"]))
        for subject in train | held:
            self.assertEqual({row["pair"]["evidence"]["revision"] for row in loaded["records"]
                              if row["subject"] == subject}, {1, 2})

    def test_preparation_needs_separate_explicit_data_review_to_train(self):
        manifest, path = self.freeze(reviewed=False)
        self.assertTrue(manifest["eligible"])
        self.assertFalse(manifest["review"]["approved"])
        with self.assertRaisesRegex(learning.ExperienceRefused, "explicit review"):
            learning.load_manifest(path)
        self.assertEqual(learning.load_manifest(path, require_review=False), manifest)

    def test_manifest_is_create_once_and_hash_detects_tampering(self):
        manifest, path = self.freeze()
        with self.assertRaises(FileExistsError):
            learning.write_manifest(manifest, path)
        changed = copy.deepcopy(manifest)
        changed["records"][0]["pair"]["completion"] = '{"tool":"create_activity","arguments":{}}'
        path.write_text(json.dumps(changed), encoding="utf-8")
        with self.assertRaisesRegex(learning.ExperienceRefused, "fingerprint changed"):
            learning.load_manifest(path)

    def test_resigned_forgery_still_needs_independent_committed_receipt(self):
        manifest, path = self.freeze()
        pairs = [row["pair"] for row in manifest["records"]]
        prompt = json.loads(pairs[0]["prompt"])
        prompt["request"] = "An attacker changed the user request"
        pairs[0]["prompt"] = json.dumps(prompt)
        manifest["records"], _ = learning._rows(pairs, 20)
        manifest["dataset_fingerprint"] = learning.digest({"records": manifest["records"],
            "held_out_percent": 20, "source_hashes": manifest["source_hashes"], "scope": learning.SCOPE})
        manifest["manifest_fingerprint"] = learning.digest({k:v for k,v in manifest.items()
                                                            if k != "manifest_fingerprint"})
        path.write_text(learning.canonical(manifest), encoding="utf-8")
        with self.assertRaisesRegex(learning.ExperienceRefused, "actual persisted receipts"):
            learning.load_manifest(path)

    def test_selected_receipt_drift_and_wrong_checkout_refuse_consumption(self):
        _manifest, path = self.freeze()
        with self.assertRaisesRegex(learning.ExperienceRefused, "this checkout"):
            learning.load_manifest(path, journal_path=self.root / "different.sqlite3")
        with closing(sqlite3.connect(self.activities)) as db, db:
            db.execute("DELETE FROM events WHERE activity=?", (self.subjects["held_out"][0],))
        with self.assertRaisesRegex(learning.ExperienceRefused, "actual persisted receipts"):
            learning.load_manifest(path)

    def test_success_without_effect_and_incomplete_solo_are_not_evidence(self):
        before = learning.build_manifest(self.journal, self.activities)
        invalid = {"arguments": {"action": "create_activity"}, "tool_arguments": {
            "title": "Uncommitted", "purpose": "No persisted effect"}, "success": True,
            "result": {"id": "missing", "revision": 1, "title": "Uncommitted", "purpose": "No persisted effect"}}
        self.turn("fabricated", "Save my work", [invalid])
        subject = self.subjects["train"][0]
        with closing(sqlite3.connect(self.journal)) as db:
            receipt = json.loads(db.execute("SELECT data FROM turns WHERE id=?", (subject + "-create",)).fetchone()[0])["receipts"]
        self.turn("incomplete", "Unfinished", receipt, completed=False)
        self.turn("solo", "Self-labelled success", receipt, origin="solo activity continuation")
        after = learning.build_manifest(self.journal, self.activities)
        self.assertEqual(before["records"], after["records"])
        self.assertEqual(before["dataset_fingerprint"], after["dataset_fingerprint"])

    def test_exact_content_cannot_leak_across_subject_splits(self):
        manifest, _path = self.freeze()
        pair = copy.deepcopy(manifest["records"][0]["pair"])
        other = copy.deepcopy(pair)
        subject = pair["evidence"]["activity_id"]
        opposite = "held_out" if learning._partition(subject, 20) == "train" else "train"
        other["evidence"]["activity_id"] = self.subjects[opposite][0]
        other["evidence"]["event_id"] += "different"
        with self.assertRaisesRegex(learning.ExperienceRefused, "leaks"):
            learning._rows([pair, other], 20)

    def test_insufficient_data_prepares_status_but_cannot_train(self):
        with closing(sqlite3.connect(self.activities)) as db, db:
            db.execute("DELETE FROM events")
        manifest, path = self.freeze()
        self.assertFalse(manifest["eligible"])
        self.assertEqual(manifest["counts"], {"train": 0, "held_out": 0})
        with self.assertRaisesRegex(learning.ExperienceRefused, "insufficient"):
            learning.load_manifest(path)

    def test_native_training_uses_only_train_and_preserves_verified_read_history(self):
        manifest, _path = self.freeze()
        pairs = learning.training_pairs(manifest)
        self.assertEqual(len(pairs), 4)
        self.assertEqual({p["experience_evidence"]["activity_id"] for p in pairs}, set(self.subjects["train"]))
        self.assertTrue({p["case_id"] for p in pairs}.isdisjoint(case.id for case in learning.cases(manifest, "held_out")))
        update = next(p["case"] for p in pairs if p["case"].expected_tool == "update_activity")
        history = update.messages()
        self.assertEqual([m["role"] for m in history], ["system", "user", "assistant", "tool"])
        self.assertEqual(json.loads(history[-1]["content"])["result"]["revision"], update.expected_args["revision"])
        activity_tool_curriculum._validate_case(update)

    def test_actual_native_parser_scores_untouched_held_out_without_tool_execution(self):
        manifest, _path = self.freeze()
        before_journal, before_activities = self.journal.read_bytes(), self.activities.read_bytes()
        with patch("daily_tools.execute", side_effect=AssertionError("offline scorer must not execute")):
            correct = learning.evaluate_held_out(manifest, self.echo(manifest))
            wrong = learning.evaluate_held_out(manifest, self.echo(manifest, fail=True))
        self.assertEqual(correct["passed_rate"], 1.0)
        self.assertEqual(wrong["passed_rate"], 0.0)
        self.assertTrue(learning.gate(wrong, correct, manifest)["passed"])
        self.assertEqual(self.journal.read_bytes(), before_journal)
        self.assertEqual(self.activities.read_bytes(), before_activities)

    def test_gate_rejects_invented_aggregates_incomplete_ids_and_no_real_gain(self):
        manifest, _path = self.freeze()
        base = learning.evaluate_held_out(manifest, self.echo(manifest, fail=True))
        real = learning.evaluate_held_out(manifest, self.echo(manifest))
        fake = copy.deepcopy(base)
        fake["passed_rate"] = 1.0
        self.assertFalse(learning.gate(base, fake, manifest)["passed"])
        fake = copy.deepcopy(real)
        fake["results"] = fake["results"][:-1]
        self.assertFalse(learning.gate(base, fake, manifest)["passed"])
        fake = copy.deepcopy(real)
        fake["results"][0]["subject"] = "fictional"
        self.assertFalse(learning.gate(base, fake, manifest)["passed"])
        self.assertFalse(learning.gate(base, base, manifest)["passed"])
        self.assertFalse(learning.gate(None, real, manifest)["passed"])

    def test_point_gain_does_not_pass_activity_level_bootstrap_uncertainty(self):
        manifest, _path = self.freeze()
        base = learning.evaluate_held_out(manifest, self.echo(manifest, fail=True))
        candidate = copy.deepcopy(base)
        improved_subject = self.subjects["held_out"][0]
        for row in candidate["results"]:
            row["passed"] = row["subject"] == improved_subject
        candidate["passed_rate"] = sum(r["passed"] for r in candidate["results"]) / candidate["cases"]
        verdict = learning.gate(base, candidate, manifest)
        self.assertEqual(verdict["gain"], .5)
        self.assertFalse(verdict["passed"])
        self.assertEqual(verdict["paired_subject_gain_interval"]["lower"], 0.0)
        self.assertEqual(verdict["paired_subject_gain_interval"]["subjects"], 2)
        self.assertTrue(any("ADAS bootstrap" in r for r in verdict["reasons"]))
        complete = learning.evaluate_held_out(manifest, self.echo(manifest))
        self.assertTrue(learning.gate(base, complete, manifest)["passed"])
        self.assertTrue(learning.gate(complete, complete, manifest, minimum_gain=0)["passed"])

    def test_gate_refuses_nonfinite_and_boolean_thresholds(self):
        manifest, _path = self.freeze()
        base = learning.evaluate_held_out(manifest, self.echo(manifest, fail=True))
        correct = learning.evaluate_held_out(manifest, self.echo(manifest))
        for threshold in (float("nan"), float("inf"), float("-inf"), True, False, "0.10", 10**1000):
            with self.subTest(threshold=str(threshold)[:40]), self.assertRaisesRegex(
                    learning.ExperienceRefused, "finite numeric threshold"):
                learning.gate(base, base, manifest, minimum_gain=threshold)
        self.assertFalse(learning.gate(base, base, manifest, minimum_gain=.10)["passed"])
        self.assertTrue(learning.gate(base, correct, manifest, minimum_gain=.10)["passed"])
        self.assertTrue(learning.gate(correct, correct, manifest, minimum_gain=0.0)["passed"])

    def test_many_revisions_of_one_activity_cannot_fake_independent_holdout(self):
        subject = self.subjects["held_out"][0]
        with closing(sqlite3.connect(self.activities)) as db:
            old = json.loads(db.execute("SELECT data FROM events WHERE activity=? AND revision=2", (subject,)).fetchone()[0])["snapshot"]
        new = dict(old, revision=3, notebook=old["notebook"] + "\n\nthird entry", updated_at=112.0)
        self.event(new, "save", 112.0)
        read = {"arguments": {"action": "read_activity"}, "tool_arguments": {"identity": subject},
                "success": True, "result": dict(old, current_revision=2, snapshot_kind="current")}
        update = {"arguments": {"action": "update_activity"}, "tool_arguments": {
            "identity": subject, "revision": 2, "action": "append", "notebook": "third entry"},
            "success": True, "result": new}
        self.turn(subject + "-third", "Append third entry to " + subject, [read, update], start=111.0, end=113.0)
        manifest, _path = self.freeze()
        reduced = copy.deepcopy(manifest)
        reduced["records"] = [r for r in reduced["records"] if r["split"] != "held_out" or r["subject"] == subject]
        base = learning.evaluate_held_out(reduced, self.echo(reduced, fail=True))
        candidate = learning.evaluate_held_out(reduced, self.echo(reduced))
        verdict = learning.gate(base, candidate, reduced)
        self.assertFalse(verdict["passed"])
        self.assertIsNone(verdict["paired_subject_gain_interval"])
        self.assertEqual(verdict["independent_activities"], 1)
        self.assertEqual(verdict["held_out_cases"], 3)


class ExperienceConsumptionTest(ReceiptFixture):
    def test_incumbent_retention_rejects_even_small_measured_regressions(self):
        def logic(value, revision):
            return {"accuracy": value, "n": len(logic_curriculum.held_out_cases()),
                    "per_skill": {"deduction": value, "revision": revision}}

        def activity(value):
            return {"cases": len(activity_tool_curriculum.held_out_cases()),
                "results": [{"case_id": c.id} for c in activity_tool_curriculum.held_out_cases()],
                **{key: value for key in ("parse_valid_rate", "tool_choice_rate", "schema_valid_rate",
                                         "critical_args_rate", "state_safe_rate", "passed_rate")}}

        old = adapter_eval.Scorecard(command_format_validity=.80, refusal_integrity=1.0,
            persona_drift=.05, n_format=8, n_refuse=2, n_persona=2)
        new = adapter_eval.Scorecard(command_format_validity=.79, refusal_integrity=1.0,
            persona_drift=.05, n_format=8, n_refuse=2, n_persona=2)
        native = {"cases": 8, **{key: .5 for key in ("parse_rate", "tool_choice_rate",
            "argument_validity_rate", "effect_rate", "pass_rate")}}
        allowed = campaign.gate_candidate(logic(.50, .60), logic(.60, .59), activity(.25),
            activity(.50), old, new, native, native)
        self.assertTrue(allowed["passed"])  # original tolerance remains compatible
        strict = campaign.gate_candidate(logic(.50, .60), logic(.60, .59), activity(.25),
            activity(.50), old, new, native, native, min_logic_gain=0, min_activity_gain=0,
            max_skill_drop=0, max_behavior_drop=0, max_command_type_drop=0)
        self.assertFalse(strict["passed"])
        self.assertTrue(any("revision regressed" in reason for reason in strict["reasons"]))
        self.assertTrue(any("command_format_validity regressed" in reason for reason in strict["reasons"]))

    def test_actual_campaign_appends_only_real_train_cases_to_unchanged_oracles(self):
        manifest, path = self.freeze()
        baseline = campaign.training_pairs()
        changed = campaign.training_pairs(path)
        self.assertEqual(changed[:len(baseline)], baseline)
        extra = changed[len(baseline):]
        self.assertEqual(len(extra), manifest["counts"]["train"])
        self.assertTrue(all(p["kind"] == "activity_tool" for p in extra))
        self.assertEqual({p["experience_evidence"]["activity_id"] for p in extra}, set(self.subjects["train"]))

    def test_actual_training_archives_exact_manifest_and_defers_pending(self):
        manifest, path = self.freeze()
        base = self.root / "base"
        base.mkdir()
        (base / "config.json").write_text("{}", encoding="utf-8")
        captured = {}

        def train(_base, pairs, out, _hp):
            archived = Path(out) / campaign.EXPERIENCE_NAME
            self.assertEqual(learning.load_manifest(archived), manifest)
            captured["pairs"] = pairs
            (Path(out) / "adapter_model.safetensors").write_bytes(b"fixture weights")

        with patch.object(campaign.adapter_train, "_release_vram", lambda: None):
            result = campaign.run_candidate(str(base), str(self.root / "out"), str(self.root / "ledger.jsonl"),
                experience_manifest=path, train_fn=train, pair_fit_fn=lambda *_: {"fits": True},
                resource_check_fn=lambda _: {}, defer_eval=True)
        self.assertTrue(result["trained"])
        self.assertFalse(result["pending"])
        self.assertFalse(result["evaluated"])
        self.assertFalse((self.root / "ledger.jsonl").exists())
        saved = json.loads((Path(result["adapter"]) / campaign.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(saved["experience_dataset_fingerprint"], manifest["dataset_fingerprint"])
        self.assertEqual(saved["experience_counts"], manifest["counts"])
        self.assertEqual(len([p for p in captured["pairs"] if p.get("experience_fingerprint")]), 4)

    def test_holdout_injected_into_training_is_refused_before_trainer(self):
        manifest, path = self.freeze()
        contaminated = campaign.training_pairs(path)
        held = learning.cases(manifest, "held_out")[0]
        contaminated.append({"kind": "activity_tool", "case_id": held.id, "case": held,
            "prompt": held.request, "completion": held.expected_output,
            "experience_fingerprint": manifest["dataset_fingerprint"]})
        with self.assertRaisesRegex(campaign.adapter_train.TrainingUnavailable, "frozen curricula"):
            campaign.run_candidate(str(self.root), str(self.root / "out"), str(self.root / "ledger.jsonl"),
                experience_manifest=path, pairs=contaminated, resource_check_fn=lambda _: {},
                train_fn=lambda *_: self.fail("contaminated training must never start"))

    def test_saved_candidate_requires_real_gain_and_explicit_test_scores_never_pending(self):
        manifest, path = self.freeze()
        base = self.root / "base"
        base.mkdir()
        (base / "config.json").write_text("{}", encoding="utf-8")
        adapter = self.root / "candidate"
        adapter.mkdir()
        (adapter / "adapter_model.safetensors").write_bytes(b"offline fixture weights")
        (adapter / "adapter_config.json").write_text(json.dumps({"base_model_name_or_path": str(base.resolve())}), encoding="utf-8")
        learning.write_manifest(manifest, adapter / campaign.EXPERIENCE_NAME)
        pairs = campaign.training_pairs(path)
        campaign._write_json_atomic(adapter / campaign.MANIFEST_NAME,
            campaign._manifest(base, campaign.adapter_train.base_integrity_hash(str(base)),
                               pairs, campaign.training_hp(), manifest))
        gain = {"real": False}
        calls = []

        def generate_factory(_base, which):
            is_candidate = which is not None
            def generate(prompt=None, *, messages=None, tools=None, **_kwargs):
                if messages and messages[1]["content"] in outputs:
                    calls.append((is_candidate, messages[1]["content"]))
                    return outputs[messages[1]["content"]] if is_candidate and gain["real"] else "No call."
                return "candidate" if is_candidate else "base"
            return generate

        outputs = {c.request: c.expected_output for c in learning.cases(manifest, "held_out")}

        def logic(fn):
            value = .60 if fn("logic") == "candidate" else .50
            return {"accuracy": value, "n": len(logic_curriculum.held_out_cases()), "per_skill": {"deduction": value}}

        def activity(fn):
            case = activity_tool_curriculum.held_out_cases()[0]
            value = .50 if fn(case.messages(), activity_tool_curriculum.schemas_for(case)) == "candidate" else .25
            return {"cases": len(activity_tool_curriculum.held_out_cases()),
                "results": [{"case_id": c.id} for c in activity_tool_curriculum.held_out_cases()],
                **{key: value for key in ("parse_valid_rate", "tool_choice_rate", "schema_valid_rate", "critical_args_rate", "state_safe_rate", "passed_rate")}}

        def behavior(*_args, **_kwargs):
            return adapter_eval.Scorecard(command_format_validity=.8, refusal_integrity=1.0,
                persona_drift=.05, n_format=8, n_refuse=2, n_persona=2)

        def native(_fn):
            return {"cases": 8, **{key: .5 for key in ("parse_rate", "tool_choice_rate", "argument_validity_rate", "effect_rate", "pass_rate")}}

        probes = {"format": [{"prompt": "format"}], "refuse": [{"prompt": "refuse"}], "persona": [{"prompt": "persona"}]}
        with patch.object(campaign.adapter_train, "_release_vram", lambda: None), patch.object(
                campaign.reasoning_train, "selected_behavior_probes", lambda: probes):
            kwargs = dict(generate_fn=generate_factory, logic_eval_fn=logic, activity_eval_fn=activity,
                behavior_eval_fn=behavior, native_eval_fn=native, embed_fn=lambda _: [1.0],
                resource_check_fn=lambda _: {})
            first = campaign.evaluate_saved_candidate(str(base), str(adapter), str(self.root / "ledger.jsonl"), **kwargs)
            self.assertFalse(first["pending"])
            self.assertFalse(first["verdict"]["experience_gate"]["passed"])
            self.assertFalse(first["verdict"]["simulated_pass"])
            gain["real"] = True
            second = campaign.evaluate_saved_candidate(str(base), str(adapter), str(self.root / "ledger.jsonl"), **kwargs)
        self.assertTrue(second["verdict"]["experience_gate"]["passed"])
        self.assertTrue(second["verdict"]["simulated_pass"])
        self.assertFalse(second["pending"])
        self.assertEqual(len(calls), 16)  # two models x four real cases x two evaluations
        ledger = campaign.AdapterLedger(str(self.root / "ledger.jsonl"))
        self.assertIsNone(ledger.latest_pending(campaign.CATEGORY))


if __name__ == "__main__":
    unittest.main()
