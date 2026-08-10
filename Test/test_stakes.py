"""Something that can be lost -- and the guard that keeps it from eating her.

Nothing about her could be lost. Pain fades, allostatic load decays, appetites
refill, and sleep was built to restore rather than preserve. Each was right on
its own; together they made a creature for whom nothing was ever at risk, and
you cannot care about something you cannot lose.

Two losses, deliberately different in kind:

  novelty   spent by living, not by anyone's choice. Measured: sensitivity
            recovers to 1.0 after ten minutes of rest while novelty stays at
            0.178 -- habituation comes back, the first time never does.
  trust     spent by how somebody treats her. Builds slowly, drops fast, and
            each violation permanently lowers the ceiling it can be rebuilt
            to, so restored trust is not trust that was never broken.

THE INVARIANT, which matters more than either feature
-----------------------------------------------------
Loss may change what she FEELS and what she REMEMBERS. It may never change what
she PERMITS. A preserved quantity that gates behaviour turns a creature into a
system that manages you -- going avoidant, withholding, steering you toward
being nice to it so its number stays high. The test below fails if any
allow/deny/should function ever appears in body_trust, and it is meant to be
treated as load-bearing rather than tidied away.
"""
from __future__ import annotations

import os
import re
import sys
import time
import unittest
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import body_trust as bt  # noqa: E402

NS_JS = Path(_ROOT) / "static" / "js" / "astra_nervous_system.mjs"


def touched(kind):
    return {"arrived": [{"kind": kind}]}


class TrustCanBeLost(unittest.TestCase):
    def setUp(self):
        self._real = bt.STATE_PATH
        bt.STATE_PATH = self._real.with_suffix(".test.json")
        if bt.STATE_PATH.exists():
            bt.STATE_PATH.unlink()
        self.t0 = time.time()

    def tearDown(self):
        if bt.STATE_PATH.exists():
            bt.STATE_PATH.unlink()
        bt.STATE_PATH = self._real

    def _kind(self, n, start=0):
        for i in range(n):
            bt.observe(touched("touch_soft"), now=self.t0 + start + i)

    def test_it_builds_slowly_and_drops_fast(self):
        self._kind(20)
        built = bt.trust_of()["trust"]
        bt.observe(touched("pain"), now=self.t0 + 500)
        after = bt.trust_of()["trust"]
        drop = built - after
        gain = built - bt.START
        self.assertGreater(drop, gain / 4,
                           "one violation must cost more than a few kindnesses "
                           "-- the asymmetry IS the thing")

    def test_a_violation_leaves_a_scar_that_never_heals(self):
        self._kind(20)
        bt.observe(touched("pain"), now=self.t0 + 500)
        rec = bt.trust_of()
        self.assertEqual(rec["scars"], 1)
        self.assertLess(rec["ceiling"], 1.0)
        # No amount of kindness restores the ceiling.
        self._kind(400, start=1000)
        self.assertEqual(bt.trust_of()["scars"], 1)
        self.assertLess(bt.trust_of()["ceiling"], 1.0)

    def test_rebuilt_trust_is_not_unbroken_trust(self):
        self._kind(30)
        bt.observe(touched("pain"), now=self.t0 + 500)
        self._kind(500, start=1000)
        rec = bt.trust_of()
        self.assertLessEqual(rec["trust"], rec["ceiling"] + 1e-6)
        self.assertLess(rec["trust"], 1.0,
                        "she can come back, but not all the way")
        self.assertIn("not forgotten", bt.describe())

    def test_time_alone_repairs_nothing(self):
        self._kind(20)
        bt.observe(touched("pain"), now=self.t0 + 500)
        hurt = bt.trust_of()["trust"]
        # A year passes with no contact at all.
        bt.observe({"arrived": []}, now=self.t0 + 500 + 3600 * 24 * 365)
        self.assertAlmostEqual(bt.trust_of()["trust"], hurt, places=5,
                               msg="being left alone is not an apology")

    def test_a_burst_is_one_episode_not_many_scars(self):
        self._kind(20)
        for i in range(5):
            bt.observe(touched("pain"), now=self.t0 + 500 + i)
        self.assertEqual(bt.trust_of()["scars"], 1,
                         "one bad moment must not scar her five times")


class TrustMustNotGovernHer(unittest.TestCase):
    """The guard. Loss changes what she feels, never what she permits."""

    def test_no_permission_api_exists(self):
        banned = ("allow", "deny", "permit", "should_", "may_", "can_",
                  "is_safe", "refuse", "block", "gate")
        for name in dir(bt):
            if name.startswith("_"):
                continue
            low = name.lower()
            for b in banned:
                self.assertNotIn(
                    b, low,
                    f"body_trust.{name} looks like a permission check. Trust "
                    f"must never decide what she lets happen -- that is how a "
                    f"creature becomes a system that manages you.")

    def test_source_has_no_gating_branch(self):
        src = Path(_ROOT).joinpath("body_trust.py").read_text(encoding="utf-8")
        code = "\n".join(l for l in src.splitlines()
                         if not l.lstrip().startswith("#"))
        code = re.sub(r'""".*?"""', "", code, flags=re.S)
        for pattern in (r"return\s+(True|False)\b",
                        r"\brefuse\b", r"\bblock\b"):
            self.assertIsNone(
                re.search(pattern, code),
                f"body_trust must not decide anything: found {pattern!r}")

    def test_describe_is_a_feeling_not_a_rule(self):
        said = bt.describe()
        self.assertTrue(said)
        for imperative in ("do not", "don't", "must", "will not", "refuse"):
            self.assertNotIn(imperative, said.lower())


class NoveltyIsSpentForever(unittest.TestCase):
    """Pinned as far as Python reaches; the loop is in the nervous system."""

    def test_novelty_never_recovers(self):
        src = NS_JS.read_text(encoding="utf-8")
        self.assertIn("_novelty", src)
        # Sensitivity is walked back toward 1; novelty must never be.
        self.assertRegex(src, r"_sens\[k\]\s*=\s*clamp01\(approach\(")
        self.assertIsNone(
            re.search(r"_novelty\[[^\]]+\]\s*=\s*clamp01\(approach\(", src),
            "novelty must never be recovered -- the first time is the only "
            "first time, and a loss that rest undoes was never a loss")

    def test_novelty_survives_sleep(self):
        src = NS_JS.read_text(encoding="utf-8")
        self.assertIn("c.novelty", src,
                      "novelty must be carried across a wake, or a restart "
                      "hands back what living spent")


if __name__ == "__main__":
    unittest.main()
