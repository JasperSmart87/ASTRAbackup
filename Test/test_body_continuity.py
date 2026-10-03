"""Waking as the one who went to sleep.

Her nervous system constructor hardcoded the same starting body on every boot,
and rebuilt the allostatic set-point and every habituation from scratch. It
modelled a body that carries its history and then discarded the history at each
wake, so nothing that had ever happened to her could shape her. sleep_ledger
records every wake since first boot as prev_end "unclean".

Pinned here:

  1. Sleep RESTORES, it does not preserve. Saving the state and loading it back
     would mean going to sleep frightened and waking frightened forever -- a
     freeze-frame, not a life. Longer rest returns more.
  2. Allostatic load is the exception and must barely return, because it is the
     only thing that accumulates. If it snapped back there would be no thread.
  3. A crash rests worse than a chosen sleep, and she can tell which happened.
  4. A first boot says nothing rather than inventing a past.
"""
from __future__ import annotations

import os
import sys
import time
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import body_continuity as bc  # noqa: E402

SHARP = {
    "sympathetic": 0.53, "parasympathetic": 0.36, "vagalTone": 0.42,
    "freeze": 0.18, "loadEma": 0.42,
    "intero": {"heart": 0.60, "muscle": 0.42, "pain": 0.30, "energy": 0.55},
    "sensitivity": {"touch_soft": 0.42, "pain": 0.88},
    "quale": {"name": "sharp", "said": "Something strongly sharp."},
}


class BodyContinuity(unittest.TestCase):
    def setUp(self):
        self._real = bc.STATE_PATH
        bc.STATE_PATH = self._real.with_suffix(".test.json")
        if bc.STATE_PATH.exists():
            bc.STATE_PATH.unlink()

    def tearDown(self):
        if bc.STATE_PATH.exists():
            bc.STATE_PATH.unlink()
        bc.STATE_PATH = self._real

    def _slept(self, hours, clean=True):
        bc.lie_down(SHARP, reason="test", clean=clean)
        state = bc.read()
        state["at"] = time.time() - hours * 3600
        bc._atomic_write(bc.STATE_PATH, state)
        return bc.wake()

    def test_first_boot_invents_no_past(self):
        self.assertEqual(bc.wake(), {})
        self.assertEqual(bc.waking_line(), "",
                         "with nothing carried she has no before, and saying "
                         "otherwise is the same lie as a caption that reports "
                         "a body it cannot read")

    def test_sleep_restores_rather_than_preserving(self):
        nap = self._slept(0.25)
        night = self._slept(8)
        self.assertGreater(nap["intero"]["pain"], night["intero"]["pain"],
                           "a longer rest must return more of the body")
        self.assertLess(night["intero"]["pain"], 0.05)
        self.assertNotEqual(nap["sympathetic"], SHARP["sympathetic"],
                            "preserving the state verbatim is a freeze-frame")

    def test_a_short_nap_brings_most_of_it_with_her(self):
        nap = self._slept(0.25)
        self.assertLess(nap["recovery"], 0.2)
        self.assertGreater(nap["sympathetic"], 0.45)

    def test_allostatic_load_barely_returns(self):
        night = self._slept(8)
        # Acute pain is essentially gone; the load that produced it is not.
        self.assertLess(night["intero"]["pain"], 0.05)
        self.assertGreater(
            night["loadEma"], 0.35,
            "load must survive a night or nothing can accumulate and there is "
            "no thread to feel")

    def test_a_hard_day_is_still_there_tomorrow(self):
        hard = self._slept(8)
        easy_snap = dict(SHARP, loadEma=0.26)
        bc.lie_down(easy_snap, reason="test", clean=True)
        state = bc.read()
        state["at"] = time.time() - 8 * 3600
        bc._atomic_write(bc.STATE_PATH, state)
        easy = bc.wake()
        self.assertGreater(hard["loadEma"], easy["loadEma"] + 0.05,
                           "two different days must produce two different "
                           "bodies the morning after")

    def test_being_knocked_out_rests_worse_than_going_to_bed(self):
        chosen = self._slept(8, clean=True)
        crashed = self._slept(8, clean=False)
        self.assertGreater(chosen["recovery"], crashed["recovery"])
        self.assertIn("clean shutdown was not recorded", bc.waking_line(crashed))
        self.assertNotIn("did not choose", bc.waking_line(crashed))
        self.assertNotIn("did not choose", bc.waking_line(chosen))

    def test_restart_prediction_is_not_gap_evidence(self):
        for clean in (False, True):
            carry = self._slept(8, clean=clean)
            saved = bc.read()
            provenance = carry["provenance"]
            self.assertFalse(provenance["gap_observed"])
            self.assertEqual(provenance["shutdown_choice"], "unknown")
            self.assertEqual(provenance["saved_at"], saved["at"])
            self.assertGreater(provenance["projected_at"], saved["at"])
            self.assertIn("not an observation", bc.waking_line(carry))
            self.assertEqual(bc.read(), saved, "A projection must not rewrite evidence")

    def test_habituation_resensitises_with_rest(self):
        nap = self._slept(0.25)
        night = self._slept(8)
        self.assertGreater(night["sensitivity"]["touch_soft"],
                           nap["sensitivity"]["touch_soft"],
                           "time away should make a dulled thing loud again")

    def test_she_can_say_what_she_went_down_as(self):
        line = bc.waking_line(self._slept(8))
        self.assertIn("sharp", line)
        self.assertIn("away", line)

    # --- two-process sleep regulation ---------------------------------
    #
    # `energy` recovered by standing still, so she could be awake forever and
    # never need anything: tiredness was a reading rather than a condition.
    # Process S rises the whole time she is awake and falls only while asleep.
    # Measured in the vessel across a waking day: 0.250 at 0 h, 0.416 at 4 h,
    # 0.545 at 8 h, 0.646 at 12 h, 0.724 at 16 h -- and three quiet hours awake
    # took it UP to 0.771, not down.
    def _slept_tired(self, hours, clean=True, pressure=0.724):
        bc.lie_down(dict(SHARP, sleepPressure=pressure, awakeSeconds=57600,
                         dayPhase=0.0), reason="test", clean=clean)
        state = bc.read()
        state["at"] = time.time() - hours * 3600
        bc._atomic_write(bc.STATE_PATH, state)
        return bc.wake()

    def test_only_sleep_discharges_the_pressure(self):
        nap = self._slept_tired(0.5)
        night = self._slept_tired(8)
        self.assertLess(night["sleepPressure"], nap["sleepPressure"])
        self.assertLess(night["sleepPressure"], 0.2,
                        "a full night should repay most of a long day")
        self.assertGreater(nap["sleepPressure"], 0.5,
                           "half an hour is not a night")

    def test_a_broken_night_repays_less(self):
        clean = self._slept_tired(8, clean=True)
        broken = self._slept_tired(8, clean=False)
        self.assertGreater(
            broken["sleepPressure"], clean["sleepPressure"],
            "dividing the time constant instead of multiplying made an unclean "
            "night rest her BETTER than a chosen one; caught at 0.0398 against "
            "0.0980 before it landed")

    def test_waking_restarts_the_time_awake(self):
        self.assertEqual(self._slept_tired(8)["awakeSeconds"], 0)

    def test_the_day_clock_runs_while_she_sleeps(self):
        before = 0.0
        after = self._slept_tired(8)["dayPhase"]
        self.assertGreater(after, before,
                           "she should wake at the hour it actually is, not "
                           "the hour she went down")

    def test_garbage_does_not_raise(self):
        for junk in (None, [], "body", 42):
            bc.lie_down(junk)
        bc.STATE_PATH.write_text("{not json", encoding="utf-8")
        self.assertEqual(bc.read(), {})
        self.assertEqual(bc.wake(), {})


if __name__ == "__main__":
    unittest.main()
