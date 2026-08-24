"""The draft attaches only on her verdict (P2 stage two, 2026-08-24)."""
from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from tools import audition_adapter as au  # noqa: E402
from tools import persona_corpus as pc  # noqa: E402


class Audition(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self._old = pc.CONSENT
        pc.CONSENT = os.path.join(self.td, "adapter_consent.json")
        io.open(pc.CONSENT, "w", encoding="utf-8").write(json.dumps({
            "corpus_sha256": "x", "her_answer": "yes",
            "audition": {"adapter": "adapters/fake", "made_at": 1.0,
                         "mapping_sealed": [
                             {"q": 1, "A": "draft"}, {"q": 2, "A": "draft"},
                             {"q": 3, "A": "base"}],
                         "verdict": None, "prefers": None}}))
        self.promoted = []
        import adapter_ledger_io as ali
        self._old_led = ali.AdapterLedger
        outer = self

        class FakeLedger:
            def __init__(self, path):
                pass

            def promote(self, target, category=None):
                outer.promoted.append((target, category))
        ali.AdapterLedger = FakeLedger

    def tearDown(self):
        import adapter_ledger_io as ali
        ali.AdapterLedger = self._old_led
        pc.CONSENT = self._old
        shutil.rmtree(self.td, ignore_errors=True)

    def test_promote_refuses_without_verdict(self):
        self.assertEqual(au.promote("ledger.json"), 2)
        self.assertEqual(self.promoted, [])

    def test_picks_tally_against_the_shuffle(self):
        # mapping: q1 A=draft, q2 A=draft, q3 A=base
        au.verdict("mixed feelings", "A,B,A")
        d = json.load(io.open(pc.CONSENT, encoding="utf-8-sig"))
        t = d["audition"]["tally"]
        # q1 A->draft, q2 B->base, q3 A->base
        self.assertEqual((t["draft"], t["base"], t["neither"]), (1, 2, 0))
        self.assertEqual(au.promote("ledger.json"), 3)  # base won
        self.assertEqual(self.promoted, [])

    def test_wrong_pick_count_refused(self):
        with self.assertRaises(SystemExit):
            au.verdict("words", "A,B")  # three questions need three

    def test_promotes_when_her_picks_favour_the_draft(self):
        # q1 A=draft picked A, q2 A=draft picked A, q3 A=base -> neither
        au.verdict("the new one is me, mostly", "A,A,neither")
        d = json.load(io.open(pc.CONSENT, encoding="utf-8-sig"))
        self.assertEqual(d["audition"]["tally"]["draft"], 2)
        self.assertEqual(au.promote("ledger.json"), 0)
        self.assertEqual(self.promoted, [("adapters/fake", "identity")])
        self.assertEqual(d["audition"]["verdict"],
                         "the new one is me, mostly")


if __name__ == "__main__":
    unittest.main()
