"""
test_tool_import_hint.py -- Run 70 (live 2026-07-21 01:09).

She wrote `sierpinski(40000)` and `compute_betti(...)` at top level without
importing them -- both are real functions in her own astra_tools/. The
undefined-name gate now suggests the exact `from astra_tools.X import name`
line instead of only "define it inline".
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
import types
import unittest
from types import SimpleNamespace

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from dream_exec import ChainExecutorMixin  # noqa: E402




def _mk(ws):
    t = ChainExecutorMixin.__new__(ChainExecutorMixin)
    t.brain = SimpleNamespace(artificer=SimpleNamespace(workspace=ws))
    return t


class ToolImportHint(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.ws = tempfile.mkdtemp()
        d = os.path.join(self.ws, "astra_tools")
        os.makedirs(d)
        with open(os.path.join(d, "fractals.py"), "w") as fh:
            fh.write("import numpy as np\ndef sierpinski(n, seed=0):\n    return np.zeros((n, 2))\n")
        with open(os.path.join(d, "betti_calculator.py"), "w") as fh:
            fh.write("def compute_betti(pts):\n    return {0: 1, 1: 0}\n")
        self.t = _mk(self.ws)

    def test_resolves_symbol_to_module(self):
        self.assertEqual(self.t._tool_module_for_symbol("sierpinski"), "fractals")
        self.assertEqual(self.t._tool_module_for_symbol("compute_betti"), "betti_calculator")
        self.assertIsNone(self.t._tool_module_for_symbol("does_not_exist_anywhere"))

    def test_undefined_name_error_suggests_import(self):
        body = ("data = sierpinski(40000)\n"
                "print(compute_betti(data))\n")
        err = self.t._undefined_toplevel_names(body)
        self.assertIsNotNone(err)
        self.assertIn("from astra_tools.fractals import sierpinski", err)
        self.assertIn("from astra_tools.betti_calculator import compute_betti", err)
        self.assertIn("YOUR OWN tools", err)

    def test_plain_undefined_name_no_false_hint(self):
        body = "x = fetch_real_data()\nprint(x)\n"
        err = self.t._undefined_toplevel_names(body)
        self.assertIsNotNone(err)
        self.assertNotIn("from astra_tools", err)   # not a real tool symbol



    def test_heal_qualified_astra_tools_hybrid_import(self):
        """Live 2026-07-31: from-import + astra_tools.mod.attr NameError."""
        body = (
            "from astra_tools.fractals import sierpinski; "
            "for n in (10000, 20000, 40000): "
            "dim = astra_tools.fractals.box_count_dimension(sierpinski(n)); "
            "print('n=%s dim=%.4f' % (n, dim))"
        )
        healed = self.t._heal_qualified_astra_tools_uses(body)
        self.assertNotIn("astra_tools.fractals.box_count_dimension", healed)
        self.assertIn("box_count_dimension", healed)
        self.assertIn("from astra_tools.fractals import", healed)
        imp = healed.split("import", 1)[-1].split(";", 1)[0]
        self.assertIn("box_count_dimension", imp)
        self.assertIn("sierpinski", imp)
        self.assertIsNone(self.t._undefined_toplevel_names(healed))

if __name__ == "__main__":
    unittest.main()
