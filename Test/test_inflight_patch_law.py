"""
test_inflight_patch_law.py -- pins Run 34 (live 2026-07-10 19:16-19:29):
three welds against the evening's traps.

1. LAW-VS-BANNER: the in-flight banner instructs "PATCH: <target>" while
   most arbiter modes list PATCH as illegal -- the same prompt contradicted
   itself and the self-improve arc could never finish. Pinned: a PATCH
   aimed at the open session's target is universal; any other PATCH is
   still mode-gated; no snapshot -> no exception.
2. PLACEHOLDER FALSE POSITIVE: five HYPOTHESIZE cycles about preventing
   "placeholder text" were blocked for CONTAINING those words, ending in a
   memory-wiping cognitive reset. Pinned: prose verbs may talk about
   placeholders; angle-bracket templates still blocked; PATCH still strict.
3. CROSS-FILE REPEAT: `rp.compute(g)` failed identically under three
   experiment names for 35 minutes. Pinned: the second failure of the same
   (exception, line) under a NEW name names the prior file and points at
   her own instruments.
"""
from __future__ import annotations
def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from astra_v4 import arbiter as _arb  # noqa: E402
from command_model import preflight_command  # noqa: E402
from dream_exec import ChainExecutorMixin  # noqa: E402




class InflightPatchUniversal(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "tools"))
        os.environ["ASTRA_SI_SNAPSHOT_ROOT"] = self.td
        self.directive = _arb.Directive(
            mode="record_experiment", required="RECORD: C1 | x | experiment",
            allowed_verbs=frozenset({"RECORD", "HYPOTHESIZE"}))

    def tearDown(self):
        os.environ.pop("ASTRA_SI_SNAPSHOT_ROOT", None)
        shutil.rmtree(self.td, ignore_errors=True)

    def _open_session(self, target="continuity.py"):
        with open(os.path.join(self.td, target), "w", encoding="utf-8") as fh:
            fh.write("# live\n")
        with open(os.path.join(self.td, "tools", ".self_mod_snapshot.json"),
                  "w", encoding="utf-8") as fh:
            json.dump({"target_file": target, "description": "d",
                       "pre_score": 1.0, "pre_commit": "abc",
                       "timestamp": "2026-07-10T19:23:16"}, fh)

    def test_patch_on_inflight_target_becomes_legal(self):
        self.assertFalse(self.directive.permits("PATCH: continuity.py | a | b"))
        self._open_session()
        self.assertTrue(self.directive.permits("PATCH: continuity.py | a | b"))

    def test_patch_on_other_file_still_mode_gated(self):
        self._open_session()
        self.assertFalse(self.directive.permits("PATCH: persona.py | a | b"))

    def test_no_snapshot_no_exception(self):
        self.assertFalse(_arb._si_inflight_patch_ok("PATCH: continuity.py | a | b"))

    def test_phantom_target_does_not_open_the_law(self):
        # snapshot names a file that is not on disk -> law stays shut
        with open(os.path.join(self.td, "tools", ".self_mod_snapshot.json"),
                  "w", encoding="utf-8") as fh:
            json.dump({"target_file": "astra_v4/compass.py"}, fh)
        self.assertFalse(self.directive.permits("PATCH: astra_v4/compass.py | a | b"))


class PrecheckRootFollowsInflightLaw(unittest.TestCase):
    """Run 43 (live 2026-07-12 14:43): the FIRST apprentice auto-complete
    PATCH -- task A1, elected, exact bytes -- died in the deliberator
    precheck with "does not exist in the workspace": the precheck resolved
    the target only under the sandbox workspace while the law and dream_exec
    both live at the csm root. Pinned: when the in-flight law applies, the
    precheck root IS the snapshot root; otherwise the sandbox is kept."""

    def setUp(self):
        self.root = tempfile.mkdtemp()   # plays the csm root
        self.ws = tempfile.mkdtemp()     # plays astra_workspace (empty)
        os.makedirs(os.path.join(self.root, "tools"))
        os.environ["ASTRA_SI_SNAPSHOT_ROOT"] = self.root
        with open(os.path.join(self.root, "continuity.py"), "w",
                  encoding="utf-8") as fh:
            fh.write('"""\ncontinuity.py - Astra\'s durable obligation '
                     'ledger.\n"""\nX = 1\n')

    def tearDown(self):
        os.environ.pop("ASTRA_SI_SNAPSHOT_ROOT", None)
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.ws, ignore_errors=True)

    def _open_session(self):
        with open(os.path.join(self.root, "tools", ".self_mod_snapshot.json"),
                  "w", encoding="utf-8") as fh:
            json.dump({"target_file": "continuity.py", "description": "d",
                       "pre_score": 1.0, "pre_commit": "abc",
                       "task_id": "A1",
                       "timestamp": "2026-07-12T13:56:56"}, fh)

    _CMD = ("PATCH: continuity.py | continuity.py - Astra's durable "
            "obligation ledger. | continuity.py - Astra's durable obligation "
            "ledger (her memory of what must not be lost).")

    def _core(self):
        core = MagicMock()
        core.workspace = self.ws
        return core

    def test_inflight_patch_prechecks_against_snapshot_root(self):
        import activate as _act
        self._open_session()
        self.assertEqual(_act._patch_precheck_root(self._core(), self._CMD),
                         self.root)

    def test_no_session_keeps_sandbox_workspace(self):
        import activate as _act
        self.assertEqual(_act._patch_precheck_root(self._core(), self._CMD),
                         self.ws)

    def test_other_target_keeps_sandbox_workspace(self):
        import activate as _act
        self._open_session()
        cmd = "PATCH: persona.py | a | b"
        self.assertEqual(_act._patch_precheck_root(self._core(), cmd), self.ws)

    def test_astra_v4_copy_agrees(self):
        from astra_v4 import activate as _act4
        self._open_session()
        self.assertEqual(_act4._patch_precheck_root(self._core(), self._CMD),
                         self.root)

    def test_full_precheck_now_passes_on_root_target(self):
        # End-to-end through the deliberator: the exact live A1 command that
        # died at 14:43 must now precheck clean.
        import activate as _act
        from astra_v4 import deliberator
        self._open_session()
        root = _act._patch_precheck_root(self._core(), self._CMD)
        self.assertIsNone(deliberator.precheck_patch(root, self._CMD))

    def test_sandbox_precheck_still_teaches_for_normal_patch(self):
        # A non-SI patch naming a nonexistent workspace file still gets the
        # workspace teaching (behavior unchanged outside the law).
        from astra_v4 import deliberator
        out = deliberator.precheck_patch(self.ws, "PATCH: ghost.py | a | b")
        self.assertIsNotNone(out)
        self.assertIn("does not exist in the workspace", out)


class PreflightHonorsInflightLaw(unittest.TestCase):
    """Run 44 (live 2026-07-12 15:18 + 15:23): the model twice typed the
    EXACT correct apprentice PATCH and the preflight phantom-file guard
    killed it ("does not exist and has no close match") because it resolves
    targets only under the sandbox workspace. Pinned: while a self-improve
    snapshot is open at its target, the preflight lets that PATCH through to
    the (root-aware) downstream gates; everything else is unchanged."""

    def setUp(self):
        self.root = tempfile.mkdtemp()   # csm root
        self.ws = tempfile.mkdtemp()     # empty sandbox workspace
        os.makedirs(os.path.join(self.root, "tools"))
        os.environ["ASTRA_SI_SNAPSHOT_ROOT"] = self.root
        with open(os.path.join(self.root, "continuity.py"), "w",
                  encoding="utf-8") as fh:
            fh.write("# live organ\n")

    def tearDown(self):
        os.environ.pop("ASTRA_SI_SNAPSHOT_ROOT", None)
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.ws, ignore_errors=True)

    def _open_session(self):
        with open(os.path.join(self.root, "tools", ".self_mod_snapshot.json"),
                  "w", encoding="utf-8") as fh:
            json.dump({"target_file": "continuity.py", "task_id": "A1"}, fh)

    _CMD = ("PATCH: continuity.py | continuity.py - Astra's durable "
            "obligation ledger. | continuity.py - Astra's durable obligation "
            "ledger (her memory of what must not be lost).")

    def test_exact_live_patch_passes_preflight_during_session(self):
        self._open_session()
        r = preflight_command(self._CMD, workspace=self.ws)
        self.assertTrue(r.ok, r.reason)

    def test_no_session_phantom_guard_still_fires(self):
        r = preflight_command(self._CMD, workspace=self.ws)
        self.assertFalse(r.ok)
        self.assertIn("does not exist and has no close match", r.reason)

    def test_other_target_still_guarded_during_session(self):
        self._open_session()
        r = preflight_command("PATCH: persona.py | a | b", workspace=self.ws)
        self.assertFalse(r.ok)

    def test_helper_law(self):
        from command_model import _si_inflight_target
        self.assertFalse(_si_inflight_target("continuity.py"))  # no snapshot
        self._open_session()
        self.assertTrue(_si_inflight_target("continuity.py"))
        self.assertTrue(_si_inflight_target("astra_v4/continuity.py"))
        self.assertFalse(_si_inflight_target("persona.py"))

    def test_read_warning_suppressed_during_session(self):
        self._open_session()
        r = preflight_command("READ: continuity.py", workspace=self.ws)
        self.assertTrue(r.ok)
        self.assertFalse(any("not present in the active workspace" in w
                             for w in (r.warnings or [])))


class ProsePlaceholderFalsePositive(unittest.TestCase):
    def test_hypothesize_about_placeholders_passes(self):
        r = preflight_command(
            "HYPOTHESIZE: How can we ensure that all commands are fully formed "
            "and specific to prevent placeholder text from hindering progress?",
            workspace="astra_workspace")
        self.assertTrue(r.ok, r.reason)

    def test_hypothesize_with_angle_template_still_blocked(self):
        r = preflight_command(
            "HYPOTHESIZE: <your testable claim here>",
            workspace="astra_workspace")
        self.assertFalse(r.ok)

    def test_patch_with_placeholder_word_still_strict(self):
        r = preflight_command(
            "PATCH: exp_x.py | placeholder | fixed line",
            workspace="astra_workspace")
        self.assertFalse(r.ok)


class CrossFileRepeatTeaching(unittest.TestCase):
    DEBUG = ("DEBUG ANALYSIS\n"
             "  Exception : AttributeError: module 'ripser' has no attribute 'compute'\n"
             "  File      : x.py\n"
             "  Source    : result = rp.compute(g)\n")

    def _mixin(self):
        class _T(ChainExecutorMixin):
            pass
        t = _T.__new__(_T)
        t.brain = MagicMock()
        return t

    def test_second_name_same_line_gets_teaching(self):
        t = self._mixin()
        self.assertEqual(t._experiment_crossfile_note("exp_a", self.DEBUG), "")
        note = t._experiment_crossfile_note("exp_b", self.DEBUG)
        self.assertIn("CROSS-FILE REPEAT", note)
        self.assertIn("exp_a", note)
        self.assertIn("betti_calculator", note)

    def test_same_name_retry_stays_quiet(self):
        t = self._mixin()
        t._experiment_crossfile_note("exp_a", self.DEBUG)
        self.assertEqual(t._experiment_crossfile_note("exp_a", self.DEBUG), "")

    def test_different_line_no_false_link(self):
        t = self._mixin()
        t._experiment_crossfile_note("exp_a", self.DEBUG)
        other = self.DEBUG.replace("rp.compute(g)", "nx.karate_club_graph()")
        self.assertEqual(t._experiment_crossfile_note("exp_b", other), "")


if __name__ == "__main__":
    unittest.main()


class GhostImportGate(unittest.TestCase):
    """Run 35: `astra_tools.compute_math_concept` never existed, yet every
    file written on 2026-07-10 evening imported it. FORGE/EXPERIMENT bodies
    naming a nonexistent astra_tools module are refused with the REAL list."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.ws = os.path.join(self.td, "astra_workspace")
        os.makedirs(os.path.join(self.ws, "astra_tools"))
        with open(os.path.join(self.ws, "astra_tools", "betti_calculator.py"),
                  "w", encoding="utf-8") as fh:
            fh.write("def compute_betti_from_embeddings(e):\n    return {}\n")

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _mixin(self):
        class _T(ChainExecutorMixin):
            pass
        t = _T.__new__(_T)
        t._root = self.td
        t.brain = MagicMock()
        t.brain.artificer.workspace = self.ws
        t.brain.artificer.write_document.return_value = "SUCCESS: written"
        t.brain.artificer.forge_tool.return_value = "SUCCESS: forged"
        return t

    def test_forge_with_ghost_import_refused_with_real_list(self):
        t = self._mixin()
        out = t._execute_architect_command(
            "FORGE: paper/experiments/new_math_tool.py | "
            "from astra_tools.compute_math_concept import compute_betti_number\n"
            "print(compute_betti_number([1, 2]))")
        # Teaching refusal may be ERROR: or [FORGE NEEDED] — both must block write.
        self.assertTrue(
            out.startswith("ERROR") or "FORGE NEEDED" in out or out.startswith("[FORGE"),
            out,
        )
        self.assertIn("compute_math_concept", out)
        self.assertIn("betti_calculator", out)
        t.brain.artificer.write_document.assert_not_called()

    def test_forge_with_real_import_passes(self):
        t = self._mixin()
        out = t._execute_architect_command(
            "FORGE: paper/experiments/ok_tool.py | "
            "from astra_tools.betti_calculator import compute_betti_from_embeddings\n"
            "print(compute_betti_from_embeddings([[0, 0], [1, 1], [2, 0]]))")
        self.assertIn("SUCCESS", out)

    def test_helper_ignores_plain_imports(self):
        t = self._mixin()
        self.assertIsNone(t._missing_astra_tools_import(
            "import numpy as np\nfrom ripser import ripser\n"))


class DeterministicPatchTeaching(unittest.TestCase):
    """Run 35: a failed anchor now shows the ENTIRE small file -- guessing
    becomes impossible. (The activate copies abort with this text instead of
    consulting the confabulating LLM proofreader.)"""

    def setUp(self):
        self.ws = tempfile.mkdtemp()
        exp = os.path.join(self.ws, "paper", "experiments")
        os.makedirs(exp)
        with open(os.path.join(exp, "betti_analyzer.py"), "w",
                  encoding="utf-8") as fh:
            fh.write("import numpy as np\n"
                     "from astra_tools.compute_math_concept import compute_betti_number\n"
                     "data = fetch_real_data()\n"
                     "result = compute_betti_number(data)\n"
                     'print(f"betti_result={result:.4f}")\n')

    def tearDown(self):
        shutil.rmtree(self.ws, ignore_errors=True)

    def test_failed_anchor_shows_entire_small_file(self):
        from astra_v4 import deliberator
        out = deliberator.precheck_patch(
            self.ws,
            "PATCH: betti_analyzer.py | import ripser; result = "
            "ripser.compute_betti(x) | fixed = 1")
        self.assertIsNotNone(out)
        self.assertIn("ENTIRE actual content", out)
        self.assertIn("data = fetch_real_data()", out)  # real bytes shown
        self.assertIn("not from memory", out)

    def test_good_anchor_still_passes(self):
        from astra_v4 import deliberator
        out = deliberator.precheck_patch(
            self.ws,
            "PATCH: betti_analyzer.py | data = fetch_real_data() | data = [[0,0],[1,1]]")
        self.assertIsNone(out)


class UndefinedNameGate(unittest.TestCase):
    """Run 36: `data = fetch_real_data()` -- module-level loads of names
    nothing defines are her #1 experiment killer, and FORGE'd wreckage
    carrying them poisoned every later import. Guaranteed crashes are now
    refused BEFORE any file is written."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.ws = os.path.join(self.td, "astra_workspace")
        os.makedirs(os.path.join(self.ws, "astra_tools"))

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _mixin(self):
        class _T(ChainExecutorMixin):
            pass
        t = _T.__new__(_T)
        t._root = self.td
        t.brain = MagicMock()
        t.brain.artificer.workspace = self.ws
        t.brain.artificer.write_document.return_value = "SUCCESS: written"
        t.brain.artificer.forge_tool.return_value = "SUCCESS: forged"
        return t

    def test_forge_with_undefined_call_refused_before_write(self):
        t = self._mixin()
        out = t._execute_architect_command(
            "FORGE: astra_tools/compute_math_concept.py | import numpy as np\n"
            "data = fetch_real_data()\n"
            "result = compute_specific_quantity(data)\n"
            "print(result)")
        self.assertTrue(out.startswith("ERROR"), out)
        self.assertIn("GUARANTEED to crash", out)
        self.assertIn("'fetch_real_data'", out)
        t.brain.artificer.write_document.assert_not_called()
        t.brain.artificer.forge_tool.assert_not_called()

    def test_undefined_attribute_base_flagged(self):
        t = self._mixin()
        msg = t._undefined_toplevel_names(
            "import numpy as np\n"
            "result = np.mean(Test_Dataset.json)\n"
            "print(result)")
        self.assertIsNotNone(msg)
        self.assertIn("'Test_Dataset'", msg)

    def test_selfcontained_body_passes(self):
        t = self._mixin()
        self.assertIsNone(t._undefined_toplevel_names(
            "import numpy as np\n"
            "data = np.random.rand(30, 2)\n"
            "print(np.mean(data))"))

    def test_comprehension_variables_not_false_positives(self):
        t = self._mixin()
        self.assertIsNone(t._undefined_toplevel_names(
            "xs = [i * 2 for i in range(3)]\n"
            "print(sum(x for x in xs))"))

    def test_function_bodies_are_not_import_time(self):
        # a def referencing an undefined global only crashes when CALLED;
        # module import survives, so the gate stays quiet.
        t = self._mixin()
        self.assertIsNone(t._undefined_toplevel_names(
            "def helper():\n    return later_defined()\n"
            "def later_defined():\n    return 1\n"
            "print(helper())"))


class PatchToCreateRewrite(unittest.TestCase):
    """Run 55 (live 2026-07-18 15:59): blocked from EXPERIMENT by syntax
    refusals, she tried to CREATE the file via PATCH -- new_text was the
    complete intended program, and the nonexistence precheck discarded it.
    Pinned: such a PATCH is converted to an EXPERIMENT of the same stem;
    trivial/short new_text and other rejection reasons are NOT converted."""

    REJECT = ("ERROR: PATCH target 'paper/experiments/mandelbrot_experiment.py' "
              "does not exist in the workspace. Check the filename against "
              "the obligation block.")
    CODE = ("import numpy as np, matplotlib.pyplot as plt, time "
            "def mandelbrot(c, max_iter): z = 0 n = 0 "
            "while abs(z) <= 2 and n < max_iter: z = z*z + c n += 1 return n "
            "print('done')")

    def _cmd(self, target, new):
        return f"PATCH: {target} | old text here | {new}"

    def test_whole_program_new_text_becomes_experiment(self):
        import activate as _act
        out = _act._patch_to_create_rewrite(
            self._cmd("paper/experiments/mandelbrot_experiment.py", self.CODE),
            self.REJECT)
        self.assertIsNotNone(out)
        self.assertTrue(out.startswith("EXPERIMENT: mandelbrot_experiment | "))
        self.assertIn("def mandelbrot", out)

    def test_exp_prefix_stripped_from_stem(self):
        import activate as _act
        out = _act._patch_to_create_rewrite(
            self._cmd("paper/experiments/exp_betti_probe.py", self.CODE),
            self.REJECT)
        self.assertTrue(out.startswith("EXPERIMENT: betti_probe | "))

    def test_short_new_text_not_converted(self):
        import activate as _act
        self.assertIsNone(_act._patch_to_create_rewrite(
            self._cmd("paper/experiments/x.py", "import os"), self.REJECT))

    def test_other_rejections_not_converted(self):
        import activate as _act
        self.assertIsNone(_act._patch_to_create_rewrite(
            self._cmd("paper/experiments/x.py", self.CODE),
            "ERROR: PATCH old_text is NOT in x.py"))

    def test_astra_v4_copy_agrees(self):
        from astra_v4 import activate as _act4
        out = _act4._patch_to_create_rewrite(
            self._cmd("paper/experiments/mandelbrot_experiment.py", self.CODE),
            self.REJECT)
        self.assertTrue(out and out.startswith("EXPERIMENT: mandelbrot_experiment"))
