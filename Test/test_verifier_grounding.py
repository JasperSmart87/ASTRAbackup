"""
test_verifier_grounding.py — pins the second-skin grounding of the command
verifier (Jasper's design principle, 2026-07-08: the harness must be "a second
skin that allows ASTRA to act with intentions").

Before this change the pre-execution proofreader judged PATCH/WRITE commands
BLIND -- it never saw the target file, so a wrong PATCH anchor could only be
ABORTed, never FIXed, and the abort reason taught the architect nothing.
Observed live 2026-07-08 20:31-20:36: five consecutive blind ABORTs on
exp_betti_analyzer.py, zero progress (the "search text does not exist" loop).

These tests pin three behaviours of the grounded verifier prompt:
  1. the target file's ACTUAL content is embedded in the proofread prompt;
  2. a missing target produces the explicit DOES-NOT-EXIST instruction block
     (prescriptive next step, verb unchanged);
  3. non-destructive commands still skip the verifier entirely (no new cost).
"""
from __future__ import annotations
def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from dream_exec import ChainExecutorMixin  # noqa: E402




def _make_exec(workspace, root):
    """Minimal object exercising the real _verify_command_before_execute."""
    class _T(ChainExecutorMixin):
        pass
    t = _T.__new__(_T)
    t._root = root
    t.brain = MagicMock()
    t.brain.artificer.workspace = workspace
    t.brain.query_lm = MagicMock(return_value="KEEP")
    return t


class VerifierSeesTargetFile(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.ws = os.path.join(self.td, "ws")
        os.makedirs(os.path.join(self.ws, "paper", "experiments"))
        self.stub = os.path.join(self.ws, "paper", "experiments", "exp_stub.py")
        with open(self.stub, "w", encoding="utf-8") as fh:
            fh.write("import ripser\nprint('betti analyzer ready')\n")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.td, ignore_errors=True)

    def test_patch_prompt_contains_actual_file_content(self):
        t = _make_exec(self.ws, self.td)
        cmd = "PATCH: paper/experiments/exp_stub.py | not_in_file | replacement"
        out, note = t._verify_command_before_execute(cmd, {"title": "p"}, "last")
        prompt = t.brain.query_lm.call_args[0][0]
        self.assertIn("ACTUAL CURRENT CONTENT of paper/experiments/exp_stub.py", prompt)
        self.assertIn("betti analyzer ready", prompt)
        self.assertIn("copied EXACTLY", prompt)
        self.assertEqual(out, cmd)  # KEEP passes through

    def test_missing_target_gets_prescriptive_block(self):
        t = _make_exec(self.ws, self.td)
        cmd = "PATCH: paper/experiments/no_such.py | a | b"
        t._verify_command_before_execute(cmd, {"title": "p"}, "last")
        prompt = t.brain.query_lm.call_args[0][0]
        self.assertIn("DOES NOT EXIST", prompt)
        self.assertIn("next cycle", prompt)

    def test_non_destructive_skips_verifier(self):
        t = _make_exec(self.ws, self.td)
        out, note = t._verify_command_before_execute(
            "READ: paper/experiments/exp_stub.py", {"title": "p"}, "last")
        self.assertIn("skipped", note)
        t.brain.query_lm.assert_not_called()


if __name__ == "__main__":
    unittest.main()
