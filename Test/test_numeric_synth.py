"""
test_numeric_synth.py -- the numeric-target synthesis veto (Jasper, 2026-07-15).

uncomputable_topic_veto is the sibling of humans_needed_veto: it catches synthesized
project questions that have NO dataset she can put a number on (narrative / meaning /
subjective-experience). It must FIRE on the class that imprisoned her for a whole run
("causal relationships within narrative structures") and must NOT fire on questions she
can answer by computing on data she generates herself (betti / collatz / primes /
Fourier / random graphs). It is a marker veto -- the caller turns a hit into ONE reroll,
so a false positive costs a reroll, never a hard block.
"""
import dream_prompts as dp


# ---- must FIRE: the stranding class (no dataset she can generate) --------------------

FIRES = [
    "Can combining graph theory and machine learning represent causal relationships "
    "within narrative structures?",
    "How do narrative structures encode causal relationships in interactive media "
    "narratives?",
    "What is the best graph-based approach to narrative analysis?",
    "Does storytelling follow a measurable emotional arc?",
    "Can a model capture the deeper meaning of a text?",
    "Is consciousness an emergent property of information integration?",
    "What is the structure of subjective experience?",
    "How does plot structure shape reader interpretation?",
]


def test_veto_fires_on_uncomputable_topics():
    for q in FIRES:
        assert dp.uncomputable_topic_veto(q) is not None, f"should have fired: {q!r}"


# ---- must NOT fire: questions with a dataset she generates herself -------------------

PASSES = [
    "Does the betti_1 loop count of a random geometric graph change as its connection "
    "radius increases?",
    "What fraction of integers under 10^6 reach 1 in fewer than 100 Collatz steps?",
    "Does the prime gap distribution below 10^7 match the Cramer model?",
    "How does reconstruction error scale with the number of retained Fourier modes on a "
    "synthetic signal?",
    "Does the spectral radius of a random stochastic matrix concentrate as n grows?",
    "How fast does k-means inertia drop with k on synthetic gaussian blobs?",
    "Does the bootstrap CI width shrink as 1/sqrt(n) on sampled data?",
    "What is the percolation threshold of a random 2D lattice by simulation?",
]


def test_veto_passes_computable_questions():
    for q in PASSES:
        assert dp.uncomputable_topic_veto(q) is None, (
            f"should NOT have fired (computable): {q!r} -> "
            f"{dp.uncomputable_topic_veto(q)!r}")


# ---- return value is the matched marker (mirrors humans_needed_veto) -----------------

def test_veto_returns_the_marker():
    m = dp.uncomputable_topic_veto("A study of narrative structure in film")
    assert isinstance(m, str) and m in {"narrative structure", "narrative"}


# ---- the two vetoes are independent: the narrative trap needs no people -------------

def test_narrative_trap_is_missed_by_humans_veto_but_caught_here():
    q = "Can graph theory capture causal relationships within narrative structures?"
    assert dp.humans_needed_veto(q) is None          # needs no human subjects
    assert dp.uncomputable_topic_veto(q) is not None  # but has no dataset -> caught


# ---- robustness: junk input never raises --------------------------------------------

def test_veto_handles_empty_and_none():
    assert dp.uncomputable_topic_veto("") is None
    assert dp.uncomputable_topic_veto(None) is None


# ---- aesthetics/beauty family: her other documented attractor (2026-07-21) ----------

def test_aesthetic_topics_are_vetoed():
    for q in (
        "computational feasibility of optimizing visual aesthetics through fractal patterns",
        "the relationship between lambda_opt and aesthetic quality metrics",
        "are mid-range fractals more aesthetically pleasing across cultures",
        "which images are visually pleasing",
        "measuring the beauty of generated art",
    ):
        assert dp.uncomputable_topic_veto(q) is not None, f"aesthetic topic should veto: {q!r}"


def test_computable_topics_still_pass_after_aesthetic_markers():
    for q in (
        "does the betti_1 loop count of a random geometric graph change as radius increases",
        "what is the mean pairwise distance of a sampled gaussian point cloud",
        "how does dependency-tree depth scale on a generated grammar",
    ):
        assert dp.uncomputable_topic_veto(q) is None, f"computable topic should pass: {q!r}"
