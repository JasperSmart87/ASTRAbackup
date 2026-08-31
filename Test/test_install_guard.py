"""
test_install_guard.py — dependency-confusion guard on INSTALL (2026-07-08).

Live 21:59–22:04: a confabulated import (`astra_tools.betti_calculator` — never
FORGEd) sent the repair loop to `pip install astra_tools` against PUBLIC PyPI,
three times. A local package name resolved from the public index is the classic
dependency-confusion attack: whoever registers the name upstream gets their code
imported into her body. The artificer must refuse local names and translate the
intention to the correct primitive (FORGE the missing tool).
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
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


def _load_artificer():
    """Import artificer with optional heavy deps stubbed (sandbox-proof).

    Handles BOTH failure shapes, repeatedly, so a fresh sandbox with none of
    the optional deps still runs this guard test (audit 2026-07-09: the
    original single-retry stub died on `from ddgs import DDGS` -- the bare
    stub module had no DDGS attribute -> ImportError, 5 gate failures that
    were environment noise, not regressions):
      - ModuleNotFoundError('X')            -> stub module X
      - ImportError cannot import name Y of X -> stub attribute X.Y
    """
    import re as _re
    for _ in range(32):
        try:
            import artificer
            return artificer
        except ModuleNotFoundError as e:
            _name = str(e).split("'")[1]
            sys.modules[_name] = types.ModuleType(_name)
        except ImportError as e:
            _m = _re.search(r"cannot import name '([^']+)' from '([^']+)'", str(e))
            if not _m:
                raise
            _attr, _mod = _m.group(1), _m.group(2)
            if _mod not in sys.modules:
                sys.modules[_mod] = types.ModuleType(_mod)
            setattr(sys.modules[_mod], _attr, type(_attr, (), {}))
    raise ImportError("artificer stubbing did not converge")


class _Fake:
    def __init__(self, ws):
        self.workspace = ws
        self.lock = threading.Lock()
        self.exec_cfg = types.SimpleNamespace(pip_timeout=5)


class LocalNameInstallRefused(unittest.TestCase):
    def setUp(self):
        A = _load_artificer()
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "ws_local_pkg"))
        self.fake = _Fake(self.td)
        self.fake.install_package = A.Artificer.install_package.__get__(self.fake)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.td, ignore_errors=True)

    def test_workspace_local_dir_refused(self):
        r = self.fake.install_package("ws_local_pkg")
        self.assertIn("LOCAL module", r)
        self.assertIn("FORGE", r)

    def test_project_root_package_refused(self):
        # astra_tools/ is a real directory at the project root
        r = self.fake.install_package("astra_tools")
        self.assertIn("LOCAL module", r)

    def test_project_root_module_refused_even_with_dotted_name(self):
        # the guard must key on the TOP-LEVEL name (pip installs top-level dists)
        r = self.fake.install_package("astra_tools.betti_calculator")
        self.assertIn("LOCAL module", r)

    def test_builtin_shortcircuits_before_guard(self):
        r = self.fake.install_package("json")
        self.assertIn("built-in", r)


if __name__ == "__main__":
    unittest.main()


class InstallChainSplit(unittest.TestCase):
    """Run 51 (live 2026-07-15 18:55-19:33): `INSTALL: ripser | INSTALL:
    persim` failed identically FIVE times across two projects and helped get
    a 2-minute-old project rotated. The pipe-chain is her natural way to ask
    for several packages; the dispatcher now splits it, sanitizes every name
    BEFORE pip, installs in order (max 4), and the single-name error teaches
    the chain form."""

    def _t(self):
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from dream_exec import ChainExecutorMixin
        class _T(ChainExecutorMixin):
            pass
        t = _T.__new__(_T)
        t._root = tempfile.mkdtemp()          # no snapshot -> auto-complete inert
        t.brain = SimpleNamespace(artificer=MagicMock())
        t.brain.artificer.install_package = MagicMock(
            side_effect=lambda p: f"SUCCESS: Installed {p}")
        return t

    def test_chain_with_repeated_verb_installs_both(self):
        t = self._t()
        out = t._execute_architect_command("INSTALL: ripser | INSTALL: persim")
        self.assertIn("ripser: SUCCESS", out)
        self.assertIn("persim: SUCCESS", out)
        calls = [c.args[0] for c in t.brain.artificer.install_package.call_args_list]
        self.assertEqual(calls, ["ripser", "persim"])

    def test_plain_name_chain_installs_all(self):
        t = self._t()
        out = t._execute_architect_command("INSTALL: ripser | persim")
        self.assertEqual(t.brain.artificer.install_package.call_count, 2)
        self.assertIn("persim: SUCCESS", out)

    def test_bad_segment_refused_before_pip(self):
        t = self._t()
        out = t._execute_architect_command(
            "INSTALL: ripser | persim and friends")
        self.assertIn("ERROR", out)
        t.brain.artificer.install_package.assert_not_called()

    def test_single_bad_name_teaches_chain_form(self):
        t = self._t()
        out = t._execute_architect_command("INSTALL: ripser and persim")
        self.assertIn("ERROR", out)
        self.assertIn("INSTALL: ripser | persim", out)   # the teaching
        t.brain.artificer.install_package.assert_not_called()

    def test_chain_capped_at_four(self):
        t = self._t()
        out = t._execute_architect_command("INSTALL: a1 | a2 | a3 | a4 | a5")
        self.assertIn("ERROR", out)
        self.assertIn("max 4", out)
        t.brain.artificer.install_package.assert_not_called()

