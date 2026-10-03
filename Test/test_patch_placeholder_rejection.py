"""
test_patch_placeholder_rejection.py — regression tests for the 2026-06-09
PATCH-placeholder preflight rule.

Live failure: after the DOCS unblock taught her the real ripser API
(`KeyError: 'd'` → `DOCS: ripser.ripser` → "returns a dict with 'dgms'"), she
*had* the right model in her head but kept emitting PATCH commands like:

    PATCH: paper/experiments/exp_c7_toy_attention_barcode.py \\
        | exact old failing line | fixed line
    PATCH: file.py | [read file first] | [corrected code using ripser(X)]

These are the prompt template`s parameter NAMES copied as if they were values.
The artificer's PATCH literal-byte matcher correctly couldn`t find them and
reported "search text not found" — which she read but didn`t recognize as
"you sent metadata, not data." Net result: ~10 wasted cycles per run on the
same broken file, even with DOCS now unblocked.

The fix: preflight detects two shapes — the prose template placeholder
(`exact old text`, `fixed line`, etc.) and the bracket-wrapped placeholder
(`[corrected code]`, `[read file first]`) — and rejects with a clear error
that names the offending field and tells her to copy verbatim from the file.

Anything that LOOKS like a placeholder but is actually legitimate file
content (e.g. a string literal containing "the old text") still passes,
because we only fire on whole-field matches at field-start and field-end.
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

from command_model import preflight_command  # noqa: E402




def _pf(cmd: str):
    with tempfile.TemporaryDirectory() as td:
        # Phantom-file guard requires the target to exist for legitimate patches.
        open(os.path.join(td, "file.py"), "w", encoding="utf-8").write(
            "x = 1\nprint(x)\ndef foo():\n    pass\n"
        )
        exp = os.path.join(td, "paper", "experiments")
        os.makedirs(exp, exist_ok=True)
        open(os.path.join(exp, "exp_c7.py"), "w", encoding="utf-8").write("print(1)\n")
        return preflight_command(cmd, workspace=td, history=[])


class ProseTemplatePlaceholderRejected(unittest.TestCase):
    """The exact strings she emitted in the live run must be rejected."""

    def test_live_failure_exact_old_failing_line(self):
        """20:46:05 — `PATCH: file.py | exact old failing line | fixed line`"""
        r = _pf("PATCH: paper/experiments/exp_c7.py | exact old failing line | fixed line")
        self.assertFalse(r.ok)
        self.assertIn("template placeholder", r.reason)
        # The error must NAME the offending text so she sees what tripped it.
        self.assertIn("fixed line", r.reason)

    def test_prompt_template_literal(self):
        """Direct copy of the PATCH description from dream_prompts.py."""
        r = _pf("PATCH: file.py | exact old text | new text")
        self.assertFalse(r.ok)
        self.assertIn("exact old text", r.reason)

    def test_short_prose_form_rejected(self):
        """`original line | replacement` — the descriptive shape without 'exact'."""
        r = _pf("PATCH: file.py | original line | replacement")
        self.assertFalse(r.ok)

    def test_case_insensitive(self):
        r = _pf("PATCH: file.py | EXACT OLD LINE | FIXED CODE")
        self.assertFalse(r.ok)
        r = _pf("PATCH: file.py | Exact Old Text | New Line")
        self.assertFalse(r.ok)

    def test_with_extra_whitespace(self):
        r = _pf("PATCH: file.py |    exact old failing line   |   fixed line   ")
        self.assertFalse(r.ok)


class BracketPlaceholderRejected(unittest.TestCase):
    """The bracket-wrapped placeholders she emitted at 21:48:40."""

    def test_live_failure_read_file_first(self):
        r = _pf("PATCH: file.py | [read file first] | [corrected code]")
        self.assertFalse(r.ok)
        self.assertIn("template placeholder", r.reason)

    def test_live_failure_corrected_code_with_args(self):
        r = _pf("PATCH: file.py | [corrected code using ripser(X)] | foo")
        self.assertFalse(r.ok)

    def test_bracket_wrapped_in_either_field(self):
        # old-text bracketed
        self.assertFalse(_pf("PATCH: file.py | [the line] | real new text").ok)
        # new-text bracketed
        self.assertFalse(_pf("PATCH: file.py | real old text | [the fix]").ok)


class LegitimatePatchesStillPass(unittest.TestCase):
    """Real PATCHes — including ones whose strings happen to contain placeholder
    words — must NOT be rejected."""

    def test_real_api_swap(self):
        r = _pf(
            "PATCH: file.py "
            "| sc = rs.SimplicialComplex(mask=mask, dim=2) "
            "| sc = rs.ripser(points)"
        )
        self.assertTrue(r.ok, f"real PATCH must pass, got: {r.reason!r}")

    def test_real_print_swap(self):
        r = _pf('PATCH: file.py | print("hello") | print("hi")')
        self.assertTrue(r.ok, r.reason)

    def test_real_signature_change(self):
        r = _pf("PATCH: file.py | def foo(): | def foo(x):")
        self.assertTrue(r.ok, r.reason)

    def test_string_literal_containing_placeholder_word(self):
        """A real PATCH whose old text is a Python string containing the words
        'old text' must NOT be rejected — only whole-field placeholder shapes
        trip the rule, not field content that happens to contain these words."""
        r = _pf('PATCH: file.py | x = "the old text" | x = "the new text"')
        self.assertTrue(r.ok, r.reason)

    def test_long_real_block_with_placeholder_word(self):
        r = _pf(
            "PATCH: file.py "
            "| result = compute(self.old_text_field)  # carries old text "
            "| result = compute(self.new_text_field)  # now new text"
        )
        self.assertTrue(r.ok, r.reason)

    def test_short_real_old_text(self):
        """Two-char old text. Not a placeholder. Should pass."""
        r = _pf("PATCH: file.py | x= | x = ")
        self.assertTrue(r.ok, r.reason)


class ErrorMessageIsActionable(unittest.TestCase):
    """The rejection message must tell her HOW to fix, not just that it failed."""

    def test_message_names_real_remedy(self):
        r = _pf("PATCH: file.py | exact old failing line | fixed line")
        self.assertIn("READ first", r.reason,
                      "error must recommend READ to copy verbatim")
        self.assertIn("literal bytes", r.reason)

    def test_message_lists_concrete_examples(self):
        r = _pf("PATCH: file.py | [corrected code] | foo")
        self.assertIn("exact old failing line", r.reason,
                      "error must enumerate the placeholder shapes that fail")
        self.assertIn("[corrected code]", r.reason)


class OtherVerbsUnaffected(unittest.TestCase):
    """The rule must fire ONLY for PATCH. Other verbs with similar-looking
    fields (RECORD evidence, EXPERIMENT names, etc.) are not affected."""

    def test_record_with_evidence_text_passes(self):
        r = _pf("RECORD: C1 | mean=0.42 std=0.11 | experiment")
        self.assertTrue(r.ok, r.reason)

    def test_experiment_with_real_code_passes(self):
        r = _pf("EXPERIMENT: foo | import math\nprint(math.pi)")
        self.assertTrue(r.ok, r.reason)

    def test_record_with_evidence_placeholder_caught_by_other_rule(self):
        """The existing `_contains_evidence_placeholder` rule catches RECORD
        with 'actual result' etc. — verify it still fires (we didn't break it)."""
        r = _pf("RECORD: C1 | actual result from latest experiment | experiment")
        self.assertFalse(r.ok)
        # This goes through the existing rule, not the new one:
        self.assertNotIn("template placeholder", r.reason,
                         "evidence-placeholder check should fire, not the new PATCH one")


if __name__ == "__main__":
    unittest.main(verbosity=2)
