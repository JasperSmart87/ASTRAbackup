# -*- coding: utf-8 -*-
"""Ticket 14: missing astra_tools API → FORGE directive; no repair on exp_*."""
from __future__ import annotations

import types
import unittest

from continuity import is_disposable_experiment_script
from dream_exec import ChainExecutorMixin


class _T(ChainExecutorMixin):
    def __init__(self):
        self._root = "."
        self.brain = types.SimpleNamespace(
            artificer=types.SimpleNamespace(
                tools_dir="astra_tools", workspace="."
            )
        )


class ForgeDirective(unittest.TestCase):
    def test_missing_symbol_suggests_forge(self):
        t = _T()
        # koch_curve was forged (Item-1); use a still-missing symbol.
        msg = t._missing_astra_tools_symbol(
            "from astra_tools.fractals import julia_set\nprint(julia_set(3))"
        )
        self.assertIsNotNone(msg)
        self.assertIn("FORGE NEEDED", msg)
        self.assertIn("FORGE:", msg)
        self.assertIn("julia_set", msg)
        self.assertIn("fractals.py", msg)
        self.assertNotIn("no file was written", msg.lower())

    def test_missing_module_suggests_forge(self):
        t = _T()
        msg = t._missing_astra_tools_import(
            "from astra_tools.signals import fft_peak"
        )
        self.assertIsNotNone(msg)
        self.assertIn("FORGE NEEDED", msg)
        self.assertIn("signals.py", msg)

    def test_real_symbol_passes(self):
        t = _T()
        msg = t._missing_astra_tools_symbol(
            "from astra_tools.fractals import sierpinski\nprint(sierpinski(100).shape)"
        )
        self.assertIsNone(msg)


class DisposableNoRepair(unittest.TestCase):
    def test_exp_is_disposable(self):
        self.assertTrue(is_disposable_experiment_script("exp_koch_curve.py"))
        self.assertTrue(
            is_disposable_experiment_script("paper/experiments/exp_x.py")
        )
        self.assertFalse(is_disposable_experiment_script("astra_tools/fractals.py"))

    def test_bridge_skips_disposable_repair_target(self):
        from omega_bridge import OmegaBridge

        class _B(OmegaBridge):
            def __init__(self):
                pass

        hist = [
            "Step 1 [EXPERIMENT]: EXPERIMENT: exp_koch | from astra_tools.fractals "
            "import koch_curve -> RUNTIME_FAILED Traceback ImportError: cannot "
            "import name 'koch_curve' File: exp_koch_curve.py",
        ]
        # Should not return a repair target for disposable exp
        t = _B()._active_repair_target(hist)
        if t is not None:
            # if something returned, it must not be the exp file
            self.assertFalse(
                str(t.get("filename") or "").lower().startswith("exp_"),
                msg=t,
            )


class SynthesisForgeable(unittest.TestCase):
    def test_capability_block_mentions_forge(self):
        import dream

        inst = dream.Subconscious.__new__(dream.Subconscious)
        inst._root = "."
        block = inst._toolkit_capability_block()
        self.assertIn("FORGE", block)
        self.assertIn("astra_tools", block)


if __name__ == "__main__":
    unittest.main()
