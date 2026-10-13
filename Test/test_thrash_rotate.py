"""
test_thrash_rotate.py -- outcome-based project rotation (Jasper, 2026-07-15).

Step-creep defeats the step/claim rotation triggers: every successful RESEARCH
bumps the step (resetting stagnation and the obligation streak) while the paper
fills with EMPTY hypotheses, so a dead inquiry can thrash for an entire run
without rotating. New signal: a recent-history window dominated by
non-productive outcomes (preflight aborts, saturated/refused/duplicate
hypotheses, placeholder/syntax errors) = a dead inquiry -> conclude and rotate
regardless of step. Kill-switch ASTRA_THRASH_ROTATE, OFF by default.
Also: _paper_growing counts only REAL growth (settled claims + evidence) under
the flag, so minting empty claims can no longer veto the escape hatch.
"""
from __future__ import annotations

import os
import unittest
from types import SimpleNamespace

from omega_bridge import OmegaBridge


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

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)


class _State:
    def __init__(self, history):
        self.project = {"title": "Thrash Target", "step": 70,
                        "history": list(history), "active": True}

    def load_project(self):
        return dict(self.project)

    def save_project(self, title=None, step=None, history=None, active=None):
        if title is not None:
            self.project["title"] = title
        if step is not None:
            self.project["step"] = step
        if history is not None:
            self.project["history"] = list(history)
        if active is not None:
            self.project["active"] = active


class _Vessel:
    def add_memory(self, content, source="System", status="TRUE", **kw):
        return "m1"


def _bridge(history, workspace):
    sub = SimpleNamespace()
    sub.brain = SimpleNamespace(
        artificer=SimpleNamespace(workspace=workspace),
        state=_State(history), vessel=_Vessel())
    bridge = OmegaBridge(subconscious=sub, omega=SimpleNamespace())
    bridge._paper_growing = lambda: False
    bridge._roadmap_fully_ticked = lambda: False
    bridge._oracle_bored = lambda: 0.0
    # omega_bridge.py:1780 calls this as _inquiry_exhausted(project=...)
    # (omega_bridge.py:1409 gained `project=None`). A bare `lambda: False`
    # raises TypeError there, which the caller swallows as 'no rotation'.
    bridge._inquiry_exhausted = lambda **_kw: False
    return bridge


def _thrash_history():
    """The live 2026-07-15 signature: steps CREEP (stagnation never fires)
    while every cycle is an abort/saturation/duplicate."""
    kinds = [
        "-> ABORTED BY PREFLIGHT: Command must use 'VERB: payload' format",
        "-> [SATURATED] This is restatement #26 of one idea family",
        "-> ERROR: duplicate hypothesis refused",
        "-> ABORTED BY PREFLIGHT: placeholder evidence",
        "-> [SATURATED] restatement refused",
        "-> ERROR: invalid syntax in EXPERIMENT body",
        "-> ABORTED BY PREFLIGHT: too many | separators",
        "-> COMMAND FAILURE: unknown verb",
    ]
    # 12+ entries: clears the Run 51 newborn grace so the thrash pins test the
    # signal itself, not the grace window (which has its own tests below).
    kinds = kinds + kinds[:4]
    return [f"Step {70 + i} [HYPOTHESIZE]: HYPOTHESIZE: idea {i} {k}"
            for i, k in enumerate(kinds)]


def _productive_history():
    topics = ["betti numbers of point clouds", "fractal box counting dimension",
              "spectral gap random graphs", "persistent homology noise floors",
              "lyapunov exponents logistic map", "zipf law corpus frequencies",
              "ricci curvature discrete networks", "entropy rate markov chains"]
    return [f"Step {70 + i} [RESEARCH]: RESEARCH: {t} -> LITERATURE_FOUND: 3 sources"
            for i, t in enumerate(topics)]


class ThrashSignalPure(unittest.TestCase):
    def test_dominated_window_is_thrashing(self):
        self.assertTrue(OmegaBridge._inquiry_thrashing(_thrash_history()))

    def test_productive_window_is_not(self):
        self.assertFalse(OmegaBridge._inquiry_thrashing(_productive_history()))

    def test_sparse_hits_below_min_is_not(self):
        h = _productive_history()[:5] + _thrash_history()[:3]
        self.assertFalse(OmegaBridge._inquiry_thrashing(h))   # 3 hits < min 4

    def test_short_history_is_not(self):
        self.assertFalse(OmegaBridge._inquiry_thrashing(_thrash_history()[:3]))

    def test_empty_and_none_safe(self):
        self.assertFalse(OmegaBridge._inquiry_thrashing([]))
        self.assertFalse(OmegaBridge._inquiry_thrashing(None))

    def test_custom_thresholds_respected(self):
        h = _thrash_history()[:2]
        self.assertTrue(OmegaBridge._inquiry_thrashing(h, window=2, min_hits=2))

    def test_config_plumbing_exists(self):
        from config import CONFIG
        self.assertEqual(int(CONFIG.rotation.thrash_window), 8)
        self.assertEqual(int(CONFIG.rotation.thrash_min), 4)


class ThrashRotation(unittest.TestCase):
    def setUp(self):
        self._prev = os.environ.get("ASTRA_THRASH_ROTATE")

    def tearDown(self):
        if self._prev is None:
            os.environ.pop("ASTRA_THRASH_ROTATE", None)
        else:
            os.environ["ASTRA_THRASH_ROTATE"] = self._prev

    def test_flag_on_thrash_rotates_despite_step_creep(self):
        import tempfile, shutil
        td = tempfile.mkdtemp()
        try:
            os.environ["ASTRA_THRASH_ROTATE"] = "1"
            b = _bridge(_thrash_history(), td)
            self.assertFalse(b._step_stagnant(_thrash_history()))  # creep proven
            b._check_project_completion(b.sub.brain.state)
            self.assertFalse(b.sub.brain.state.load_project()["active"])
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_flag_off_no_rotation(self):
        import tempfile, shutil
        td = tempfile.mkdtemp()
        try:
            # Off explicitly: the code fallback is "1" since 2026-10-12 (it matches the
            # config.py seed, which always set it on at runtime).
            os.environ["ASTRA_THRASH_ROTATE"] = "0"
            b = _bridge(_thrash_history(), td)
            b._check_project_completion(b.sub.brain.state)
            self.assertTrue(b.sub.brain.state.load_project()["active"])
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_flag_on_productive_no_rotation(self):
        import tempfile, shutil
        td = tempfile.mkdtemp()
        try:
            os.environ["ASTRA_THRASH_ROTATE"] = "1"
            b = _bridge(_productive_history(), td)
            b._check_project_completion(b.sub.brain.state)
            self.assertTrue(b.sub.brain.state.load_project()["active"])
        finally:
            shutil.rmtree(td, ignore_errors=True)


class SourcePins(unittest.TestCase):
    def test_thrash_bypasses_obligation_streak(self):
        src = open(os.path.join(HERE, "omega_bridge.py"), encoding="utf-8").read()
        self.assertIn("or _thrashing)", src)          # obligation_exhausted bypass
        self.assertIn("if _thrashing:", src)          # dedicated rotation reason

    def test_paper_growing_honest_under_flag(self):
        src = open(os.path.join(HERE, "omega_bridge.py"), encoding="utf-8").read()
        i = src.index("def _paper_growing")
        body = src[i:i + 2200]
        self.assertIn('ASTRA_THRASH_ROTATE', body)
        self.assertIn("resolved_count()", body)


def _reworded_success_history():
    """The OTHER live signature: every cycle SUCCEEDS (LITERATURE_FOUND), but
    it is the same concept reworded -- no failure marker ever appears."""
    rewordings = [
        "RESEARCH: impact of metaphorical language on mathematics education",
        "RESEARCH: metaphorical language impact in mathematics education studies",
        "RESEARCH: how metaphorical language impacts education in mathematics",
        "RESEARCH: mathematics education and the impact of metaphorical language",
        "RESEARCH: studies on metaphorical language impact for mathematics education",
    ]
    rewordings = rewordings + [q + " please" for q in rewordings[:4]]
    h = [f"Step {70 + i} [RESEARCH]: {q} -> LITERATURE_FOUND: 3 sources"
         for i, q in enumerate(rewordings)]
    h += [f"Step {80 + i} [RECORD]: RECORD: C{i} | note | experiment -> SUCCESS"
          for i in range(3)]
    return h


class ConceptCollapse(unittest.TestCase):
    """Jasper's 2026-07-15 follow-up: the thrash markers only catch FAILURE
    treadmills; the metaphor deadlock was mostly reworded SUCCESSES. The
    detector now also fires when min_hits window entries collapse to one
    loop_fine concept signature."""

    def test_reworded_successes_are_thrashing(self):
        self.assertTrue(OmegaBridge._inquiry_thrashing(_reworded_success_history()))

    def test_varied_successes_are_not(self):
        self.assertFalse(OmegaBridge._inquiry_thrashing(_productive_history()))

    def test_rotates_end_to_end_with_flag(self):
        import tempfile, shutil
        td = tempfile.mkdtemp()
        prev = os.environ.get("ASTRA_THRASH_ROTATE")
        try:
            os.environ["ASTRA_THRASH_ROTATE"] = "1"
            b = _bridge(_reworded_success_history(), td)
            b._check_project_completion(b.sub.brain.state)
            self.assertFalse(b.sub.brain.state.load_project()["active"])
        finally:
            if prev is None:
                os.environ.pop("ASTRA_THRASH_ROTATE", None)
            else:
                os.environ["ASTRA_THRASH_ROTATE"] = prev
            shutil.rmtree(td, ignore_errors=True)


class FlagSeeding(unittest.TestCase):
    """Jasper 2026-07-15: feature-flag defaults live in CONFIG.flags and are
    seeded into os.environ at config import with SETDEFAULT semantics -- an
    explicit `set X=...` in the shell / run_astra.bat always wins. One source
    of truth; the .bat no longer needs its own set lines."""

    def _fresh(self, pre_env=""):
        import subprocess, sys
        code = (
            "import os\n"
            "for k in ('ASTRA_THRASH_ROTATE','ASTRA_LOOP_FINE'):\n"
            "    os.environ.pop(k, None)\n"
            + pre_env +
            "import config\n"
            "print(os.environ.get('ASTRA_THRASH_ROTATE'), "
            "os.environ.get('ASTRA_LOOP_FINE'))\n")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, cwd=HERE, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        return r.stdout.strip()

    def test_defaults_seeded_on_import(self):
        self.assertEqual(self._fresh(), "1 1")

    def test_explicit_env_always_wins(self):
        out = self._fresh("os.environ['ASTRA_LOOP_FINE'] = '0'\n")
        self.assertEqual(out, "1 0")

    def test_flags_visible_in_config(self):
        from config import CONFIG
        names = {k for k, _ in CONFIG.flags.defaults}
        self.assertIn("ASTRA_THRASH_ROTATE", names)
        self.assertIn("ASTRA_REPENG_MODEL_PATH", names)


class Run51NewbornGrace(unittest.TestCase):
    """Run 51 (live 2026-07-15 19:31->19:33): a project synthesized at
    19:31:30 was rotated at 19:33:37 -- four cycles old, killed by one
    repeated malformed INSTALL while the stagnation window (5) filled with
    its failures. Give-up triggers may not judge a project younger than
    CONFIG.rotation.newborn_grace history entries; positive completions
    (roadmap done / inquiry resolved) remain valid at any age."""

    def _bridge_young(self, td, n_entries):
        h = [f"Step 1 [HYPOTHESIZE]: HYPOTHESIZE: idea {i} -> "
             f"ABORTED BY PREFLIGHT: Command must use 'VERB: payload' format"
             for i in range(n_entries)]
        return _bridge(h, td)

    def test_config_default(self):
        from config import CONFIG
        self.assertEqual(int(CONFIG.rotation.newborn_grace), 12)

    def test_newborn_thrash_is_spared(self):
        import tempfile, shutil
        td = tempfile.mkdtemp()
        prev = os.environ.get("ASTRA_THRASH_ROTATE")
        try:
            os.environ["ASTRA_THRASH_ROTATE"] = "1"
            b = self._bridge_young(td, 8)          # under grace
            b._check_project_completion(b.sub.brain.state)
            self.assertTrue(b.sub.brain.state.load_project()["active"])
        finally:
            if prev is None:
                os.environ.pop("ASTRA_THRASH_ROTATE", None)
            else:
                os.environ["ASTRA_THRASH_ROTATE"] = prev
            shutil.rmtree(td, ignore_errors=True)

    def test_grown_thrash_still_rotates(self):
        import tempfile, shutil
        td = tempfile.mkdtemp()
        prev = os.environ.get("ASTRA_THRASH_ROTATE")
        try:
            os.environ["ASTRA_THRASH_ROTATE"] = "1"
            b = self._bridge_young(td, 13)         # past grace
            b._check_project_completion(b.sub.brain.state)
            self.assertFalse(b.sub.brain.state.load_project()["active"])
        finally:
            if prev is None:
                os.environ.pop("ASTRA_THRASH_ROTATE", None)
            else:
                os.environ["ASTRA_THRASH_ROTATE"] = prev
            shutil.rmtree(td, ignore_errors=True)

    def test_positive_completion_ignores_grace(self):
        import tempfile, shutil
        td = tempfile.mkdtemp()
        try:
            b = self._bridge_young(td, 3)          # newborn
            b._roadmap_fully_ticked = lambda: True # but genuinely FINISHED
            b._check_project_completion(b.sub.brain.state)
            self.assertFalse(b.sub.brain.state.load_project()["active"])
        finally:
            shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
