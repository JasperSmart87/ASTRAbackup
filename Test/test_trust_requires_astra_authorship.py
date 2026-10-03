# -*- coding: utf-8 -*-
"""Gradient B3: trust only counts author==astra positive deltas."""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent


def _load_sc():
    p = ROOT / "tools" / "self_checkpoint.py"
    spec = importlib.util.spec_from_file_location("sc_b3", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class TrustRequiresAstra(unittest.TestCase):
    def test_human_positive_delta_does_not_advance_trust(self):
        sc = _load_sc()
        thr = sc.TRUST_EXPANSION_THRESHOLD
        with tempfile.TemporaryDirectory() as td:
            hist = Path(td) / "h.json"
            recs = [
                {"delta": 0.05, "author": "human", "description": f"h{i}"}
                for i in range(thr * 2)
            ]
            hist.write_text(json.dumps(recs), encoding="utf-8")
            sc.HISTORY_FILE = hist
            level, successful = sc._compute_trust_level()
            self.assertEqual(successful, [])
            self.assertEqual(level, 0)

    def test_astra_positive_delta_advances_trust(self):
        sc = _load_sc()
        thr = sc.TRUST_EXPANSION_THRESHOLD
        with tempfile.TemporaryDirectory() as td:
            hist = Path(td) / "h.json"
            recs = [
                {"delta": 0.05, "author": "astra", "description": f"a{i}"}
                for i in range(thr)
            ]
            # human noise
            recs += [{"delta": 0.9, "author": "human", "description": "nope"}]
            hist.write_text(json.dumps(recs), encoding="utf-8")
            sc.HISTORY_FILE = hist
            level, successful = sc._compute_trust_level()
            self.assertEqual(len(successful), thr)
            self.assertEqual(level, 1)

    def test_missing_author_does_not_count(self):
        sc = _load_sc()
        with tempfile.TemporaryDirectory() as td:
            hist = Path(td) / "h.json"
            recs = [{"delta": 0.1, "description": "legacy"} for _ in range(9)]
            hist.write_text(json.dumps(recs), encoding="utf-8")
            sc.HISTORY_FILE = hist
            level, successful = sc._compute_trust_level()
            self.assertEqual(level, 0)
            self.assertEqual(successful, [])


if __name__ == "__main__":
    unittest.main()
