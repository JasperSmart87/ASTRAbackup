"""
test_corpus_harvest_hook.py -- P5.0 live-wiring hook (omega_bridge).

Exercises OmegaBridge._harvest_corpus_arc against a stub omega/handle/state so
we prove the bridge harvests a certified arc, skips uncertified ones, respects
the one-shot reset, and never raises -- all without a live model.
"""
import json
import os
import tempfile
import types
import unittest

import corpus
from omega_bridge import OmegaBridge


class _Omega:
    def __init__(self, advantage, reward=0.8):
        self._last_advantage = advantage
        self._last_reward = reward


class _Handle:
    situation = "steady|low|nominal"


class _State:
    def load_project(self):
        return {"mode": "repair", "step": 3}


def _bridge(advantage, cmd, ctx="ARCHITECT: fix the import"):
    b = OmegaBridge.__new__(OmegaBridge)
    b.omega = _Omega(advantage)
    b._last_arc_command = cmd
    b._last_arc_context = ctx
    b._last_arc_result = "SUCCESS: fixture execution returned"
    b._last_arc_emitted = cmd
    return b


class HarvestHook(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd); os.remove(self.path)
        os.environ["ASTRA_CORPUS_HARVEST"] = "1"
        os.environ["ASTRA_CORPUS_ADV_MIN"] = "0.15"
        os.environ["ASTRA_CORPUS_PATH"] = self.path

    def tearDown(self):
        if os.path.isfile(self.path):
            os.remove(self.path)
        for k in ("ASTRA_CORPUS_HARVEST", "ASTRA_CORPUS_ADV_MIN", "ASTRA_CORPUS_PATH"):
            os.environ.pop(k, None)

    def test_certified_arc_is_harvested(self):
        b = _bridge(0.25, "FORGE: x.py | from astra_tools.fractals import sierpinski\nprint(1)")
        b._harvest_corpus_arc(_Handle(), "SUCCESS: clusters=1", _State())
        self.assertEqual(corpus.count_records(self.path), 1)
        with open(self.path, encoding="utf-8") as fh:
            rec = json.loads(fh.readline())
        self.assertEqual(rec["mode"], "repair")
        self.assertEqual(rec["verdict"], "execution_succeeded")
        self.assertEqual(rec["claim_status"], "unverified")
        self.assertIn("situation", rec["state"])

    def test_one_shot_reset_prevents_restale(self):
        b = _bridge(0.25, "FORGE: x.py | print(1)")
        b._harvest_corpus_arc(_Handle(), "SUCCESS: ok", _State())
        self.assertEqual(b._last_arc_command, "")   # cleared
        # a following cycle that ran NO command must not re-harvest
        b._harvest_corpus_arc(_Handle(), "SUCCESS: ok", _State())
        self.assertEqual(corpus.count_records(self.path), 1)

    def test_failure_outcome_not_harvested(self):
        b = _bridge(0.9, "PATCH: x | ALL | print(1)")
        b._last_arc_result = "ABORTED BY PREFLIGHT: bad"
        b._harvest_corpus_arc(_Handle(), "ABORTED BY PREFLIGHT: bad", _State())
        self.assertEqual(corpus.count_records(self.path), 0)

    def test_low_advantage_not_harvested(self):
        b = _bridge(0.02, "EXPERIMENT: x | print(1)")
        b._harvest_corpus_arc(_Handle(), "SUCCESS: ok", _State())
        self.assertEqual(corpus.count_records(self.path), 0)

    def test_empty_command_no_crash(self):
        b = _bridge(0.9, "")
        b._harvest_corpus_arc(_Handle(), "SUCCESS: ok", _State())
        self.assertEqual(corpus.count_records(self.path), 0)


if __name__ == "__main__":
    unittest.main()
