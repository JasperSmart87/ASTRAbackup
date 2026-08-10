"""
test_tool_ghost_lib.py -- Run 88 (live 2026-07-22 11:21-11:44).

She wrote astra_tools/compute_fractal_time.py = `def compute_fractal_time(points):
return np.array(points)` -- references `np`, never imports numpy. It imports fine
but NameErrors the moment it is CALLED, deep inside the tool; she then spent ~25
min patching the caller. This static gate rejects a tool whose body loads a
well-known library alias the file never imports.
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
import unittest

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from tool_hygiene import tool_ghost_lib_error as _g




class GhostLibGuard(unittest.TestCase):
    def test_the_live_case_is_blocked(self):
        msg = _g("def compute_fractal_time(points): return np.array(points)", "compute_fractal_time.py")
        self.assertIsNotNone(msg)
        self.assertIn("np", msg)
        self.assertIn("import numpy as np", msg)

    def test_imported_np_passes(self):
        body = ("import numpy as np\n"
                "def compute(points):\n"
                "    return np.array(points)\n")
        self.assertIsNone(_g(body))

    def test_import_inside_function_passes(self):
        body = ("def compute(points):\n"
                "    import numpy as np\n"
                "    return np.array(points)\n")
        self.assertIsNone(_g(body))

    def test_pandas_and_plt_caught(self):
        self.assertIsNotNone(_g("def f(): return pd.DataFrame()"))
        self.assertIsNotNone(_g("def g(): plt.plot([1,2]); return 1"))

    def test_np_as_param_not_flagged(self):
        # if 'np' is a parameter it is defined -> no false positive
        self.assertIsNone(_g("def f(np): return np.array([1])"))

    def test_no_lib_reference_passes(self):
        self.assertIsNone(_g("def add(a, b):\n    return a + b\n"))

    def test_syntax_error_defers(self):
        self.assertIsNone(_g("def broken(:\n"))


if __name__ == "__main__":
    unittest.main()
