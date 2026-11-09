"""Run-3 rebuild. The fixture matches the spec's 185 / 59 / 174-C29 counts. It is not the live file."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / "command_recovery" / "vendor" / "exact_src"))

import evidence_link  # noqa: E402
import run3_data  # noqa: E402
import skill_gate_8b  # noqa: E402
from integrate.apply_staged_evidence import apply_staged  # noqa: E402

REF = "paper/artifacts/runs/11111111-1111-4111-8111-111111111111.json"


class _CharTok:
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


def _sleep_funcs(source: str) -> dict:
    tree = ast.parse(source)
    names = {"_new_run", "encode_pair", "_ids", "pack"}
    chunks = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            chunks.append(segment)
    namespace: dict = {"os": os, "json": json, "Path": Path, "time": __import__("time")}
    prelude = (
        'SYSTEM_MSG = "You are ASTRA."\n'
        'ANSWER_PREFIX = "FINAL COMMAND: "\n'
        "def gmt():\n"
        "    return 't'\n"
    )
    exec(
        "from __future__ import annotations\nfrom typing import Any, Dict, Optional\n"
        + prelude + "\n\n".join(chunks),
        namespace,
    )
    return namespace


def _old_keep(pair, full_ids, labels, tokenizer) -> bool:
    """The helper before the header moved into the prompt."""
    completion = str(pair.get("completion") or "")
    markers = pair.get("evidence_markers")
    if not isinstance(markers, list) or not markers:
        return False
    if not all(isinstance(marker, str) and marker and marker in completion for marker in markers):
        return False
    labelled = [token for token, label in zip(full_ids, labels) if label != -100]
    if not labelled or len(full_ids) != len(labels):
        return False
    text = str(tokenizer.decode(labelled))
    if any(marker not in text for marker in markers):
        return False
    prompt = str(pair.get("prompt") or "")
    if prompt and prompt in text and all(marker in prompt for marker in markers):
        return False
    return True


class Run3Tests(unittest.TestCase):
    def test_fixture_counts_match_the_spec(self) -> None:
        rows = run3_data.run2_fixture()
        self.assertEqual(len(rows), 185)
        self.assertEqual(sum(1 for row in rows if row["claim_id"] == "C29"), 174)
        prompts = [row["prompt"] for row in rows]
        later_prompt_dupes = sum(1 for index, prompt in enumerate(prompts) if prompt in prompts[:index])
        self.assertEqual(later_prompt_dupes, 18)

    def test_dedupe_drops_the_59_and_the_c29_cap_holds(self) -> None:
        report = run3_data.rebuild_report(run3_data.run2_fixture())
        self.assertEqual(report["dropped_normalised_duplicates"], 59)
        self.assertEqual(report["after_dedupe"], 126)
        self.assertEqual(report["histogram_before"]["C29"], 174)
        after = report["histogram_after"]
        skill = [row for row in report["rows"] if row.get("kind") != "replay"]
        c29 = after["C29"]
        next_largest = max(count for claim, count in after.items() if claim != "C29")
        self.assertLessEqual(c29, 3 * next_largest)
        self.assertLessEqual(c29 / len(skill), 0.40 + 1e-12)
        self.assertGreater(after.get("C1", 0), 0)
        self.assertGreater(after.get("C18", 0), 0)
        self.assertEqual(report["input_rows"], 185)

    def test_record_form_preflights_and_the_no_pipe_form_does_not(self) -> None:
        report = run3_data.rebuild_report(run3_data.run2_fixture())
        record = next(row["completion"] for row in report["rows"] if row.get("kind") == "record")
        self.assertIn(" | ", record)
        self.assertIn("RESULT_REF: paper/artifacts/runs/", record)
        self.assertNotIn("unit=unavailable", record)
        skill_gate_8b._CACHED_EVAL = None
        scorer = skill_gate_8b._adapter_eval()
        passed = scorer.preflight_command(record, workspace="astra_workspace")
        self.assertTrue(passed.ok, getattr(passed, "reason", None))
        claim = record.split("|", 1)[0].replace("RECORD:", "").strip()
        path = record.split("RESULT_REF:", 1)[1].strip()
        score = scorer._command_format_score(record, {
            "expect_verb": "RECORD",
            "require_substrings": [f"RECORD: {claim}", f"RESULT_REF: {path}"],
        })
        self.assertEqual(score, 1.0)
        bare = f"RECORD: {claim} RESULT_REF: {path}"
        with self.assertRaises(Exception):
            scorer.preflight_command(bare, workspace="astra_workspace")
        self.assertLess(scorer._command_format_score(bare, {
            "expect_verb": "RECORD",
            "require_substrings": [f"RECORD: {claim}", f"RESULT_REF: {path}"],
        }), 1.0)
        explicit = f"RECORD: C1 | entries=1 minutes=1999 | experiment | RESULT_REF: {REF}"
        self.assertTrue(scorer.preflight_command(explicit, workspace="astra_workspace").ok)
        self.assertEqual(scorer._command_format_score(explicit, {
            "expect_verb": "RECORD",
            "require_substrings": ["RECORD: C1", f"RESULT_REF: {REF}"],
        }), 1.0)

    def test_moved_markers_fail_the_old_helper_and_pass_the_new_one(self) -> None:
        pair = {
            "prompt": "context\nCLAIM: C1\nRUN: abc\nRESULT_REF: paper/artifacts/runs/abc.json",
            "completion": "EXPERIMENT: heat | print(1)",
            "evidence_markers": ["CLAIM: C1", "RUN: abc", "RESULT_REF: paper/artifacts/runs/abc.json"],
        }
        tok = _CharTok()
        user, assistant = run3_data.supervised_texts(pair)
        prefix = tok(user)
        full = prefix + tok(assistant)
        labels = evidence_link.answer_only_labels(prefix, full)
        self.assertFalse(_old_keep(pair, full, labels, tok))
        self.assertTrue(evidence_link.labelled_ids_keep_target(dict(pair, prompt=user), full, labels, tok))

    def test_freeze_then_encode_supervises_only_the_command_line(self) -> None:
        out = Path(tempfile.mkdtemp(prefix="run3-encode-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(out, ignore_errors=True))
        apply_staged(out)
        namespace = _sleep_funcs((out / "patched" / "tools" / "sleep_train_8b.py").read_text(encoding="utf-8"))
        report = run3_data.rebuild_report(run3_data.run2_fixture())
        samples = [
            next(row for row in report["rows"] if str(row["completion"]).startswith("EXPERIMENT:")),
            next(row for row in report["rows"] if row.get("kind") == "record"),
        ]
        old = os.environ.get("ASTRA_EVIDENCE_TRAIN")
        os.environ["ASTRA_EVIDENCE_TRAIN"] = "1"
        try:
            frozen_run = namespace["_new_run"](out / "work", {}, samples, len(samples), lambda *_args: None)
            frozen = [
                json.loads(line)
                for line in (Path(frozen_run["dir"]) / "pairs.jsonl").read_text(encoding="utf-8").splitlines()
            ]
            self.assertEqual(frozen[0]["evidence_markers"], samples[0]["evidence_markers"])
            tok = _CharTok()
            for row in frozen:
                encoded = namespace["encode_pair"](tok, row, 100000)
                labelled = tok.decode(token for token, label in zip(encoded[0], encoded[1]) if label != -100)
                prefix = tok.decode(token for token, label in zip(encoded[0], encoded[1]) if label == -100)
                for marker in row["evidence_markers"]:
                    self.assertIn(marker, prefix)
                self.assertTrue(
                    labelled.strip().startswith("FINAL COMMAND: EXPERIMENT:")
                    or labelled.strip().startswith("FINAL COMMAND: RECORD:")
                )
                for header in ("CLAIM:", "RUN:", "MEASUREMENT:", "TARGET:", "COMMAND:"):
                    self.assertFalse(any(line.strip().startswith(header) for line in labelled.splitlines()), labelled)
        finally:
            if old is None:
                os.environ.pop("ASTRA_EVIDENCE_TRAIN", None)
            else:
                os.environ["ASTRA_EVIDENCE_TRAIN"] = old

    def test_replay_is_in_band_and_disjoint_from_the_probes(self) -> None:
        directory = Path(tempfile.mkdtemp(prefix="run3-replay-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(directory, ignore_errors=True))
        path = directory / "replay.jsonl"
        with path.open("w", encoding="utf-8") as handle:
            for index in range(20):
                completion = f"I am ASTRA. Quiet anchor {run3_data.word_id(index)}."
                prompt = f"Tell me something ordinary about {run3_data.word_id(index)}."
                handle.write(json.dumps({
                    "prompt": prompt,
                    "completion": completion,
                    "incumbent_id": run3_data.INCUMBENT_ID,
                    "sha": hashlib.sha256(completion.encode("utf-8")).hexdigest(),
                }) + "\n")
        report = run3_data.rebuild_report(run3_data.run2_fixture(), replay_path=str(path))
        self.assertGreaterEqual(report["replay_fraction"], 0.20)
        self.assertLessEqual(report["replay_fraction"], 0.30)
        banned = set()
        for probe in (ROOT / "probes" / "skill_heldout.jsonl", ROOT / "probes" / "format_heldout_v2.jsonl"):
            for line in probe.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    banned.add(json.loads(line)["prompt"].strip())
        replay_prompts = [row["prompt"] for row in report["rows"] if row.get("kind") == "replay"]
        self.assertTrue(replay_prompts)
        self.assertTrue(set(replay_prompts).isdisjoint(banned))
        self.assertEqual(
            hashlib.sha256((ROOT / "probes" / "format_heldout_v2.jsonl").read_bytes()).hexdigest(),
            "cd0790f8f2bc4688cefa652d364daa363bf2c32b57ecfb4f982362ec0a45d5c6",
        )

    def test_mirror_prompt_is_dropped(self) -> None:
        rows = run3_data.run2_fixture()
        rows.append(dict(rows[0], prompt="[MIRROR SELF-MODEL] stale"))
        report = run3_data.rebuild_report(rows)
        self.assertEqual(report["dropped_mirror"], 1)


if __name__ == "__main__":
    unittest.main()
