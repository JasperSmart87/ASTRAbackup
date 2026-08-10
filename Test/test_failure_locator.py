# -*- coding: utf-8 -*-
"""Gradient B2: failure_locator unique windows from recorded tracebacks."""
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

import failure_locator as fl  # noqa: E402


class FailureLocator(unittest.TestCase):
    def _tb(self, path: Path, line: int, exc: str = "ImportError", msg: str = "x") -> str:
        return (
            "Traceback (most recent call last):\n"
            f'  File "{path.as_posix()}", line {line}, in run_probe\n'
            "    do_it()\n"
            f"{exc}: {msg}\n"
        )

    def test_three_recorded_tracebacks(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cases = []
            for i, (name, line_body, lineno) in enumerate([
                ("mod_a.py", "def run_probe():\n    alpha_unique_token_aaa = 1\n    return alpha_unique_token_aaa\n", 2),
                ("mod_b.py", "def run_probe():\n    beta_unique_token_bbb = 2\n    return beta_unique_token_bbb\n", 2),
                ("pkg/mod_c.py", "def run_probe():\n    gamma_unique_token_ccc = 3\n    return gamma_unique_token_ccc\n", 2),
            ]):
                p = root / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(line_body, encoding="utf-8")
                cases.append((p, lineno, self._tb(p, lineno, "ValueError", f"case{i}")))

            # Point PROJECT
            old = fl.PROJECT
            try:
                fl.PROJECT = root
                for p, lineno, tb in cases:
                    loc = fl.locate_from_text(tb, root=root)
                    self.assertIsNotNone(loc, msg=tb)
                    assert loc is not None
                    self.assertEqual(loc["line"], lineno)
                    self.assertTrue(loc["old_text"])
                    body = p.read_text(encoding="utf-8")
                    self.assertEqual(body.count(loc["old_text"]), 1)
            finally:
                fl.PROJECT = old

    def test_ambiguous_returns_none(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p = root / "dup.py"
            p.write_text("z = 0\n" * 10, encoding="utf-8")
            tb = self._tb(p, 3, "RuntimeError", "dup")
            old = fl.PROJECT
            try:
                fl.PROJECT = root
                loc = fl.locate_from_text(tb, root=root)
                # single line "z = 0\n" appears many times → None
                self.assertIsNone(loc)
            finally:
                fl.PROJECT = old


if __name__ == "__main__":
    unittest.main()
