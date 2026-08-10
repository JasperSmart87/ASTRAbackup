# -*- coding: utf-8 -*-
"""Ticket 10: RECORD auto-bind for hallucinated claim ids."""
from __future__ import annotations

import os
import tempfile
import types
import unittest
from unittest.mock import MagicMock

from paper import Paper


class ResolveRecordTarget(unittest.TestCase):
    def _paper(self, claims):
        td = tempfile.mkdtemp()
        paper_dir = os.path.join(td, "paper")
        os.makedirs(paper_dir)
        p = Paper(paper_dir)
        for text in claims:
            p.add_claim(text)
        p.save()
        return p

    def test_exact_id(self):
        p = self._paper(["Sierpinski dimension is approximately 1.585"])
        cid = p._data["claims"][0]["id"]
        c = p.resolve_record_target(cid, "box_dimension=1.5899")
        self.assertIsNotNone(c)
        self.assertEqual(c["id"], cid)

    def test_sole_open_binds_ghost_id(self):
        p = self._paper(["Sierpinski dimension is approximately 1.585"])
        real = p._data["claims"][0]["id"]
        c = p.resolve_record_target("C44", "box_dimension=1.5899")
        self.assertIsNotNone(c)
        self.assertEqual(c["id"], real)

    def test_sole_open_binds_prose_label(self):
        p = self._paper(["Sierpinski fractal dimension near log2(3)"])
        real = p._data["claims"][0]["id"]
        c = p.resolve_record_target("fractal_properties", "sierpinski box count")
        self.assertIsNotNone(c)
        self.assertEqual(c["id"], real)

    def test_best_text_match_among_multiple(self):
        p = self._paper([
            "Circle Betti numbers are {0:1, 1:1}",
            "Sierpinski box-count dimension is near 1.585",
        ])
        c = p.resolve_record_target(
            "C99",
            "sierpinski box count dimension measured 1.5899",
        )
        self.assertIsNotNone(c)
        self.assertIn("Sierpinski", c["text"])

    def test_ghost_id_binds_newest_open_when_no_text_signal(self):
        p = self._paper([
            "Circle Betti numbers are {0:1, 1:1}",
            "Sierpinski box-count dimension is near 1.585",
        ])
        # Ticket 10 strengthen: C44 + empty evidence still banks on newest open
        c = p.resolve_record_target("C44", "")
        self.assertIsNotNone(c)
        self.assertEqual(c["id"], p.open_questions()[-1]["id"])

    def test_ghost_id_with_evidence_prefers_text_match(self):
        p = self._paper([
            "Circle Betti numbers are {0:1, 1:1}",
            "Sierpinski box-count dimension is near 1.585",
        ])
        c = p.resolve_record_target(
            "C44",
            "sierpinski box count dimension measured 1.5899",
        )
        self.assertIsNotNone(c)
        self.assertIn("Sierpinski", c["text"])


class PredictRefusalAllowsBind(unittest.TestCase):
    def test_predict_refusal_allows_ghost_when_sole_open(self):
        import activate

        td = tempfile.mkdtemp()
        paper_dir = os.path.join(td, "paper")
        os.makedirs(paper_dir)
        p = Paper(paper_dir)
        cid = p.add_claim("Sierpinski dimension is approximately 1.585")
        p.save()

        dreamer = MagicMock()
        dreamer._open_paper.return_value = p
        dreamer.brain = MagicMock()
        dreamer.brain.state.load_project.return_value = {"history": []}
        arbiter = MagicMock()
        arbiter.current.return_value = None
        core = types.SimpleNamespace(
            dreamer=dreamer,
            arbiter=arbiter,
            bridge=None,
            repair_latch_refusals=0,
            force_next_move="",
        )

        refusal = activate._predict_refusal(
            core,
            f"RECORD: C44 | box_dimension=1.5899 | experiment",
        )
        self.assertIsNone(
            refusal,
            f"should allow auto-bindable RECORD, got: {refusal}",
        )
        # Sanity: real unknown with NO open claims still refuses after we
        # resolve all claims... close the open claim first.
        p.resolve_claim(cid, "supported", confidence=0.9)
        p.save()
        refusal2 = activate._predict_refusal(
            core,
            "RECORD: C44 | box_dimension=1.5899 | experiment",
        )
        self.assertIsNotNone(refusal2)
        self.assertIn("no claim", str(refusal2).lower())


if __name__ == "__main__":
    unittest.main()
