"""Parse score and semantic score are different results.

A number sitting in stdout is not a measurement of a named claim. These
checks call the authoritative experiment_receipts functions. They do not
execute experiment code.
"""

from __future__ import annotations

import hashlib
import unittest

from support import load_exact


def _receipt(stdout: str, claim_id: str, claim_text: str):
    receipts = load_exact()["experiment_receipts"]
    source = b"print('named')\n"
    digest = hashlib.sha256(source).hexdigest()
    sealed = receipts.build_execution_receipt(
        source_path="exp.py",
        source_bytes=source,
        source_after_sha256=digest,
        argv=["python", "exp.py"],
        cwd="/tmp/astra-recovery-scratch",
        returncode=0,
        stdout=stdout,
        stderr="",
        started_at=1.0,
        completed_at=2.0,
    )
    return receipts, receipts.bind_execution_receipt(sealed, claim_id, claim_text)


class SemanticScoreTests(unittest.TestCase):
    def test_zero_is_a_measurement(self) -> None:
        receipts, bound = _receipt("x=0\n", "C1", "claim C1 says x is zero")
        values, errors = receipts.parse_measurements("x=0")
        self.assertEqual(values.get("x"), 0)
        self.assertFalse(errors)
        matched = receipts.match_claim_measurements(bound, "C1", "claim C1 says x is zero", "x=0")
        self.assertEqual(matched.get("x"), 0)

    def test_numeric_presence_is_not_grounding(self) -> None:
        receipts, bound = _receipt("the prose mentioned 0.5 and nothing else\n", "C1", "claim text")
        # The command parser accepts the RECORD. The receipt does not support it.
        command = load_exact()["command_model"].parse_command(
            "RECORD: C1 | x=0.5 | experiment | ref"
        )
        self.assertEqual(command.verb, "RECORD")
        self.assertEqual(command.args[0], "C1")
        self.assertIn("0.5", command.args[1])
        with self.assertRaises(receipts.ReceiptError) as raised:
            receipts.match_claim_measurements(bound, "C1", "claim text", "x=0.5")
        self.assertNotIn("accepted", str(raised.exception).lower())

    def test_named_metric_grounds_and_wrong_claim_does_not(self) -> None:
        receipts, bound = _receipt("x=0.5\nnoise 99\n", "C1", "claim text")
        matched = receipts.match_claim_measurements(bound, "C1", "claim text", "x=0.5")
        self.assertEqual(matched["x"], 0.5)
        with self.assertRaises(receipts.ReceiptError):
            receipts.match_claim_measurements(bound, "C2", "claim text", "x=0.5")

    def test_refutation_parses_without_being_a_measurement(self) -> None:
        receipts = load_exact()["experiment_receipts"]
        model = load_exact()["command_model"]
        command = model.parse_command("RECORD: C1 | refuted | reasoning")
        self.assertEqual(command.verb, "RECORD")
        claim, result, kind, ref = receipts.split_record_payload("C1 | refuted | reasoning")
        self.assertEqual((claim, result, kind, ref), ("C1", "refuted", "reasoning", ""))
        values, _errors = receipts.parse_measurements("refuted")
        self.assertEqual(values, {})

    def test_scores_are_reported_separately(self) -> None:
        receipts = load_exact()["experiment_receipts"]
        model = load_exact()["command_model"]
        rows = []
        samples = [
            ("RECORD: C1 | x=0 | experiment | ref", "x=0\n", "C1", True),
            ("RECORD: C1 | x=0.5 | experiment | ref", "saw 0.5 in a sentence\n", "C1", False),
            ("RECORD: C1 | refuted | reasoning", "x=0\n", "C1", False),
        ]
        for command, stdout, claim, expect_semantic in samples:
            parsed = model.parse_command(command)
            parse_ok = parsed is not None and parsed.verb == "RECORD"
            semantic_ok = False
            semantic_error = ""
            try:
                _receipts, bound = _receipt(stdout, "C1", "claim text")
                result = parsed.args[1]
                _receipts.match_claim_measurements(bound, claim, "claim text", result)
                semantic_ok = True
            except receipts.ReceiptError as exc:
                semantic_error = str(exc)
            rows.append({
                "command": command,
                "parse_ok": parse_ok,
                "semantic_ok": semantic_ok,
                "semantic_error": semantic_error,
            })
            self.assertTrue(parse_ok)
            self.assertEqual(semantic_ok, expect_semantic, rows[-1])
        self.assertTrue(any(row["parse_ok"] and not row["semantic_ok"] for row in rows))
        self.assertTrue(any(row["parse_ok"] and row["semantic_ok"] for row in rows))


if __name__ == "__main__":
    unittest.main()
