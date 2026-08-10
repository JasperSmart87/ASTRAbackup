"""READ astra_tools inventory + symbol guard path + repair abandon cooldown."""
from __future__ import annotations

import os
import tempfile
import types
import unittest
from unittest.mock import MagicMock

from coder import Coder
from config import CONFIG
from continuity import (
    record_repair_abandon,
    repair_abandon_cooled,
    tick_repair_abandon_cooldowns,
    _active_repair,
    _count_unsatisfiable_repair_fails,
)
from dream_exec import ChainExecutorMixin


class ReadAstraToolsSurface(unittest.TestCase):
    def setUp(self):
        self.coder = Coder(MagicMock(), CONFIG)

    def test_read_astra_tools_directory_lists_exports(self):
        out = self.coder.read_code("astra_tools")
        self.assertNotIn("ERROR:", out[:20])
        self.assertIn("fractals.py", out)
        self.assertIn("sierpinski", out)
        self.assertIn("topology.py", out)
        self.assertIn("READ: astra_tools/fractals.py", out)

    def test_read_astra_tools_fractals_file(self):
        out = self.coder.read_code("astra_tools/fractals.py")
        self.assertIn("def sierpinski", out)
        self.assertIn("box_count_dimension", out)


class SymbolGuardUsesProjectTools(unittest.TestCase):
    def setUp(self):
        self.ex = ChainExecutorMixin.__new__(ChainExecutorMixin)
        self.ex._root = os.path.abspath(os.path.dirname(__file__))
        self.ex.brain = types.SimpleNamespace(
            artificer=types.SimpleNamespace(
                workspace=os.path.join(self.ex._root, "astra_workspace"),
                tools_dir=os.path.join(self.ex._root, "astra_tools"),
            )
        )

    def test_koch_curve_passes_now_that_forged(self):
        """Item-1 landed koch_curve; missing-symbol guard must not block it."""
        msg = self.ex._missing_astra_tools_symbol(
            "from astra_tools.fractals import koch_curve\n"
            "print(koch_curve(3))"
        )
        self.assertIsNone(msg)

    def test_missing_symbol_blocked_with_real_exports(self):
        msg = self.ex._missing_astra_tools_symbol(
            "from astra_tools.fractals import julia_set\n"
            "print(julia_set(3))"
        )
        self.assertIsNotNone(msg)
        self.assertIn("julia_set", msg)
        self.assertIn("sierpinski", msg)
        self.assertIn("box_count_dimension", msg)
        self.assertNotIn("annotations", msg)

    def test_sierpinski_passes(self):
        self.assertIsNone(self.ex._missing_astra_tools_symbol(
            "from astra_tools.fractals import sierpinski\npts = sierpinski(100)"
        ))


class RepairAbandonCooldown(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "tools"))
        self.ws = os.path.join(self.td, "astra_workspace")
        os.makedirs(self.ws)
        os.environ["ASTRA_REPAIR_ABANDON_COOLDOWN"] = "3"
        os.environ["ASTRA_REPAIR_ABANDON_FAILS"] = "3"

    def tearDown(self):
        os.environ.pop("ASTRA_REPAIR_ABANDON_COOLDOWN", None)
        os.environ.pop("ASTRA_REPAIR_ABANDON_FAILS", None)

    def test_record_and_cool(self):
        record_repair_abandon(
            root=self.td, filename="exp_demo.py", reason="thrash")
        self.assertTrue(
            repair_abandon_cooled(root=self.td, filename="exp_demo.py"))
        self.assertFalse(
            repair_abandon_cooled(root=self.td, filename="other.py"))

    def test_tick_expires(self):
        record_repair_abandon(
            root=self.td, filename="exp_demo.py", reason="thrash")
        tick_repair_abandon_cooldowns(root=self.td)
        tick_repair_abandon_cooldowns(root=self.td)
        tick_repair_abandon_cooldowns(root=self.td)
        self.assertFalse(
            repair_abandon_cooled(root=self.td, filename="exp_demo.py"))

    def test_active_repair_skips_cooled_instrument(self):
        record_repair_abandon(
            root=self.td, filename="fractals.py", reason="prior")
        hist = [
            "Step 1 [RUN]: RUN: astra_tools/fractals.py\n"
            "File: astra_tools/fractals.py\n"
            "Exception: SyntaxError: bad\n"
            "[OUTCOME]: RUNTIME_FAILED",
        ]
        self.assertIsNone(_active_repair(hist, workspace=self.ws))


class DisposableExpNoRepairLatch(unittest.TestCase):
    """Ticket 4: failed exp_*.py must not open mode=repair."""

    def test_exp_import_error_no_repair_mode(self):
        from continuity import _active_repair

        hist = [
            "Step 1 [EXPERIMENT]: EXPERIMENT: exp_koch_curve | "
            "from astra_tools.fractals import koch_curve\n"
            "ERROR: EXPERIMENT 'exp_koch_curve' failed.\n"
            "File: paper/experiments/exp_koch_curve.py\n"
            "Exception: ImportError: cannot import name 'koch_curve'\n"
            "[OUTCOME]: RUNTIME_FAILED",
        ]
        self.assertIsNone(_active_repair(hist))

    def test_instrument_path_still_can_repair(self):
        from continuity import _active_repair, is_repairable_instrument
        import os

        root = os.path.abspath(os.path.dirname(__file__))
        self.assertTrue(
            is_repairable_instrument("astra_tools/fractals.py", root=root)
        )
        hist = [
            "Step 1 [RUN]: RUN: astra_tools/fractals.py\n"
            "File: astra_tools/fractals.py\n"
            "Exception: SyntaxError: invalid syntax\n"
            "[OUTCOME]: RUNTIME_FAILED",
        ]
        ob = _active_repair(hist, workspace=os.path.join(root, "astra_workspace"))
        self.assertIsNotNone(ob)
        self.assertEqual(ob["mode"], "repair")
        self.assertIn("fractals", ob["filename"])


if __name__ == "__main__":
    unittest.main()
