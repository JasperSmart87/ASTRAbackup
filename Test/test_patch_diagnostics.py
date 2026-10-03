"""
test_patch_diagnostics.py — regression tests for the 2026-06-07 PATCH-shape diagnostics.

Live failure: the 9B emitted `PATCH: file | Line 61: \`print(...)\` | \`print(...)\``.
Her search text was a paraphrase wrapped in `Line N: ` + backticks; PATCH literal-byte
matching correctly failed. The defensive choice was to NOT auto-strip the wrappers
(backticks and 'Line N:' strings appear in real code — docstrings, log templates),
and instead:

  1. Sharpen the PATCH error to NAME the specific wrapper she used so she learns
     at point of failure.
  2. Add a ✗ WRONG anti-example to dream_prompts.py so she doesn't reach for the
     shape in the first place.

These tests lock in both: the prompt carries the anti-example, and the artificer
error message names the specific wrapper when it fires.
"""

from __future__ import annotations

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

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)


class PromptCarriesPatchAntiExample(unittest.TestCase):
    """dream_prompts must carry the ✗ WRONG: PATCH anti-example."""

    def test_line_n_anti_example_present(self):
        import dream_prompts
        found = False
        for name in dir(dream_prompts):
            val = getattr(dream_prompts, name, None)
            if isinstance(val, str) and "WRONG:  PATCH" in val and "Line 61:" in val:
                found = True
                break
        self.assertTrue(found,
                        "dream_prompts must carry the ✗ WRONG: PATCH | Line 61: anti-example")

    def test_paraphrase_anti_example_present(self):
        """Second anti-example: prose paraphrase ('the print statement on line 61')."""
        import dream_prompts
        found = False
        for name in dir(dream_prompts):
            val = getattr(dream_prompts, name, None)
            if isinstance(val, str) and "WRONG:  PATCH" in val and "the print statement" in val:
                found = True
                break
        self.assertTrue(found,
                        "dream_prompts must call out prose-paraphrase PATCH attempts too")

    def test_right_example_present(self):
        """And the ✓ RIGHT counter-example so she knows what TO do."""
        import dream_prompts
        found = False
        for name in dir(dream_prompts):
            val = getattr(dream_prompts, name, None)
            if isinstance(val, str) and "RIGHT:  PATCH" in val:
                found = True
                break
        self.assertTrue(found,
                        "dream_prompts must show the ✓ RIGHT: PATCH shape too")


class PatchErrorNamesTheShape(unittest.TestCase):
    """When PATCH fails because the search text has a known wrapper, the error
    must name which wrapper — so she learns the rule at point of failure rather
    than at the next training cycle (which never comes for a running agent)."""

    def _run_patch(self, file_contents: str, search: str, replacement: str) -> str:
        """Drive Artificer.patch_document end-to-end and return its message string.
        Artificer takes (llm, vessel, state) — we use minimal stubs since the patch
        path is pure file-IO + string matching (no LLM call)."""
        from artificer import Artificer

        class _LLM:
            def query(self, *a, **k): return ""

        class _Vessel:
            def add_memory(self, *a, **k): return "id"

        class _State:
            pass

        class _Eyes:  # stub: avoid AstraEyes(camera_index=0) opening the real
            def capture(self, *a, **k): return ""   # camera (blocks ~minutes on
            def see(self, *a, **k): return ""        # Windows / when app holds it)

        art = Artificer(_LLM(), _Vessel(), _State(), eyes=_Eyes())
        # Write the test file directly inside the artificer's own sandboxed workspace
        # so the _secure_path resolution doesn't reject it.
        fpath = os.path.join(art.workspace, "exp.py")
        os.makedirs(art.workspace, exist_ok=True)
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(file_contents)
        try:
            return art.patch_document("exp.py", search, replacement)
        finally:
            # Best-effort cleanup so the next test starts clean.
            try:
                os.remove(fpath)
            except OSError:
                pass

    def test_line_n_wrapper_named_in_error(self):
        result = self._run_patch(
            file_contents='print(f"x: {d[\'a\']}")\n',
            search="Line 61: `print(f\"x: {d['a']}\")`",
            replacement="`print(f\"x: {d.get('a', 0)}\")`",
        )
        self.assertIn("ERROR", result)
        self.assertIn("Line N:", result,
                      f"error must name 'Line N:' wrapper, got: {result!r}")

    def test_backtick_wrapper_named_in_error(self):
        result = self._run_patch(
            file_contents='print(f"x: {d[\'a\']}")\n',
            search="`print(f\"x: {d['a']}\")`",
            replacement="`print(f\"x: {d.get('a', 0)}\")`",
        )
        self.assertIn("ERROR", result)
        self.assertIn("backtick", result.lower(),
                      f"error must name 'backtick' wrapper, got: {result!r}")

    def test_no_wrapper_no_extra_hint(self):
        """A normal PATCH miss (no wrapper detected) gets the standard error,
        not the wrapper-specific hint — so we don't false-positive on every miss."""
        result = self._run_patch(
            file_contents='print("hello")\n',
            search='print("world")',
            replacement='print("bye")',
        )
        self.assertIn("ERROR", result)
        self.assertNotIn("'Line N:' annotation", result,
                         "must not name 'Line N:' wrapper when none was used")
        self.assertNotIn("wrapped in `backticks`", result,
                         "must not name 'backticks' wrapper when none was used")

    def test_successful_patch_returns_success(self):
        """Sanity: the new diagnostic block doesn't break the happy path."""
        result = self._run_patch(
            file_contents='print("hello")\n',
            search='print("hello")',
            replacement='print("hi")',
        )
        self.assertIn("SUCCESS", result, f"happy path broken: {result!r}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
