"""
test_no_pipe_verbs.py — regression tests for the live 2026-06-07 READ-syntax loop.

The 9B was emitting READ commands shaped like EXPERIMENT (verb + filename + `|`
+ Python code), e.g. `READ: paper/figures/exp_c1.json | python ...`. The path
resolver tried to find a file with that whole string as a name and failed. The
next cycle she escalated to `READ with error handling | python ...`, which made
the verb itself become `READ WITH ERROR HANDLING` — unknown verb, preflight
aborted.

The fix: `_NO_PIPE_VERBS = {"READ", "VIEW", "LINT", "DEBUG", "DOCS", "TEST",
"VERIFY"}`. If any of these carries a `|` payload, preflight hard-rejects with a
clear diagnostic that points her at EXPERIMENT for the code-bearing shape.

Verbs that legitimately take pipes (CITE, GREP, PATCH, RECORD, EXPERIMENT, FORGE,
EXECUTE_TOOL, DRAFT, WRITE) MUST still pass — those are explicitly excluded.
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


import os
import sys
import tempfile
import unittest

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from command_model import preflight_command, _NO_PIPE_VERBS  # noqa: E402




def _pf(cmd: str, workspace: str):
    return preflight_command(cmd, workspace=workspace, history=[])


class NoPipeVerbsRejected(unittest.TestCase):
    """Every verb in _NO_PIPE_VERBS must reject a pipe payload."""

    def test_read_with_pipe_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("READ: paper/figures/exp_c1.json | python json.load(open(...))", td)
            self.assertFalse(r.ok)
            self.assertIn("pipe", r.reason.lower())
            self.assertIn("READ", r.reason)
            # Reason must point her at the right alternative.
            self.assertIn("EXPERIMENT", r.reason)

    def test_live_failure_case_a(self):
        """The exact shape from the 22:49 cycle in the user's run."""
        with tempfile.TemporaryDirectory() as td:
            r = _pf(
                "READ: paper/figures/exp_c1_diagonal_zeroing_test.json "
                "| full content with explicit variable extraction",
                td,
            )
            self.assertFalse(r.ok)
            self.assertIn("single argument", r.reason.lower())

    def test_view_with_pipe_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("VIEW: paper/figures/foo.png | extra", td)
            self.assertFalse(r.ok)
            self.assertIn("VIEW", r.reason)

    def test_debug_with_pipe_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("DEBUG: exp_c1.py | extra junk", td)
            self.assertFalse(r.ok)
            self.assertIn("DEBUG", r.reason)

    def test_lint_with_pipe_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("LINT: file.py | python style", td)
            self.assertFalse(r.ok)

    def test_docs_with_pipe_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("DOCS: numpy.linalg.svd | help text", td)
            self.assertFalse(r.ok)

    def test_test_with_pipe_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("TEST: file.py | extra args", td)
            self.assertFalse(r.ok)

    def test_verify_with_pipe_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("VERIFY: C1 | extra evidence", td)
            self.assertFalse(r.ok)
            self.assertIn("VERIFY", r.reason)


class CleanSingleArgStillPasses(unittest.TestCase):
    """No regression: the canonical single-arg shape still works for each verb."""

    def test_clean_read(self):
        with tempfile.TemporaryDirectory() as td:
            # Workspace doesn't have the file, but preflight only WARNS on missing
            # file (it doesn't reject) — so ok is True with a warning.
            r = _pf("READ: paper/experiments/exp_c1.py", td)
            self.assertTrue(r.ok)

    def test_clean_view(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("VIEW: paper/figures/exp_c1.png", td)
            self.assertTrue(r.ok)

    def test_clean_debug(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("DEBUG: exp_c1.py", td)
            self.assertTrue(r.ok)

    def test_clean_verify(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("VERIFY: C1", td)
            self.assertTrue(r.ok)

    def test_clean_docs(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("DOCS: numpy.linalg.svd", td)
            self.assertTrue(r.ok)


class PipeRequiringVerbsUnaffected(unittest.TestCase):
    """Verbs that legitimately use pipes MUST still pass — we did NOT include
    them in _NO_PIPE_VERBS. This is the load-bearing exclusion list:
        EXPERIMENT, RECORD, CITE, GREP, PATCH, DRAFT, WRITE, FORGE, EXECUTE_TOOL.
    """

    def test_experiment_with_pipe_passes(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("EXPERIMENT: foo | import math\nprint(math.pi)", td)
            self.assertTrue(r.ok, r.reason)

    def test_record_with_pipe_passes(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("RECORD: C1 | real evidence here | experiment", td)
            self.assertTrue(r.ok, r.reason)

    def test_cite_with_pipe_passes(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("CITE: C1 | Newman et al. 2017", td)
            self.assertTrue(r.ok, r.reason)

    def test_grep_with_pipe_passes(self):
        with tempfile.TemporaryDirectory() as td:
            r = _pf("GREP: TODO | *.py", td)
            self.assertTrue(r.ok, r.reason)

    def test_patch_with_pipe_passes(self):
        # Note: the old/new fields are literal code snippets, not the prose
        # placeholders `old text` / `new line` — those are now caught by the
        # 2026-06-09 PATCH-placeholder preflight rule (see
        # test_patch_placeholder_rejection.py for that rule's coverage).
        with tempfile.TemporaryDirectory() as td:
            # PATCH edits EXISTING files; create the target so the phantom-file
            # redirect (audit 2026-07-08) doesn't fire. This test checks pipe shape,
            # not file existence — the assertion below is unchanged.
            with open(os.path.join(td, "file.py"), "w", encoding="utf-8") as _fh:
                _fh.write("print('hi')\n")
            r = _pf("PATCH: file.py | print('hi') | print('bye')", td)
            self.assertTrue(r.ok, r.reason)


class VerbSetIntegrity(unittest.TestCase):
    """Lock in that the NO-PIPE set does not accidentally swallow pipe-required verbs."""

    def test_no_pipe_and_pipe_required_disjoint(self):
        from command_model import _PIPE_REQUIRED_VERBS
        overlap = _NO_PIPE_VERBS & _PIPE_REQUIRED_VERBS
        self.assertEqual(overlap, set(),
                         f"NO_PIPE and PIPE_REQUIRED must be disjoint, got: {overlap}")

    def test_no_pipe_set_is_what_we_expect(self):
        # If you change this set, also update the prompt anti-example block in
        # dream_prompts.py so the agent and the gate stay in sync.
        self.assertEqual(
            _NO_PIPE_VERBS,
            {"READ", "VIEW", "LINT", "DEBUG", "DOCS", "TEST", "VERIFY"},
        )


class PromptAntiExampleAlignsWithGate(unittest.TestCase):
    """The prompt's ✗ WRONG anti-example must reflect an actual preflight rejection."""

    def test_prompt_wrong_example_actually_rejects(self):
        # The exact ✗ WRONG line from dream_prompts.py — if this passes preflight,
        # the prompt is lying to the agent.
        with tempfile.TemporaryDirectory() as td:
            r = _pf("READ: paper/figures/exp_c1.json | python ...", td)
            self.assertFalse(r.ok,
                             "the prompt's anti-example must actually be rejected")

    def test_dream_prompts_block_includes_anti_example(self):
        import dream_prompts
        # Walk all string attributes for the anti-example marker. Robust to the
        # template being defined as a constant or returned by a function.
        found = False
        for name in dir(dream_prompts):
            val = getattr(dream_prompts, name, None)
            if isinstance(val, str) and "WRONG:  READ:" in val:
                found = True
                break
        self.assertTrue(found,
                        "dream_prompts must carry the ✗ WRONG: READ: anti-example")


if __name__ == "__main__":
    unittest.main(verbosity=2)
