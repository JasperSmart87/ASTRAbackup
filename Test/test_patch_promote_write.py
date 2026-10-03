"""Ticket 2: PATCH ALL missing file promotes to WRITE."""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import MagicMock

from dream_exec import ChainExecutorMixin


def _make(root):
    class T(ChainExecutorMixin):
        pass
    t = T.__new__(T)
    t._root = root
    t.brain = MagicMock()
    t.brain.artificer.workspace = os.path.join(root, "astra_workspace")
    t.brain.artificer.write_document = MagicMock(
        return_value="SUCCESS: wrote file")
    t.brain.artificer.patch_document = MagicMock(
        return_value="ERROR: should not patch")
    return t


class PatchPromoteWrite(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "astra_workspace"))
        os.makedirs(os.path.join(self.td, "astra_tools"))
        os.makedirs(os.path.join(self.td, "tools"))

    def test_promote_all_missing_to_write(self):
        t = _make(self.td)
        # Intercept WRITE path via execute
        calls = []
        def _exec(cmd):
            calls.append(cmd)
            if str(cmd).upper().startswith("WRITE:"):
                return "SUCCESS: created"
            return "ERROR: unexpected"
        t._execute_architect_command = _exec
        # Call promote helper directly
        prom = t._try_promote_patch_to_write(
            "astra_tools/topology/dominant_b0.py",
            "ALL",
            "def dominant_b0(x):\n    return 1\n",
        )
        self.assertIsNotNone(prom)
        self.assertTrue(prom.startswith("WRITE:"))
        self.assertIn("astra_tools/dominant_b0.py", prom)
        self.assertNotIn("topology/dominant", prom)

    def test_specific_old_missing_not_promoted(self):
        t = _make(self.td)
        prom = t._try_promote_patch_to_write(
            "astra_tools/new_tool.py",
            "def old(): pass",
            "def new(): pass",
        )
        self.assertIsNone(prom)

    def test_existing_file_not_promoted(self):
        path = os.path.join(self.td, "astra_tools", "exists.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        t = _make(self.td)
        prom = t._try_promote_patch_to_write(
            "astra_tools/exists.py", "ALL", "x = 2\n")
        self.assertIsNone(prom)


if __name__ == "__main__":
    unittest.main()
