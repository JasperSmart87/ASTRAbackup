"""
test_forge_overwrite_guard.py -- pins E-P3-23 and E-P3-22 (2026-07-09).

E-P3-23: FORGE silently overwrote the working betti_calculator (62 lines,
validated the same morning, source of her {0: 9, 1: 0} measurement) with a
4-line stub that crashed at import. A FORGE replacing a substantive file
with something much smaller is a memory error, not an intent -- blocked with
teaching (READ + PATCH are the safe paths).

E-P3-22: she FORGEd an experiment whose body was literally
`result = 0.43313325013427983; print(result)` -- the invented number passed
the printed-output provenance check because the run really printed it.
A high-precision float appearing verbatim in experiment SOURCE was typed,
not measured -- RECORD refuses it.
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
import shutil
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



WORKING_TOOL = "\n".join(
    ["import numpy as np", "", ""]
    + [f"def helper_{i}(x):\n    y = x + {i}\n    z = y * 2\n    w = z - 1\n    v = w + x\n    return v\n" for i in range(6)]
    + ["def compute_betti_from_embeddings(embeddings):",
       "    return {0: 1, 1: 1}", ""]
)


def _make_exec(root, workspace):
    class _T(ChainExecutorMixin):
        pass
    t = _T.__new__(_T)
    t._root = root
    t.brain = MagicMock()
    t.brain.artificer.workspace = workspace
    t.brain.artificer.write_document.return_value = "SUCCESS: written"
    t.brain.artificer.forge_tool.return_value = "SUCCESS: forged"
    return t


class ForgeOverwriteGuard(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.ws = os.path.join(self.td, "astra_workspace")
        os.makedirs(os.path.join(self.ws, "astra_tools"))
        self.tool = os.path.join(self.ws, "astra_tools", "betti_calculator.py")
        with open(self.tool, "w", encoding="utf-8") as fh:
            fh.write(WORKING_TOOL)

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def test_stub_over_working_tool_blocked_with_teaching(self):
        t = _make_exec(self.td, self.ws)
        out = t._execute_architect_command(
            "FORGE: astra_tools/betti_calculator.py | import ripser; "
            "result = ripser(point_cloud); print(result)")
        self.assertTrue(out.startswith("BLOCKED"), out)
        self.assertIn("READ:", out)
        self.assertIn("PATCH:", out)
        # the working file is untouched
        with open(self.tool, encoding="utf-8") as fh:
            self.assertIn("compute_betti_from_embeddings", fh.read())
        t.brain.artificer.write_document.assert_not_called()

    def test_new_file_forge_still_allowed(self):
        t = _make_exec(self.td, self.ws)
        out = t._execute_architect_command(
            "FORGE: astra_tools/brand_new_tool.py | print('hello')")
        self.assertIn("SUCCESS", out)

    def test_overwriting_own_small_stub_still_allowed(self):
        stub = os.path.join(self.ws, "astra_tools", "small_stub.py")
        with open(stub, "w", encoding="utf-8") as fh:
            fh.write("import ripser; result = broken(x)\n")
        t = _make_exec(self.td, self.ws)
        out = t._execute_architect_command(
            "FORGE: astra_tools/small_stub.py | print('iterating on my stub')")
        self.assertIn("SUCCESS", out)

    def test_comparable_size_replacement_allowed(self):
        body = "\\n".join(f"line_{i} = {i}" for i in range(30))
        t = _make_exec(self.td, self.ws)
        out = t._execute_architect_command(
            f"FORGE: astra_tools/betti_calculator.py | {body}")
        self.assertIn("SUCCESS", out)


class ConstantLaunderingGuard(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.ws = os.path.join(self.td, "astra_workspace")
        self.exp = os.path.join(self.ws, "paper", "experiments")
        os.makedirs(self.exp)

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _mixin(self):
        class _T(ChainExecutorMixin):
            pass
        t = _T.__new__(_T)
        t._root = self.td
        t.brain = MagicMock()
        t.brain.artificer.workspace = self.ws
        return t

    def test_literal_typed_into_source_is_caught(self):
        with open(os.path.join(self.exp, "exp_fake.py"), "w", encoding="utf-8") as fh:
            fh.write("result = 0.43313325013427983\nprint(f'result={result}')\n")
        t = self._mixin()
        hit = t._experiment_source_literal(
            "Experiment Result: 0.43313325013427983 indicates a claim")
        self.assertEqual(hit, "0.43313325013427983")

    def test_computed_value_not_in_source_passes(self):
        with open(os.path.join(self.exp, "exp_real.py"), "w", encoding="utf-8") as fh:
            fh.write("import numpy as np\nprint(np.mean(np.random.rand(10)))\n")
        t = self._mixin()
        self.assertIsNone(t._experiment_source_literal(
            "measured mean = 0.512398741234 from the run"))

    def test_short_constants_ignored(self):
        with open(os.path.join(self.exp, "exp_t.py"), "w", encoding="utf-8") as fh:
            fh.write("loop_frac = 0.1\nprint('threshold', 0.1)\n")
        t = self._mixin()
        self.assertIsNone(t._experiment_source_literal("threshold used was 0.1"))


if __name__ == "__main__":
    unittest.main()
