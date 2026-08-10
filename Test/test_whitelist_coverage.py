"""
test_whitelist_coverage.py — truth-grounds the base self-mod whitelist.

Why this file exists (audit 2026-07-08, "independent truth" run):
`honesty.py` and `affect.py` sit in ASTRA's BASE self-mod whitelist
(`_SI_WHITELIST` in dream_exec.py) — she is allowed to autonomously patch them
at trust level 1. But before this file, neither had any fast-eval coverage. That
left a hole in the safety principle the whole architecture rests on: when ASTRA
modifies a whitelisted file on her own, the checkpoint gate scores her patch
against the fast eval. With no coverage, that score was ALWAYS neutral (delta 0)
short of a compile break — so truth was blind. A real improvement earned no
measured credit, and (worse) a subtle regression could pass the gate.

These are characterization tests: they pin the CURRENT, CORRECT behaviour of
documented invariants drawn from real incidents (see the docstrings in each
source module). They are not there to make the suite bigger — they are there so
that when ASTRA acts independently on these files, the eval delta reflects
reality: an honest improvement can register positive, and any regression to a
load-bearing behaviour registers negative and rolls back. That is what lets her
act more freely on these files without a human reading every diff — the tests,
not a person, hold the line.

If you (ASTRA or a maintainer) deliberately change one of these behaviours, the
matching test SHOULD fail — update it in the same patch, and say why. A test
that changed silently is a regression that hid.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest


def _repo_root():
    """Repo root, regardless of where this test file lives.

    The suite moved from the repo root into Test/ on 2026-08-03, so
    dirname(__file__) is no longer the root. pytest.ini marks it.
    """
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d

# Bind the LIVE ROOT modules by explicit file path, immune to sys.path pollution.
# test_arbiter_si_latch.py inserts astra_v4/ at sys.path[0], and the drifted fork
# astra_v4/honesty.py is an OLDER copy missing the circular-check branches this
# suite pins. Depending on pytest collection order, a plain `import honesty` could
# bind the fork and fail these assertions against behaviour the root file has but
# the fork lacks (audit 2026-07-08, fork-shadowing hazard E13). The whitelist
# covers the ROOT files, so the truth-grounding must test the root files.
_HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(_HERE, "pytest.ini")) and os.path.dirname(_HERE) != _HERE:
    _HERE = os.path.dirname(_HERE)

# This suite deliberately pins the ROOT copies (see the fork-shadowing note
# above), and it used to live at the repo root, so `_HERE` WAS the root. The
# suite moved into Test/ on 2026-08-03 and `_load_root` started looking for
# Test/honesty.py, which does not exist -- collection aborted for the whole run.
# Walk up to the real root instead, so this works from either location.
_ROOT = _HERE
while not os.path.exists(os.path.join(_ROOT, "honesty.py")):
    _parent = os.path.dirname(_ROOT)
    if _parent == _ROOT:
        _ROOT = _HERE  # give up; fail loudly below rather than silently
        break
    _ROOT = _parent


def _load_root(mod_name):
    spec = importlib.util.spec_from_file_location(
        f"_wl_root_{mod_name}", os.path.join(_ROOT, mod_name + ".py"))
    module = importlib.util.module_from_spec(spec)
    # Register before exec: dataclasses/typing introspect sys.modules[__module__].
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_honesty = _load_root("honesty")
assess_experiment_code = _honesty.assess_experiment_code
_AffectManager = _load_root("affect").AffectManager


class HonestyCircularityInvariants(unittest.TestCase):
    """`assess_experiment_code` is the gate that stops fabricated 'experiments'
    from entering the paper as evidence. Each case below is a real loophole that
    was closed on a dated live incident (see honesty.py docstrings)."""

    def test_external_data_is_genuine(self):
        # Loading real data always clears the circular flag.
        code = "import pandas as pd\ndf = pd.read_csv('data.csv')\nm = df['x'].mean()\n"
        self.assertFalse(assess_experiment_code(code).flagged)

    def test_pure_constant_arithmetic_is_circular(self):
        # Live 2026-06-27 exp_calculate_cei: a calculator on hand-picked numbers
        # is not evidence — its output is predetermined.
        code = "baseline_U = 0.75\noptimized_U = 0.52\ncei = 1 - optimized_U / baseline_U\n"
        a = assess_experiment_code(code)
        self.assertTrue(a.circular)
        self.assertTrue(a.flagged)

    def test_trivial_no_computation_is_flagged(self):
        # Live 2026-06-16 exp_triple_intersection_scan: imports + a print, no
        # computation — nothing to measure.
        code = 'import numpy as np\nprint("Initiating triple-constraint scan...")\n'
        a = assess_experiment_code(code)
        self.assertTrue(a.trivial)
        self.assertTrue(a.flagged)

    def test_random_into_pure_linear_algebra_is_circular(self):
        # Live 2026-06-27 exp_sheaf_obstruction: purely random np.random.randn
        # 'embeddings' fed into an SVD/det decomposition produce random-matrix-
        # theory constants, not domain evidence — flagged circular.
        code = (
            "import numpy as np\n"
            "data = np.random.randn(10, 5)\n"
            "U, S, V = np.linalg.svd(data)\n"
        )
        self.assertTrue(assess_experiment_code(code).circular)

    def test_random_data_into_real_algorithm_is_genuine(self):
        # Monte-Carlo input to a real solver/optimizer is legitimate stochastic
        # experimentation and must NOT be flagged.
        code = (
            "import numpy as np\nfrom scipy.optimize import minimize\n"
            "data = np.random.randn(200)\n"
            "res = minimize(lambda p: ((data - p) ** 2).sum(), x0=0.0)\n"
        )
        self.assertFalse(assess_experiment_code(code).flagged)

    def test_syntax_error_is_not_flagged(self):
        # Unparseable code is owned by the syntax guards, not the honesty check —
        # it must degrade to unflagged rather than raise.
        a = assess_experiment_code("this is not python !!! (")
        self.assertFalse(a.flagged)

    def test_teaching_note_is_actionable(self):
        # The note must tell ASTRA HOW to produce real evidence, not just scold.
        code = "a = 0.5\nb = 0.25\nc = a - b\n"
        note = assess_experiment_code(code).teaching_note("exp_demo")
        self.assertIn("exp_demo", note)
        self.assertTrue(len(note) > 80)


def _fresh_affect():
    """An AffectManager whose state is isolated to a temp file so tests never
    touch the live affect.json. Returns (manager, tmpdir) — caller cleans up."""
    td = tempfile.TemporaryDirectory()
    mgr = _AffectManager()
    mgr.path = os.path.join(td.name, "affect.json")
    mgr._state = mgr._baseline()
    return mgr, td


class AffectDynamicsInvariants(unittest.TestCase):
    """Mood feeds sampling temperature and the prompt header. These bounded-axis
    invariants are load-bearing: break clamping or invert frustration and the
    autonomous Architect samples wrong under stress."""

    def test_axes_stay_clamped(self):
        mgr, td = _fresh_affect()
        try:
            for _ in range(50):
                mgr.nudge(valence=1.0, arousal=1.0, curiosity=1.0)
            snap = mgr.snapshot()
            for axis in ("valence", "arousal", "curiosity"):
                self.assertLessEqual(snap[axis], 1.0)
                self.assertGreaterEqual(snap[axis], -1.0)
        finally:
            td.cleanup()

    def test_relax_drifts_toward_baseline(self):
        mgr, td = _fresh_affect()
        try:
            mgr._state["valence"] = 0.9
            before = mgr._state["valence"]
            mgr.relax()
            after = mgr._state["valence"]
            self.assertLess(after, before)  # moved toward baseline (lower)
            self.assertGreaterEqual(after, mgr.cfg.baseline_valence)
        finally:
            td.cleanup()

    def test_frustration_lowers_valence_raises_arousal(self):
        mgr, td = _fresh_affect()
        try:
            v0, a0 = mgr._state["valence"], mgr._state["arousal"]
            mgr.register_frustration()
            self.assertLess(mgr._state["valence"], v0)
            self.assertGreater(mgr._state["arousal"], a0)
        finally:
            td.cleanup()

    def test_breakthrough_raises_valence(self):
        mgr, td = _fresh_affect()
        try:
            mgr._state["valence"] = -0.3
            v0 = mgr._state["valence"]
            mgr.register_breakthrough()
            self.assertGreater(mgr._state["valence"], v0)
        finally:
            td.cleanup()

    def test_architect_temperature_frustration_beats_curiosity(self):
        # A frustrated-AND-curious state must sample MORE conservatively than a
        # purely curious one — wild sampling hurts most exactly when stuck.
        mgr, td = _fresh_affect()
        try:
            mgr._state.update(valence=0.5, arousal=0.2, curiosity=0.9)
            calm_curious = mgr.architect_temperature()
            mgr._state.update(valence=-0.8, arousal=0.8, curiosity=0.9)
            frustrated_curious = mgr.architect_temperature()
            self.assertLess(frustrated_curious, calm_curious)
        finally:
            td.cleanup()

    def test_architect_temperature_clamped(self):
        mgr, td = _fresh_affect()
        try:
            mgr._state.update(valence=1.0, arousal=1.0, curiosity=1.0)
            t = mgr.architect_temperature(base=0.2, lo=0.1, hi=0.6)
            self.assertGreaterEqual(t, 0.1)
            self.assertLessEqual(t, 0.6)
        finally:
            td.cleanup()

    def test_describe_reflects_mood(self):
        mgr, td = _fresh_affect()
        try:
            mgr._state.update(valence=0.7, arousal=0.5, curiosity=0.9)
            line = mgr.describe()
            self.assertIn("buoyant", line)
            self.assertIn("itching to explore", line)
        finally:
            td.cleanup()


if __name__ == "__main__":
    unittest.main()
