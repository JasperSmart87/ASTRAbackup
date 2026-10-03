"""
test_patch_exp_fallback.py -- Run 67 (live 2026-07-20 23:43-23:44).

She PATCHes an experiment by the name she gave it (betti_number_computation)
but the artificer wrote exp_betti_number_computation.py, so the bare-name PATCH
died 'does not exist' and she looped on a phantom 'the file was modified'. The
artificer now maps a bare paper/experiments name to its exp_-prefixed file when
that file exists -- scoped to paper/experiments/*.py so no trust-gated source
file can ever be reached.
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

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    import ddgs  # noqa: F401
except ImportError:
    sys.modules["ddgs"] = types.SimpleNamespace(DDGS=object)

import artificer as A  # noqa: E402




def _fake(base):
    f = A.Artificer.__new__(A.Artificer)
    f._secure_path = lambda rel: (os.path.join(base, rel.replace("/", os.sep)), None)
    f._exp_name_fallback = A.Artificer._exp_name_fallback.__get__(f)
    return f


class PatchExpFallback(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.base = tempfile.mkdtemp()
        d = os.path.join(self.base, "paper", "experiments")
        os.makedirs(d)
        with open(os.path.join(d, "exp_betti_number_computation.py"), "w") as fh:
            fh.write("print('ok')\n")
        self.f = _fake(self.base)

    def test_bare_name_maps_to_exp_file(self):
        r = self.f._exp_name_fallback("betti_number_computation.py")
        self.assertIsNotNone(r)
        self.assertEqual(r[0], "paper/experiments/exp_betti_number_computation.py")

    def test_experiments_path_without_prefix_maps(self):
        r = self.f._exp_name_fallback("paper/experiments/betti_number_computation.py")
        self.assertTrue(r and r[0].endswith("exp_betti_number_computation.py"))

    def test_nonexistent_returns_none(self):
        self.assertIsNone(self.f._exp_name_fallback("no_such_experiment.py"))

    def test_already_exp_prefixed_not_doubled(self):
        self.assertIsNone(self.f._exp_name_fallback("exp_betti_number_computation.py"))

    def test_non_experiment_path_never_mapped(self):
        # a trust-gated-looking source path must NEVER be resolved by this fallback
        r = self.f._exp_name_fallback("astra_tools/betti_calculator.py")
        self.assertIsNone(r)
        r2 = self.f._exp_name_fallback("arbiter.py")  # bare .py but no exp_ file exists
        self.assertIsNone(r2)


if __name__ == "__main__":
    unittest.main()
