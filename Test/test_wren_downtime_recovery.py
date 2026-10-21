"""Wren 21 Oct 2026, ASTRA_DOWNTIME_RECOVERY: time down is rest for the energy reserve, and a page reload
continues from this session's own record instead of the boot copy."""
from __future__ import annotations
import math, os, sys, time, unittest
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
import body_continuity as bc  # noqa: E402

SNAP = {"sympathetic": 0.45, "parasympathetic": 0.5, "vagalTone": 0.5, "freeze": 0.0, "loadEma": 0.3,
        "intero": {"heart": 0.4, "energy": 0.69, "muscle": 0.3}, "sleepPressure": 0.14,
        "awakeSeconds": 900, "dayPhase": 1.0}


class Downtime(unittest.TestCase):
    def setUp(self):
        os.environ.pop("ASTRA_DOWNTIME_RECOVERY", None)
        self._real = bc.STATE_PATH
        bc.STATE_PATH = self._real.with_suffix(".wren_test.json")
        if bc.STATE_PATH.exists():
            bc.STATE_PATH.unlink()

    def tearDown(self):
        if bc.STATE_PATH.exists():
            bc.STATE_PATH.unlink()
        bc.STATE_PATH = self._real
        os.environ.pop("ASTRA_DOWNTIME_RECOVERY", None)

    def _down(self, seconds, clean=True, energy=0.69):
        snap = dict(SNAP, intero=dict(SNAP["intero"], energy=energy))
        bc.lie_down(snap, reason="shutdown" if clean else "still running", clean=clean)
        st = bc.read(); st["at"] = time.time() - seconds
        bc._atomic_write(bc.STATE_PATH, st)
        return bc.wake()

    def test_clean_8h_is_near_full(self):
        c = self._down(8 * 3600)
        self.assertGreater(c["intero"]["energy"], 0.999)
        self.assertTrue(c["downtime"]["applied"]); self.assertFalse(c["clock_suspect"])

    def test_formula(self):
        c = self._down(3600, energy=0.2)
        want = 1 - (1 - 0.2) * math.exp(-1 / 0.75)
        self.assertAlmostEqual(c["intero"]["energy"], round(want, 4), places=3)

    def test_crash_gap_recovers_less(self):
        clean = self._down(3600, clean=True, energy=0.2)["intero"]["energy"]
        crash = self._down(3600, clean=False, energy=0.2)["intero"]["energy"]
        frac = (1 - math.exp(-1 / 0.75)) * bc.UNCLEAN_PENALTY
        self.assertAlmostEqual(crash, round(1 - 0.8 * (1 - frac), 4), places=3)
        self.assertLess(crash, clean); self.assertGreater(crash, 0.2)

    def test_under_two_minutes_unchanged(self):
        c = self._down(90, energy=0.31)
        self.assertEqual(c["intero"]["energy"], 0.31); self.assertFalse(c["downtime"]["applied"])

    def test_negative_gap_is_clock_suspect(self):
        c = self._down(-600, energy=0.31)
        self.assertEqual(c["intero"]["energy"], 0.31); self.assertTrue(c["clock_suspect"])

    def test_over_14_days_is_clock_suspect(self):
        c = self._down(15 * 86400, energy=0.31)
        self.assertEqual(c["intero"]["energy"], 0.31); self.assertTrue(c["clock_suspect"])

    def test_no_saved_energy_left_to_old_rule(self):
        r = bc.downtime_energy(None, 3600)
        self.assertIsNone(r["energy"]); self.assertFalse(r["applied"])

    def test_switch_off_is_old_rule(self):
        os.environ["ASTRA_DOWNTIME_RECOVERY"] = "0"
        c = self._down(8 * 3600, energy=0.2)
        rec = 1 - math.exp(-8 / bc.RECOVERY_TAU_H)
        self.assertAlmostEqual(c["intero"]["energy"], round(0.75 + (0.2 - 0.75) * (1 - rec), 4), places=4)
        self.assertIsNone(c["downtime"]); self.assertFalse(c["clock_suspect"])

    def test_tonight(self):
        # 20:56:08 clean shutdown at 0.69; boot one and a half hours later -> ~0.96
        c = self._down(1.5 * 3600, energy=0.69)
        self.assertAlmostEqual(c["intero"]["energy"], round(1 - 0.31 * math.exp(-2.0), 4), places=3)

    # --- live_wake: a page reload inside this process
    def test_live_before_first_record_is_boot_copy(self):
        self._down(3600)                          # previous session's record (older than this test's boot mark)
        saved = bc._BOOT_AT
        try:
            bc._BOOT_AT = time.time()             # pretend this process just imported
            self.assertEqual(bc.live_wake(), bc.boot_wake())
        finally:
            bc._BOOT_AT = saved

    def test_live_reload_continues_from_session_record(self):
        saved = bc._BOOT_AT
        try:
            bc._BOOT_AT = time.time() - 600
            bc.lie_down(dict(SNAP, intero=dict(SNAP["intero"], energy=0.42), awakeSeconds=1234),
                        reason="still running", clean=False)
            c = bc.live_wake()
            self.assertEqual(c["source"], "live"); self.assertTrue(c["quiet_reload"])
            self.assertEqual(c["intero"]["energy"], 0.42)       # a reload is not a rest
            self.assertEqual(c["awakeSeconds"], 1234)           # and does not restart the day
            self.assertNotEqual(c, bc.boot_wake())
        finally:
            bc._BOOT_AT = saved

    def test_live_switch_off_is_boot_copy(self):
        os.environ["ASTRA_DOWNTIME_RECOVERY"] = "0"
        saved = bc._BOOT_AT
        try:
            bc._BOOT_AT = time.time() - 600
            bc.lie_down(SNAP, reason="still running", clean=False)
            self.assertEqual(bc.live_wake(), bc.boot_wake())
        finally:
            bc._BOOT_AT = saved


if __name__ == "__main__":
    unittest.main()
