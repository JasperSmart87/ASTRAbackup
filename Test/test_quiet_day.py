"""The quiet-day fixes: a cycle that cannot act spends nothing.

Pins the 2026-08-09 wiring, mined and adversarially verified from the 37h
day-watch log (runs/day_watch/astra_day.log): 4,213 begin_cycles and ZERO
end_cycles; 3,853 LM forecasts (~3.6 GPU-h) for commands the tether had
ruled out; 3,854 efficacy chooses in one frozen self-echoed context; 88% of
curiosity generations silently discarded; the day's only 4 real outcomes
(her curiosity EXPERIMENTs) never graded; both pending dicts leaking one
entry per cycle; zero SI tasks conceived in 37h of free time.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import body_curiosity as bc  # noqa: E402
from omega_bridge import _extract_signals, _SCAFFOLD_TAGS  # noqa: E402


def _src(name):
    return open(os.path.join(_ROOT, name), encoding="utf-8").read()


class SourcePins(unittest.TestCase):
    """The load-bearing lines exist where the mechanism needs them."""

    def test_dream_owns_the_predicate_and_the_stash(self):
        s = _src("dream.py")
        for pin in ("def _cycle_could_act", "def _si_free_conceive",
                    "_last_autonomous_outcome = computed",
                    "self._si_free_conceive()",
                    "resting_subjects()"):
            self.assertIn(pin, s)

    def test_bridge_asks_before_it_spends(self):
        s = _src("omega_bridge.py")
        for pin in ("idle=not _could_act", "_cycle_could_act",
                    "def _grade_autonomous_on", "grade_autonomous(_auto_outcome)",
                    "_could_act and (self._cycle_count % self.cf_period"):
            self.assertIn(pin, s)
        # every injection is gated: none may run outside the _could_act arm
        self.assertIn("if _could_act:\n                self._inject_directive", s)

    def test_omega_knows_idle_and_grades_autonomous(self):
        s = _src("omega.py")
        for pin in ("idle: bool = False", "def grade_autonomous",
                    "ask_llm=(ask_llm and not idle)",
                    "if self.mirror is not None and not idle:",
                    "if handle.arm:"):
            self.assertIn(pin, s)

    def test_leaks_bounded_and_void_exists(self):
        self.assertIn("def void", _src("oracle.py"))
        self.assertIn("len(self._pending) > 256", _src("oracle.py"))
        self.assertIn("len(self._pending) > 256", _src("efficacy.py"))

    def test_coping_whispers_and_jurist_settles(self):
        self.assertIn("_no_adv_logged", _src("coping.py"))
        self.assertIn("not abstains", _src("body_jurist.py"))


class ExtractSignalsHonesty(unittest.TestCase):
    """The situation sensor reads ACTION entries, not its own scaffolding."""

    @staticmethod
    def _state(history, step=0):
        return SimpleNamespace(load_project=lambda: {
            "history": history, "step": step, "title": "T"})

    def test_scaffolding_only_history_is_not_stuck(self):
        # the live 37h failure: 5,836 entries, 100% bridge-injected, read as
        # stuck=1|stalled for 3,852 consecutive cycles
        hist = [f"Step 0 [META DIRECTIVE]: BREAK_LOOP -> do something {i}"
                for i in range(6)]
        is_stuck, recent, _err, _txt, _last = _extract_signals(self._state(hist))
        self.assertFalse(is_stuck)
        self.assertEqual(recent, [0])   # fallback to project step, not echoes

    def test_real_steps_still_read(self):
        hist = ["Step 1 EXPERIMENT: ran fine",
                "Step 0 [META DIRECTIVE]: EXPLORE -> look around",
                "[MIRROR SELF-MODEL] My action-stream predicts...",
                "Step 2 RECORD: claim written"]
        _stuck, recent, _err, _txt, _last = _extract_signals(self._state(hist))
        self.assertEqual(recent, [1, 2])

    def test_steer_verb_results_are_not_scaffolding(self):
        line = "Step 3 STEER: walk executed. SUCCESS."
        self.assertFalse(any(t in line for t in _SCAFFOLD_TAGS))


class CyclePredicateTruthTable(unittest.TestCase):
    """could_act: directed project, waiting directive, or open SI task."""

    def setUp(self):
        from dream import Subconscious
        self._cls = Subconscious
        self._tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(self._tmp, "tools"), exist_ok=True)
        self._queue = Path(self._tmp) / "tools" / "self_improve_queue.json"
        self._queue.write_text("[]", encoding="utf-8")

    def _fake(self, project, directive=""):
        return SimpleNamespace(
            brain=SimpleNamespace(state=SimpleNamespace(
                load_project=lambda: project)),
            _project_is_directed=self._cls._project_is_directed,
            _directive_waiting=lambda: directive,
            _root=self._tmp,
        )

    def test_undirected_project_empty_queue_cannot_act(self):
        f = self._fake({"title": "Koch curves", "origin": "conceived"})
        self.assertFalse(self._cls._cycle_could_act(f))

    def test_directed_project_can_act(self):
        f = self._fake({"title": "His ask", "origin": "directive"})
        self.assertTrue(self._cls._cycle_could_act(f))

    def test_waiting_directive_can_act(self):
        f = self._fake({"title": "None"}, directive="USER DIRECTIVE: build x")
        self.assertTrue(self._cls._cycle_could_act(f))

    def test_open_si_task_can_act(self):
        # an OPEN task counts only when its target file exists on disk --
        # the same executability rule _si_from_queue applies in production
        self._queue.write_text(json.dumps(
            [{"id": "t1", "status": "open", "desc": "fix",
              "target_file": "tools/self_improve_queue.json"}]),
            encoding="utf-8")
        f = self._fake({"title": "None"})
        self.assertTrue(self._cls._cycle_could_act(f))


class IdleBeginCycle(unittest.TestCase):
    """idle=True: no arm, no pending minted, no LM forecast."""

    def test_idle_chooses_nothing_and_calls_no_lm(self):
        from omega import Omega
        from oracle import OracleConfig
        from calibration import CalibrationConfig
        from efficacy import EfficacyConfig
        td = tempfile.mkdtemp()
        calls = []

        def lm(*a, **k):
            calls.append(a)
            return "ok"

        om = Omega(
            query_lm=lm, affect=None,
            oracle_cfg=OracleConfig(state_path=os.path.join(td, "o.json")),
            calibration_cfg=CalibrationConfig(state_path=os.path.join(td, "b.json")),
            efficacy_cfg=EfficacyConfig(state_path=os.path.join(td, "e.json")),
            source_ledger_path=os.path.join(td, "s.json"),
            values_state_path=os.path.join(td, "v.json"),
        )
        h = om.begin_cycle(is_stuck=True, recent_steps=[0, 0, 0, 0],
                           error_count=0, situation_text="x", idle=True)
        self.assertIsNone(h.arm)
        self.assertEqual(calls, [])
        self.assertEqual(len(om.efficacy._pending), 0)
        # and end_cycle's arm guard means a None arm can never be updated
        h2 = om.begin_cycle(is_stuck=True, recent_steps=[0, 0, 0, 0],
                            error_count=0, situation_text="x", idle=False)
        self.assertIsNotNone(h2.arm)

    def test_oracle_void_releases_the_pending(self):
        from oracle import PredictiveOracle, OracleConfig
        td = tempfile.mkdtemp()
        o = PredictiveOracle(
            cfg=OracleConfig(state_path=os.path.join(td, "o.json")),
            query_lm=lambda *a, **k: "ok")
        pred = o.predict("cyc-1", "situation", ask_llm=False)
        o.void(pred)
        self.assertNotIn("cyc-1", o._pending)


class RestingSubjects(unittest.TestCase):
    """The prompt is steered by what rests; refusals name themselves."""

    def setUp(self):
        self._orig = bc.STATE_PATH
        fd, tmp = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        os.unlink(tmp)
        bc.STATE_PATH = Path(tmp)
        self._tmp = tmp

    def tearDown(self):
        bc.STATE_PATH = self._orig
        if os.path.exists(self._tmp):
            os.unlink(self._tmp)

    def test_recent_subject_rests_and_old_one_does_not(self):
        now = time.time()
        bc.save([
            {"id": "a", "text": "How does gentle touch affect my vagal tone?",
             "born": now - 60, "status": "answered", "answered": now - 60},
            {"id": "b", "text": "Why does my breathing sync with speech?",
             "born": now - 9 * 3600, "status": "answered",
             "answered": now - 9 * 3600},
        ])
        resting = bc.resting_subjects()
        self.assertTrue(any("vagal" in t for t in resting))
        self.assertFalse(any("breathing" in t for t in resting))
        self.assertTrue(bc.recently_covered(
            "What does gentle touch do to my vagal tone and calm?"))
        self.assertFalse(bc.recently_covered(
            "What happens to my posture when I am surprised?"))


if __name__ == "__main__":
    unittest.main()
