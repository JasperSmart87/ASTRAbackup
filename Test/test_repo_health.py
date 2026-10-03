# -*- coding: utf-8 -*-
"""Gradient C2: repo_health message rules + lock refuse."""
from __future__ import annotations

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

import repo_health as rh  # noqa: E402


class RepoHealthMessages(unittest.TestCase):
    def test_reject_at_sign(self):
        ok, why = rh.is_message_ok("@")
        self.assertFalse(ok)
        self.assertTrue(
            "short" in why.lower() or "degenerate" in why.lower(),
            msg=why,
        )

    def test_reject_short(self):
        ok, _ = rh.is_message_ok("hi there")
        self.assertFalse(ok)

    def test_accept_normal(self):
        ok, why = rh.is_message_ok("Fix trust arithmetic for zero deltas")
        self.assertTrue(ok, why)

    def test_refuse_pre_when_lock_present(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            git = root / ".git"
            git.mkdir()
            (git / "index.lock").write_text("locked", encoding="utf-8")
            ok, why = rh.refuse_pre_if_locked(root)
            self.assertFalse(ok)
            self.assertIn("index.lock", why)

    def test_refuse_pre_ok_without_lock(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".git").mkdir()
            # Without a real git repo, integrity may soft-pass via fallbacks
            with mock.patch.object(rh, "check_index_integrity",
                                   return_value={"ok": True, "detail": "mock"}):
                ok, why = rh.refuse_pre_if_locked(root)
            self.assertTrue(ok, why)


if __name__ == "__main__":
    unittest.main()
