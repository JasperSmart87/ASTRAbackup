# -*- coding: utf-8 -*-
"""X3 rate metrics surface in prompt helper + status."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

import rate_metrics as rm  # noqa: E402


class RatePromptSurface(unittest.TestCase):
    def test_format_prompt_block_empty(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "r.jsonl"
            state = Path(td) / "s.json"
            with mock.patch.object(rm, "LOG_PATH", log), \
                 mock.patch.object(rm, "STATE_PATH", state):
                text = rm.format_prompt_block()
        self.assertIn("X3", text)
        self.assertIn("SELF-IMPROVE RATE", text)

    def test_format_prompt_block_with_arcs(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "r.jsonl"
            state = Path(td) / "s.json"
            with mock.patch.object(rm, "LOG_PATH", log), \
                 mock.patch.object(rm, "STATE_PATH", state):
                rm.record_arc_open(target_file="a.py", pre_score=1.0)
                rm.record_arc_close(
                    target_file="a.py", accepted=True, delta=0.02,
                    duration_sec=15.0, status="committed",
                )
                text = rm.format_prompt_block()
        self.assertIn("arcs=1", text)
        self.assertIn("yield=", text)

    def test_dream_has_rate_hook(self):
        src = (ROOT / "dream.py").read_text(encoding="utf-8")
        self.assertIn("def _get_rate_metrics_block", src)
        self.assertIn("_get_rate_metrics_block()", src)


if __name__ == "__main__":
    unittest.main()
