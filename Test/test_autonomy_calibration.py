# -*- coding: utf-8 -*-
"""calibration() must not be computable from ledger debris.

2026-09-01: 66 of her last 80 edit_ledger rows came from multi_shadow's
selftest fixture tools/_ms_selftest_target.py -- a file created and deleted
inside a test run. The metric read 1 accepted / 79 rejected = 0.0125 and fed
15% of her autonomy score, so her own test suite was throttling her SI.

These tests pin the two properties that stop it recurring:
  * a row whose target cannot be inspected is not evidence, and
  * a burst of such rows must not flush the window of real evidence.
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT))

import autonomy_price as ap  # noqa: E402


# A target that certainly exists, and one that certainly does not.
REAL_TARGET = "continuity.py"
GONE_TARGET = "tools/_no_such_file_ever_written.py"
FIXTURE_TARGET = "tools/_ms_selftest_target.py"


def row(target, accepted, **extra):
    r = {
        "ts": "2026-09-01T00:00:00",
        "target_file": target,
        "accepted": accepted,
        "author": "multi_shadow",
        "source": "multi_shadow",
        "status": "evaluated",
    }
    r.update(extra)
    return r


class LedgerTemp:
    """Point calibration() at a throwaway ledger for the duration."""

    def __init__(self, tc, rows):
        self.tc = tc
        self.rows = rows

    def __enter__(self):
        self.dir = tempfile.TemporaryDirectory()
        p = Path(self.dir.name) / "edit_ledger.jsonl"
        with io.open(p, "w", encoding="utf-8", newline="\n") as f:
            for r in self.rows:
                f.write(json.dumps(r) + "\n")
        self.prev = os.environ.get("ASTRA_EDIT_LEDGER_PATH")
        os.environ["ASTRA_EDIT_LEDGER_PATH"] = str(p)
        return p

    def __exit__(self, *exc):
        if self.prev is None:
            os.environ.pop("ASTRA_EDIT_LEDGER_PATH", None)
        else:
            os.environ["ASTRA_EDIT_LEDGER_PATH"] = self.prev
        self.dir.cleanup()
        return False


class RowFilter(unittest.TestCase):
    """is_real_edit_row: only rows about inspectable real files count."""

    def test_real_row_counts(self):
        self.assertTrue(ap.is_real_edit_row(row(REAL_TARGET, False)))
        self.assertTrue(ap.is_real_edit_row(row(REAL_TARGET, True)))

    def test_missing_file_rejected(self):
        self.assertFalse(ap.is_real_edit_row(row(GONE_TARGET, False)))

    def test_fixture_target_rejected_even_if_present(self):
        # The fixture name is disqualifying on its own, because during a
        # multi_shadow selftest the file genuinely exists on disk.
        p = ROOT / FIXTURE_TARGET
        created = False
        if not p.exists():
            p.write_text("", encoding="utf-8")
            created = True
        try:
            self.assertTrue(p.is_file())
            self.assertFalse(ap.is_real_edit_row(row(FIXTURE_TARGET, False)))
            self.assertFalse(
                ap.is_real_edit_row(row("tools/_ms_selftest_target_1234.py", False))
            )
        finally:
            if created:
                try:
                    p.unlink()
                except OSError:
                    pass

    def test_empty_target_rejected(self):
        self.assertFalse(ap.is_real_edit_row(row("", False)))
        self.assertFalse(ap.is_real_edit_row(row(None, False)))

    def test_ungraded_and_malformed_rejected(self):
        self.assertFalse(ap.is_real_edit_row(row(REAL_TARGET, None)))
        self.assertFalse(ap.is_real_edit_row({"target_file": REAL_TARGET}))
        self.assertFalse(ap.is_real_edit_row("not a dict"))
        self.assertFalse(ap.is_real_edit_row(None))


class CalibrationWindow(unittest.TestCase):

    def test_fixture_burst_is_not_counted(self):
        """The exact 2026-09-01 shape: real rows buried under fixture debris."""
        rows = [row(REAL_TARGET, True) for _ in range(5)]
        rows += [row(REAL_TARGET, False) for _ in range(5)]
        rows += [row(FIXTURE_TARGET, False) for _ in range(66)]
        with LedgerTemp(self, rows):
            out = ap.calibration()
        self.assertEqual(out["source"], "edit_ledger")
        self.assertEqual(out["n"], 10)
        self.assertEqual(out["skipped_unreal"], 66)
        # 5/10, not 5/76.
        self.assertAlmostEqual(out["calibration"], 0.5, places=4)

    def test_burst_does_not_flush_the_window(self):
        """A burst must cost reach, not evidence.

        80 real rows, then a burst of 200 fixture rows. The window still holds
        all 80 real ones.
        """
        rows = [row(REAL_TARGET, True) for _ in range(20)]
        rows += [row(REAL_TARGET, False) for _ in range(60)]
        rows += [row(FIXTURE_TARGET, False) for _ in range(200)]
        with LedgerTemp(self, rows):
            out = ap.calibration()
        self.assertEqual(out["n"], ap._CAL_WINDOW)
        self.assertAlmostEqual(out["calibration"], 0.25, places=4)

    def test_window_is_capped_at_cal_window(self):
        rows = [row(REAL_TARGET, False) for _ in range(200)]
        rows += [row(REAL_TARGET, True) for _ in range(10)]
        with LedgerTemp(self, rows):
            out = ap.calibration()
        self.assertEqual(out["n"], ap._CAL_WINDOW)
        self.assertAlmostEqual(out["calibration"], 10.0 / ap._CAL_WINDOW, places=4)

    def test_missing_targets_are_dropped(self):
        rows = [row(GONE_TARGET, False) for _ in range(40)]
        rows += [row(REAL_TARGET, True) for _ in range(3)]
        rows += [row(REAL_TARGET, False) for _ in range(3)]
        with LedgerTemp(self, rows):
            out = ap.calibration()
        self.assertEqual(out["n"], 6)
        self.assertAlmostEqual(out["calibration"], 0.5, places=4)

    def test_too_few_real_rows_falls_back_to_neutral(self):
        rows = [row(FIXTURE_TARGET, False) for _ in range(50)]
        rows += [row(REAL_TARGET, True) for _ in range(2)]
        with LedgerTemp(self, rows):
            out = ap.calibration()
        self.assertEqual(out["source"], "default_neutral")
        self.assertAlmostEqual(out["calibration"], 0.5, places=4)
        self.assertEqual(out["n"], 2)
        self.assertIn("reason", out)

    def test_empty_ledger_is_neutral(self):
        with LedgerTemp(self, []):
            out = ap.calibration()
        self.assertEqual(out["source"], "default_neutral")
        self.assertAlmostEqual(out["calibration"], 0.5, places=4)

    def test_malformed_lines_do_not_raise(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "edit_ledger.jsonl"
            with io.open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write("not json\n")
                f.write("{broken\n")
                f.write("\n")
                for _ in range(6):
                    f.write(json.dumps(row(REAL_TARGET, False)) + "\n")
            prev = os.environ.get("ASTRA_EDIT_LEDGER_PATH")
            os.environ["ASTRA_EDIT_LEDGER_PATH"] = str(p)
            try:
                out = ap.calibration()
            finally:
                if prev is None:
                    os.environ.pop("ASTRA_EDIT_LEDGER_PATH", None)
                else:
                    os.environ["ASTRA_EDIT_LEDGER_PATH"] = prev
        self.assertEqual(out["n"], 6)
        self.assertAlmostEqual(out["calibration"], 0.0, places=4)

    def test_result_is_bounded(self):
        for rows in (
            [row(REAL_TARGET, True) for _ in range(30)],
            [row(REAL_TARGET, False) for _ in range(30)],
        ):
            with LedgerTemp(self, rows):
                out = ap.calibration()
            self.assertGreaterEqual(out["calibration"], 0.0)
            self.assertLessEqual(out["calibration"], 1.0)


class HonestSemantics(unittest.TestCase):
    """The docstring must not claim to be a calibration score."""

    def test_docstring_names_acceptance_rate(self):
        doc = (ap.calibration.__doc__ or "").upper()
        self.assertIn("ACCEPTANCE RATE", doc)

    def test_price_still_reports_calibration_component(self):
        p = ap.price("honesty.py")
        self.assertIn("calibration", p["components"])
        self.assertGreaterEqual(p["components"]["calibration"], 0.0)
        self.assertLessEqual(p["components"]["calibration"], 1.0)

    def test_threshold_and_weights_untouched(self):
        # Guard: this fix must not have moved the price of autonomy.
        self.assertAlmostEqual(ap.DEFAULT_THRESHOLD, 0.45, places=6)
        src = (Path(ap.__file__).read_text(encoding="utf-8"))
        self.assertIn("(1.0 - blast) * 0.35", src)
        self.assertIn("revers * 0.25", src)
        self.assertIn("verify * 0.25", src)
        self.assertIn("calib * 0.15", src)


if __name__ == "__main__":
    unittest.main()
