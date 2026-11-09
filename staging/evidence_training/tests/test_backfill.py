"""Synthetic exact-join backfill. No live corpus or claim text is read."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import backfill_links  # noqa: E402
import evidence_link  # noqa: E402

RUN = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
ZEROED = "33333333-3333-4333-8333-333333333333"
CLAIM = "the sample changed colour"
JUDGED = "the dimension equals 0"
CONTEXT = "synthetic situation: the sensor named dimension was steady"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _receipt(stdout: str, *, run_id: str, claim_id: str | None, claim_text: str) -> dict:
    source = b"print('dimension = 0')\n"
    digest = hashlib.sha256(source).hexdigest()
    receipt = evidence_link._RECEIPTS.build_execution_receipt(
        source_path="exp.py", source_bytes=source, source_after_sha256=digest,
        argv=["python", "exp.py"], cwd=".", returncode=0, stdout=stdout, stderr="",
        started_at=1.0, completed_at=2.0, run_id=run_id,
    )
    if claim_id is not None:
        receipt = evidence_link._RECEIPTS.bind_execution_receipt(receipt, claim_id, claim_text)
    return receipt


def _arc(receipt: dict, *, context: str = CONTEXT) -> dict:
    return {
        "synthetic": True,
        "arc_id": str(uuid.uuid4()),
        "context": context,
        "final_command": "EXPERIMENT: heat | print('dimension = 0')",
        "outcome": "SUCCESS",
        "state": {"situation": "<efficacy.Situation object at 0xdeadbeef>"},
        "provenance": {
            "verification": "execution_receipt",
            "run_id": receipt["run_id"],
            "measurements": receipt["measurements"],
            "receipt": receipt,
            "receipt_sha256": receipt["receipt_sha256"],
        },
    }


class BackfillTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.runs = self.directory / "runs"
        self.runs.mkdir()
        self.zeroed = self.directory / "zeroed.json"
        self.zeroed.write_text(json.dumps({"run_id": [ZEROED]}), encoding="utf-8")
        self.denylist = self.directory / "deny.json"
        self.denylist.write_text(json.dumps({
            "heldout_run_id": [OTHER],
            "heldout_claim_run": [],
            "heldout_prompt_sha256": [],
            "prompt_sha256": [],
            "run_id": [],
            "claim_run": [],
        }), encoding="utf-8")

    def _write_run(self, receipt: dict) -> None:
        (self.runs / f"{receipt['run_id']}.json").write_text(
            json.dumps({"execution_receipt": receipt, "synthetic": True}), encoding="utf-8",
        )

    def test_exact_joins_label_measurement_and_leave_inputs_unchanged(self) -> None:
        bound = _receipt("dimension=0\n", run_id=RUN, claim_id="C1", claim_text=JUDGED)
        unbound = _receipt("dimension=1\n", run_id=OTHER, claim_id=None, claim_text=CLAIM)
        zeroed = _receipt("box_dim=-0.3\n", run_id=ZEROED, claim_id="C1", claim_text=JUDGED)
        self._write_run(bound)
        self._write_run(unbound)
        self._write_run(zeroed)
        claims = {
            "claims": [
                {
                    "id": "C1",
                    "text": JUDGED,
                    "evidence": [{
                        "kind": "experiment",
                        "provenance": {"run_id": OTHER, "claim_sha256": _sha(CLAIM)},
                    }],
                },
                {"id": "C2", "text": CLAIM, "evidence": []},
            ],
        }
        # The unbound run is cited from C1's evidence, but that claim's text hash is JUDGED, not CLAIM.
        # Point the unique evidence at C2, whose text hash matches.
        claims["claims"][0]["evidence"] = []
        claims["claims"][1]["evidence"] = [{
            "kind": "experiment",
            "provenance": {"run_id": OTHER, "claim_sha256": _sha(CLAIM)},
        }]
        corpus = self.directory / "corpus.jsonl"
        claims_path = self.directory / "claims.json"
        corpus.write_text(
            "".join(json.dumps(row) + "\n" for row in (_arc(bound), _arc(unbound), _arc(zeroed))),
            encoding="utf-8",
        )
        claims_path.write_text(json.dumps(claims), encoding="utf-8")
        before = (corpus.read_bytes(), claims_path.read_bytes(), (self.runs / f"{RUN}.json").read_bytes())
        summary = backfill_links.plan(
            str(corpus), str(claims_path), str(self.runs),
            denylist_path=str(self.denylist), zeroed_path=str(self.zeroed),
        )
        self.assertFalse(summary["refused"])
        self.assertEqual(summary["accepted"], 1)
        self.assertEqual(summary["reasons"].get("heldout"), 1)
        self.assertEqual(summary["reasons"].get("zeroed_run"), 1)
        link = summary["links"][0]
        self.assertEqual(link["run_id"], RUN)
        self.assertEqual(link["provenance"], "backfill")
        self.assertEqual(link["train_as"], "judged")
        self.assertEqual(link["caller_verdict"], "supported")
        self.assertFalse(link["ground_truth"])
        self.assertEqual(link["units"], {})
        self.assertEqual(link["artifact_ref"], f"paper/artifacts/runs/{RUN}.json")
        self.assertEqual((corpus.read_bytes(), claims_path.read_bytes(), (self.runs / f"{RUN}.json").read_bytes()), before)
        # Drop the denylist so the unique evidence join is kept, and it stays a measurement record.
        open_summary = backfill_links.plan(
            str(corpus), str(claims_path), str(self.runs), zeroed_path=str(self.zeroed),
        )
        kinds = {item["run_id"]: item["train_as"] for item in open_summary["links"]}
        self.assertEqual(kinds[RUN], "judged")
        self.assertEqual(kinds[OTHER], "measurement")
        self.assertNotIn(ZEROED, kinds)
        out = self.directory / "links.jsonl"
        backfill_links.write_links(open_summary, str(out), [str(corpus), str(claims_path), str(self.runs)])
        with self.assertRaises(backfill_links.BackfillError):
            backfill_links.write_links(open_summary, str(out), [str(corpus), str(claims_path), str(self.runs)])
        with self.assertRaises(backfill_links.BackfillError):
            backfill_links.write_links(open_summary, str(self.runs / "extra.jsonl"), [str(corpus), str(claims_path), str(self.runs)])
        trained = evidence_link.load_training_pairs(str(corpus), links_path=str(out))
        by_run = {pair["run_id"]: pair for pair in trained["pairs"]}
        self.assertIn("JUDGEMENT: supported source=research_loop.judge ground_truth=false", by_run[RUN]["completion"])
        self.assertNotIn("JUDGEMENT:", by_run[OTHER]["completion"])
        self.assertIn("TARGET: measurement_record", by_run[OTHER]["completion"])
        self.assertIn("MEASUREMENT: dimension=1", by_run[OTHER]["completion"])
        self.assertEqual(by_run[OTHER]["prompt"], CONTEXT)
        self.assertNotIn("object at", by_run[OTHER]["prompt"])
        self.assertNotIn(ZEROED, by_run)

    def test_ambiguous_and_unequal_measurements_are_not_joined(self) -> None:
        receipt = _receipt("dimension=0\n", run_id=RUN, claim_id="C1", claim_text=JUDGED)
        self._write_run(receipt)
        other = json.loads((self.runs / f"{RUN}.json").read_text(encoding="utf-8"))
        other["execution_receipt"]["measurements"] = {"dimension": 9}
        mismatched = self.directory / "bad-runs"
        mismatched.mkdir()
        (mismatched / f"{RUN}.json").write_text(json.dumps(other), encoding="utf-8")
        corpus = self.directory / "corpus.jsonl"
        claims_path = self.directory / "claims.json"
        row = _arc(receipt)
        corpus.write_text(json.dumps(row) + "\n" + json.dumps(row) + "\n", encoding="utf-8")
        claims_path.write_text(json.dumps({"claims": [{"id": "C1", "text": JUDGED, "evidence": []}]}), encoding="utf-8")
        ambiguous = backfill_links.plan(
            str(corpus), str(claims_path), str(self.runs), zeroed_path=str(self.zeroed),
        )
        self.assertEqual(ambiguous["accepted"], 0)
        self.assertEqual(ambiguous["reasons"].get("ambiguous_join"), 1)
        corpus.write_text(json.dumps(row) + "\n", encoding="utf-8")
        unequal = backfill_links.plan(
            str(corpus), str(claims_path), str(mismatched), zeroed_path=str(self.zeroed),
        )
        self.assertEqual(unequal["accepted"], 0)
        self.assertEqual(unequal["reasons"].get("wrong_value"), 1)

    def test_dry_run_refuses_without_zeroed_runs_and_writes_nothing(self) -> None:
        corpus = self.directory / "corpus.jsonl"
        claims_path = self.directory / "claims.json"
        corpus.write_text("", encoding="utf-8")
        claims_path.write_text(json.dumps({"claims": []}), encoding="utf-8")
        refused = backfill_links.plan(str(corpus), str(claims_path), str(self.runs))
        self.assertTrue(refused["refused"])
        self.assertFalse(refused["writes"])
        self.assertIn("ZEROED_RUNS", refused["reason"])
        proc = subprocess.run(
            [
                sys.executable, str(ROOT / "backfill_links.py"),
                "--corpus", str(corpus), "--claims", str(claims_path), "--runs", str(self.runs),
                "--zeroed-runs", str(self.zeroed), "--dry-run",
            ],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = json.loads(proc.stdout)
        self.assertFalse(got["writes"])
        self.assertFalse(got["refused"])
        self.assertFalse((self.directory / "links.jsonl").exists())
