# -*- coding: utf-8 -*-
"""Gradient C1: atexit/signal clean exit records sleep; next wake is clean."""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest

import sleep_ledger


class CleanExitLedger(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        # Reset module-level handler state between tests
        sleep_ledger._HANDLERS_INSTALLED = False
        sleep_ledger._EXIT_RECORDED = False
        sleep_ledger._HANDLER_ROOT = ""
        sleep_ledger._CYCLE_GETTER = None

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)
        sleep_ledger._HANDLERS_INSTALLED = False
        sleep_ledger._EXIT_RECORDED = False

    def test_record_clean_exit_then_wake_is_clean(self):
        sleep_ledger._HANDLER_ROOT = self.td
        sleep_ledger._record_clean_exit("unit test stop", initiated_by="signal")
        events = sleep_ledger.read_tail(self.td, 5)
        self.assertEqual(events[-1]["event"], "sleep")
        self.assertEqual(events[-1]["initiated_by"], "signal")
        wake = sleep_ledger.wake(self.td)
        self.assertEqual(wake["prev_end"], "clean")

    def test_self_sleep_still_chosen(self):
        sleep_ledger.append_event(
            self.td, "sleep", initiated_by="self", reason="nap"
        )
        wake = sleep_ledger.wake(self.td)
        self.assertEqual(wake["prev_end"], "chosen_sleep")

    def test_install_handlers_idempotent(self):
        ok1 = sleep_ledger.install_clean_exit_handlers(self.td)
        ok2 = sleep_ledger.install_clean_exit_handlers(self.td)
        self.assertTrue(ok1)
        self.assertFalse(ok2)

    def test_cycle_count_field(self):
        sleep_ledger._HANDLER_ROOT = self.td
        sleep_ledger._CYCLE_GETTER = lambda: 42
        sleep_ledger._record_clean_exit("c", initiated_by="atexit")
        e = sleep_ledger.read_tail(self.td, 1)[-1]
        self.assertEqual(e.get("cycle_count"), 42)

    def test_mark_exit_prevents_double(self):
        sleep_ledger._HANDLER_ROOT = self.td
        sleep_ledger.mark_exit_already_recorded()
        sleep_ledger._record_clean_exit("should not write", initiated_by="atexit")
        self.assertEqual(sleep_ledger.read_tail(self.td, 5), [])


if __name__ == "__main__":
    unittest.main()
