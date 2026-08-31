"""WRITE is how a file gets created, and the verifier must not be told otherwise.

Live 2026-08-06, nine consecutive cycles on one question -- her own question,
"what specific change to my error recovery pipeline would eliminate the recurring
failure I have logged 8 times" -- and twice inside it:

    ABORTED BY VERIFICATION: verified: ABORT - The target file
    'astra_tools/error_recovery.py' does not exist. Please provide the full
    content of the file using the WRITE command...

She HAD used the WRITE command. The abort was not the verifier model being
stochastic; it was authored. When the target file did not exist, the prompt
builder injected:

    PATCH/WRITE here will fail. You may NOT change the verb, so ABORT -- and
    make your reason a next-step instruction ... 'emit WRITE: <path> |
    <full content> next cycle' if creation is the intent.

For PATCH that is true. For WRITE it is false -- artificer.write_document's own
guards "only fire on EXISTING files; first writes are unaffected" -- and it
closes a loop she cannot escape: she emits exactly the WRITE it asks for, the
file still does not exist BECAUSE that WRITE was aborted, and it asks again.

Pinned here:
  1. A WRITE to a path that does not exist is described as a CREATE, not a
     failure, and the verifier is not ordered to abort it.
  2. The verifier is still told to reject placeholder or truncated bodies, so
     nothing is loosened -- she emitted a literal
     "<full module with the functions you need>" in this same run and that must
     still be caught.
  3. PATCH to a missing file still says PATCH will fail, because it will.
"""
from __future__ import annotations

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from dream_exec import ChainExecutorMixin  # noqa: E402


class _Artificer:
    def __init__(self, workspace):
        self.workspace = workspace


class _Brain:
    """Captures the prompt instead of spending a model call on it."""

    def __init__(self):
        self.prompts = []
        self.artificer = None

    def query_lm(self, prompt, system=None, temp=None):
        self.prompts.append(prompt)
        return "KEEP"


class _Verifier(ChainExecutorMixin):
    def __init__(self, workspace, root):
        self.brain = _Brain()
        self.brain.artificer = _Artificer(workspace)
        self._root = root


class WriteCreatesFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = os.path.join(_ROOT, "astra_workspace")
        cls.missing = "astra_tools/error_recovery.py"   # the real one from the log
        assert not os.path.isfile(os.path.join(_ROOT, *cls.missing.split("/"))), (
            "this test needs a path that genuinely does not exist")

    def _prompt_for(self, command):
        v = _Verifier(self.ws, _ROOT)
        v._verify_command_before_execute(
            command, {"title": "error recovery", "step": 1}, "")
        self.assertTrue(v.brain.prompts, "verifier never built a prompt")
        return v.brain.prompts[-1]

    # --- 1. the loop is gone ------------------------------------------
    def test_write_to_a_new_path_is_not_called_a_failure(self):
        p = self._prompt_for(f"WRITE: {self.missing} | print('hello')")
        self.assertNotIn(
            "PATCH/WRITE here will fail", p,
            "telling the verifier a WRITE will fail is what closed the loop")
        self.assertIn("CREATES it", p)

    def test_write_is_not_ordered_to_abort(self):
        p = self._prompt_for(f"WRITE: {self.missing} | print('hello')")
        self.assertNotIn(
            "so ABORT --", p,
            "a standing order to abort every creating WRITE is unwinnable")

    def test_it_does_not_ask_for_the_write_it_was_just_given(self):
        p = self._prompt_for(f"WRITE: {self.missing} | print('hello')")
        self.assertNotIn(
            f"emit WRITE: {self.missing} | <full content> next cycle", p,
            "she emitted precisely this and was told to emit it again")

    # --- 2. nothing was loosened --------------------------------------
    def test_placeholder_bodies_are_still_rejectable(self):
        p = self._prompt_for(f"WRITE: {self.missing} | print('hello')")
        self.assertIn("placeholder", p.lower())
        self.assertIn("truncated", p.lower(),
                      "she emitted a literal '<full module with the functions "
                      "you need>' in this same run; that must still be caught")

    def test_the_content_still_reaches_the_verifier(self):
        p = self._prompt_for(f"WRITE: {self.missing} | print('unique_marker_42')")
        self.assertIn("unique_marker_42", p,
                      "the verifier cannot judge a body it cannot see")

    # --- 3. PATCH is untouched, because PATCH really does need the file --
    def test_patch_to_a_missing_file_still_says_it_will_fail(self):
        p = self._prompt_for(f"PATCH: {self.missing} | old | new")
        self.assertIn("PATCH here will fail", p)
        self.assertIn("so\nABORT", p.replace("\r", ""))


if __name__ == "__main__":
    unittest.main()
