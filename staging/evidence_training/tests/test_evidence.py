"""Synthetic acceptance tests for the evidence-to-training join.

Fixtures are labelled synthetic. No corpus, log, or prompt text from the live
tree is read. atomic_io was not in the handoff, so the harvest test installs a
replace double and does not import the checkout's atomic_io.py.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import evidence_link  # noqa: E402
from integrate.apply_staged_evidence import apply_staged, rollback_staged  # noqa: E402

RUN = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
CLAIM = "the dimension equals 0"
CONTEXT = "synthetic situation: the room was cold and the sensor was named dimension"
COMMAND = "EXPERIMENT: heat | print('dimension = 0')"
REF = f"paper/artifacts/runs/{RUN}.json"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _receipt(stdout: str, *, run_id: str = RUN, returncode: int = 0, claim_id: str | None = "C1",
             claim_text: str = CLAIM) -> dict:
    source = b"print('dimension = 0')\n"
    digest = hashlib.sha256(source).hexdigest()
    receipt = evidence_link._RECEIPTS.build_execution_receipt(
        source_path="exp.py", source_bytes=source, source_after_sha256=digest,
        argv=["python", "exp.py"], cwd=".", returncode=returncode, stdout=stdout, stderr="",
        started_at=1.0, completed_at=2.0, run_id=run_id,
    )
    if claim_id is not None and returncode == 0:
        receipt = evidence_link._RECEIPTS.bind_execution_receipt(receipt, claim_id, claim_text)
    return receipt


def _arc(receipt: dict, *, context: str = CONTEXT, outcome: str = "SUCCESS", units: dict | None = None,
         arc_id: str | None = None) -> dict:
    return {
        "synthetic": True,
        "arc_id": arc_id or str(uuid.uuid4()),
        "context": context,
        "final_command": COMMAND,
        "outcome": outcome,
        "advantage": 0.0,
        "verdict": "execution_succeeded",
        "claim_status": "unverified",
        "state": {},
        "provenance": {
            "verification": "execution_receipt",
            "run_id": receipt.get("run_id"),
            "measurements": receipt.get("measurements"),
            "receipt": receipt,
            "receipt_sha256": receipt.get("receipt_sha256"),
            "measurement_units": units or {},
        },
    }


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


class CharTok:
    eos_token_id = 0

    def apply_chat_template(self, messages, tokenize, add_generation_prompt=False):
        text = "\n".join(item["role"] + ":" + item["content"] for item in messages)
        if add_generation_prompt:
            text += "\nassistant:"
        return [ord(ch) for ch in text] if tokenize else text

    def __call__(self, text, add_special_tokens=False):
        del add_special_tokens
        return [ord(ch) for ch in text]

    def decode(self, ids):
        return "".join(chr(item) for item in ids)


class EvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env = os.environ.copy()
        os.environ["ASTRA_HER_COMMAND_LANDS"] = "0"
        os.environ["ASTRA_RECORD_BINDS_RUN"] = "0"
        os.environ["ASTRA_LABELLED_MEASUREMENTS"] = "0"
        os.environ.pop("ASTRA_EVIDENCE_TRAIN", None)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self._restore)

    def _restore(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)

    def _dir(self) -> Path:
        return Path(self.tmp.name)

    def _join(self, arc: dict, link_result: str, *, claim_id: str = "C1", claim_text: str = CLAIM,
              verdict: str | None = "supported", units: dict | None = None, kind: str = "numeric",
              observation: str = "", context_sha256: str = "") -> dict:
        directory = self._dir() / uuid.uuid4().hex
        directory.mkdir()
        corpus = directory / "corpus.jsonl"
        links = directory / "links.jsonl"
        quarantine = directory / "quarantine.jsonl"
        before = corpus.read_bytes() if corpus.is_file() else None
        _write_jsonl(corpus, [arc])
        if before is None:
            before = corpus.read_bytes()
        os.environ["ASTRA_EVIDENCE_LINKS"] = str(links)
        os.environ["ASTRA_EVIDENCE_QUARANTINE"] = str(quarantine)
        noted = evidence_link.note_from_record(
            arc["provenance"], claim_id, claim_text, link_result, verdict,
            artifact_ref=REF if arc["provenance"].get("run_id") == RUN else f"paper/artifacts/runs/{arc['provenance'].get('run_id')}.json",
            units=units, kind=kind, observation=observation, context_sha256=context_sha256,
        )
        self.assertEqual(corpus.read_bytes(), before)
        got = evidence_link.load_training_pairs(str(corpus), links_path=str(links), min_adv=10)
        got["noted"] = noted
        got["corpus"] = corpus
        got["links"] = links
        return got

    def test_validated_zero_keeps_exact_reference_and_unit(self) -> None:
        arc = _arc(_receipt("dimension=0\n"), units={"dimension": "m"})
        got = self._join(arc, "dimension=0", units={"dimension": "m"})
        self.assertEqual(len(got["pairs"]), 1)
        pair = got["pairs"][0]
        self.assertEqual(pair["prompt"], CONTEXT)
        for marker in (f"CLAIM: C1", f"RUN: {RUN}", f"RESULT_REF: {REF}", "MEASUREMENT: dimension=0 unit=m"):
            self.assertIn(marker, pair["completion"])
            self.assertIn(marker, pair["evidence_markers"])
        self.assertIn("JUDGEMENT: supported source=research_loop.judge ground_truth=false", pair["completion"])
        self.assertNotIn("<", pair["prompt"])
        self.assertNotIn("object at", pair["prompt"])
        reasons = {row["reason"] for row in got["quarantine"]}
        self.assertNotIn("no_data", reasons)
        self.assertNotIn("not_success", reasons)

    def test_unbound_harvest_receipt_accepts_the_later_claim(self) -> None:
        receipt = _receipt("dimension=0\n", claim_id=None)
        self.assertIsNone(receipt["claim_binding"])
        got = self._join(_arc(receipt), "dimension=0")
        self.assertEqual(len(got["pairs"]), 1)
        self.assertIn("CLAIM: C1", got["pairs"][0]["completion"])
        self.assertIn("unit=unavailable", got["pairs"][0]["completion"])

    def test_rejection_matrix(self) -> None:
        cases = {
            "wrong_run": lambda: self._join(_arc(_receipt("dimension=0\n", run_id=OTHER)), "dimension=0"),
            "wrong_claim": lambda: self._join(_arc(_receipt("dimension=0\n")), "dimension=0", claim_id="C2",
                                              claim_text="the dimension equals 0"),
            "wrong_value": lambda: self._join(_arc(_receipt("dimension=0\n")), "dimension=1"),
            "wrong_name": lambda: self._join(_arc(_receipt("dimension=0\n")), "other=0"),
            "wrong_unit": lambda: self._join(_arc(_receipt("dimension=0\n"), units={"dimension": "m"}),
                                            "dimension=0", units={"dimension": "s"}),
            "no_data": lambda: self._join(_arc(_receipt("\n")), ""),
            "not_success": lambda: self._join(_arc(_receipt("dimension=0\n", returncode=1, claim_id=None)),
                                              "dimension=0"),
            "held": lambda: self._join(_arc(_receipt("dimension=0\n"), outcome="SUCCESS but self-review REVISE"),
                                       "dimension=0"),
            "stale_context": lambda: self._join(
                _arc(_receipt("dimension=0\n"), context="<Handle object at 0xdeadbeef>"), "dimension=0"),
        }
        # wrong_run's arc uses OTHER, and the helper writes REF from that run.
        # The link run id comes from the arc, so it joins. Build an explicit mismatch.
        cases["wrong_run"] = lambda: self._wrong_run()
        for reason, build in cases.items():
            with self.subTest(reason=reason):
                got = build()
                self.assertEqual(got["pairs"], [])
                self.assertIn(reason, {row["reason"] for row in got["quarantine"]})

    def _wrong_run(self) -> dict:
        arc = _arc(_receipt("dimension=0\n"))
        directory = self._dir() / "wrong-run"
        directory.mkdir()
        corpus = directory / "corpus.jsonl"
        links = directory / "links.jsonl"
        _write_jsonl(corpus, [arc])
        _write_jsonl(links, [{
            "type": "evidence_link",
            "link_id": "synthetic-wrong-run",
            "run_id": OTHER,
            "claim_id": "C1",
            "claim_text": CLAIM,
            "artifact_ref": f"paper/artifacts/runs/{OTHER}.json",
            "result": "dimension=0",
            "measurements": {"dimension": 0},
            "units": {},
            "kind": "numeric",
        }])
        return evidence_link.load_training_pairs(str(corpus), links_path=str(links))

    def test_refutation_is_labelled_and_not_ground_truth(self) -> None:
        claim = "the dimension equals 5"
        got = self._join(_arc(_receipt("dimension=0\n", claim_text=claim)), "dimension=0",
                         claim_text=claim, verdict="supported")
        self.assertEqual(len(got["pairs"]), 1)
        text = got["pairs"][0]["completion"]
        self.assertIn("JUDGEMENT: refuted source=research_loop.judge ground_truth=false", text)
        self.assertIn("CALLER_JUDGEMENT: supported source=caller ground_truth=false", text)
        self.assertEqual(got["pairs"][0]["ground_truth"], "false")

    def test_nonnumeric_is_explicit_and_not_false(self) -> None:
        receipt = _receipt("the sample turned blue\n", claim_text="the colour changed")
        got = self._join(
            _arc(receipt), "", claim_text="the colour changed", verdict=None, kind="nonnumeric",
            observation="the sample turned blue",
        )
        self.assertEqual(len(got["pairs"]), 1)
        text = got["pairs"][0]["completion"]
        self.assertIn("NONNUMERIC: execution_succeeded", text)
        self.assertNotIn("MEASUREMENT:", text)
        self.assertNotIn("refuted", text)
        self.assertNotIn("supported", text)

    def test_pending_duplicate_dedup_late_verdict_and_idempotence(self) -> None:
        receipt = _receipt("dimension=0\n")
        arc = _arc(receipt)
        directory = self._dir()
        corpus = directory / "corpus.jsonl"
        links = directory / "links.jsonl"
        links.write_text("", encoding="utf-8")
        _write_jsonl(corpus, [arc])
        pending = evidence_link.load_training_pairs(str(corpus), links_path=str(links))
        self.assertEqual(pending["pairs"], [])
        self.assertIn("pending_verdict", {row["reason"] for row in pending["quarantine"]})
        before = corpus.read_bytes()
        os.environ["ASTRA_EVIDENCE_LINKS"] = str(links)
        first = evidence_link.note_from_record(
            arc["provenance"], "C1", CLAIM, "dimension=0", "supported", artifact_ref=REF,
        )
        second = evidence_link.note_from_record(
            arc["provenance"], "C1", CLAIM, "dimension=0", "supported", artifact_ref=REF,
        )
        self.assertEqual(first["status"], "linked")
        self.assertEqual(second["status"], "duplicate")
        self.assertEqual(corpus.read_bytes(), before)
        self.assertEqual(sum(1 for line in links.read_text(encoding="utf-8").splitlines() if line.strip()), 1)
        linked = evidence_link.load_training_pairs(str(corpus), links_path=str(links))
        self.assertEqual(len(linked["pairs"]), 1)
        doubled = links.read_text(encoding="utf-8") + links.read_text(encoding="utf-8")
        links.write_text(doubled, encoding="utf-8")
        deduped = evidence_link.load_training_pairs(str(corpus), links_path=str(links))
        self.assertEqual(len(deduped["pairs"]), 1)
        evidence_link.note_from_record(
            arc["provenance"], "C1", CLAIM, "dimension=1", "refuted", artifact_ref=REF,
        )
        conflicted = evidence_link.load_training_pairs(str(corpus), links_path=str(links))
        self.assertEqual(conflicted["pairs"], [])
        self.assertIn("duplicate_conflict", {row["reason"] for row in conflicted["quarantine"]})
        same = _arc(receipt, arc_id=arc["arc_id"])
        other = _arc(receipt, arc_id=arc["arc_id"])
        _write_jsonl(corpus, [same, other])
        duplicated = evidence_link.load_training_pairs(str(corpus), links_path="")
        self.assertIn("duplicate_id", {row["reason"] for row in duplicated["quarantine"]})
        _write_jsonl(corpus, [arc, _arc(_receipt("dimension=0\n", run_id=OTHER))])
        # two different runs are fine; the same run twice is ambiguous
        twin = _arc(_receipt("dimension=0\n"))
        _write_jsonl(corpus, [arc, twin])
        ambiguous = evidence_link.load_training_pairs(str(corpus), links_path="")
        self.assertIn("ambiguous_join", {row["reason"] for row in ambiguous["quarantine"]})

    def test_denylist_and_heldout_are_hashes_only(self) -> None:
        example = json.loads((ROOT / "denylist.example.json").read_text(encoding="utf-8"))
        self.assertEqual(example["prompt_sha256"], [])
        self.assertEqual(example["heldout_prompt_sha256"], [])
        self.assertEqual(example["claim_run"], [])
        self.assertEqual(example["heldout_claim_run"], [])
        self.assertNotIn(CONTEXT, json.dumps(example))
        arc = _arc(_receipt("dimension=0\n"))
        directory = self._dir()
        corpus = directory / "corpus.jsonl"
        links = directory / "links.jsonl"
        deny = directory / "deny.json"
        _write_jsonl(corpus, [arc])
        os.environ["ASTRA_EVIDENCE_LINKS"] = str(links)
        evidence_link.note_from_record(arc["provenance"], "C1", CLAIM, "dimension=0", None, artifact_ref=REF)
        deny.write_text(json.dumps({
            "prompt_sha256": [_sha(CONTEXT)],
            "run_id": [],
            "heldout_prompt_sha256": [],
            "heldout_run_id": [],
        }), encoding="utf-8")
        blocked = evidence_link.load_training_pairs(str(corpus), links_path=str(links), denylist_path=str(deny))
        self.assertEqual(blocked["pairs"], [])
        self.assertIn("denylist", {row["reason"] for row in blocked["quarantine"]})
        deny.write_text(json.dumps({
            "prompt_sha256": [],
            "run_id": [],
            "heldout_prompt_sha256": [_sha(CONTEXT)],
            "heldout_run_id": [RUN],
        }), encoding="utf-8")
        held = evidence_link.load_training_pairs(str(corpus), links_path=str(links), denylist_path=str(deny))
        self.assertEqual(held["pairs"], [])
        self.assertIn("heldout", {row["reason"] for row in held["quarantine"]})

    def test_identity_exclusion_binds_context_shapes_and_not_another_run(self) -> None:
        short = "synthetic short context"
        wrapped = "SYNTHETIC HEADER\n\n" + short + "\n\nfooter"
        full_prompt = "synthetic full architect prompt\n" + ("line of prompt\n" * 40) + short
        other_claim = "the dimension equals 7"
        receipt_a = _receipt("dimension=0\n")
        receipt_b = _receipt("dimension=7\n", run_id=OTHER, claim_text=other_claim)
        arc_short = _arc(receipt_a, context=short)
        arc_wrapped = _arc(receipt_a, context=wrapped)
        arc_other = _arc(receipt_b, context=short)
        directory = self._dir() / "identity"
        directory.mkdir()
        links = directory / "links.jsonl"
        os.environ["ASTRA_EVIDENCE_LINKS"] = str(links)
        evidence_link.note_from_record(
            arc_short["provenance"], "C1", CLAIM, "dimension=0", "supported", artifact_ref=REF,
        )
        evidence_link.note_from_record(
            arc_other["provenance"], "C1", other_claim, "dimension=7", "supported",
            artifact_ref=f"paper/artifacts/runs/{OTHER}.json",
        )
        hash_only = directory / "full-prompt.json"
        hash_only.write_text(json.dumps({
            "heldout_prompt_sha256": [_sha(full_prompt)],
            "prompt_sha256": [],
            "run_id": [],
            "heldout_run_id": [],
            "claim_run": [],
            "heldout_claim_run": [],
        }), encoding="utf-8")
        short_path = directory / "short.jsonl"
        wrapped_path = directory / "wrapped.jsonl"
        mixed_path = directory / "mixed.jsonl"
        _write_jsonl(short_path, [arc_short])
        _write_jsonl(wrapped_path, [arc_wrapped])
        _write_jsonl(mixed_path, [arc_short, arc_other])
        untouched = evidence_link.load_training_pairs(
            str(short_path), links_path=str(links), denylist_path=str(hash_only),
        )
        self.assertEqual(len(untouched["pairs"]), 1)
        self.assertEqual(untouched["pairs"][0]["run_id"], RUN)
        identity = directory / "claim-run.json"
        identity.write_text(json.dumps({
            "heldout_prompt_sha256": [_sha(full_prompt)],
            "prompt_sha256": [],
            "run_id": [],
            "heldout_run_id": [],
            "claim_run": [],
            "heldout_claim_run": [{"claim_id": "C1", "run_id": RUN}],
        }), encoding="utf-8")
        for path in (short_path, wrapped_path):
            excluded = evidence_link.load_training_pairs(
                str(path), links_path=str(links), denylist_path=str(identity),
            )
            self.assertEqual(excluded["pairs"], [])
            self.assertIn("heldout", {row["reason"] for row in excluded["quarantine"]})
        kept = evidence_link.load_training_pairs(
            str(mixed_path), links_path=str(links), denylist_path=str(identity),
        )
        self.assertEqual([pair["run_id"] for pair in kept["pairs"]], [OTHER])
        text = kept["pairs"][0]["completion"]
        self.assertIn(f"RUN: {OTHER}", text)
        self.assertIn("MEASUREMENT: dimension=7", text)
        self.assertNotIn(f"RUN: {RUN}", text)
        self.assertNotIn("dimension=0", text)
        self.assertIn("ground_truth=false", text)
        open_pairs = evidence_link.load_training_pairs(str(mixed_path), links_path=str(links))
        self.assertEqual(sorted(pair["run_id"] for pair in open_pairs["pairs"]), sorted([RUN, OTHER]))
        os.environ["ASTRA_EVIDENCE_DENYLIST"] = str(identity)
        try:
            sleep_kept = evidence_link.receive_sleep_pairs(open_pairs["pairs"])
        finally:
            os.environ.pop("ASTRA_EVIDENCE_DENYLIST", None)
        self.assertEqual([pair["run_id"] for pair in sleep_kept], [OTHER])
        out = Path(tempfile.mkdtemp(prefix="evidence-identity-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(out, ignore_errors=True))
        apply_staged(out)
        namespace = _functions(
            out / "patched" / "tools" / "adapter_train.py",
            {"_receipt_pairs_on", "_set_field", "_receipt_pair", "load_corpus"},
        )
        os.environ["ASTRA_EVIDENCE_TRAIN"] = "1"
        os.environ["ASTRA_EVIDENCE_DENYLIST"] = str(identity)
        os.environ["ASTRA_EVIDENCE_LINKS"] = str(links)
        try:
            trained = namespace["load_corpus"](str(mixed_path))
        finally:
            os.environ.pop("ASTRA_EVIDENCE_TRAIN", None)
            os.environ.pop("ASTRA_EVIDENCE_DENYLIST", None)
        self.assertEqual([pair["run_id"] for pair in trained], [OTHER])
        sleep_source = (out / "patched" / "tools" / "sleep_train_8b.py").read_text(encoding="utf-8")
        self.assertIn("receive_sleep_pairs", sleep_source)

    def test_pending_and_unknown_are_not_targets(self) -> None:
        arc = _arc(_receipt("dimension=0\n"))
        for verdict in ("pending", "unknown"):
            with self.subTest(verdict=verdict):
                got = self._join(arc, "dimension=0", verdict=verdict)
                self.assertEqual(got["pairs"], [])
                self.assertIn("pending_verdict", {row["reason"] for row in got["quarantine"]})

    def test_dry_run_counts_without_writing_or_training(self) -> None:
        short = "synthetic short context"
        other_claim = "the dimension equals 7"
        arc_short = _arc(_receipt("dimension=0\n"), context=short)
        arc_other = _arc(_receipt("dimension=7\n", run_id=OTHER, claim_text=other_claim), context=short)
        pending = _arc(_receipt("dimension=0\n", run_id="33333333-3333-4333-8333-333333333333"), context="synthetic pending")
        directory = self._dir() / "dry"
        directory.mkdir()
        corpus = directory / "corpus.jsonl"
        links = directory / "links.jsonl"
        denylist = directory / "denylist.json"
        quarantine = directory / "quarantine.jsonl"
        _write_jsonl(corpus, [arc_short, arc_other, pending])
        os.environ["ASTRA_EVIDENCE_LINKS"] = str(links)
        evidence_link.note_from_record(
            arc_short["provenance"], "C1", CLAIM, "dimension=0", "supported", artifact_ref=REF,
        )
        evidence_link.note_from_record(
            arc_other["provenance"], "C1", other_claim, "dimension=7", "supported",
            artifact_ref=f"paper/artifacts/runs/{OTHER}.json",
        )
        denylist.write_text(json.dumps({
            "heldout_run_id": [RUN],
            "heldout_claim_run": [],
            "heldout_prompt_sha256": [],
            "prompt_sha256": [],
            "run_id": [],
            "claim_run": [],
        }), encoding="utf-8")
        before = {
            "corpus": corpus.read_bytes(),
            "links": links.read_bytes(),
            "denylist": denylist.read_bytes(),
        }
        env_before = os.environ.copy()
        os.environ["ASTRA_EVIDENCE_QUARANTINE"] = str(quarantine)
        summary = evidence_link.dry_run_summary(
            str(corpus), links_path=str(links), denylist_path=str(denylist),
        )
        self.assertFalse(quarantine.exists())
        self.assertEqual(corpus.read_bytes(), before["corpus"])
        self.assertEqual(links.read_bytes(), before["links"])
        self.assertEqual(denylist.read_bytes(), before["denylist"])
        self.assertEqual(os.environ["ASTRA_EVIDENCE_QUARANTINE"], str(quarantine))
        self.assertFalse(summary["training"])
        self.assertEqual(summary["accepted"], 1)
        self.assertEqual(summary["accepted_runs"], [OTHER])
        self.assertGreaterEqual(summary["reasons"].get("heldout", 0), 1)
        self.assertGreaterEqual(summary["reasons"].get("pending_verdict", 0), 1)
        os.environ.clear()
        os.environ.update(env_before)
        env = os.environ.copy()
        env["ASTRA_EVIDENCE_QUARANTINE"] = str(quarantine)
        proc = subprocess.run(
            [
                sys.executable, str(ROOT / "evidence_link.py"), "dry-run",
                "--corpus", str(corpus), "--links", str(links), "--denylist", str(denylist),
            ],
            check=False, capture_output=True, text=True, env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertNotIn("torch", proc.stdout)
        got = json.loads(proc.stdout)
        self.assertEqual(got["accepted"], 1)
        self.assertEqual(got["accepted_runs"], [OTHER])
        self.assertFalse(got["training"])
        self.assertFalse(quarantine.exists())
        self.assertEqual(corpus.read_bytes(), before["corpus"])
        self.assertEqual(links.read_bytes(), before["links"])

    def test_stale_context_hash_and_missing_ids(self) -> None:
        arc = _arc(_receipt("dimension=0\n"))
        got = self._join(arc, "dimension=0", context_sha256="0" * 64)
        self.assertEqual(got["pairs"], [])
        self.assertIn("stale_context", {row["reason"] for row in got["quarantine"]})
        missing = _arc(_receipt("dimension=0\n"))
        missing["provenance"]["run_id"] = None
        directory = self._dir() / "missing"
        directory.mkdir()
        corpus = directory / "corpus.jsonl"
        _write_jsonl(corpus, [missing])
        got = evidence_link.load_training_pairs(str(corpus), links_path=str(directory / "no-links.jsonl"))
        self.assertIn("missing_id", {row["reason"] for row in got["quarantine"]})
        noted = evidence_link.note_from_record(
            {"run_id": RUN, "measurements": {"dimension": 0}}, "", CLAIM, "dimension=0", None,
            links_path=str(directory / "links.jsonl"),
        )
        self.assertEqual(noted["status"], "quarantine")
        self.assertEqual(noted["row"]["reason"], "missing_id")

    def test_truncation_and_answer_only_supervision(self) -> None:
        arc = _arc(_receipt("dimension=0\n"), units={"dimension": "m"})
        got = self._join(arc, "dimension=0", units={"dimension": "m"})
        pair = got["pairs"][0]
        tok = CharTok()
        prefix = tok(pair["prompt"])
        full = prefix + tok(pair["completion"])
        labels = evidence_link.answer_only_labels(prefix, full)
        self.assertEqual(labels[:len(prefix)], [-100] * len(prefix))
        self.assertTrue(evidence_link.labelled_ids_keep_target(pair, full, labels, tok))
        short = prefix + tok(pair["completion"])[:8]
        short_labels = evidence_link.answer_only_labels(prefix, short)
        self.assertFalse(evidence_link.labelled_ids_keep_target(pair, short, short_labels, tok))
        fitted = evidence_link.load_training_pairs(
            str(got["corpus"]), links_path=str(got["links"]), max_seq=8, tokenize=tok,
        )
        self.assertEqual(fitted["pairs"], [])
        self.assertIn("truncated_target", {row["reason"] for row in fitted["quarantine"]})
        sidecar = dict(pair)
        sidecar["completion"] = COMMAND
        sidecar["evidence_sidecar"] = pair["completion"]
        self.assertEqual(evidence_link.receive_sleep_pairs([sidecar]), [])
        self.assertFalse(evidence_link.labelled_ids_keep_target(sidecar, full, labels, tok))
        frozen = self._dir() / "pairs.jsonl"
        with frozen.open("w", encoding="utf-8") as handle:
            handle.write(json.dumps({"prompt": pair["prompt"], "completion": pair["completion"]}) + "\n")
        saved = json.loads(frozen.read_text(encoding="utf-8"))
        self.assertIn(f"RESULT_REF: {REF}", saved["completion"])
        self.assertNotIn("evidence_markers", saved)

    def test_situation_text_rejects_object_repr(self) -> None:
        class Handle:
            text = "synthetic situation text"

        self.assertEqual(evidence_link.situation_text(Handle()), "synthetic situation text")
        self.assertIsNone(evidence_link.situation_text(object()))
        self.assertTrue(evidence_link.context_is_placeholder("<Handle object at 0x1>"))

        class Situation:
            stuck = False
            momentum = "steady"
            error_freq = "low"
            regime = "nominal"

        serialised = evidence_link.serialise_situation(Situation())
        self.assertEqual(serialised, "stuck=0|momentum=steady|error_freq=low|regime=nominal")
        self.assertNotIn("object at", serialised or "")
        truncated = "<efficacy.Situation object at 0x00000123456789"
        self.assertTrue(evidence_link.context_is_placeholder(truncated))

    def test_object_repr_situation_is_absent_when_context_is_valid(self) -> None:
        arc = _arc(_receipt("dimension=0\n"))
        arc["state"] = {"situation": "<efficacy.Situation object at 0xdeadbeef>"}
        got = self._join(arc, "dimension=0")
        self.assertEqual(len(got["pairs"]), 1)
        self.assertEqual(got["pairs"][0]["prompt"], CONTEXT)
        self.assertNotIn("object at", got["pairs"][0]["prompt"])
        self.assertNotIn("object at", got["pairs"][0]["completion"])

    def test_patched_readers_and_legacy_switch(self) -> None:
        out = Path(tempfile.mkdtemp(prefix="evidence-apply-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(out, ignore_errors=True))
        apply_staged(out)
        patched_train = (out / "patched" / "tools" / "adapter_train.py").read_text(encoding="utf-8")
        patched_sleep = (out / "patched" / "tools" / "sleep_train_8b.py").read_text(encoding="utf-8")
        patched_bridge = (out / "patched" / "omega_bridge.py").read_text(encoding="utf-8")
        patched_exec = (out / "patched" / "dream_exec.py").read_text(encoding="utf-8")
        self.assertIn("evidence_link", patched_train)
        self.assertIn("labelled_ids_keep_target", patched_train)
        self.assertIn("receive_sleep_pairs", patched_sleep)
        self.assertIn("labelled_ids_keep_target", patched_sleep)
        self.assertIn("serialise_situation", patched_bridge)
        self.assertIn("str(sit)[:120]", patched_bridge)
        self.assertIn("note_from_record", patched_exec)
        self.assertIn("result[:60]", patched_exec)
        arc = _arc(_receipt("dimension=0\n"), units={"dimension": "m"})
        corpus = self._dir() / "reader.jsonl"
        links = self._dir() / "reader-links.jsonl"
        _write_jsonl(corpus, [arc])
        os.environ["ASTRA_EVIDENCE_LINKS"] = str(links)
        evidence_link.note_from_record(
            arc["provenance"], "C1", CLAIM, "dimension=0", "supported", artifact_ref=REF,
            units={"dimension": "m"},
        )
        namespace = _functions(out / "patched" / "tools" / "adapter_train.py",
                               {"_receipt_pairs_on", "_set_field", "_receipt_pair", "load_corpus"})
        os.environ["ASTRA_EVIDENCE_TRAIN"] = "1"
        trained = namespace["load_corpus"](str(corpus), min_adv=10)
        self.assertEqual(len(trained), 1)
        self.assertIn(f"RESULT_REF: {REF}", trained[0]["completion"])
        self.assertIn("MEASUREMENT: dimension=0 unit=m", trained[0]["completion"])
        os.environ["ASTRA_EVIDENCE_TRAIN"] = "0"
        self.assertIn('pairs.append({"prompt": ctx, "completion": cmd})', patched_train)
        legacy_path = self._dir() / "legacy.jsonl"
        _write_jsonl(legacy_path, [{
            "synthetic": True,
            "advantage": 0.2,
            "verdict": "confirmed",
            "context": "synthetic legacy context",
            "final_command": "READ: notes.txt",
        }])
        # The checkout's corpus.py is the stale backup. Block it so this asserts
        # the off-switch branch, which keeps the pair when that import fails.
        blocked = sys.modules.get("corpus", None)
        sys.modules["corpus"] = None
        try:
            legacy = namespace["load_corpus"](str(legacy_path))
        finally:
            if blocked is None:
                sys.modules.pop("corpus", None)
            else:
                sys.modules["corpus"] = blocked
        self.assertEqual(legacy, [{"prompt": "synthetic legacy context", "completion": "READ: notes.txt"}])
        sleep_ns = _functions(out / "patched" / "tools" / "sleep_train_8b.py",
                              {"_ids", "curated_pairs", "encode_pair", "exp_pairs"},
                              prelude="SYSTEM_MSG = 'You are ASTRA.'\nANSWER_PREFIX = 'FINAL COMMAND: '\n")
        os.environ["ASTRA_EVIDENCE_TRAIN"] = "1"
        self.assertIsNone(sleep_ns["exp_pairs"]([], lambda *_args: None))
        module = types.ModuleType("tools")
        adapter = types.ModuleType("tools.adapter_train")
        sidecar = {"prompt": CONTEXT, "completion": COMMAND, "evidence_markers": [f"RESULT_REF: {REF}"]}
        adapter.load_corpus = lambda _path: [trained[0], sidecar]
        sys.modules["tools"] = module
        sys.modules["tools.adapter_train"] = adapter
        try:
            kept = sleep_ns["curated_pairs"](str(corpus))
        finally:
            sys.modules.pop("tools", None)
            sys.modules.pop("tools.adapter_train", None)
        self.assertEqual(len(kept), 2)
        experiment = next(row for row in kept if str(row["completion"]).startswith("EXPERIMENT:"))
        record = next(row for row in kept if row.get("kind") == "record")
        self.assertEqual(experiment["completion"], COMMAND)
        self.assertIn("CLAIM: C1", experiment["evidence_header"])
        self.assertTrue(record["completion"].startswith(
            f"RECORD: C1 | dimension=0 | experiment | RESULT_REF: {REF}"
        ))
        self.assertNotIn("unit=", record["completion"])
        full, labels = sleep_ns["encode_pair"](CharTok(), trained[0], 100000)
        self.assertTrue(full)
        self.assertIn(-100, labels)
        self.assertTrue(evidence_link.labelled_ids_keep_target(trained[0], full, labels, CharTok()))
        empty_full, empty_labels = sleep_ns["encode_pair"](CharTok(), trained[0], 12)
        self.assertEqual(empty_full, [])
        self.assertEqual(empty_labels, [])
        restored = rollback_staged(out)
        self.assertEqual(
            hashlib.sha256((out / "patched" / "corpus.py").read_bytes()).hexdigest(),
            restored["corpus.py"],
        )

    def test_applier_refuses_tamper_and_workspace(self) -> None:
        vendor = Path(tempfile.mkdtemp(prefix="evidence-vendor-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(vendor, ignore_errors=True))
        for path in (ROOT / "vendor" / "exact_src").rglob("*"):
            if path.is_file():
                target = vendor / path.relative_to(ROOT / "vendor" / "exact_src")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
        corpus = vendor / "corpus.py"
        corpus.write_bytes(corpus.read_bytes().replace(b"return", b"retrn1", 1))
        out = Path(tempfile.mkdtemp(prefix="evidence-tamper-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(out, ignore_errors=True))
        with self.assertRaises(SystemExit):
            apply_staged(out, vendor=vendor)
        with self.assertRaises(SystemExit):
            apply_staged(Path("/workspace/evidence-out-should-not-exist"))
        self.assertFalse(Path("/workspace/evidence-out-should-not-exist").exists())

    def test_harvest_writer_uses_real_context_and_keeps_the_row(self) -> None:
        out = Path(tempfile.mkdtemp(prefix="evidence-harvest-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(out, ignore_errors=True))
        apply_staged(out)
        atomic = types.ModuleType("atomic_io")
        atomic.replace_with_retry = os.replace
        atomic.__doc__ = "synthetic test double; atomic_io.py was not in the evidence handoff"
        sys.modules["atomic_io"] = atomic
        vendor = str(ROOT / "vendor" / "exact_src")
        sys.path.insert(0, vendor)
        try:
            spec = importlib.util.spec_from_file_location("patched_corpus_under_test", out / "patched" / "corpus.py")
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            receipt = _receipt("dimension=0\n", claim_id=None)
            corpus = self._dir() / "harvest.jsonl"
            os.environ["ASTRA_EVIDENCE_TRAIN"] = "1"
            refused = module.harvest_arc(
                context="<Handle object at 0xabc>",
                final_command=COMMAND,
                outcome="SUCCESS",
                advantage=0.2,
                verdict="confirmed",
                execution_receipt=receipt,
                receipt_command_sha256=module.command_digest(COMMAND),
                path=str(corpus),
                state={"situation": "<Handle object at 0xabc>"},
            )
            self.assertIsNone(refused)
            self.assertFalse(corpus.exists())
            written = module.harvest_arc(
                context=CONTEXT,
                final_command=COMMAND,
                outcome="SUCCESS",
                advantage=0.2,
                verdict="confirmed",
                execution_receipt=receipt,
                receipt_command_sha256=module.command_digest(COMMAND),
                path=str(corpus),
                state={"situation": "synthetic situation text"},
            )
            self.assertIsNotNone(written)
            saved = json.loads(corpus.read_text(encoding="utf-8"))
            self.assertEqual(saved["claim_status"], "unverified")
            self.assertEqual(saved["verdict"], "execution_succeeded")
            self.assertEqual(saved["provenance"]["run_id"], RUN)
            self.assertEqual(saved["context"], CONTEXT)
            self.assertNotIn("object at", json.dumps(saved["state"]))
            before = corpus.read_bytes()
            links = self._dir() / "harvest-links.jsonl"
            os.environ["ASTRA_EVIDENCE_LINKS"] = str(links)
            evidence_link.note_from_record(
                saved["provenance"], "C1", CLAIM, "dimension=0", "supported", artifact_ref=REF,
            )
            self.assertEqual(corpus.read_bytes(), before)
            trained = evidence_link.load_training_pairs(str(corpus), links_path=str(links))
            self.assertEqual(len(trained["pairs"]), 1)
            self.assertEqual(trained["pairs"][0]["prompt"], CONTEXT)
            self.assertIn(f"RUN: {RUN}", trained["pairs"][0]["completion"])
            self.assertIn(f"RESULT_REF: {REF}", trained["pairs"][0]["completion"])
        finally:
            sys.path.remove(vendor)
            sys.modules.pop("atomic_io", None)


def _functions(path: Path, names: set[str], prelude: str = "") -> dict:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    chunks = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            chunks.append(segment)
    namespace: dict = {"os": os, "json": json}
    exec("from __future__ import annotations\nfrom typing import Any, Dict, List, Optional\n" + prelude + "\n\n".join(chunks), namespace)
    return namespace


if __name__ == "__main__":
    unittest.main()
