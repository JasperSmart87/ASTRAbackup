"""
test_stub_guard.py -- Run 60 (live 2026-07-20 21:40:36).

She wrote `def generate_synthetic_social_media_data(...): pass` (empty body,
returns None) then `result = generate_...(); print(len(result))` -> certain
`TypeError: object of type 'NoneType' has no len()`. This static gate rejects
scripts that CONSUME the result of an empty-body stub in a way None cannot
satisfy (len / subscript / attribute / iteration), before the write+run.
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
    return t._stub_result_consumed(body)


LIVE = ("import numpy as np\n"
        "def generate_synthetic_social_media_data(n_points, seed):\n"
        "    # custom impl\n"
        "    pass\n"
        "result = generate_synthetic_social_media_data(1000, 42)\n"
        "print(f'Generated {len(result)} points.')\n")


class StubGuard(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("ASTRA_STUB_GUARD", None)

    def test_live_case_len_of_stub_result_rejected(self):
        msg = _g(LIVE)
        self.assertIsNotNone(msg)
        self.assertIn("GUARANTEED to crash", msg)
        self.assertIn("generate_synthetic_social_media_data", msg)

    def test_direct_len_of_stub_call_rejected(self):
        body = "def f():\n    pass\nprint(len(f()))\n"
        self.assertIsNotNone(_g(body))

    def test_subscript_of_stub_result_rejected(self):
        body = "def f():\n    ...\nx = f()\nprint(x[0])\n"
        self.assertIsNotNone(_g(body))

    def test_iterate_stub_result_rejected(self):
        body = "def f():\n    pass\nfor a in f():\n    print(a)\n"
        self.assertIsNotNone(_g(body))

    def test_attribute_of_stub_result_rejected(self):
        body = "def f():\n    pass\nr = f()\nprint(r.shape)\n"
        self.assertIsNotNone(_g(body))

    # ---- negatives: must NOT fire ----
    def test_real_return_body_allowed(self):
        body = ("import numpy as np\n"
                "def f(n):\n    return np.random.rand(n, 2)\n"
                "r = f(10)\nprint(len(r))\n")
        self.assertIsNone(_g(body))

    def test_stub_result_not_consumed_allowed(self):
        # printing None directly is fine; no len/subscript/attr/iter
        body = "def f():\n    pass\nr = f()\nprint(r)\n"
        self.assertIsNone(_g(body))

    def test_reassigned_name_not_flagged(self):
        # r assigned twice -> not provably None at use -> conservative allow
        body = ("import numpy as np\n"
                "def f():\n    pass\n"
                "r = f()\nr = np.arange(5)\nprint(len(r))\n")
        self.assertIsNone(_g(body))

    def test_kill_switch(self):
        os.environ["ASTRA_STUB_GUARD"] = "0"
        self.assertIsNone(_g(LIVE))


if __name__ == "__main__":
    unittest.main()
