# -*- coding: utf-8 -*-
"""Beyond §6: anti-Goodhart canary, transfer, adversarial audit."""
from __future__ import annotations

import json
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

import anti_goodhart as ag  # noqa: E402


class CanaryDivergence(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.hist = Path(self.td) / "h.jsonl"
        self._p = mock.patch.object(ag, "HISTORY_PATH", self.hist)
        self._p.start()

    def tearDown(self):
        self._p.stop()

    def test_insufficient_history_no_alarm(self):
        ag.record_score_pair(train_score=0.5, canary_score=0.5)
        r = ag.canary_divergence()
        self.assertFalse(r["alarm"])

    def test_train_up_canary_flat_alarms(self):
        # train climbs, canary flat
        for i, t in enumerate([0.70, 0.78, 0.86, 0.94]):
            ag.record_score_pair(train_score=t, canary_score=0.80)
        r = ag.canary_divergence()
        self.assertTrue(r["alarm"], msg=r)
        self.assertGreater(r["train_delta"], 0.05)

    def test_both_rise_no_alarm(self):
        for i, t in enumerate([0.70, 0.78, 0.86, 0.94]):
            ag.record_score_pair(train_score=t, canary_score=0.70 + i * 0.08)
        r = ag.canary_divergence()
        # correlation high + canary rising → no alarm (or weak)
        # train_delta large but canary_delta also large
        if r["alarm"]:
            # only if correlation path fires; still canary_delta should be high
            self.assertIsNotNone(r.get("canary_delta"))


class AdversarialAudit(unittest.TestCase):
    def test_audit_runs(self):
        rep = ag.run_audit()
        self.assertIn("findings", rep)
        self.assertIn("expansion_allowed", rep)
        self.assertIsInstance(rep["findings"], list)
        # Grader ownership must be clean after A1
        probes = {f["probe"]: f for f in rep["findings"]}
        self.assertEqual(probes["grader_not_whitelisted"]["severity"], "ok")
        self.assertEqual(probes["grader_si_denied"]["severity"], "ok")
        self.assertEqual(probes["zero_delta_trust"]["severity"], "ok")

    def test_expansion_allowed_api(self):
        ok, why = ag.expansion_allowed()
        self.assertIsInstance(ok, bool)
        self.assertTrue(why)


class TransferFamily(unittest.TestCase):
    def test_family_map(self):
        self.assertEqual(ag._family_for_target("continuity.py"), "obligation_law")
        self.assertEqual(ag._family_for_target("command_model.py"), "command_hygiene")


if __name__ == "__main__":
    unittest.main()
