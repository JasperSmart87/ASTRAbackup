"""
test_ellipsis_guard.py -- Run 86 (live 2026-07-21 23:00:47).

She wrote `data = ...` -- a bare Ellipsis literal as a stand-in value. Valid
syntax, `data` is defined, so every existing guard passed; it only crashed deep
inside a tool (`float() argument must be ... not 'ellipsis'`), burning a full
experiment->debug->patch cycle. This static gate rejects a top-level name bound
to a bare `...` before the write+run.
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

from dream_exec import ChainExecutorMixin  # noqa: E402




def _g(body):
    t = ChainExecutorMixin.__new__(ChainExecutorMixin)
    return t._ellipsis_placeholder_assignments(body)


class EllipsisGuard(unittest.TestCase):
    def test_the_live_case_is_blocked(self):
        body = ("import numpy as np\n"
                "from astra_tools.betti_calculator import compute_betti\n"
                "data = ...\n"
                "result = compute_betti(data)\n"
                "print(result)\n")
        msg = _g(body)
        self.assertIsNotNone(msg)
        self.assertIn("PLACEHOLDER", msg)
        self.assertIn("data", msg)

    def test_annotated_ellipsis_blocked(self):
        self.assertIsNotNone(_g("x: list = ...\nprint(x)\n"))

    def test_chained_ellipsis_blocked(self):
        msg = _g("a = b = ...\nprint(a, b)\n")
        self.assertIsNotNone(msg)

    def test_real_code_passes(self):
        body = ("import numpy as np\n"
                "data = np.random.rand(30, 2)\n"
                "print(data.mean())\n")
        self.assertIsNone(_g(body))

    def test_ellipsis_inside_expression_not_flagged(self):
        # `...` used as a real value (e.g. numpy newaxis slicing) is not a
        # top-level placeholder ASSIGNMENT -> must not false-positive.
        body = ("import numpy as np\n"
                "a = np.arange(4)\n"
                "b = a[..., None]\n"
                "print(b.shape)\n")
        self.assertIsNone(_g(body))

    def test_kill_switch_disables(self):
        os.environ["ASTRA_ELLIPSIS_GUARD"] = "0"
        try:
            self.assertIsNone(_g("data = ...\nprint(data)\n"))
        finally:
            os.environ.pop("ASTRA_ELLIPSIS_GUARD", None)

    def test_syntax_error_defers(self):
        # malformed body is another gate's job; this guard must not raise
        self.assertIsNone(_g("data = (((\n"))


class StubFunctionBody(unittest.TestCase):
    """Run 90: a def whose whole body is a bare `...` is her dominant stub."""

    def test_the_live_mandelbrot_stub_is_blocked(self):
        body = ("import numpy as np\n"
                "import time\n"
                "def mandelbrot_set(xmin, xmax, ymin, ymax, width, height, maxiter): ...\n")
        msg = _g(body)
        self.assertIsNotNone(msg)
        self.assertIn("PLACEHOLDER", msg)
        self.assertIn("mandelbrot_set", msg)

    def test_ellipsis_body_with_docstring_blocked(self):
        self.assertIsNotNone(_g('def f():\n    "doc"\n    ...\n'))

    def test_real_function_body_passes(self):
        body = ("import numpy as np\n"
                "def gen(n):\n"
                "    return np.random.rand(n)\n"
                "print(gen(5).mean())\n")
        self.assertIsNone(_g(body))

    def test_pass_body_not_flagged_here(self):
        # `pass`-only bodies are the stub_result_consumed guard's job, not this one
        self.assertIsNone(_g("def f():\n    pass\n"))

if __name__ == "__main__":
    unittest.main()
