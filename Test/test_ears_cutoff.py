"""Mic cutoff is a pause, not the end of a turn."""
from __future__ import annotations

import os
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class EarsCutoff(unittest.TestCase):
    def test_open_clause_requests_one_bounded_continuation(self):
        from ears import likely_incomplete_utterance
        self.assertTrue(likely_incomplete_utterance("Can you tell me how"))
        self.assertTrue(likely_incomplete_utterance("I was thinking about"))
        self.assertFalse(likely_incomplete_utterance("Can you tell me how?"))
        self.assertFalse(likely_incomplete_utterance("How are you today?"))
        self.assertFalse(likely_incomplete_utterance("Please continue"))

    def test_hangover_and_preroll(self):
        with open(os.path.join(_ROOT, "ears.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("silence_duration = 1.15", src)
        self.assertIn("preroll_s = 0.85", src)
        self.assertIn("del frames[:-preroll_chunks]", src)
        listen = src.split("def listen")[1].split("def _kick_draft")[0]
        self.assertIn("if active_speech and frames", listen)
        self.assertIn("return self._finish(frames)", listen)

    def test_mic_open_is_a_listen_turn(self):
        with open(os.path.join(_ROOT, "app.py"), encoding="utf-8") as fh:
            app = fh.read()
        idle = app.split("def _maybe_idle_speak")[1].split("def _screen")[0]
        self.assertIn("_MIC_OPEN[0]", idle)
        self.assertIn("from my microphone, spoken, not typed", app)
        with open(os.path.join(_ROOT, "brain.py"), encoding="utf-8") as fh:
            brain = fh.read()
        self.assertIn("Do not say they typed", brain)


if __name__ == "__main__":
    unittest.main()
