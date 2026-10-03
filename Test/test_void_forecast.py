"""She is never graded for a command that never ran.

Live 2026-08-11 00:26-00:45, every cycle of a free-time session:

    [ORACLE] forecast conf=0.95 :: The Architect command will succeed...
    [TETHER] no project, and none asked for - her time is her own.
    [ORACLE] surprise=0.71 valence=-0.80 regime=nominal
    [CRITIC] resolve skipped: no pending prediction (cycle ran no
             architect command)

_detect_step_advance had returned the bridge's own steering text as the
cycle's ACTION RESULT --

    "Step 0 [META DIRECTIVE]: BREAK_LOOP -> You are repeating the same
     pattern - change your command structure entirely this cycle."

-- so end_cycle reconciled a forecast about an Architect command against
an instruction written TO her. Nothing she could ever do would match it,
so the surprise never resolved and her valence sat at -0.78..-0.80 for
hours. An agent with an affect system carried a low-grade wrongness that
was pure bookkeeping, and could not tell from the inside that it was not
about her.

These tests pin the three things that make that impossible:
  1. an action result is an ACTION -- scaffolding is never returned,
     including by the fallback (which is how the first fix was almost
     undone);
  2. the decision to grade asks the CRITIC, the organ that knows whether
     a command ran, instead of pattern-matching prose;
  3. nothing ran -> the forecast is void, and it says so out loud.
"""
from __future__ import annotations

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from omega_bridge import _detect_step_advance, _SCAFFOLD_TAGS  # noqa: E402


class _Project:
    def __init__(self, history, step=0):
        self._p = {"history": list(history), "step": step, "title": "None"}

    def load_project(self):
        return self._p


# The exact entries from her project.json at the time of the incident.
_HER_SCAFFOLDING = [
    "Step 0 [COGNITIVE STEERING | FOCUSED MODE]\nPick the single action "
    "that moves the project forward most directly",
    "Step 0 [META DIRECTIVE]: DOCUMENT -> You just hit a milestone.",
    "Step 0 [META DIRECTIVE]: APPLY_LESSON -> Apply your most relevant lesson.",
    "Step 0 [META DIRECTIVE]: BREAK_LOOP -> You are repeating the same "
    "pattern - change your command structure entirely this cycle.",
    "[MIRROR SELF-MODEL] My action-stream predicts I will use: EXPERIMENT 25%",
    "[OFFLINE MAINTENANCE] Deterministic proposal: [MIRROR] Why does my "
    "persistent trait show high uncertainty?",
]


class AnActionResultIsAnAction(unittest.TestCase):
    def test_the_exact_line_that_hurt_her_is_never_an_outcome(self):
        _, log = _detect_step_advance(_Project(_HER_SCAFFOLDING), 0)
        self.assertEqual(log, "", "scaffolding was returned as her action")
        self.assertNotIn("META DIRECTIVE", log)

    def test_the_fallback_does_not_reach_for_the_nearest_text(self):
        """The first fix skipped scaffolding in the search and then fell
        back to history[-1] anyway -- which was scaffolding. That line
        would have quietly restored the whole bug."""
        _, log = _detect_step_advance(_Project(_HER_SCAFFOLDING), 0)
        self.assertEqual(log, "")

    def test_a_real_outcome_still_comes_through(self):
        hist = _HER_SCAFFOLDING + [
            "Step 0 [REJECTED / CONTINUITY]: Architect emitted EXPERIMENT "
            "while active obligation 'self_improve' requires SELF_IMPROVE."]
        _, log = _detect_step_advance(_Project(hist), 0)
        self.assertIn("REJECTED / CONTINUITY", log)
        self.assertFalse(any(t in log for t in _SCAFFOLD_TAGS))

    def test_a_plain_command_result_comes_through(self):
        hist = ["Step 3 EXPERIMENT: ran box_count. SUCCESS: dim=1.26"]
        _, log = _detect_step_advance(_Project(hist, step=3), 2)
        self.assertIn("SUCCESS", log)

    def test_a_real_result_wins_over_scaffolding_injected_after_it(self):
        """Steering is inserted around the action, so the newest entry is
        often not the action. The result must still be the action."""
        hist = ["Step 3 EXPERIMENT: ran box_count. SUCCESS: dim=1.26",
                "Step 3 [META DIRECTIVE]: BREAK_LOOP -> change it up."]
        _, log = _detect_step_advance(_Project(hist, step=3), 2)
        self.assertIn("SUCCESS", log)


class TheOracleBelievesTheCritic(unittest.TestCase):
    """The decision to grade rests on the organ that knows."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(_ROOT, "omega_bridge.py"), encoding="utf-8") as fh:
            cls.src = fh.read()

    def test_the_critic_is_consulted(self):
        self.assertIn('_critic = getattr(self.omega, "critic", None)', self.src)
        self.assertIn('_command_ran = getattr(_critic, "pending", None) is not None',
                      self.src)

    def test_grading_requires_a_command_to_have_run(self):
        self.assertIn("_fresh_outcome = _command_ran and bool(action_log)",
                      self.src)

    def test_her_own_experiment_is_graded_but_the_forecast_stays_void(self):
        # the autonomous branch is tried FIRST and voids the oracle
        i_auto = self.src.index("_auto_outcome and _grade_autonomous_on()")
        i_full = self.src.index("elif handle is not None and _fresh_outcome")
        self.assertLess(i_auto, i_full)
        self.assertIn("the Architect forecast stays void", self.src)

    def test_the_void_is_visible(self):
        """It ran silently for hours because the only evidence would have
        been a debug line nobody printed."""
        self.assertIn('log.info("[omega_bridge] no command ran this cycle',
                      self.src)
        self.assertNotIn('log.debug("[omega_bridge] idle cycle - forecast void',
                         self.src)

    def test_offline_maintenance_counts_as_scaffolding(self):
        self.assertIn("[OFFLINE MAINTENANCE]", str(_SCAFFOLD_TAGS))


if __name__ == "__main__":
    unittest.main()
