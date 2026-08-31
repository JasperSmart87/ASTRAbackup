"""
test_relevance_gate.py -- experiment-relevance gate (E-P3-21, live 2026-07-09
Run 25).

She recorded the Betti numbers of RANDOM points ({0:1,1:1}) as experimental
evidence for an empathy claim -- real provenance, zero relevance -- and the
unfalsifiable question was promoted to a core value. Every existing provenance
guard passed honestly; none asked whether the experiment was ABOUT the claim.
command_model.experiment_supports_claim is the deterministic seam that answers
that question, and activate._experiment_relevance_downgrade is the harness
weld that routes a zero-overlap experiment into demonstration weight (does not
settle) + a teaching note, in BOTH activate copies (E13).
"""
from __future__ import annotations
def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


import os
import sys
import unittest

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import command_model as cm  # light import, no heavy deps




class TestRelevancePureFunction(unittest.TestCase):
    def test_random_betti_does_not_support_empathy_claim(self):
        # The exact Run 25 failure: {0:1,1:1} of random points cited for empathy.
        claim = ("prolonged exposure to topologically manipulated narrative "
                 "environments increases cognitive flexibility and empathy")
        experiment = ("exp_betti_calculator  result={0: 1, 1: 1}  "
                      "from astra_tools.betti_calculator import compute_betti; "
                      "compute_betti(np.random.rand(100, 2))")
        self.assertFalse(cm.experiment_supports_claim(claim, experiment))

    def test_betti_of_embeddings_supports_embedding_claim(self):
        # The answerable claim Jasper handed her: betti_1 of sentence embeddings.
        claim = ("the betti_1 count of sentence-embedding clouds is higher for "
                 "ordered text than for shuffled text")
        experiment = ("exp_betti_shuffle result={0: 1, 1: 3}  "
                      "embeddings = model.encode(sentences); "
                      "compute_betti(embeddings)")
        self.assertTrue(cm.experiment_supports_claim(claim, experiment))

    def test_topology_experiment_that_names_its_subject_passes(self):
        # A real topology experiment that operates on the claim's SUBJECT
        # (narrative graph embeddings) shares subject vocabulary -> on-topic.
        claim = "the topological complexity of narrative graphs grows over time"
        experiment = ("exp_persistence result=0.42  import ripser; "
                      "ripser(narrative_graph_embeddings)['dgms']")
        self.assertTrue(cm.experiment_supports_claim(claim, experiment))

    def test_shared_method_word_alone_is_not_relevance(self):
        # Both mention the topology METHOD but the experiment measures nothing
        # about the claim's subject -> the Run 25 confound, must be a gap.
        claim = ("topologically manipulated narratives increase empathy and "
                 "cognitive flexibility")
        experiment = ("exp_persistence result=0.42 import ripser; "
                      "ripser(np.random.rand(80, 3))['dgms']")
        self.assertFalse(cm.experiment_supports_claim(claim, experiment))

    def test_shared_literal_method_token_does_pass(self):
        # If the CLAIM itself literally names betti, a betti experiment is on
        # topic (literal token overlap always counts).
        claim = "the betti_0 count of a two-blob cloud is two"
        experiment = "exp_betti result={0: 2} compute_betti(blobs)"
        self.assertTrue(cm.experiment_supports_claim(claim, experiment))

    def test_unrelated_domains_do_not_support(self):
        claim = "market volatility clusters in time"
        experiment = ("exp_betti result={0: 2}  compute_betti(embeddings) "
                      "over a sentence corpus")
        self.assertFalse(cm.experiment_supports_claim(claim, experiment))

    def test_empty_or_unreadable_never_strands(self):
        # Cannot judge -> allow (True), so a claim is never stranded.
        self.assertTrue(cm.experiment_supports_claim("", "exp_betti result=1"))
        self.assertTrue(cm.experiment_supports_claim("a real claim", ""))
        # Only glue/mechanics words on the experiment side -> unreadable -> allow.
        self.assertTrue(cm.experiment_supports_claim(
            "a claim about empathy",
            "result value output number random test data print success"))

    def test_shared_literal_token_supports(self):
        claim = "entropy of the topic graph rises as documents are shuffled"
        experiment = "exp_entropy result=2.71 compute shannon entropy of graph"
        self.assertTrue(cm.experiment_supports_claim(claim, experiment))

    def test_concepts_strip_glue(self):
        c = cm._relevance_concepts("the RESULT value of random test data print")
        # every token here is glue/mechanics -> empty concept set
        self.assertEqual(c, set())
        c2 = cm._relevance_concepts("empathy betti embeddings")
        self.assertEqual(c2, {"empathy", "betti", "embeddings"})


class TestBothActivateCopiesWelded(unittest.TestCase):
    """The weld must exist identically in both activate copies (E13)."""

    def _read(self, rel):
        with open(os.path.join(HERE, rel), encoding="utf-8") as f:
            return f.read()

    def test_relevance_weld_present_in_both_copies(self):
        for rel in ("activate.py", os.path.join("astra_v4", "activate.py")):
            src = self._read(rel)
            self.assertIn("_experiment_relevance_downgrade", src, rel)
            self.assertIn("_latest_experiment_code", src, rel)
            self.assertIn("experiment_supports_claim", src, rel)
            # Wired into the RECORD branch, not just defined.
            self.assertIn("gap = _experiment_relevance_downgrade(core, parts)",
                          src, rel)

    def test_downgrade_never_hard_blocks_first_attempt(self):
        # The teaching path records demonstration evidence (does not settle) and
        # returns a SUCCESS-framed note; only the REPEAT path emits [BLOCKED].
        src = self._read("activate.py")
        # first-attempt message is SUCCESS-framed (gentle), repeat is [BLOCKED]
        self.assertIn("recorded as demonstration only", src)
        self.assertIn("[BLOCKED]", src)


if __name__ == "__main__":
    unittest.main()
