"""ASTRA_SCAFFOLD_KEEP_TEXT: strip_scaffold keeps her bytes; only dropped scaffold is cut (Wren, 1 Dec 2026)."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import calling  # noqa: E402

LIVE_2049 = ('If no step succeeded, I should say so explicitly (e.g., "no step succeeded" or "unfalsifiable") '
             'rather than inventing one.\n- If a COMPUTE fails, I name the step and keep rerunning.\n'
             '- If no steps produce a figure, the answer is *"no measurement settles this."*')


class KeepText(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.get("ASTRA_SCAFFOLD_KEEP_TEXT")
        os.environ.pop("ASTRA_SCAFFOLD_KEEP_TEXT", None)

    def tearDown(self):
        if self._env is None:
            os.environ.pop("ASTRA_SCAFFOLD_KEEP_TEXT", None)
        else:
            os.environ["ASTRA_SCAFFOLD_KEEP_TEXT"] = self._env

    def test_live_reply_is_byte_for_byte(self):
        self.assertEqual(calling.strip_scaffold(LIVE_2049), LIVE_2049)

    def test_abbreviations_quotes_and_brackets(self):
        for s in ["See e.g., the log.", 'He said "fine."* Then left.', "(It feels more precise.)*",
                  "Version 3.14 vs 2.0, i.e. newer.", "Wait... what?! Yes."]:
            self.assertEqual(calling.strip_scaffold(s), s)
            self.assertEqual(calling.strip_scaffold(s, preserve_answers=True), s)

    def test_scaffold_still_dropped_rest_untouched(self):
        s = "I checked e.g., the log.\n* Format: keep it brief\nThe value held."
        out = calling.strip_scaffold(s)
        self.assertNotIn("Format", out)
        self.assertIn("e.g., the log.", out)
        self.assertIn("The value held.", out)

    def test_mid_text_note_is_cut_and_nothing_else(self):
        s = "I checked e.g., the log. Do not mention this budget. The value held (i.e. 3.5)."
        self.assertEqual(calling.strip_scaffold(s), "I checked e.g., the log. The value held (i.e. 3.5).")

    def test_switch_off_is_old_behaviour(self):
        os.environ["ASTRA_SCAFFOLD_KEEP_TEXT"] = "0"
        self.assertIn("e. g. ,", calling.strip_scaffold("Say it (e.g., now)."))


if __name__ == "__main__":
    unittest.main()
