"""Learning progress. Inherited ASTRA_* values are cleared, then only the case's switches are set."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "staging" / "evidence_training" / "vendor" / "exact_src"))

import learning_progress as lp  # noqa: E402
import novelty_reward as nov  # noqa: E402
from integrate.apply_learning_progress import apply  # noqa: E402


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class LearningProgressTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = {key: os.environ.get(key) for key in list(os.environ) if key.startswith("ASTRA_")}
        for key in self._saved:
            os.environ.pop(key, None)
        self.out = Path(tempfile.mkdtemp(prefix="lp-apply-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.out, ignore_errors=True))
        self.manifest = apply(self.out)
        self.loop = _load("lp_research_loop", self.out / "patched" / "research_loop.py")
        self.patched_nov = _load("lp_novelty", self.out / "patched" / "novelty_reward.py")

    def tearDown(self) -> None:
        for key in list(os.environ):
            if key.startswith("ASTRA_"):
                os.environ.pop(key, None)
        for key, value in self._saved.items():
            if value is not None:
                os.environ[key] = value

    def _claim(self, claim_id: str) -> dict:
        replay = json.loads((FIXTURES / "progress_replay.json").read_text(encoding="utf-8"))
        return next(row for row in replay["claims"] if row["id"] == claim_id)

    def test_estimator_matches_the_fixtures(self) -> None:
        synthetic = json.loads((FIXTURES / "progress_synthetic.json").read_text(encoding="utf-8"))
        for case in synthetic.values():
            got = lp.walk(case["values"])
            for actual, expected in zip(got, case["series"]):
                self.assertEqual(actual["t"], expected["t"])
                self.assertAlmostEqual(actual["x"], expected["x"], delta=1e-6)
                if expected["pred"] is None:
                    self.assertIsNone(actual["pred"])
                else:
                    self.assertAlmostEqual(actual["pred"], expected["pred"], delta=1e-6)
                if expected["s"] is None:
                    self.assertIsNone(actual["s"])
                else:
                    self.assertAlmostEqual(actual["s"], expected["s"], delta=0.02)
        for claim_id in ("C29", "C14"):
            block = self._claim(claim_id)["quantities"]["dim"]
            got = lp.annotate(block["values"])
            self.assertEqual(got["first_index_predicted_after_warmup3"], block["first_index_predicted_after_warmup3"])
            self.assertAlmostEqual(got["last_s"], block["last_s"], delta=0.02)
            self.assertAlmostEqual(got["last_ratio"], block["last_ratio"], delta=0.02)
        threshold = "0.0" + "5"
        source = (ROOT / "learning_progress.py").read_text(encoding="utf-8")
        self.assertNotIn(threshold, source)
        self.assertNotIn(threshold, Path(__file__).read_text(encoding="utf-8").replace('"0.0" + "5"', ""))

    def test_switches_off_match_today(self) -> None:
        text = self._claim("C29")  # series only; the judge uses the settleability claim text
        settle = json.loads((FIXTURES / "claims_settleability.json").read_text(encoding="utf-8"))
        c29 = next(row for row in settle["claims"] if row["id"] == "C29")
        self.assertIsNone(self.loop.stated_relation(c29["text"]))
        self.assertIsNone(self.loop.judge(c29["text"], {"dim": 1.58123, "drift_from_1.59": 0.0088}))
        left = nov.experiment_body_signature("EXPERIMENT: a | print(box_count_dimension(sierpinski(n_points=2048)))")
        right = nov.experiment_body_signature("EXPERIMENT: a | print(box_count_dimension(sierpinski(n_points=4096)))")
        self.assertNotEqual(left, right)
        self.assertEqual(lp.recall_block({"claim_id": "C29"}, [{"id": "C29", "status": "hypothesis"}]), "")
        claims = [{"id": "C1", "status": "hypothesis"}, {"id": "C2", "status": "hypothesis", "meta": {"carried_across_rotation": True}}]
        self.assertEqual(lp.scoped_open_count(claims, {"claim_id": "C1"}), 2)

    def test_recall_states_numbers_and_does_not_script_a_choice(self) -> None:
        os.environ["ASTRA_LEARNING_PROGRESS"] = "1"
        os.environ["ASTRA_LEARNING_PROGRESS_RECALL"] = "1"
        c29 = self._claim("C29")
        claim = {
            "id": "C29",
            "status": "hypothesis",
            "evidence": [
                {"kind": "experiment", "result": f"dim={value}"}
                for value in c29["quantities"]["dim"]["values"]
            ],
        }
        c14 = self._claim("C14")
        thin = {
            "id": "C14",
            "status": "uncertain",
            "evidence": [{"kind": "experiment", "result": "clean_dim=1.2"}] + [{"kind": "experiment", "result": "ran"}] * 9,
        }
        empty = {"id": "C6", "status": "hypothesis", "evidence": [{"kind": "experiment", "result": "No prior result this cycle."}]}
        text = lp.recall_block({"claim_id": "C29"}, [claim, thin, empty])
        self.assertIn("C29", text)
        self.assertIn("dim", text)
        self.assertIn("8", text)
        self.assertIn("C14", text)
        self.assertIn("C6", text)
        self.assertNotIn("VERIFY, keep measuring, or switch", text)
        self.assertNotIn("you should leave", text.lower())
        (self.out / "prompt.txt").write_text(text + "\n", encoding="utf-8")

    def test_criterion_is_hers_and_migration_does_not_invent_one(self) -> None:
        command = "HYPOTHESIZE: the dimension holds | CRITERION: dim abs_delta_lt 1.59 tol 0.04 | the drift stays inside what I wrote"
        parsed = lp.parse_criterion(command)
        self.assertEqual(parsed["status"], "stated")
        self.assertEqual(parsed["her_words"], "the drift stays inside what I wrote")
        self.assertEqual(lp.parse_criterion("HYPOTHESIZE: a claim with no clause"), {"status": "unknown"})
        os.environ["ASTRA_CLAIM_CRITERION"] = "1"
        self.assertIsNone(self.loop.judge("anything", {"dim": 1.58}, criterion={"status": "unknown"}))
        self.assertEqual(
            self.loop.judge("anything", {"dim": 1.5812}, criterion=parsed),
            "supported",
        )
        self.assertEqual(
            self.loop.judge("anything", {"dim": 1.70}, criterion=parsed),
            "refuted",
        )
        os.environ["ASTRA_CLAIM_CRITERION_MIGRATE"] = "1"
        settle = json.loads((FIXTURES / "claims_settleability.json").read_text(encoding="utf-8"))
        opens = [row for row in settle["claims"] if row.get("status") in {"hypothesis", "uncertain"}]
        self.assertEqual(len(opens), 28)
        for row in opens:
            migrated = lp.migrate_claim(dict(row))
            self.assertEqual(migrated["criterion"], {"status": "unknown"})
            self.assertNotIn("target", migrated["criterion"])
            self.assertNotIn("her_words", migrated["criterion"])
        self.assertIn("no settle criterion", lp.criterion_fact(opens[0] | {"criterion": {"status": "unknown"}}))

    def test_inquiry_scope_counts_only_this_inquiry(self) -> None:
        carried = [
            {"id": f"C{index}", "status": "hypothesis", "meta": {"carried_across_rotation": True}, "text": f"carried {index}"}
            for index in range(1, 29)
        ]
        native = {"id": "C30", "status": "hypothesis", "text": "native question", "meta": {}}
        claims = carried + [native]
        self.assertEqual(lp.scoped_open_count(claims, {"claim_id": "C30"}), 29)
        os.environ["ASTRA_INQUIRY_SCOPE"] = "1"
        self.assertEqual(lp.scoped_open_count(claims, {"claim_id": "C30"}), 1)
        native_rows, other = lp.split_open(claims, {"claim_id": "C30"})
        self.assertEqual([row["id"] for row in native_rows], ["C30"])
        self.assertEqual(len(other), 28)
        omega = (self.out / "patched" / "omega_bridge.py").read_text(encoding="utf-8")
        self.assertIn("ASTRA_INQUIRY_SCOPE", omega)
        self.assertNotIn("ASTRA_ARCHIVE_GRACE", omega[omega.index("ASTRA_INQUIRY_SCOPE"):omega.index("ASTRA_INQUIRY_SCOPE") + 400])

    def test_information_gain_ignores_a_predicted_point_count_change(self) -> None:
        prior = [1.58123, 1.605979, 1.6025, 1.58123]
        predicted = 1.5812
        surprising = 2.4
        self.assertTrue(lp.outcome_novel(prior, predicted))
        os.environ["ASTRA_NOVELTY_INFORMATION_GAIN"] = "1"
        self.assertFalse(lp.outcome_novel(prior, predicted))
        self.assertTrue(lp.outcome_novel(prior, surprising))
        fact = lp.information_gain_fact(prior, predicted)
        self.assertNotIn("point count", fact.lower())
        self.assertNotIn("Vary", fact)
        self.assertIsNone(self.patched_nov.should_block_experiment(
            "EXPERIMENT: verify_n_8192 | print(box_count_dimension(sierpinski(n_points=8192)))",
            [],
            measured={"prior": prior, "value": predicted},
        ))
        os.environ["ASTRA_NOVELTY_IG_BLOCK"] = "1"
        blocked = self.patched_nov.should_block_experiment(
            "EXPERIMENT: verify_n_8192 | print(box_count_dimension(sierpinski(n_points=8192)))",
            [],
            measured={"prior": prior, "value": predicted},
        )
        self.assertIn("surprise", blocked)
        self.assertNotIn("Vary a REAL parameter", blocked)

    def test_moments_use_their_own_dedup_range(self) -> None:
        payload = lp.moment_payload("C29", "dim", [1.58123, 1.605979, 1.6025])
        self.assertTrue(payload["dedup_key"].startswith("tl-lp:"))
        self.assertNotIn("tl-moment:", payload["dedup_key"])
        again = lp.moment_payload("C29", "dim", [1.58123, 1.605979, 1.6025])
        self.assertEqual(payload["dedup_key"], again["dedup_key"])
        outcome = lp.inquiry_outcome(title="C29", claim_ids=["C29"], reason="no real result", next_command="EXPERIMENT: verify_n_4096")
        self.assertTrue(outcome["dedup_key"].startswith("tl-inquiry:"))
        self.assertEqual(outcome["next_command"], "EXPERIMENT: verify_n_4096")
        timeline = (self.out / "patched" / "timeline.py").read_text(encoding="utf-8")
        self.assertIn('"learning_progress", "inquiry_outcome"', timeline)

    def test_rotations_are_not_a_measurement_plateau(self) -> None:
        rotations = json.loads((FIXTURES / "rotations.json").read_text(encoding="utf-8"))
        rows = rotations["rotations"] if isinstance(rotations, dict) else rotations
        self.assertEqual(len(rows), 148)
        families = {}
        for row in rows:
            family = str(row.get("family") or row.get("reason") or "")
            families[family] = families.get(family, 0) + 1
        self.assertEqual(families.get("line of inquiry resolved", 0), 0)
        growth = json.loads((FIXTURES / "paper_claim_growth.json").read_text(encoding="utf-8"))
        archives = growth["archives"] if isinstance(growth, dict) else growth
        self.assertGreaterEqual(len(archives), 132)


if __name__ == "__main__":
    unittest.main()
