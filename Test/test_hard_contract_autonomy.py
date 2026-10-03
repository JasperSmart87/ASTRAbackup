# -*- coding: utf-8 -*-
"""Hard require_contract when autonomy price is low."""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT / "tools"))


def _load_sc():
    p = ROOT / "tools" / "self_checkpoint.py"
    spec = importlib.util.spec_from_file_location("sc_hc", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class HardContractAutonomy(unittest.TestCase):
    def test_low_autonomy_requires_contract_without_env_force(self):
        sc = _load_sc()
        # Isolate snap / history
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            sc.SNAP_FILE = td_p / "snap.json"
            sc.HISTORY_FILE = td_p / "hist.json"
            sc.PROJECT = td_p
            # Mock gates that would otherwise run eval/git
            sc._compile_all = lambda: (True, [])
            sc._run_eval = lambda: {"score": 1.0, "passed": 10, "total": 10}
            sc._eval_unavailable = lambda ev: False
            sc._git_available = lambda: False
            sc._snap_backup = lambda label: str(td_p / "bak")
            # Low autonomy
            fake_price = {
                "autonomy": 0.1,
                "threshold": 0.45,
                "require_contract": True,
                "components": {"blast_radius": 0.9},
            }
            with mock.patch.dict(os.environ, {
                "ASTRA_CONTRACT_PATH": "",
                "ASTRA_REQUIRE_CONTRACT": "0",
                "ASTRA_CONTRACT_BYPASS": "0",
            }, clear=False):
                # patch imports used inside cmd_pre
                import sys as _sys
                tools = str(ROOT / "tools")
                if tools not in _sys.path:
                    _sys.path.insert(0, tools)
                with mock.patch("autonomy_price.price", return_value=fake_price), \
                     mock.patch("repo_health.refuse_pre_if_locked", return_value=(True, "ok")), \
                     mock.patch("immutable_check.refuse_pre_if_immutable_broken", return_value=(True, "ok")):
                    # Also patch Path resolve for refuse helpers already mocked
                    rc = sc.cmd_pre("test low autonomy", "continuity.py")
            self.assertEqual(rc, 8, "low autonomy without contract must return 8")

    def test_bypass_allows_pre(self):
        sc = _load_sc()
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            sc.SNAP_FILE = td_p / "snap.json"
            sc.HISTORY_FILE = td_p / "hist.json"
            sc.PROJECT = td_p
            sc._compile_all = lambda: (True, [])
            sc._run_eval = lambda: {"score": 1.0, "passed": 10, "total": 10}
            sc._eval_unavailable = lambda ev: False
            sc._git_available = lambda: False
            sc._snap_backup = lambda label: str(td_p / "bak")
            fake_price = {
                "autonomy": 0.1,
                "threshold": 0.45,
                "require_contract": True,
                "components": {"blast_radius": 0.9},
            }
            with mock.patch.dict(os.environ, {
                "ASTRA_CONTRACT_PATH": "",
                "ASTRA_CONTRACT_BYPASS": "1",
            }, clear=False):
                with mock.patch("autonomy_price.price", return_value=fake_price), \
                     mock.patch("repo_health.refuse_pre_if_locked", return_value=(True, "ok")), \
                     mock.patch("immutable_check.refuse_pre_if_immutable_broken", return_value=(True, "ok")):
                    rc = sc.cmd_pre("test bypass", "honesty.py")
            self.assertEqual(rc, 0)
            self.assertTrue(sc.SNAP_FILE.is_file())


if __name__ == "__main__":
    unittest.main()
