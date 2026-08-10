"""
test_mirror.py — unit tests for the Mirror self-model.

The discipline mirrors test_omega.py: pure stdlib, no LLM, no network, no DB.
Every test makes ONE claim. The whole file runs in well under a second.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from mirror import (
    SelfModel,
    SelfModelConfig,
    SelfPrediction,
    SelfSurpriseReport,
)


def _mk(tmpdir: str, **cfg_overrides) -> SelfModel:
    """Construct a Mirror with state in `tmpdir` and any cfg overrides."""
    path = os.path.join(tmpdir, "mirror_state.json")
    cfg = SelfModelConfig(state_path=path, **cfg_overrides)
    return SelfModel(cfg=cfg)


def _warm(m, arm, verb, n=40, sit=None):
    """Train a Mirror to confidence on one (arm, verb) in a situation bucket.
    Graded surprise is 1 - P(actual), so 'low surprise on a correct call' is only a
    meaningful claim once the model is confident — these helpers establish that."""
    sit = {} if sit is None else sit
    for i in range(n):
        pr = m.predict_self(f"warm-{arm}-{verb}-{i}", situation=sit)
        m.reconcile_self(pr, actual_arm=arm, actual_verb=verb,
                         actual_reward=0.5, situation=sit)
    return m


class PredictionShape(unittest.TestCase):
    """A fresh Mirror returns a well-formed prediction with sane defaults."""

    def test_uniform_prior_on_day_one(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            p = m.predict_self("cyc-1", situation={"is_stuck": True, "error_count": 2})
            self.assertIsInstance(p, SelfPrediction)
            self.assertEqual(p.cycle_id, "cyc-1")
            # Distributions should be normalised and cover all arms/verbs.
            self.assertAlmostEqual(sum(p.arm_distribution.values()), 1.0, places=5)
            self.assertAlmostEqual(sum(p.verb_distribution.values()), 1.0, places=5)
            self.assertGreater(len(p.arm_distribution), 0)
            self.assertGreater(len(p.verb_distribution), 0)
            # Confidence is bounded ∈ [0,1] and YOUNG => low.
            self.assertGreaterEqual(p.confidence, 0.0)
            self.assertLessEqual(p.confidence, 1.0)
            self.assertLess(p.confidence, 0.5,
                            "day-one confidence should be tentative")

    def test_predicted_reward_defaults_to_neutral(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            p = m.predict_self("c", situation={})
            self.assertEqual(p.predicted_reward, 0.5)


class VerbExtraction(unittest.TestCase):
    """The verb parser should match the Architect's emission protocol."""

    def test_write_command(self):
        self.assertEqual(SelfModel.extract_verb("WRITE: foo.py\n..."), "WRITE")

    def test_leading_whitespace(self):
        self.assertEqual(SelfModel.extract_verb("   EXPERIMENT: probe.py | python probe.py"),
                         "EXPERIMENT")

    def test_unknown_payload_returns_empty(self):
        self.assertEqual(SelfModel.extract_verb("just some prose, no verb"), "")

    def test_first_verb_wins(self):
        log = "Some prose.\nWRITE: a.py\nDEBUG: a.py\n"
        self.assertEqual(SelfModel.extract_verb(log), "WRITE")


class VerbExtractionHygiene(unittest.TestCase):
    """Vocabulary-constrained extraction (audit 2026-07-08, E-P3-1).

    Live action logs are full of uppercase artifact tokens (STDERR:, STDOUT:,
    RESULT_REF:, NEXT:) and the true verb often hides mid-line in a step tag
    (`Step 3 [READ]: READ: ...`). The unconstrained parser learned the artifacts
    as behaviour; with `known=` only real vocabulary verbs are learnable."""

    VOCAB = ("READ", "PATCH", "EXPERIMENT", "RESEARCH", "SELF_IMPROVE", "FORGE")

    def test_noise_tokens_are_unlearnable(self):
        log = "RESULT_REF: exp_001\nSTDERR: Traceback (most recent call last)\nSTDOUT: done\nNEXT: retry"
        self.assertEqual(SelfModel.extract_verb(log, known=self.VOCAB), "")

    def test_realistic_step_log_extracts_true_verb(self):
        log = "Step 3 [READ]: READ: dream_exec.py -> SUCCESS\nSTDOUT: 120 lines\nRESULT_REF: r7"
        self.assertEqual(SelfModel.extract_verb(log, known=self.VOCAB), "READ")

    def test_noise_before_verb_is_skipped(self):
        log = "STDERR: KeyError 'arm'\nStep 9 [SELF_IMPROVE]: SELF_IMPROVE: dream_exec.py | fix"
        self.assertEqual(SelfModel.extract_verb(log, known=self.VOCAB), "SELF_IMPROVE")

    def test_reconcile_learns_vocabulary_verb_not_noise(self):
        with tempfile.TemporaryDirectory() as td:
            m = SelfModel(cfg=SelfModelConfig(state_path=os.path.join(td, "m.json")))
            p = m.predict_self("c1", situation={})
            m.reconcile_self(p, actual_arm="PUSH_FORWARD", actual_reward=0.7,
                             action_log="Step 1 [PATCH]: PATCH: a.py -> SUCCESS\nSTDERR: warning\nRESULT_REF: r1")
            bucket = m._verb_counts.get(p.situation_key, {})
            self.assertIn("PATCH", bucket)
            for junk in ("STDERR", "RESULT_REF", "STDOUT", "NEXT"):
                self.assertNotIn(junk, bucket)

    def test_unconstrained_behaviour_unchanged(self):
        self.assertEqual(SelfModel.extract_verb("WRITE: foo.py"), "WRITE")


class PredictionQualityFloor(unittest.TestCase):
    """U-P3-5 (audit 2026-07-08): gate-visible predictor calibration.

    The E-P3-1 degeneracy (predicting the global-marginal argmax forever) was
    invisible to the suite: every existing test checked *scoring*, none checked
    that predictions track behaviour. This replay is deterministic (fixed verb
    sequences, no randomness): if the Mirror can no longer lock onto the
    per-situation behavioural mode through realistic noisy logs, the gate fails
    loudly instead of the self-signal decaying silently."""

    def _run_cycles(self, m, sit, verbs, prefix, n=30):
        hits = 0
        for i in range(n):
            v = verbs[i % len(verbs)]
            p = m.predict_self(f"{prefix}{i}", situation=sit)
            if p.predicted_verb == v:
                hits += 1
            log = (f"Step {i} [{v}]: {v}: target.py -> SUCCESS\n"
                   f"STDOUT: ok\nRESULT_REF: r{i}\nSTDERR: none")
            m.reconcile_self(p, actual_arm="PUSH_FORWARD", actual_reward=0.7,
                             action_log=log, situation=sit)
        return hits

    def test_predictor_locks_per_situation_modes(self):
        with tempfile.TemporaryDirectory() as td:
            m = SelfModel(cfg=SelfModelConfig(state_path=os.path.join(td, "m.json")))
            sit_a = {"is_stuck": False, "error_count": 0, "regime": "nominal"}
            sit_b = {"is_stuck": True, "error_count": 3, "regime": "confused"}
            # Distinct behavioural modes per situation, learned through noisy logs.
            self._run_cycles(m, sit_a, ["READ"] * 3 + ["PATCH", "EXPERIMENT"], "a")
            self._run_cycles(m, sit_b, ["PATCH"] * 3 + ["READ", "FORGE"], "b")
            pa = m.predict_self("probe-a", situation=sit_a)
            pb = m.predict_self("probe-b", situation=sit_b)
            self.assertEqual(pa.predicted_verb, "READ",
                             f"nominal-situation mode lost (got {pa.predicted_verb})")
            self.assertEqual(pb.predicted_verb, "PATCH",
                             f"stuck-situation mode lost (got {pb.predicted_verb})")

    def test_top1_beats_base_rate_floor(self):
        with tempfile.TemporaryDirectory() as td:
            m = SelfModel(cfg=SelfModelConfig(state_path=os.path.join(td, "m.json")))
            sit = {"is_stuck": False, "error_count": 0, "regime": "nominal"}
            verbs = ["READ"] * 5 + ["PATCH"] * 2 + ["EXPERIMENT"] * 2 + ["FORGE"]
            self._run_cycles(m, sit, verbs, "warm", n=20)          # warm-up
            hits = self._run_cycles(m, sit, verbs, "test", n=40)    # measured
            # Mode base rate is 0.5; a healthy learner sits near it. The degenerate
            # regime measured live was ~0.06. Floor at 0.35 leaves headroom for
            # smoothing while catching any relapse by a wide margin.
            self.assertGreaterEqual(hits / 40.0, 0.35,
                                    f"top-1 {hits}/40 below calibration floor")

    def test_learned_mass_is_vocabulary_only(self):
        with tempfile.TemporaryDirectory() as td:
            m = SelfModel(cfg=SelfModelConfig(state_path=os.path.join(td, "m.json")))
            sit = {"is_stuck": False, "error_count": 0, "regime": "nominal"}
            self._run_cycles(m, sit, ["READ", "PATCH"], "v", n=10)
            vocab = set(m.verb_names)
            for key, bucket in m._verb_counts.items():
                junk = [v for v in bucket if v not in vocab]
                self.assertFalse(junk, f"non-vocabulary mass in bucket {key}: {junk}")


class LoadTimeVocabularyInvariant(unittest.TestCase):
    """U-P3-7: polluted persisted state must not survive a restart.

    E-P3-1 pollution entered via extraction and then LIVED IN THE STATE FILE —
    fixing extraction alone would have left the old junk mass steering the
    global marginal forever. The load filter makes the state self-healing: any
    non-vocabulary verb mass (from old bugs, corruption, or future extraction
    regressions) is dropped the next time the Mirror wakes up."""

    def test_junk_mass_dropped_on_load_real_mass_kept(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "m.json")
            m1 = SelfModel(cfg=SelfModelConfig(state_path=path))
            # legitimate learning
            p = m1.predict_self("c1", situation={})
            m1.reconcile_self(p, actual_arm="PUSH_FORWARD", actual_verb="READ",
                              actual_reward=0.7)
            # simulate legacy pollution directly in the persisted state
            with open(path, encoding="utf-8") as f:
                payload = json.load(f)
            for bucket in payload["verb_counts"].values():
                bucket["STDERR"] = 2.0
                bucket["RESULT_REF"] = 1.5
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            # restart
            m2 = SelfModel(cfg=SelfModelConfig(state_path=path))
            for key, bucket in m2._verb_counts.items():
                self.assertNotIn("STDERR", bucket, key)
                self.assertNotIn("RESULT_REF", bucket, key)
            self.assertIn("READ", m2._verb_counts[p.situation_key])

    def test_clean_state_untouched(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "m.json")
            m1 = SelfModel(cfg=SelfModelConfig(state_path=path))
            p = m1.predict_self("c1", situation={})
            m1.reconcile_self(p, actual_arm="PUSH_FORWARD", actual_verb="PATCH",
                              actual_reward=0.6)
            before = json.load(open(path, encoding="utf-8"))["verb_counts"]
            m2 = SelfModel(cfg=SelfModelConfig(state_path=path))
            for key, bucket in before.items():
                for verb, mass in bucket.items():
                    self.assertAlmostEqual(m2._verb_counts[key][verb], mass, places=6)


class ReconcileMath(unittest.TestCase):
    """Surprise magnitude has the right monotonicities and bounds."""

    def test_confident_correct_prediction_is_low_surprise(self):
        # Graded (proper-scoring) semantics: surprise is 1 - P(actual). A correct call
        # is LOW surprise only when it was CONFIDENT; a cold near-uniform "correct"
        # guess still carries the model's own uncertainty. Train to confidence first.
        with tempfile.TemporaryDirectory() as td:
            m = _warm(_mk(td), "PUSH_FORWARD", "EXPERIMENT", n=40)
            p = m.predict_self("c1", situation={})
            self.assertEqual(p.predicted_arm, "PUSH_FORWARD")
            self.assertEqual(p.predicted_verb, "EXPERIMENT")
            r = m.reconcile_self(p, actual_arm="PUSH_FORWARD", actual_verb="EXPERIMENT",
                                 actual_reward=p.predicted_reward, situation={})
            self.assertTrue(r.arm_match)
            self.assertTrue(r.verb_match)
            self.assertEqual(r.reward_error, 0.0)
            self.assertLess(r.magnitude, 0.25)

    def test_arm_mismatch_dominates_verb(self):
        # With both channels trained to confidence, a full arm miss (weight 0.5) must
        # outweigh a full verb miss (weight 0.3).
        with tempfile.TemporaryDirectory() as td1:
            m1 = _warm(_mk(td1), "PUSH_FORWARD", "EXPERIMENT", n=40)
            p1 = m1.predict_self("a", situation={})
            r_arm = m1.reconcile_self(p1, actual_arm="WILDCARD_ARM", actual_verb="EXPERIMENT",
                                      actual_reward=p1.predicted_reward, situation={})
        with tempfile.TemporaryDirectory() as td2:
            m2 = _warm(_mk(td2), "PUSH_FORWARD", "EXPERIMENT", n=40)
            p2 = m2.predict_self("b", situation={})
            r_verb = m2.reconcile_self(p2, actual_arm="PUSH_FORWARD", actual_verb="WILDCARD_VERB",
                                       actual_reward=p2.predicted_reward, situation={})
        self.assertGreater(r_arm.magnitude, r_verb.magnitude,
                           "arm mismatch (policy-level) should outweigh verb mismatch")

    def test_valence_signed_by_reward_gap(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            p = m.predict_self("c", situation={})
            # predicted_reward defaults to 0.5
            r_good = m.reconcile_self(p, actual_arm=p.predicted_arm,
                                      actual_verb=p.predicted_verb, actual_reward=0.9)
            self.assertGreater(r_good.valence, 0)
            p2 = m.predict_self("c2", situation={})
            r_bad = m.reconcile_self(p2, actual_arm=p2.predicted_arm,
                                     actual_verb=p2.predicted_verb, actual_reward=0.1)
            self.assertLess(r_bad.valence, 0)

    def test_magnitude_bounded_zero_to_one(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            p = m.predict_self("c", situation={})
            # Worst-case: total mismatch + max reward error.
            r = m.reconcile_self(p, actual_arm="OTHER", actual_verb="OTHER",
                                 actual_reward=1.0 if p.predicted_reward < 0.5 else 0.0)
            self.assertGreaterEqual(r.magnitude, 0.0)
            self.assertLessEqual(r.magnitude, 1.0)


class Learning(unittest.TestCase):
    """The posterior should converge toward repeated observations."""

    def test_repeated_arm_becomes_predicted(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            sit = {"is_stuck": True, "error_count": 2}
            # Drill BREAK_LOOP into the bucket.
            for i in range(15):
                p = m.predict_self(f"c{i}", situation=sit)
                m.reconcile_self(p, actual_arm="BREAK_LOOP",
                                 actual_verb="DEBUG", actual_reward=0.7)
            p_final = m.predict_self("final", situation=sit)
            self.assertEqual(p_final.predicted_arm, "BREAK_LOOP")
            self.assertEqual(p_final.predicted_verb, "DEBUG")
            # Reward EMA tracks toward 0.7 (with α=0.2, ≥15 obs → close enough).
            self.assertGreater(p_final.predicted_reward, 0.55)

    def test_situation_buckets_isolated(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            stuck = {"is_stuck": True, "error_count": 3}
            ok = {"is_stuck": False, "error_count": 0}
            for i in range(10):
                p = m.predict_self(f"s{i}", situation=stuck)
                m.reconcile_self(p, actual_arm="BREAK_LOOP",
                                 actual_verb="DEBUG", actual_reward=0.5)
            for i in range(10):
                p = m.predict_self(f"o{i}", situation=ok)
                m.reconcile_self(p, actual_arm="PUSH_FORWARD",
                                 actual_verb="WRITE", actual_reward=0.5)
            self.assertEqual(m.predict_self("x", situation=stuck).predicted_arm,
                             "BREAK_LOOP")
            self.assertEqual(m.predict_self("y", situation=ok).predicted_arm,
                             "PUSH_FORWARD")


class TendencyPosteriors(unittest.TestCase):
    """self_portrait should grow toward observed behavior."""

    def test_rigorous_trait_grows_with_verify(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            for i in range(20):
                p = m.predict_self(f"c{i}", situation={})
                m.reconcile_self(p, actual_arm="PUSH_FORWARD",
                                 actual_verb="VERIFY", actual_reward=0.6)
            portrait = m.self_portrait()
            rigorous = portrait["traits"]["rigorous"]
            self.assertGreater(rigorous["score"], 0.55,
                               "consistent VERIFY should raise the rigorous tendency")
            self.assertTrue(rigorous["settled"])
            self.assertEqual(rigorous["samples"], 20)

    def test_unsettled_traits_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            for i in range(2):
                p = m.predict_self(f"c{i}", situation={})
                m.reconcile_self(p, actual_arm="PUSH_FORWARD",
                                 actual_verb="WRITE", actual_reward=0.5)
            portrait = m.self_portrait()
            # All traits should report settled=False with only 2 samples.
            for name, t in portrait["traits"].items():
                self.assertFalse(t["settled"], f"{name} should not be settled")
            self.assertIn("do not yet know myself", portrait["narrative"])


class MetaQuestion(unittest.TestCase):
    """Meta-questions surface only on persistent self-surprise."""

    def test_silent_when_no_history(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            self.assertIsNone(m.meta_question())

    def test_silent_on_single_surprise_spike(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td, persistent_window=6, persistent_threshold=0.45)
            # One bad cycle in a sea of matches.
            for i in range(5):
                p = m.predict_self(f"c{i}", situation={})
                m.reconcile_self(p, actual_arm=p.predicted_arm,
                                 actual_verb=p.predicted_verb,
                                 actual_reward=p.predicted_reward)
            p = m.predict_self("spike", situation={})
            m.reconcile_self(p, actual_arm="WILDCARD",
                             actual_verb="WILDCARD", actual_reward=0.0)
            self.assertIsNone(m.meta_question(),
                              "isolated spike should not trigger a meta-question")

    def test_fires_on_sustained_arm_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td, persistent_window=6, persistent_threshold=0.35)
            # Predicted arm becomes PUSH_FORWARD via learning, then she actually
            # picks something different for a full window.
            for i in range(10):
                p = m.predict_self(f"warm{i}", situation={})
                m.reconcile_self(p, actual_arm="PUSH_FORWARD",
                                 actual_verb="WRITE", actual_reward=0.7)
            for i in range(6):
                p = m.predict_self(f"miss{i}", situation={})
                m.reconcile_self(p, actual_arm="EXPLORE_LATERAL",
                                 actual_verb="WRITE", actual_reward=0.4)
            q = m.meta_question()
            self.assertIsNotNone(q,
                                 "sustained mismatch should surface a meta-question")
            self.assertIn("?", q or "")

    def test_idempotency_on_consecutive_call(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td, persistent_window=4, persistent_threshold=0.3)
            for i in range(8):
                p = m.predict_self(f"w{i}", situation={})
                m.reconcile_self(p, actual_arm="PUSH_FORWARD",
                                 actual_verb="WRITE", actual_reward=0.6)
            for i in range(4):
                p = m.predict_self(f"d{i}", situation={})
                m.reconcile_self(p, actual_arm="BREAK_LOOP",
                                 actual_verb="DEBUG", actual_reward=0.3)
            q1 = m.meta_question()
            q2 = m.meta_question()
            self.assertIsNotNone(q1)
            self.assertIsNone(q2, "the same question must not re-fire back-to-back")


class Persistence(unittest.TestCase):
    """State round-trips through the JSON file atomically."""

    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            for i in range(8):
                p = m.predict_self(f"c{i}", situation={"is_stuck": True})
                m.reconcile_self(p, actual_arm="BREAK_LOOP",
                                 actual_verb="DEBUG", actual_reward=0.6)
            portrait_before = m.self_portrait()

            # New instance pointing at the same state file.
            m2 = SelfModel(cfg=SelfModelConfig(
                state_path=os.path.join(td, "mirror_state.json")))
            portrait_after = m2.self_portrait()
            # Traits should match samples & score.
            for name, t in portrait_before["traits"].items():
                self.assertEqual(portrait_after["traits"][name]["samples"], t["samples"],
                                 f"sample count mismatch for {name}")
                self.assertAlmostEqual(portrait_after["traits"][name]["score"],
                                       t["score"], places=4)
            # Prediction for the same bucket should yield the learned arm.
            p = m2.predict_self("after", situation={"is_stuck": True})
            self.assertEqual(p.predicted_arm, "BREAK_LOOP")

    def test_atomic_write_leaves_no_temp_files(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            p = m.predict_self("c", situation={})
            m.reconcile_self(p, actual_arm="PUSH_FORWARD",
                             actual_verb="WRITE", actual_reward=0.5)
            leftovers = [f for f in os.listdir(td) if f.startswith(".mirror_")]
            self.assertEqual(leftovers, [],
                             "atomic write must clean up its tempfile")

    def test_corrupt_state_starts_fresh(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "mirror_state.json")
            with open(path, "w") as f:
                f.write("{ this is not json")
            # Should not raise.
            m = SelfModel(cfg=SelfModelConfig(state_path=path))
            p = m.predict_self("c", situation={})
            self.assertIsInstance(p, SelfPrediction)


class GracefulDegradation(unittest.TestCase):
    """Mirror must never block the cognitive loop."""

    def test_reconcile_with_none_action_log(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            p = m.predict_self("c", situation={})
            r = m.reconcile_self(p, actual_arm="PUSH_FORWARD",
                                 actual_verb=None, actual_reward=None,
                                 action_log=None)
            self.assertIsInstance(r, SelfSurpriseReport)
            # Reward defaults to 0.5 when None.
            self.assertEqual(r.actual_reward, 0.5)

    def test_unknown_situation_key_uses_default(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            p = m.predict_self("c", situation=None)
            self.assertEqual(p.situation_key, "default")


class IntrospectShape(unittest.TestCase):
    """introspect() returns a dashboard-ready payload."""

    def test_payload_has_required_keys(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            for i in range(3):
                p = m.predict_self(f"c{i}", situation={})
                m.reconcile_self(p, actual_arm="PUSH_FORWARD",
                                 actual_verb="WRITE", actual_reward=0.5)
            payload = m.introspect()
            self.assertIn("self_portrait", payload)
            self.assertIn("recent_reports", payload)
            self.assertIn("config", payload)
            self.assertEqual(len(payload["recent_reports"]), 3)


class OmegaIntegration(unittest.TestCase):
    """Smoke test: Mirror wires into the Omega facade without breaking the loop."""

    def test_attached_via_omega(self):
        # Lazy import so test_mirror runs even if omega imports fail.
        try:
            from omega import Omega
        except Exception as e:  # noqa: BLE001
            self.skipTest(f"omega import unavailable: {e}")

        # Stub LLM. Omega only calls query_lm during predict; we want a deterministic stub.
        def fake_lm(prompt, system="", **kwargs):
            return "I expect SUCCESS with high confidence."

        with tempfile.TemporaryDirectory() as td:
            old = os.getcwd()
            os.chdir(td)
            try:
                omega = Omega(query_lm=fake_lm, seed_heuristics=False)
                self.assertTrue(hasattr(omega, "mirror"),
                                "Omega must construct .mirror")
                # Drive one full cycle through the facade.
                cyc = omega.begin_cycle(is_stuck=False, recent_steps=[1, 2, 3],
                                        error_count=0, situation_text="test",
                                        ask_llm=False)
                self.assertTrue(hasattr(cyc, "self_prediction"),
                                "begin_cycle must stash the self-prediction on the handle")
                report = omega.end_cycle(cyc, "WRITE: foo.py\nSUCCESS",
                                         step_advanced=True)
                # Both world surprise and self surprise should be produced.
                self.assertIsNotNone(report)
                intro = omega.introspect()
                self.assertIn("self_portrait", intro,
                              "introspect() must expose the self-portrait")
            finally:
                os.chdir(old)


class ExplorationPressureFolding(unittest.TestCase):
    """omega.exploration_pressure folds in self-surprise as a second tributary."""

    def _make_omega(self, td):
        from omega import Omega
        omega = Omega(query_lm=lambda *a, **k: "stub", seed_heuristics=False)
        # Isolate the identity-drift tributary: omega.exploration_pressure reads the
        # REAL identity.json via a __file__-relative path (ignores the test temp cwd),
        # so a drifted live identity leaks ~drift*gain into these baselines. These
        # tests exercise only the oracle + self-surprise tributaries, so neutralise
        # the drift gain on this instance. (audit 2026-06-28)
        omega._DRIFT_EXPLORATION_GAIN = 0.0
        return omega

    def test_baseline_with_no_self_surprise(self):
        with tempfile.TemporaryDirectory() as td:
            old = os.getcwd(); os.chdir(td)
            try:
                omega = self._make_omega(td)
                # Pin the oracle's pressure to a known value.
                omega.oracle.exploration_pressure = lambda: 0.20
                # Fresh mirror: empty history -> recent_self_surprise=0.
                p_no = omega.exploration_pressure()
                self.assertAlmostEqual(p_no, 0.20, places=4)
            finally:
                os.chdir(old)

    def test_self_surprise_raises_pressure(self):
        with tempfile.TemporaryDirectory() as td:
            old = os.getcwd(); os.chdir(td)
            try:
                omega = self._make_omega(td)
                omega.oracle.exploration_pressure = lambda: 0.20
                # Drive enough mismatched cycles to push recent_self_surprise high.
                for i in range(8):
                    p = omega.mirror.predict_self(f"c{i}", situation={})
                    omega.mirror.reconcile_self(
                        p, actual_arm="WILDCARD", actual_verb="WILDCARD",
                        actual_reward=1.0 if p.predicted_reward < 0.5 else 0.0,
                    )
                p_self = omega.exploration_pressure()
                self.assertGreater(p_self, 0.20,
                                   "self-surprise should raise exploration pressure")
                self.assertLessEqual(p_self, 0.60, "must stay clamped to hi")
            finally:
                os.chdir(old)

    def test_missing_mirror_is_clean_noop(self):
        with tempfile.TemporaryDirectory() as td:
            old = os.getcwd(); os.chdir(td)
            try:
                omega = self._make_omega(td)
                omega.mirror = None  # simulate degraded facade
                omega.oracle.exploration_pressure = lambda: 0.30
                p = omega.exploration_pressure()
                self.assertAlmostEqual(p, 0.30, places=4)
            finally:
                os.chdir(old)


class ArchitectPromptNarrative(unittest.TestCase):
    """dream_prompts.build_architect_prompt includes the self_portrait_line when given."""

    def _prompt(self, **overrides):
        from dream_prompts import build_architect_prompt
        kwargs = dict(
            ego="I am Astra.", inquiry_question="Q", hypothesis="H",
            open_questions="", paper_block="", last_action_result="",
            workspace_files=[], stagnation_line="", debugging_line="",
            meta_cognitive_block="", coping_block="", relevant_lessons="",
            history_block="", relevant_tools="", user_voice="",
            compass_block="",
        )
        kwargs.update(overrides)
        return build_architect_prompt(**kwargs)

    def test_back_compat_default_empty(self):
        out = self._prompt()
        self.assertIn("=== IDENTITY ===", out)
        self.assertIn("=== WHAT YOU ARE ===", out)
        self.assertNotIn("{self_portrait_line}", out)

    def test_portrait_line_appears_when_passed(self):
        line = "I tend to be persistent and self-correcting."
        out = self._prompt(self_portrait_line=line)
        identity_block = out.split("=== WHAT YOU ARE ===")[0]
        self.assertIn(line, identity_block,
                      "self_portrait_line must render inside the IDENTITY block")


class MetaQuestionPrecedence(unittest.TestCase):
    """When no USER DIRECTIVE is present, mirror.meta_question() takes precedence
    over LLM topic-synthesis in dream._advance_project. We assert the contract on
    SelfModel directly — the dream.py wiring is a thin guarded read of this API."""

    def test_meta_question_is_inquiry_shaped(self):
        with tempfile.TemporaryDirectory() as td:
            m = SelfModel(cfg=SelfModelConfig(
                state_path=os.path.join(td, "s.json"),
                persistent_window=4, persistent_threshold=0.3))
            for i in range(8):
                p = m.predict_self(f"w{i}", situation={})
                m.reconcile_self(p, actual_arm="PUSH_FORWARD",
                                 actual_verb="WRITE", actual_reward=0.6)
            for i in range(4):
                p = m.predict_self(f"d{i}", situation={})
                m.reconcile_self(p, actual_arm="BREAK_LOOP",
                                 actual_verb="DEBUG", actual_reward=0.3)
            q = m.meta_question()
            self.assertIsNotNone(q, "persistent self-surprise must surface a question")
            self.assertTrue(q.endswith("?"),
                            "meta_question must be inquiry-shaped for paper.set_inquiry")

    def test_meta_question_silent_when_well_aligned(self):
        with tempfile.TemporaryDirectory() as td:
            m = SelfModel(cfg=SelfModelConfig(
                state_path=os.path.join(td, "s.json")))
            for i in range(10):
                p = m.predict_self(f"c{i}", situation={})
                m.reconcile_self(p, actual_arm=p.predicted_arm,
                                 actual_verb=p.predicted_verb,
                                 actual_reward=p.predicted_reward)
            self.assertIsNone(m.meta_question(),
                              "no meta-question when the agent matches her own model")


class CalibrationHonesty(unittest.TestCase):
    """Guards the audit pass-2 fixes: recency tracking + graded (proper-scoring) verb
    surprise. A binary verb-match against high-entropy actions saturates near its
    entropy floor and carries no signal; the graded test below fails on that old code."""

    def test_prediction_is_never_empty(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            p = m.predict_self("cold", situation={})
            self.assertTrue(p.predicted_verb, "cold prediction must not be empty-string")
            self.assertIn(p.predicted_verb, set(m.verb_names))

    def test_predictor_tracks_recent_regime_not_stale(self):
        with tempfile.TemporaryDirectory() as td:
            m = _mk(td)
            _warm(m, "PUSH_FORWARD", "RESEARCH", n=30)
            _warm(m, "PUSH_FORWARD", "PATCH",    n=30)
            self.assertEqual(m.predict_self("now", situation={}).predicted_verb, "PATCH",
                             "predictor must track the recent regime, not the stale one")

    def _mixed_model(self, td):
        m = _mk(td)
        sit = {}
        for i in range(60):                       # EXPERIMENT-dominant, real PATCH minority
            v = "PATCH" if i % 3 == 0 else "EXPERIMENT"
            pr = m.predict_self(f"mix{i}", situation=sit)
            m.reconcile_self(pr, actual_arm="PUSH_FORWARD", actual_verb=v,
                             actual_reward=0.5, situation=sit)
        for i in range(6):                        # end on EXPERIMENT so it stays argmax
            pr = m.predict_self(f"tail{i}", situation=sit)
            m.reconcile_self(pr, actual_arm="PUSH_FORWARD", actual_verb="EXPERIMENT",
                             actual_reward=0.5, situation=sit)
        return m

    def test_graded_surprise_beats_binary_on_nonargmax_actions(self):
        # Reconcile two NON-argmax actions: PATCH (has mass) vs WHISPER (~zero). Binary
        # scores both as full mismatches (equal); graded scores PATCH as less surprising.
        with tempfile.TemporaryDirectory() as td1:
            m1 = self._mixed_model(td1)
            p = m1.predict_self("probe", situation={})
            self.assertEqual(p.predicted_verb, "EXPERIMENT")
            self.assertGreater(p.verb_distribution.get("PATCH", 0.0), 0.05,
                               "PATCH should hold real probability mass")
            r_mass = m1.reconcile_self(p, actual_arm=p.predicted_arm, actual_verb="PATCH",
                                       actual_reward=p.predicted_reward, situation={})
        with tempfile.TemporaryDirectory() as td2:
            m2 = self._mixed_model(td2)
            p2 = m2.predict_self("probe", situation={})
            r_novel = m2.reconcile_self(p2, actual_arm=p2.predicted_arm, actual_verb="WHISPER",
                                        actual_reward=p2.predicted_reward, situation={})
        self.assertLess(r_mass.magnitude, r_novel.magnitude,
                        "an action the model placed mass on must be less surprising than a novel one")


if __name__ == "__main__":
    unittest.main(verbosity=2)
