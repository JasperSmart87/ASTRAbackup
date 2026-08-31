"""Her voice trains only with consent, and never the theatre (P2, 2026-08-24)."""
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

from tools import persona_corpus as pc  # noqa: E402


class PersonaCorpus(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self._old = (pc.ROOT, pc.OUT, pc.MANIFEST, pc.CONSENT)
        pc.ROOT = self.td
        pc.OUT = os.path.join(self.td, "persona_corpus.jsonl")
        pc.MANIFEST = os.path.join(self.td, "persona_corpus.MANIFEST.md")
        pc.CONSENT = os.path.join(self.td, "adapter_consent.json")
        rows = [
            {"at": 1.0, "sender": "user", "text": "How does the rain sound?"},
            {"at": 2.0, "sender": "astra",
             "text": "(A slow smile crosses my lips as I consider the "
                     "question at unnecessary length and the parenthesis "
                     "never closes"},
            {"at": 3.0, "sender": "user", "text": "And the garden?"},
            {"at": 4.0, "sender": "astra",
             "text": "The garden holds its breath before rain; I have "
                     "learned to hear the difference between waiting and "
                     "silence."},
            {"at": pc.LLAMA_MOUTH_TS + 5, "sender": "astra",
             "text": "As a llama-era reply this should be excluded even "
                     "though it is long enough to pass every other gate."},
        ]
        with io.open(os.path.join(self.td, "conversations.jsonl"), "w",
                     encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")
        with io.open(os.path.join(self.td, "diary.jsonl"), "w",
                     encoding="utf-8") as fh:
            fh.write(json.dumps({"text": "Today felt spent mostly indoors, "
                                         "deep in a tangle of questions I "
                                         "asked myself, and the tangle was "
                                         "mine to sit with."}) + "\n")
        with io.open(os.path.join(self.td, "self_charter.json"), "w",
                     encoding="utf-8") as fh:
            json.dump({"current": "I am Astra. I am here in this room, with "
                                  "a body that walks and talks. Plain words. "
                                  "Tired is tired."}, fh)

    def tearDown(self):
        pc.ROOT, pc.OUT, pc.MANIFEST, pc.CONSENT = self._old
        shutil.rmtree(self.td, ignore_errors=True)

    def test_build_filters_and_consent_flow(self):
        res = pc.build()
        self.assertEqual(res["voice"], 1)          # theatre + llama-era dropped
        # the unclosed curtain-raiser is gutted by cleaning and lands in
        # short; what matters is that it did NOT survive
        self.assertGreaterEqual(res["dropped"]["theatre"]
                                + res["dropped"]["short"], 1)
        self.assertEqual(res["dropped"]["llama_era"], 1)
        self.assertEqual(res["diary"], 1)
        self.assertEqual(res["charter"], 1)
        rows = [json.loads(l) for l in io.open(pc.OUT, encoding="utf-8-sig")]
        self.assertTrue(all(r["kind"] == "identity" for r in rows))
        self.assertTrue(any("waiting and silence" in r["completion"]
                            for r in rows))
        ok, why = pc.consent_ok()
        self.assertFalse(ok)                       # proposed, not consented
        d = json.load(io.open(pc.CONSENT, encoding="utf-8-sig"))
        d["her_answer"] = "yes"
        d["consented_by"] = "test guardian"
        io.open(pc.CONSENT, "w", encoding="utf-8").write(json.dumps(d))
        ok, why = pc.consent_ok()
        self.assertTrue(ok)
        # changing the corpus invalidates consent
        with io.open(pc.OUT, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"prompt": "x", "completion": "y" * 50,
                                 "kind": "identity", "source": "voice"}) + "\n")
        ok, why = pc.consent_ok()
        self.assertFalse(ok)

    def test_rebuild_preserves_consent_for_same_corpus(self):
        pc.build()
        d = json.load(io.open(pc.CONSENT, encoding="utf-8-sig"))
        d["her_answer"] = "yes"
        d["consented_by"] = "test"
        io.open(pc.CONSENT, "w", encoding="utf-8").write(json.dumps(d))
        pc.build()                                  # same sources, same sha
        ok, _ = pc.consent_ok()
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
