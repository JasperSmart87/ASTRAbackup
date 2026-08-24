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

    def test_promote_refuses_when_she_prefers_current(self):
        au.verdict("the old one is me", "B")  # draft holds A by majority
        self.assertEqual(au.promote("ledger.json"), 3)
        self.assertEqual(self.promoted, [])

    def test_promotes_on_her_yes_for_the_draft(self):
        au.verdict("A sounds more like me", "A")
        self.assertEqual(au.promote("ledger.json"), 0)
        self.assertEqual(self.promoted, [("adapters/fake", "identity")])
        d = json.load(io.open(pc.CONSENT, encoding="utf-8-sig"))
        self.assertEqual(d["audition"]["verdict"], "A sounds more like me")


if __name__ == "__main__":
    unittest.main()
