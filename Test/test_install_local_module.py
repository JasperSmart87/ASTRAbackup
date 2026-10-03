"""
test_install_local_module.py -- pins Run 33 (live 2026-07-10 15:31-16:00):
'INSTALL: betti_calculator' ran pip SIX times against PyPI -- her own tool
lives at astra_workspace/astra_tools/betti_calculator.py, one level below
what the dependency-confusion guard checked. Worse, pip's failure surfaced
its irrelevant 'consider upgrading pip' notice as the error, so she then
tried INSTALL: pip and INSTALL: pip --upgrade.

Pinned: (1) a name matching a module ONE SUBDIRECTORY DEEP in workspace or
project root is refused with import teaching, without touching pip;
(2) when pip does fail, the surfaced line is the one naming the real
failure (No matching distribution), never the upgrade notice, plus a
'no such public package' hint.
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
import threading
import types
import unittest
from unittest.mock import patch

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from test_offline_research_hint import _load_artificer  # noqa: E402




def _bare(workspace):
    A = _load_artificer()
    a = A.Artificer.__new__(A.Artificer)
    a.lock = threading.Lock()
    a.workspace = workspace
    a.exec_cfg = types.SimpleNamespace(pip_timeout=5)
    return a


class InstallLocalModuleGuard(unittest.TestCase):
    def setUp(self):
        self.ws = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.ws, "astra_tools"))
        with open(os.path.join(self.ws, "astra_tools", "betti_calculator.py"),
                  "w", encoding="utf-8") as fh:
            fh.write("def compute_betti_from_embeddings(e):\n    return {}\n")

    def tearDown(self):
        shutil.rmtree(self.ws, ignore_errors=True)

    def test_own_subdir_tool_refused_with_import_teaching(self):
        a = _bare(self.ws)
        A = _load_artificer()
        with patch.object(A, "subprocess") as sp:
            out = A.Artificer.install_package(a, "betti_calculator")
            sp.run.assert_not_called()
        self.assertTrue(out.startswith("ERROR"), out)
        self.assertIn("YOUR OWN module", out)
        self.assertIn("astra_tools/betti_calculator.py", out)
        self.assertIn("from astra_tools.betti_calculator import", out)

    def test_real_pip_failure_surfaces_the_real_line_not_upgrade_notice(self):
        a = _bare(self.ws)
        A = _load_artificer()
        fake = types.SimpleNamespace(
            returncode=1,
            stderr=("ERROR: Could not find a version that satisfies the "
                    "requirement nosuchpkg (from versions: none)\n"
                    "ERROR: No matching distribution found for nosuchpkg\n"
                    "WARNING: You are using pip version 21.0\n"
                    "You should consider upgrading via the "
                    "'python -m pip install --upgrade pip' command.\n"),
            stdout="")
        with patch.object(A.subprocess, "run", return_value=fake):
            out = A.Artificer.install_package(a, "nosuchpkg")
        self.assertIn("No matching distribution", out)
        self.assertIn("NO public package", out)
        self.assertNotIn("upgrading", out.split("--")[0])

    def test_genuine_package_name_still_reaches_pip(self):
        a = _bare(self.ws)
        A = _load_artificer()
        fake = types.SimpleNamespace(returncode=0, stderr="", stdout="ok")
        with patch.object(A.subprocess, "run", return_value=fake) as sp:
            out = A.Artificer.install_package(a, "ripser")
            sp.assert_called_once()
        self.assertIn("SUCCESS", out)


if __name__ == "__main__":
    unittest.main()
