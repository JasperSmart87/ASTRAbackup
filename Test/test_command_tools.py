"""The tool bridge speaks the pipeline's exact language."""
from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import command_tools as CT  # noqa: E402


def _call(_verb, **args):
    import json
    return {"function": {"name": _verb, "arguments": json.dumps(args)}}


class Schemas(unittest.TestCase):
    def test_only_allowed_and_known_verbs(self):
        out = CT.schemas(["WRITE", "READ", "NOT_A_VERB", "WRITE"])
        names = [t["function"]["name"] for t in out]
        self.assertEqual(names, ["WRITE", "READ"])

    def test_synonyms_canonicalize(self):
        out = CT.schemas(["HYPOTHESISE"])
        self.assertEqual(out[0]["function"]["name"], "HYPOTHESIZE")

    def test_write_schema_shape(self):
        (t,) = CT.schemas(["WRITE"])
        fn = t["function"]
        self.assertEqual(sorted(fn["parameters"]["properties"]),
                         ["content", "file"])
        self.assertEqual(sorted(fn["parameters"]["required"]),
                         ["content", "file"])


class Reconstruction(unittest.TestCase):
    def test_write(self):
        cmd = CT.calls_to_command(
            [_call("WRITE", file="demo.py", content="print('ok')")])
        self.assertEqual(cmd, "WRITE: demo.py | print('ok')")

    def test_patch_three_parts_in_order(self):
        cmd = CT.calls_to_command(
            [_call("PATCH", file="f.py", old="a", new="b")])
        self.assertEqual(cmd, "PATCH: f.py | a | b")

    def test_read_no_pipe(self):
        cmd = CT.calls_to_command([_call("READ", payload="f.py")])
        self.assertEqual(cmd, "READ: f.py")

    def test_record_with_kind(self):
        cmd = CT.calls_to_command(
            [_call("RECORD", claim_id="C1", result="signal=1.7",
                   kind="experiment")])
        self.assertEqual(cmd, "RECORD: C1 | signal=1.7 | experiment")

    def test_record_kind_optional(self):
        cmd = CT.calls_to_command(
            [_call("RECORD", claim_id="C1", result="signal=1.7")])
        self.assertEqual(cmd, "RECORD: C1 | signal=1.7")

    def test_chain_joins_with_arrows(self):
        cmd = CT.calls_to_command([
            _call("HYPOTHESIZE", payload="X rises"),
            _call("EXPERIMENT", name="exp_x", code="print(1)"),
        ])
        self.assertEqual(
            cmd, "HYPOTHESIZE: X rises >> EXPERIMENT: exp_x | print(1)")

    def test_unknown_tool_skipped(self):
        cmd = CT.calls_to_command([
            _call("SUMMON_DEMON", payload="no"),
            _call("READ", payload="f.py"),
        ])
        self.assertEqual(cmd, "READ: f.py")

    def test_bad_json_skipped(self):
        bad = {"function": {"name": "WRITE", "arguments": "{not json"}}
        self.assertEqual(CT.calls_to_command([bad]), "")

    def test_missing_required_skipped(self):
        cmd = CT.calls_to_command([_call("WRITE", file="f.py")])
        self.assertEqual(cmd, "")

    def test_empty_is_empty(self):
        self.assertEqual(CT.calls_to_command([]), "")
        self.assertEqual(CT.calls_to_command(None), "")

    def test_continuity_bare(self):
        cmd = CT.calls_to_command([_call("CONTINUITY")])
        self.assertEqual(cmd, "CONTINUITY: status")

    def test_chain_splits_back_through_the_pipeline(self):
        from command_model import split_command_chain
        cmd = CT.calls_to_command([
            _call("WRITE", file="a.py", content="print(1)"),
            _call("RUN", payload="a.py"),
        ])
        segs = split_command_chain(cmd)
        self.assertEqual(segs, ["WRITE: a.py | print(1)", "RUN: a.py"])


class RefusedToolCall(unittest.TestCase):
    def test_a_pipe_in_debug_is_refused_and_visible(self):
        import re
        call = _call("DEBUG", payload="fractals.py | box_count_dimension")
        command, reasons = CT.reconstruct([call])
        self.assertEqual(command, "")
        self.assertEqual(CT.calls_to_command([call]), "")
        self.assertEqual(reasons, ["DEBUG: pipe in a non-body argument"])
        line, action = CT.refused_tool_history(2, reasons)
        self.assertIn("pipe in a non-body argument", line)
        self.assertIn("pipe in a non-body argument", action)
        self.assertIn(
            "[OUTCOME]: COMMAND_FAILED (not-success; step unchanged):",
            line,
        )
        self.assertNotIn("cognitive_journal", line.lower())
        self.assertNotIn("cognitive_journal", action.lower())
        self.assertNotIn("fractals.py |", line)
        receipts = re.findall(
            r"(?m)^\s*\[OUTCOME\]:\s*[A-Z_]+\s*\((success|not-success);",
            line.split("->", 1)[1],
        )
        self.assertEqual(receipts, ["not-success"])

    def test_a_refused_call_does_not_drop_a_usable_sibling(self):
        command, reasons = CT.reconstruct([
            _call("DEBUG", payload="a.py | extra"),
            _call("READ", payload="a.py"),
        ])
        self.assertEqual(command, "READ: a.py")
        self.assertEqual(reasons, ["DEBUG: pipe in a non-body argument"])

    def test_experiment_code_may_contain_a_pipe(self):
        command, reasons = CT.reconstruct([
            _call("EXPERIMENT", name="edge", code="print(1 | 2)"),
        ])
        self.assertEqual(reasons, [])
        self.assertEqual(command, "EXPERIMENT: edge | print(1 | 2)")

    def test_dream_records_a_refused_tool_call(self):
        path = os.path.join(_ROOT, "dream.py")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("_ct2.reconstruct(_native_calls)", text)
        self.assertIn("refused_tool_history", text)


if __name__ == "__main__":
    unittest.main()
