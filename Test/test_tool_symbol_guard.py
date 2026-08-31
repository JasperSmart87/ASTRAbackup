"""
test_tool_symbol_guard.py -- block hallucinated tool SYMBOLS pre-write (2026-07-14).

_missing_astra_tools_import already catches a fake MODULE. This guards the next
layer: a REAL module (or a TODO-stub she just forged) with a NAME that doesn't
exist -- `from astra_tools.compute_math_concept import calculate_visual_complexity`,
`astra_tools.narrative_parser.parse(...)`. Valid syntax, real module, guaranteed
AttributeError/ImportError at run. Checked against the module's real exports first.
"""
from __future__ import annotations

import os
import tempfile
import types
import unittest

from dream_exec import ChainExecutorMixin


class _Exec(ChainExecutorMixin):
    def __init__(self, workspace):
        self.brain = types.SimpleNamespace(
            artificer=types.SimpleNamespace(workspace=workspace))


class ToolSymbolGuard(unittest.TestCase):
    def setUp(self):
        self.ws = tempfile.mkdtemp()
        tools = os.path.join(self.ws, "astra_tools")
        os.makedirs(tools)
        with open(os.path.join(tools, "compute_math_concept.py"), "w") as f:
            f.write("import numpy as np\ndef compute_math_concept(x):\n    return float(np.sum(x))\n")
        with open(os.path.join(tools, "fractals.py"), "w") as f:
            f.write("def sierpinski(n_points=40000, seed=0):\n    return None\n"
                    "def box_count_dimension(points, k_min=2, k_max=7):\n    return 1.58\n")
        with open(os.path.join(tools, "narrative_parser.py"), "w") as f:
            f.write("# TODO: Implement narrative parsing logic\n")
        self.ex = _Exec(self.ws)

    # --- should BLOCK (the exact 20:43 run shapes) -------------------------------
    def test_fake_function_from_real_module_blocked(self):
        msg = self.ex._missing_astra_tools_symbol(
            "from astra_tools.compute_math_concept import calculate_visual_complexity\n"
            "print(calculate_visual_complexity(1))")
        self.assertIsNotNone(msg)
        self.assertIn("has no `calculate_visual_complexity`", msg)
        self.assertIn("compute_math_concept", msg)   # names the real member(s)

    def test_fake_attr_on_stub_module_blocked(self):
        msg = self.ex._missing_astra_tools_symbol(
            "import astra_tools.narrative_parser\n"
            "n = astra_tools.narrative_parser.parse('x')")
        self.assertIsNotNone(msg)
        self.assertIn("has no `parse`", msg)

    def test_aliased_fake_attr_blocked(self):
        msg = self.ex._missing_astra_tools_symbol(
            "import astra_tools.compute_math_concept as cmc\n"
            "y = cmc.compute_mssc([1, 2])")
        self.assertIsNotNone(msg)
        self.assertIn("has no `compute_mssc`", msg)

    # --- should PASS -------------------------------------------------------------
    def test_real_functions_pass(self):
        self.assertIsNone(self.ex._missing_astra_tools_symbol(
            "from astra_tools.fractals import sierpinski, box_count_dimension\n"
            "pts = sierpinski(40000)\nprint(box_count_dimension(pts))"))

    def test_plain_numpy_passes(self):
        self.assertIsNone(self.ex._missing_astra_tools_symbol(
            "import numpy as np\nprint(float(np.random.rand(10).mean()))"))

    def test_unknown_module_deferred_to_other_guard(self):
        # module itself doesn't exist -> _missing_astra_tools_import owns it; this returns None
        self.assertIsNone(self.ex._missing_astra_tools_symbol(
            "import astra_tools.computational_geometry as cg\nprint(cg.foo())"))

    def test_kill_switch_disables(self):
        prev = os.environ.get("ASTRA_TOOL_SYMBOL_GUARD")
        os.environ["ASTRA_TOOL_SYMBOL_GUARD"] = "0"
        try:
            self.assertIsNone(self.ex._missing_astra_tools_symbol(
                "from astra_tools.compute_math_concept import calculate_visual_complexity\n"
                "print(calculate_visual_complexity(1))"))
        finally:
            if prev is None:
                os.environ.pop("ASTRA_TOOL_SYMBOL_GUARD", None)
            else:
                os.environ["ASTRA_TOOL_SYMBOL_GUARD"] = prev


if __name__ == "__main__":
    unittest.main()
