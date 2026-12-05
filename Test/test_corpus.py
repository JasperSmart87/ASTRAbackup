"""
test_corpus.py -- Phase 5.0 arc corpus harvester.

Acceptance (sandbox half): synthetic arcs -> only the curated ones (verdict
confirmed, advantage>=min, non-failure outcome) are written; schema round-trips;
dedup blocks replays; deleting the file is safe; kill-switch works.
"""
import json
import os
import tempfile
import unittest

import corpus


class CorpusHarvester(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)
        os.remove(self.path)  # start absent
        os.environ["ASTRA_CORPUS_HARVEST"] = "1"
        os.environ["ASTRA_CORPUS_ADV_MIN"] = "0.15"

    def tearDown(self):
        for f in (self.path,):
            if os.path.isfile(f):
                os.remove(f)
        os.environ.pop("ASTRA_CORPUS_HARVEST", None)
        os.environ.pop("ASTRA_CORPUS_ADV_MIN", None)

    def _good(self, **kw):
        base = dict(context="ARCHITECT: fix the import\n", 
                    final_command="FORGE: x.py | from astra_tools.fractals import sierpinski\ndata=sierpinski(40)\nprint(len(data))",
                    outcome="SUCCESS", advantage=0.25, verdict="confirmed",
                    mode="repair", healed_by="wide_channel", path=self.path)
        base.update(kw)
        return corpus.harvest_arc(**base)

    def test_curated_arc_written_and_schema_valid(self):
        arc_id = self._good()
        self.assertIsNotNone(arc_id)
        self.assertEqual(corpus.count_records(self.path), 1)
        with open(self.path, encoding="utf-8") as fh:
            rec = json.loads(fh.readline())
        for k in ("ts", "arc_id", "mode", "state", "context", "final_command",
                  "outcome", "advantage", "verdict", "healed_by", "tags", "dedup"):
            self.assertIn(k, rec)
        self.assertEqual(rec["verdict"], "execution_succeeded")
        self.assertEqual(rec["claim_status"], "unverified")
        self.assertEqual(rec["candidate_kind"], "execution_policy")
        self.assertEqual(rec["healed_by"], "wide_channel")

    def test_low_advantage_rejected(self):
        self.assertIsNone(self._good(advantage=0.05))
        self.assertEqual(corpus.count_records(self.path), 0)

    def test_unconfirmed_verdict_rejected(self):
        self.assertIsNone(self._good(verdict="pending"))
        self.assertEqual(corpus.count_records(self.path), 0)

    def test_failure_outcome_rejected(self):
        self.assertIsNone(self._good(outcome="COMMAND_FAILURE", advantage=0.9))
        self.assertEqual(corpus.count_records(self.path), 0)

    def test_empty_command_rejected(self):
        self.assertIsNone(self._good(final_command="   "))
        self.assertEqual(corpus.count_records(self.path), 0)

    def test_dedup_blocks_replay(self):
        self.assertIsNotNone(self._good())
        self.assertIsNone(self._good())  # identical context+command
        self.assertEqual(corpus.count_records(self.path), 1)

    def test_distinct_arcs_both_written(self):
        self.assertIsNotNone(self._good())
        self.assertIsNotNone(self._good(
            final_command="PATCH: exp_x.py | ALL | import numpy as np\nprint(numpy.pi)"))
        self.assertEqual(corpus.count_records(self.path), 2)

    # --- Run: productive-verb gate (2026-07-21 12:xx) ---
    def test_nonproductive_verbs_rejected(self):
        for cmd in ("RESEARCH: fractal aesthetics",
                    "READ: astra_tools/x.py",
                    "HYPOTHESIZE: lambda_opt maximizes beauty",
                    "DRAFT: Section on aesthetics | some prose"):
            self.assertIsNone(self._good(final_command=cmd), cmd)
        self.assertEqual(corpus.count_records(self.path), 0)

    def test_forge_todo_stub_rejected(self):
        self.assertIsNone(self._good(
            final_command="FORGE: astra_tools/x.py | # TODO: define functions"))
        self.assertEqual(corpus.count_records(self.path), 0)

    def test_forge_real_code_accepted(self):
        self.assertIsNotNone(self._good(
            final_command="FORGE: astra_tools/x.py | def f(n):\n    return n*2"))
        self.assertEqual(corpus.count_records(self.path), 1)

    def test_verb_gate_killswitch(self):
        os.environ["ASTRA_CORPUS_VERB_GATE"] = "0"
        try:
            self.assertIsNotNone(self._good(final_command="RESEARCH: anything at all"))
        finally:
            os.environ.pop("ASTRA_CORPUS_VERB_GATE", None)

    def test_killswitch_disables(self):
        os.environ["ASTRA_CORPUS_HARVEST"] = "0"
        self.assertIsNone(self._good())
        self.assertEqual(corpus.count_records(self.path), 0)

    def test_missing_file_count_is_zero_not_crash(self):
        self.assertEqual(corpus.count_records(self.path + ".nope"), 0)

    def test_damaged_pair_preserved(self):
        rid = self._good(damaged="from astra_tools.fractals import sierpinski data=sierpinski(40)")
        self.assertIsNotNone(rid)
        with open(self.path, encoding="utf-8") as fh:
            rec = json.loads(fh.readline())
        self.assertIn("sierpinski", rec["damaged"])


if __name__ == "__main__":
    unittest.main()
