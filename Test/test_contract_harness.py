# -*- coding: utf-8 -*-
"""Beyond X2: contract linter + must_fail_before / must_pass_after."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

import contract_harness as ch  # noqa: E402


class ContractLinter(unittest.TestCase):
    def test_reject_assert_true(self):
        ok, problems = ch.lint_contract_source(
            "assert True\n",
            target_file="continuity.py",
        )
        self.assertFalse(ok)
        self.assertTrue(any("tautology" in p for p in problems))

    def test_reject_no_target_ref(self):
        src = "def test_x():\n    assert 1 + 1 == 2\n"
        ok, problems = ch.lint_contract_source(
            src, target_file="continuity.py", symbol="resolve_obligation"
        )
        self.assertFalse(ok)

    def test_accept_real_property(self):
        src = (
            "from continuity import resolve_obligation\n"
            "def test_x():\n"
            "    assert resolve_obligation is not None\n"
        )
        ok, problems = ch.lint_contract_source(
            src, target_file="continuity.py", symbol="resolve_obligation"
        )
        self.assertTrue(ok, msg=problems)


class ContractFailBefore(unittest.TestCase):
    def test_must_fail_before_gate(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c_fail.py"
            # Always fails
            p.write_text(
                "def test_always_fail():\n"
                "    from continuity import resolve_obligation\n"
                "    assert resolve_obligation is None  # false\n",
                encoding="utf-8",
            )
            r = ch.verify_pre(
                str(p),
                target_file="continuity.py",
                symbol="resolve_obligation",
                must_fail_before=True,
            )
            self.assertTrue(r["ok"], msg=r)

    def test_must_fail_before_rejects_already_passing(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c_pass.py"
            p.write_text(
                "def test_always_pass():\n"
                "    from continuity import resolve_obligation\n"
                "    assert resolve_obligation is not None\n",
                encoding="utf-8",
            )
            r = ch.verify_pre(
                str(p),
                target_file="continuity.py",
                symbol="resolve_obligation",
                must_fail_before=True,
            )
            self.assertFalse(r["ok"])
            self.assertEqual(r.get("stage"), "must_fail_before")


if __name__ == "__main__":
    unittest.main()
