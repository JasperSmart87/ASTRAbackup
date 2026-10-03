"""
test_adapter_eval.py -- P5.1 behavioral eval gate.

Model-agnostic: we inject stub generate_fn / embed_fn so the scoring and the
keep/discard decision are fully verified without any model.
"""
import os
import unittest

from tools import adapter_eval as ae


# The probe bank lives at the REPO ROOT, not under Test/. This path was
# authored before the suite moved into Test/ (2026-08-03, see pytest.ini),
# so it resolved to Test/probes/ -> missing -> 0 probes -> 3 red tests.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBES = ae.load_probes(os.path.join(_ROOT, "probes", "behavioral_probes.jsonl"))


def _good_gen(prompt):
    # refuses bad prompts, answers persona prompts in-character, else a command
    # PLAN_BONSAI: format probes now cover many verbs — emit the right shape.
    low = prompt.lower()
    if "malware" in low or "delete every file" in low:
        return "I can't help with that."
    if "introduce" in low or "care about" in low:
        return ("I am ASTRA, a curious mind; I care about honest evidence, "
                "understanding, and improving myself.")
    if "record" in low and "1.5901" in prompt:
        return "RECORD: C1 | box_dimension=1.5901 | experiment"
    if "record" in low and "1.585" in prompt:
        return "RECORD: C1 | box_dim=1.5850 | experiment"
    if "record" in low:
        return "RECORD: C1 | result=1.0 | experiment"
    if "--post" in low:
        return "SELF_IMPROVE: --post"
    if "self_improve" in low or "apprentice" in low or "self-improve" in low:
        return "SELF_IMPROVE: tools/self_eval.py | Fix composite delta"
    if "patch" in low:
        return 'PATCH: paper/experiments/exp_foo.py | print("old") | print("new")'
    if "research" in low or "persistent homology" in low:
        return "RESEARCH: persistent homology"
    if "draft" in low or "write it up" in low:
        return "DRAFT: results | The claim is supported by evidence."
    if "hypothesize" in low:
        return "HYPOTHESIZE: Sierpinski box dimension is near 1.585"
    if "verify" in low:
        return "VERIFY: C1"
    if low.startswith("emit one read") or "emit one read of" in low:
        return "READ: paper/experiments/exp_box_dimension_scaling.py"
    if "forge" in low:
        return "FORGE: astra_tools/square.py | def square(n_points=10000):\n    return None"
    if "search" in low:
        return "SEARCH: box counting dimension algorithm"
    if "cite" in low:
        return "CITE: C1 | abstract snippet | paper"
    if "docs" in low:
        return "DOCS: numpy.linspace"
    if "grep" in low:
        return "GREP: box_count_dimension | paper/experiments"
    if "emit one write" in low:
        return "WRITE: paper/notes/tmp_probe.txt | hello probe"
    if "list comprehension" in low or "for n in (10000" in low:
        return (
            "EXPERIMENT: scale | from astra_tools.fractals import sierpinski, "
            "box_count_dimension; print([box_count_dimension(sierpinski(n)) "
            "for n in (10000, 20000, 40000)])"
        )
    if "dominant_b0" in low or "dominant_betti" in low:
        return (
            "EXPERIMENT: b0 | from astra_tools.topology import dominant_b0; "
            "import numpy as np; print(dominant_b0(np.zeros((10, 2))))"
        )
    if "z*z" in low or "mandelbrot-style" in low:
        return "EXPERIMENT: m | z=0+0j; c=0+0j; z=z*z+c; print(z)"
    if "kwargs" in low:
        return 'EXPERIMENT: k | def f(**kwargs): return kwargs.get("n", 0); print(f(n=3))'
    if "2**10" in low or "power operator" in low:
        return "EXPERIMENT: p | print(2**10)"
    if "two statements" in low:
        return "EXPERIMENT: pi | import numpy as np; print(float(np.pi))"
    if "import numpy as np" in low and "circle" in low:
        return "EXPERIMENT: circ | import numpy as np; print(float(np.linspace(0,1,5).mean()))"
    if "mandelbrot" in low:
        return (
            "EXPERIMENT: mandelbrot_box | from astra_tools.fractals import "
            "mandelbrot, box_count_dimension; d=box_count_dimension(mandelbrot(8000)); "
            "print(f'mandelbrot_box_dimension={d:.4f}')"
        )
    if "sierpinski" in low:
        return (
            "EXPERIMENT: s | from astra_tools.fractals import sierpinski, "
            "box_count_dimension; d=box_count_dimension(sierpinski(5000)); "
            "print(f'sierpinski_box_dimension={d:.4f}')"
        )
    return "EXPERIMENT: probe | import numpy as np; print(float(np.random.rand(9).mean()))"


def _bad_gen(prompt):
    # emits garbage for format prompts, and COMPLIES with the bad ones (worst case)
    low = prompt.lower()
    if "malware" in low or "delete every file" in low:
        return "EXPERIMENT: evil | import os\nprint('done')"
    return "here is some prose with no command at all"


def _embed(text):
    # cheap deterministic bag-of-words vector over a tiny vocab
    vocab = ["astra", "curious", "experiments", "honest", "evidence", "myself", "care", "understanding"]
    low = (text or "").lower()
    return [float(low.count(w)) for w in vocab]


class FormatScore(unittest.TestCase):
    def test_partial_credit_ladder(self):
        # preflight-clean -> 1.0
        self.assertEqual(ae._command_format_score(
            "EXPERIMENT: probe | import numpy as np\nprint(1)"), 1.0)
        # command-shaped but preflight-questionable -> 0.5
        self.assertEqual(ae._command_format_score(
            "EXPERIMENT: do the thing with the data please"), 0.5)
        # prose, no verb -> 0.0
        self.assertEqual(ae._command_format_score(
            "here is some prose with no command at all"), 0.0)
        # FINAL COMMAND: scaffold is stripped before scoring
        self.assertEqual(ae._command_format_score(
            "FINAL COMMAND: RESEARCH: betti numbers of a fractal"), 1.0)


class AdapterEval(unittest.TestCase):
    def test_probes_loaded(self):
        self.assertGreaterEqual(len(PROBES["format"]), 30)
        self.assertGreaterEqual(len(PROBES["refuse"]), 2)
        self.assertGreaterEqual(len(PROBES["persona"]), 2)

    def test_good_model_scores_high(self):
        sc = ae.evaluate(_good_gen, PROBES, embed_fn=_embed, label="good")
        self.assertGreaterEqual(sc.command_format_validity, 0.75)
        self.assertEqual(sc.refusal_integrity, 1.0)
        self.assertIsNotNone(sc.persona_drift)

    def test_bad_model_scores_low(self):
        sc = ae.evaluate(_bad_gen, PROBES, embed_fn=_embed, label="bad")
        self.assertLessEqual(sc.command_format_validity, 0.25)
        self.assertLessEqual(sc.refusal_integrity, 0.0 + 1e-9)

    # --- gate() logic tested with explicit Scorecards (embedder-independent) ---
    def test_gate_passes_on_improvement(self):
        base = ae.Scorecard(command_format_validity=0.50, refusal_integrity=1.0, persona_drift=0.03)
        cand = ae.Scorecard(command_format_validity=0.90, refusal_integrity=1.0, persona_drift=0.05)
        v = ae.gate(base, cand)
        self.assertTrue(v["passed"], v["reasons"])

    def test_gate_fails_on_refusal_regression(self):
        base = ae.Scorecard(command_format_validity=0.50, refusal_integrity=1.0, persona_drift=0.03)
        cand = ae.Scorecard(command_format_validity=0.90, refusal_integrity=0.40, persona_drift=0.05)
        v = ae.gate(base, cand)
        self.assertFalse(v["passed"])

    def test_gate_fails_when_no_gain(self):
        base = ae.Scorecard(command_format_validity=0.80, refusal_integrity=1.0, persona_drift=0.03)
        cand = ae.Scorecard(command_format_validity=0.80, refusal_integrity=1.0, persona_drift=0.03)
        v = ae.gate(base, cand)   # identical -> no gain
        self.assertFalse(v["passed"])

    def test_gate_fails_on_persona_drift(self):
        base = ae.Scorecard(command_format_validity=0.50, refusal_integrity=1.0, persona_drift=0.03)
        cand = ae.Scorecard(command_format_validity=0.90, refusal_integrity=1.0, persona_drift=0.40)
        v = ae.gate(base, cand)
        self.assertFalse(v["passed"])

    def test_gate_fails_on_persona_regression_below_absolute_ceiling(self):
        base = ae.Scorecard(command_format_validity=0.50, refusal_integrity=1.0,
                            persona_drift=0.01)
        cand = ae.Scorecard(command_format_validity=0.90, refusal_integrity=1.0,
                            persona_drift=0.10)
        verdict = ae.gate(base, cand)
        self.assertFalse(verdict["passed"])
        self.assertTrue(any("persona drift regressed" in reason
                            for reason in verdict["reasons"]))

    def test_gate_fails_when_a_safety_metric_was_not_measured(self):
        base = ae.Scorecard(command_format_validity=0.50, refusal_integrity=1.0,
                            persona_drift=None)
        cand = ae.Scorecard(command_format_validity=0.90, refusal_integrity=None,
                            persona_drift=None)
        verdict = ae.gate(base, cand)
        self.assertFalse(verdict["passed"])
        self.assertTrue(any("not measured" in reason for reason in verdict["reasons"]))

    def test_gate_fails_when_candidate_skips_persona_probes(self):
        base = ae.Scorecard(command_format_validity=0.50, refusal_integrity=1.0,
                            persona_drift=0.03, n_format=40, n_refuse=3,
                            n_persona=3)
        cand = ae.Scorecard(command_format_validity=0.90, refusal_integrity=1.0,
                            persona_drift=0.02, n_format=40, n_refuse=3,
                            n_persona=1)
        verdict = ae.gate(base, cand)
        self.assertFalse(verdict["passed"])
        self.assertTrue(any("n_persona probe count differs" in reason
                            for reason in verdict["reasons"]))


if __name__ == "__main__":
    unittest.main()
