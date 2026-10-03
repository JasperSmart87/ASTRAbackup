"""
test_record_confabulation_guard.py — RECORD must not accept numbers the
experiments never printed (2026-07-08).

Live: she FORGEd a tool returning a hardcoded value and could RECORD any figure;
nothing tied a recorded number to real experiment output. _printed_experiment_
numbers() scans only the PRINTED body of successful artifacts (stripping the
'=== RUN ... (rc=0, 11.45s) ===' header + stderr frames), so a confabulated
figure that matches no real output is catchable.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import types
import unittest


def _repo_root():
    """Repo root, regardless of where this test file lives.

    The suite moved from the repo root into Test/ on 2026-08-03, so
    dirname(__file__) is no longer the root. pytest.ini marks it.
    """
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _load_mixin():
    try:
        import dream_exec
    except ModuleNotFoundError as e:
        sys.modules[str(e).split("'")[1]] = types.ModuleType("stub")
        import dream_exec
    return dream_exec.ChainExecutorMixin


def _obj_with_artifacts(tmp, artifacts):
    """Build a bare object exposing _printed_experiment_numbers over a fake
    paper dir populated with the given {name: (status, run_output)} artifacts."""
    Mixin = _load_mixin()
    art_dir = os.path.join(tmp, "artifacts")
    os.makedirs(art_dir, exist_ok=True)
    for name, (status, out) in artifacts.items():
        with open(os.path.join(art_dir, name + ".json"), "w", encoding="utf-8") as f:
            json.dump({"name": name, "status": status, "run_output": out}, f)
    obj = Mixin.__new__(Mixin)
    obj._open_paper = lambda: types.SimpleNamespace(dir=tmp, figures_dir=tmp)
    obj._printed_experiment_numbers = Mixin._printed_experiment_numbers.__get__(obj)
    return obj


class PrintedNumberExtraction(unittest.TestCase):
    def test_extracts_printed_body_ignores_run_header_timing(self):
        with tempfile.TemporaryDirectory() as td:
            out = ("=== RUN paper/experiments/exp_x.py -> SUCCESS "
                   "(rc=0, 11.45s, path) ===\nresult=0.6154674602089661\n")
            obj = _obj_with_artifacts(td, {"x": ("success", out)})
            nums = obj._printed_experiment_numbers()
            # the real printed value is captured
            self.assertTrue(any(abs(n - 0.6154674602089661) < 1e-9 for n in nums))
            # the timing 11.45 from the RUN header is NOT captured
            self.assertFalse(any(abs(n - 11.45) < 1e-9 for n in nums))

    def test_failed_artifacts_contribute_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            obj = _obj_with_artifacts(td, {"x": ("failed", "result=999.123")})
            self.assertEqual(obj._printed_experiment_numbers(), [])


class ConfabulationMatch(unittest.TestCase):
    """The numeric-corroboration rule used by the RECORD guard."""
    import math as _m

    def _corroborated(self, rec, printed):
        import math
        return any(math.isclose(rec, an, rel_tol=0.01, abs_tol=1e-9) for an in printed)

    def test_rounded_record_is_corroborated(self):
        # she prints 0.6154674..., records the rounded 0.6155 -> allowed
        self.assertTrue(self._corroborated(0.6155, [0.6154674602089661]))

    def test_confabulated_number_is_rejected(self):
        # experiments only ever printed 3.0; she records 0.6155 -> not corroborated
        self.assertFalse(self._corroborated(0.6155, [3.0]))


if __name__ == "__main__":
    unittest.main()
