"""
test_outcome_verdict.py -- Run 85: the EXPERIMENT_RAN verdict must show the
COMPUTED OUTPUT, not save boilerplate.

Live 2026-07-21 22:59-23:29: the architect narrated 0.78-scoring experiments as
"produced no measurable output" and looped RESEARCH against that false premise.
Root cause: the ground-truth verdict she is told to trust (dream.py Run 39) is
built from outcome.summary = _short(text, 200), and the success message leads
with "ran (saved as ...). RESULT_REF: ... Use RECORD ..." (~200 chars of
boilerplate) with the actual printed output appended AFTER the first newline --
so the verdict showed no output at all. The summary now leads with the real
output.
"""
import unittest

from outcome import classify_outcome, format_outcome_for_prompt

# The exact production shape (dream_exec.py:3799): boilerplate line, then \n, then run output.
_SUCCESS_MSG = (
    "SUCCESS: EXPERIMENT 'alt_method_efficiency' ran (saved as "
    "paper/experiments/exp_alt_method_efficiency.py). RESULT_REF: "
    "paper/artifacts/alt_method_efficiency.json. Use RECORD: C# | "
    "<experiment summary> | experiment to attach it to a claim, or READ "
    "paper/experiments/exp_alt_method_efficiency.py for the full script.\n"
    "{0: 1, 1: 1}"
)


class Verdict(unittest.TestCase):
    def test_label_and_success_unchanged(self):
        o = classify_outcome("EXPERIMENT: alt_method_efficiency | ...", _SUCCESS_MSG)
        self.assertEqual(o.label, "EXPERIMENT_RAN")
        self.assertTrue(o.success)

    def test_summary_shows_computed_output_not_boilerplate(self):
        o = classify_outcome("EXPERIMENT: alt_method_efficiency | ...", _SUCCESS_MSG)
        self.assertIn("{0: 1, 1: 1}", o.summary)          # the real printed value
        self.assertNotIn("saved as", o.summary)            # not the save boilerplate
        self.assertNotIn("RESULT_REF", o.summary)

    def test_verdict_prompt_line_carries_the_output(self):
        o = classify_outcome("EXPERIMENT: alt_method_efficiency | ...", _SUCCESS_MSG)
        line = format_outcome_for_prompt(o)
        self.assertIn("EXPERIMENT_RAN", line)
        self.assertIn("success", line)
        self.assertIn("{0: 1, 1: 1}", line)               # what she COMPUTED is visible

    def test_no_output_run_is_named_plainly(self):
        msg = (
            "SUCCESS: EXPERIMENT 'trivial' ran (saved as paper/experiments/exp_trivial.py). "
            "RESULT_REF: paper/artifacts/trivial.json. Use RECORD ... for the full script.\n"
            "(no output - the script ran cleanly but printed nothing)"
        )
        o = classify_outcome("EXPERIMENT: trivial | ...", msg)
        self.assertEqual(o.label, "EXPERIMENT_RAN")
        self.assertIn("no output", o.summary.lower())      # honest about no evidence

    def test_message_with_no_output_tail_says_printed_nothing(self):
        msg = "SUCCESS: EXPERIMENT 'x' ran (saved as x.py). RESULT_REF: r. READ x.py."
        o = classify_outcome("EXPERIMENT: x | ...", msg)
        self.assertEqual(o.label, "EXPERIMENT_RAN")
        self.assertIn("nothing", o.summary.lower())


if __name__ == "__main__":
    unittest.main()
