"""
test_phantom_selfheal.py — the missing_files belief must self-heal against disk
(2026-07-08).

Live 22:15-22:27: `exp_betti_analyzer.py` sat in core.missing_files from an
earlier session, but the workspace persists across restarts so the file was
physically on disk. The refusal-predictor kept telling her READ/DEBUG/PATCH
"does not exist on disk" while the artificer happily re-wrote it -- cycles
burned on a contradiction with ground truth. The [MISSING] refusal now verifies
against disk first and drops the stale belief when the file is really there.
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

from astra_v4.activate import V4Core, _predict_refusal, _exp_key  # noqa: E402
from astra_v4.arbiter import Arbiter, Directive, _MODE_VERBS  # noqa: E402




def _core(tmp):
    core = V4Core(arbiter=Arbiter(str(tmp)), workspace=str(tmp),
                  dreamer=None, bridge=None)
    # a repair directive makes READ a legal, universal move that still flows
    # through the missing-files predictor branch
    core.arbiter._current = Directive(
        mode="repair", required="", allowed_verbs=_MODE_VERBS["repair"])
    return core


class MissingBeliefSelfHeals(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.td = tempfile.mkdtemp()
        self.exp_dir = os.path.join(self.td, "paper", "experiments")
        os.makedirs(self.exp_dir)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.td, ignore_errors=True)

    def test_read_of_existing_file_not_refused_and_belief_cleared(self):
        # file physically present (as after a prior session), but wrongly
        # remembered as missing
        path = os.path.join(self.exp_dir, "exp_betti_analyzer.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("print('hi')\n")
        core = _core(self.td)
        key = _exp_key("exp_betti_analyzer.py")
        core.missing_files.add(key)
        out = _predict_refusal(core, "READ: paper/experiments/exp_betti_analyzer.py")
        self.assertIsNone(out, f"existing file must not be refused, got: {out!r}")
        self.assertNotIn(key, core.missing_files,
                         "stale missing belief must be cleared on disk contact")

    def test_read_of_truly_missing_file_still_refused(self):
        core = _core(self.td)
        key = _exp_key("exp_ghost.py")
        core.missing_files.add(key)
        out = _predict_refusal(core, "READ: paper/experiments/exp_ghost.py")
        self.assertIsNotNone(out)
        self.assertIn("[MISSING]", out)
        self.assertIn(key, core.missing_files, "genuine absence stays remembered")


if __name__ == "__main__":
    unittest.main()
