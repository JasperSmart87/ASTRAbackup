"""
test_patch_path_pipe_verifier.py — regression tests for the 2026-06-09 PATCH
trio of failures observed in the live run starting 16:11.

Three independent bugs fixed in one pass:

  (1) PATCH path resolution. The artificer's `_secure_path` does a literal
      `os.path.join(workspace, target)` with no walk-match. So `PATCH:
      exp_c7_toy_attention_barcode.py | ...` died with "file does not exist"
      even though the file was sitting in `paper/experiments/`. Now: preflight
      walks the workspace, and if the bare basename matches a deeper path,
      the command is rewritten to use that path.

  (2) Excess pipe-fields. 9B used `|` as a visual line separator inside the
      new-text body, producing PATCHes with 6+ pipe-args. The downstream
      handler treats `args[0..2]` and silently discards the rest, applying
      a broken patch. Now: hard-reject any PATCH with >3 pipe-args.

  (3) Verifier corrupting PATCH. The proofreader LLM rewrote a valid PATCH
      into `PATCH: file || def foo() | reason: verified: FIX applied` —
      empty old-text, partial new-text, and its own log annotation leaked
      into the command body. Now: after a FIX, validate that PATCH has
      exactly 2 `|` separators AND no leaked annotation; otherwise keep
      the original.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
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
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from command_model import (  # noqa: E402
    _resolve_bare_path,
    _patch_existing_path_replacement,
    _patch_excess_pipes_count,
    parse_command,
    preflight_command,
)


# ────────────────────────────────────────────── (1) PATCH path resolution ──

class ResolveBarePath(unittest.TestCase):
    """Walk-match a bare basename to its actual location in the workspace."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.exp_dir = os.path.join(self.td, "paper", "experiments")
        os.makedirs(self.exp_dir)
        self.exp_file = os.path.join(self.exp_dir, "exp_c7_toy.py")
        with open(self.exp_file, "w") as f:
            f.write("# fixture\n")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.td, ignore_errors=True)

    def test_bare_name_resolves_to_deeper_path(self):
        rel = _resolve_bare_path(self.td, "exp_c7_toy.py")
        self.assertEqual(rel, "paper/experiments/exp_c7_toy.py")

    def test_file_at_root_returns_none(self):
        # File exists at root — no rewrite needed.
        root_file = os.path.join(self.td, "exists_at_root.py")
        with open(root_file, "w") as f:
            f.write("# root\n")
        self.assertIsNone(_resolve_bare_path(self.td, "exists_at_root.py"))

    def test_path_with_slash_returns_none(self):
        # Already a path — let the artificer handle it.
        self.assertIsNone(_resolve_bare_path(
            self.td, "paper/experiments/exp_c7_toy.py"))

    def test_nonexistent_returns_none(self):
        self.assertIsNone(_resolve_bare_path(self.td, "does_not_exist.py"))

    def test_traversal_rejected(self):
        self.assertIsNone(_resolve_bare_path(self.td, "../etc/passwd"))

    def test_absolute_rejected(self):
        self.assertIsNone(_resolve_bare_path(self.td, "/etc/passwd"))


class PatchExistingPathReplacement(unittest.TestCase):
    """The PATCH-target rewriter wired into preflight."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.exp_dir = os.path.join(self.td, "paper", "experiments")
        os.makedirs(self.exp_dir)
        with open(os.path.join(self.exp_dir, "exp_c7_toy.py"), "w") as f:
            f.write("x = 1\n")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.td, ignore_errors=True)

    def test_rewrites_bare_name_to_resolved_path(self):
        r = preflight_command(
            "PATCH: exp_c7_toy.py | old | new",
            workspace=self.td, history=[],
        )
        self.assertTrue(r.ok)
        self.assertIsNotNone(r.replacement)
        self.assertIn("paper/experiments/exp_c7_toy.py", r.replacement)
        # The old/new fields are preserved (join may collapse whitespace
        # around pipes — that's fine, the artificer's PATCH handler trims).
        self.assertIn("old", r.replacement)
        self.assertIn("new", r.replacement)

    def test_preserves_correct_path_unchanged(self):
        r = preflight_command(
            "PATCH: paper/experiments/exp_c7_toy.py | old | new",
            workspace=self.td, history=[],
        )
        self.assertTrue(r.ok)
        # When path is already correct, no replacement is needed:
        if r.replacement:
            self.assertEqual(
                r.replacement,
                "PATCH: paper/experiments/exp_c7_toy.py | old | new",
            )

    def test_live_failure_shape_resolved(self):
        """The EXACT shape that died at 16:19:40 and 16:31:53 in the live run."""
        # Set up the real failure file
        rec_dir = os.path.join(self.td, "paper", "experiments")
        with open(os.path.join(rec_dir, "exp_c7_toy_attention_barcode.py"), "w") as f:
            f.write("import ripser as rs\n")
        r = preflight_command(
            "PATCH: exp_c7_toy_attention_barcode.py | import ripser as rs | "
            "from ripser import ripser",
            workspace=self.td, history=[],
        )
        self.assertTrue(r.ok)
        self.assertIn("paper/experiments/exp_c7_toy_attention_barcode.py",
                      r.replacement)


# ──────────────────────────────────────────────── (2) PATCH excess pipes ──

class PatchExcessPipesRejected(unittest.TestCase):
    """PATCH using `|` as a line-separator inside the body must be rejected."""

    def test_returns_none_when_within_limit(self):
        cmd = parse_command("PATCH: file.py | old | new")
        self.assertIsNone(_patch_excess_pipes_count(cmd))

    def test_returns_count_when_excess(self):
        cmd = parse_command("PATCH: file.py | a | b | c | d")
        self.assertEqual(_patch_excess_pipes_count(cmd), 4)

    def test_live_failure_shape_rejected(self):
        """The EXACT shape from 16:31:53 — `|` as line separator.

        When the target does NOT exist, multi-pipe PATCH heals to EXPERIMENT
        (create+run). When it DOES exist, excess pipes must teach-abort so a
        blind rewrite cannot destroy work.
        """
        cmd_str = (
            "PATCH: exp_c7_toy_attention_barcode.py "
            "| import ripser as rs"
            "| def build_complex(points):"
            "| r = rs.ripser(points, maxdim=2)"
            "| betti = [len(r['dgms'][i]) for i in range(3)]"
            "| return np.array(betti)"
        )
        with tempfile.TemporaryDirectory() as td:
            open(os.path.join(td, "exp_c7_toy_attention_barcode.py"),
                 "w", encoding="utf-8").write("x = 1\n")
            r = preflight_command(cmd_str, workspace=td, history=[])
            self.assertFalse(r.ok)
            self.assertIn("too many", r.reason.lower())
            self.assertIn("expected 2", r.reason)
            # Error must point at the cure:
            self.assertIn("newlines", r.reason.lower())

    def test_ellipsis_wildcard_three_args_still_passes(self):
        """`head ... tail` lives INSIDE the old-text field, not as a separator."""
        with tempfile.TemporaryDirectory() as td:
            # Create the target so the phantom-file redirect (2026-07-08) doesn't
            # fire; this test checks the 3-arg ellipsis shape, not file existence.
            with open(os.path.join(td, "file.py"), "w", encoding="utf-8") as _fh:
                _fh.write("head middle tail\n")
            r = preflight_command(
                "PATCH: file.py | head ... tail | replacement",
                workspace=td, history=[],
            )
            # 3 args = OK
            self.assertTrue(r.ok, r.reason)

    def test_other_verbs_unaffected(self):
        """EXPERIMENT body can legitimately contain `|` — must not trip."""
        with tempfile.TemporaryDirectory() as td:
            r = preflight_command(
                "EXPERIMENT: foo | import sys\nx = 1 | 2 | 3\nprint(x)",
                workspace=td, history=[],
            )
            self.assertTrue(r.ok, r.reason)


# ─────────────────────────────────────────────── (3) verifier PATCH guard ──

class VerifierPatchGuard(unittest.TestCase):
    """The verifier's FIX path must reject malformed PATCH rewrites."""

    def _make_subc(self):
        """Construct a Subconscious with just the verifier method bound, plus a
        brain whose query_lm returns a configurable string. The verifier method
        lives on `ChainExecutorMixin` in dream_exec.py (which Subconscious mixes
        in)."""
        import dream
        sub = dream.Subconscious.__new__(dream.Subconscious)
        sub.brain = MagicMock()
        return sub

    def _run_verifier(self, original: str, reply: str):
        sub = self._make_subc()
        sub.brain.query_lm = MagicMock(return_value=reply)
        # Need brain.artificer.workspace for the verifier's file listing
        sub.brain.artificer.workspace = tempfile.mkdtemp()  # empty dir: gettempdir() is the huge shared temp root (~minutes to walk)
        return sub._verify_command_before_execute(
            original, project={"title": "t", "step": 1}, last_action_result="",
        )

    def test_malformed_patch_fix_rejected(self):
        """The live failure: verifier emits PATCH with 3 `|` separators (= 4
        args) including its own annotation. We must keep the original."""
        original = "PATCH: exp_c7_toy.py | def foo():\n    pass | def foo():\n    return 1"
        fix_reply = (
            "FIX: PATCH: exp_c7_toy.py || def foo() | reason: verified: FIX applied"
        )
        cmd, log_str = self._run_verifier(original, fix_reply)
        self.assertEqual(cmd, original,
            f"malformed PATCH FIX must keep original; got {cmd!r}, log: {log_str!r}")
        self.assertTrue("kept original" in log_str.lower()
                        or "expected exactly 2" in log_str.lower(),
            f"log must explain why; got {log_str!r}")

    def test_annotation_leak_rejected(self):
        """Even with correct pipe count, a leaked 'verified: FIX applied' in the
        body means the verifier hallucinated its own log into the command."""
        original = "PATCH: file.py | old | new"
        fix_reply = (
            "FIX: PATCH: file.py | old verified: FIX applied | new"
        )
        cmd, log_str = self._run_verifier(original, fix_reply)
        self.assertEqual(cmd, original,
            "PATCH with leaked annotation must be rejected")
        self.assertIn("leaked", log_str.lower())

    def test_clean_patch_fix_passes(self):
        """A well-formed FIX with correct pipe count must still apply.
        (Trailing `:` is stripped by the verifier's pre-existing FIX-parser;
        we deliberately use bodies that don't end with `:` so this test
        exercises only the new PATCH-shape guard.)"""
        original = "PATCH: file.py | x = 1 | x = 2"
        fix_reply = "FIX: PATCH: file.py | x = 1 | x = 42"
        cmd, log_str = self._run_verifier(original, fix_reply)
        self.assertEqual(cmd, "PATCH: file.py | x = 1 | x = 42")
        self.assertIn("verified", log_str.lower())

    def test_too_few_pipes_rejected(self):
        """FIX that drops a pipe field is also corruption."""
        original = "PATCH: file.py | old | new"
        fix_reply = "FIX: PATCH: file.py | combined-no-second-pipe"
        cmd, log_str = self._run_verifier(original, fix_reply)
        self.assertEqual(cmd, original)
        self.assertIn("1", log_str)  # got 1 pipe
        self.assertIn("expected", log_str.lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
