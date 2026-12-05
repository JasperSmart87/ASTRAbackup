"""Tickets 5+6: claim chain banner/auto-bind/persist + roadmap auto-tick."""
from __future__ import annotations

import json
import os
import tempfile
import types
import unittest
from unittest.mock import MagicMock

from continuity import format_obligation_for_prompt, _unrecorded_experiment
from paper import (
    Paper,
    archive_paper,
    export_scientific_record,
    scientific_record_path,
)


class ClaimBannerAndBind(unittest.TestCase):
    def test_record_banner_lists_real_open_ids_not_fiction(self):
        ob = {
            "mode": "record_experiment",
            "experiment": "sierpinski_dim",
            "result_hint": "box_dimension=1.5899",
            "claim_id": "C42",  # fictional
            "open_claim_ids": ["C1"],
            "required_next_move": "RECORD: C1 | box_dimension=1.5899 | experiment",
        }
        text = format_obligation_for_prompt(ob)
        self.assertIn("Open claim ids", text)
        self.assertIn("C1", text)
        self.assertIn("NOT in the open set", text)
        self.assertNotIn("use exactly one of these): C42", text)

    def test_record_banner_no_open_claims(self):
        ob = {
            "mode": "record_experiment",
            "experiment": "x",
            "open_claim_ids": [],
            "required_next_move": "HYPOTHESIZE: something",
        }
        text = format_obligation_for_prompt(ob)
        self.assertIn("HYPOTHESIZE first", text)
        self.assertIn("C42", text)  # anti-example only

    def test_unrecorded_leaves_run_unbound_when_claim_names_no_object(self):
        # ASTRA_SUBJECT_MATCH: same quantity is not enough; with no stated subject it stays her own unbound result.
        import os
        if os.environ.get("ASTRA_BIND_RELEVANT", "0") != "1" or os.environ.get("ASTRA_SUBJECT_MATCH", "1") == "0":
            return
        claims = [{"id": "C1", "text": "dim approx 1.58", "status": "hypothesis"}]
        hist = [
            "Step 1 [EXPERIMENT]: EXPERIMENT: sierpinski_dim | code -> "
            "SUCCESS: EXPERIMENT 'sierpinski_dim' ran. RESULT_REF: paper/artifacts/x.json. "
            "STDOUT:\nbox_dimension=1.5899\n"
            "[OUTCOME]: EXPERIMENT_RAN",
        ]
        self.assertIsNone(_unrecorded_experiment(hist, claims))

    def test_unrecorded_binds_sole_open_claim(self):
        claims = [
            # ASTRA_SUBJECT_MATCH (1 Dec 2026): the claim names what the run works on.
            {"id": "C1", "text": "Sierpinski dim approx 1.58", "status": "hypothesis"},
        ]
        hist = [
            "Step 1 [EXPERIMENT]: EXPERIMENT: sierpinski_dim | code -> "
            "SUCCESS: EXPERIMENT 'sierpinski_dim' ran. RESULT_REF: paper/artifacts/x.json. "
            "STDOUT:\nbox_dimension=1.5899\n"
            "[OUTCOME]: EXPERIMENT_RAN",
        ]
        ob = _unrecorded_experiment(hist, claims)
        self.assertIsNotNone(ob)
        self.assertEqual(ob["mode"], "record_experiment")
        self.assertEqual(ob["claim_id"], "C1")
        self.assertEqual(ob["open_claim_ids"], ["C1"])
        self.assertIn("RECORD: C1", ob["required_next_move"])


class ScientificRecordPersist(unittest.TestCase):
    def test_claims_survive_paper_archive(self):
        td = tempfile.mkdtemp()
        paper_dir = os.path.join(td, "paper")
        os.makedirs(paper_dir)
        p = Paper(paper_dir)
        cid = p.add_claim("Sierpinski dimension is approximately 1.585")
        p.save()
        self.assertTrue(archive_paper(paper_dir))
        self.assertTrue(os.path.isfile(scientific_record_path(paper_dir)))
        p2 = Paper(paper_dir)
        texts = [c.get("text") for c in p2._data["claims"]]
        self.assertTrue(any("1.585" in str(t) for t in texts))
        ids = [c.get("id") for c in p2._data["claims"]]
        self.assertIn(cid, ids)


class RoadmapAutoTick(unittest.TestCase):
    def test_experiment_success_ticks_matching_step(self):
        import dream

        td = tempfile.mkdtemp()
        paper = os.path.join(td, "paper")
        os.makedirs(paper)
        rm = os.path.join(paper, "roadmap.txt")
        with open(rm, "w", encoding="utf-8") as fh:
            fh.write(
                "[ ] Step 1: measure sierpinski fractal dimension\n"
                "[ ] Step 2: compute betti numbers of a circle\n"
            )
        inst = dream.Subconscious.__new__(dream.Subconscious)
        inst.brain = types.SimpleNamespace(
            artificer=types.SimpleNamespace(workspace=td)
        )
        inst._update_roadmap_on_milestone(
            "EXPERIMENT: sierpinski_dim | from astra_tools.fractals import sierpinski",
            "SUCCESS: EXPERIMENT 'sierpinski_dim' ran. STDOUT: box_dimension=1.5899",
        )
        text = open(rm, encoding="utf-8").read()
        self.assertIn("[x] Step 1:", text)
        self.assertIn("[ ] Step 2:", text)




class RoadmapScoreGate(unittest.TestCase):
    def test_score_zero_does_not_tick(self):
        """Ticket 8a: fractal success must not rubber-stamp quantum step."""
        import dream

        td = tempfile.mkdtemp()
        paper = os.path.join(td, "paper")
        os.makedirs(paper)
        rm = os.path.join(paper, "roadmap.txt")
        with open(rm, "w", encoding="utf-8") as fh:
            fh.write(
                "[ ] Step 1: Develop a mathematical framework for entanglement simulation\n"
                "[ ] Step 2: Build biophilic VR rendering pipeline\n"
            )
        inst = dream.Subconscious.__new__(dream.Subconscious)
        inst.brain = types.SimpleNamespace(
            artificer=types.SimpleNamespace(workspace=td)
        )
        inst._update_roadmap_on_milestone(
            "EXPERIMENT: sierpinski_dim | from astra_tools.fractals import sierpinski",
            "SUCCESS: EXPERIMENT 'sierpinski_dim' ran. STDOUT: box_dimension=1.5899",
        )
        text = open(rm, encoding="utf-8").read()
        self.assertNotIn("[x]", text)
        self.assertIn("[ ] Step 1:", text)
        self.assertIn("[ ] Step 2:", text)


class ToolkitCapability(unittest.TestCase):
    def test_capability_block_lists_real_tools(self):
        """Ticket 8b: synthesis ground lists astra_tools exports."""
        import dream

        inst = dream.Subconscious.__new__(dream.Subconscious)
        inst._root = os.path.dirname(os.path.abspath(dream.__file__))
        block = inst._toolkit_capability_block()
        self.assertIn("TOOLKIT CAPABILITY", block)
        self.assertIn("astra_tools.fractals", block)
        self.assertIn("AVOID", block)
        self.assertIn("quantum", block.lower())


if __name__ == "__main__":
    unittest.main()
