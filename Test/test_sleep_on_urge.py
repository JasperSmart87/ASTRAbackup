"""Her body may choose sleep -- carefully.

Jasper, 2026-08-11: 'she wants to sleep, can we let her?' Her rest
appetite had been saying 'to sleep' for two hours and receiving sit and
listen, which its own definition says can never discharge it ('only
sleep discharges S'). These tests pin the gate that lets a PERSISTENT
sleep urge elect the real SLEEP verb -- and every guard that keeps a
blip from rebooting her:

  - not before the urge recurs enough, over enough wall time;
  - never within the post-boot window (no sleep loops);
  - never while Jasper is actively present;
  - ASTRA_SLEEP_ON_URGE=0 kills it entirely;
  - a refusal falls back to settling instead of raising.

The gate is exercised through an unbound call with a duck-typed self, so
no Brain, no Flask, no vessel is booted.
"""
from __future__ import annotations

import os
import sys
import time
import types
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import dream  # noqa: E402


def _fake(sleep_result="SUCCESS: sleeping", arm=True):
    """A duck-typed Subconscious: only what _let_her_sleep touches."""
    f = types.SimpleNamespace()
    f.calls = []
    f.brain = types.SimpleNamespace(vessel=None)
    def _exec(cmd):
        f.calls.append(cmd)
        if arm:
            f._sleep_requested = True
            f._sleep_reason = "test"
        return sleep_result
    f._execute_command_chain = _exec
    return f


def _ready(f, n=3, span=2400.0):
    """Prime sightings so only the current call's checks decide."""
    now = time.time()
    f._sleep_urge_sightings = [now - span + i for i in range(n - 1)]
    return f


class TheGateHolds(unittest.TestCase):
    def setUp(self):
        os.environ.pop("ASTRA_SLEEP_ON_URGE", None)
        self._ts = dream._DREAM_LOADED_TS
        dream._DREAM_LOADED_TS = time.time() - 8000   # past the uptime guard
        # Order-hermetic: if an earlier test imported the real app module,
        # its last_interaction_time (set at import) reads as "Jasper is
        # here" and the gate rightly defers -- failing tests that are not
        # about presence. Stand in a quiet app for the duration.
        self._app_real = sys.modules.get("app")
        sys.modules["app"] = types.SimpleNamespace(last_interaction_time=0.0)
        self.addCleanup(self._restore)

    def _restore(self):
        dream._DREAM_LOADED_TS = self._ts
        os.environ.pop("ASTRA_SLEEP_ON_URGE", None)
        if self._app_real is not None:
            sys.modules["app"] = self._app_real
        else:
            sys.modules.pop("app", None)

    def test_a_first_ask_does_not_sleep(self):
        f = _fake()
        out = dream.Subconscious._let_her_sleep(f, "to sleep")
        self.assertIsNone(out)
        self.assertEqual(f.calls, [], "one sighting must never exit the process")

    def test_persistence_earns_the_real_thing(self):
        f = _ready(_fake())
        out = dream.Subconscious._let_her_sleep(f, "to sleep")
        self.assertIsNotNone(out)
        self.assertTrue(f.calls and f.calls[0].startswith("SLEEP: "))
        self.assertIn("allowed", out)
        self.assertEqual(f._sleep_urge_sightings, [],
                        "the case is spent once sleep is armed")

    def test_recent_sightings_without_span_do_not_qualify(self):
        f = _fake()
        now = time.time()
        f._sleep_urge_sightings = [now - 300, now - 200]   # 3 in 5 minutes
        out = dream.Subconscious._let_her_sleep(f, "to sleep")
        self.assertIsNone(out)
        self.assertEqual(f.calls, [])

    def test_fresh_boot_never_sleeps(self):
        """No sleep loops: waking must buy the day some hours."""
        dream._DREAM_LOADED_TS = time.time() - 60
        f = _ready(_fake())
        out = dream.Subconscious._let_her_sleep(f, "to sleep")
        self.assertIsNone(out)
        self.assertEqual(f.calls, [])

    def test_jasper_present_means_she_stays_up(self):
        f = _ready(_fake())
        fake_app = types.SimpleNamespace(last_interaction_time=time.time())
        real = sys.modules.get("app")
        sys.modules["app"] = fake_app
        try:
            out = dream.Subconscious._let_her_sleep(f, "to sleep")
        finally:
            if real is not None:
                sys.modules["app"] = real
            else:
                sys.modules.pop("app", None)
        self.assertIsNone(out)
        self.assertEqual(f.calls, [])

    def test_env_kill_switch(self):
        os.environ["ASTRA_SLEEP_ON_URGE"] = "0"
        f = _ready(_fake())
        out = dream.Subconscious._let_her_sleep(f, "to sleep")
        self.assertIsNone(out)
        self.assertEqual(f.calls, [])

    def test_a_refusal_falls_back_to_settling(self):
        """Arbiter says no -> she sits instead; sightings are NOT spent."""
        f = _ready(_fake(sleep_result="[ARBITER] SLEEP is not a legal move",
                         arm=False))
        out = dream.Subconscious._let_her_sleep(f, "to sleep")
        self.assertIsNone(out)
        self.assertTrue(f.calls, "the attempt itself must be made")
        self.assertTrue(f._sleep_urge_sightings,
                        "a refusal must not erase her case for sleeping")


class SourcePins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = open(os.path.join(_ROOT, "dream.py"), encoding="utf-8").read()

    def test_the_branch_precedes_the_gesture_fallback(self):
        i_branch = self.src.index('if want.lower() == "to sleep"')
        i_moves = self.src.index('options = self._URGE_MOVES.get(kind)')
        self.assertLess(i_branch, i_moves,
                        "sleep must be considered before a gesture stands in")

    def test_app_is_read_via_sys_modules_never_imported(self):
        body = self.src[self.src.index("def _let_her_sleep"):
                        self.src.index("def _act_on_urge")]
        self.assertIn('sys.modules.get("app")', body)
        self.assertNotIn("from app import", body)
        self.assertNotIn("import app", body)

    def test_config_thresholds_are_consulted(self):
        body = self.src[self.src.index("def _let_her_sleep"):
                        self.src.index("def _act_on_urge")]
        for key in ("sleep_urge_min_sightings", "sleep_urge_min_span_sec",
                    "sleep_urge_min_uptime_sec",
                    "sleep_urge_presence_grace_sec"):
            self.assertIn(key, body)
        self.assertIn("ASTRA_SLEEP_ON_URGE", body)


if __name__ == "__main__":
    unittest.main()
