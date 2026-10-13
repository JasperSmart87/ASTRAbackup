"""
test_omega.py - Verification harness for the v3-Omega reference modules.

Runs without LM Studio, ChromaDB, or any network: the Oracle's only external dependency
(query_lm) is replaced by deterministic stubs, and calibration/efficacy are pure math.
Every assertion checks a property the design *claims*, so a green run is evidence the
modules behave as the spec promises - not just that they import.

Run:  python3 test_omega.py
"""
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
import tempfile
import random

# Run persistence side-effects in a throwaway dir. Do NOT chdir at import time
# under pytest — that permanently relocates cwd for later tests (astra_tools
# lookup, relative paths) and pollutes the full suite. Under pytest the chdir
# is done per test by the fixture below: until 2026-10-03 it was skipped, so
# every run wrote beliefs.json (her real belief book: 'earth_age' reached
# trials=3882) and mirror_state.json in the repo root.
_TMP = None
if not os.environ.get("PYTEST_CURRENT_TEST") and "pytest" not in sys.modules:
    _TMP = tempfile.mkdtemp(prefix="omega_test_")        # script mode only: pytest uses the per-test tmp_path below (this used to leave one empty dir behind per pytest process)
    os.chdir(_TMP)

try:
    import pytest as _pytest
except ImportError:  # run as a script: python test_omega.py
    _pytest = None
if _pytest is not None:
    @_pytest.fixture(autouse=True)
    def _in_a_throwaway_dir(tmp_path, monkeypatch):
        """Every state file these tests name (beliefs.json, oracle*.json, policy*.json,
        f_*.json and Omega's own defaults: mirror_state.json, source_trust.json,
        values.json, critic_state.json) is cwd-relative: put the cwd somewhere
        that is not hers."""
        monkeypatch.chdir(tmp_path)

# Imports resolve from the script's own directory (sys.path[0]), not the cwd we changed.
_HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(_HERE, "pytest.ini")) and os.path.dirname(_HERE) != _HERE:
    _HERE = os.path.dirname(_HERE)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from oracle import PredictiveOracle, OracleConfig, Prediction
from calibration import BeliefBook, CalibrationConfig
from efficacy import EfficacyPolicy, EfficacyConfig, Situation, INTERVENTIONS
from omega import Omega, CycleHandle



PASS, FAIL = 0, 0


def check(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}")
        # Under pytest a failed check must fail the test: until 2026-10-03 this only
        # counted, FAIL was read only under __main__ (which nothing runs), so the four
        # tests passed whatever the checks said.
        if os.environ.get("PYTEST_CURRENT_TEST"):
            raise AssertionError(name)


# ------------------------------------------------------------------------------------
# ORACLE
# ------------------------------------------------------------------------------------
def test_oracle():
    print("\n[ORACLE]")

    def stub_lm(prompt, system=None, temp=0.7):
        if "commit to a forecast" in prompt:
            return '{"expectation": "the script prints the eigenvalues cleanly", "confidence": 0.9}'
        if "measure the gap" in (system or "").lower():
            return '{"mismatch": 0.9, "good": false}'
        return "{}"

    o = PredictiveOracle(query_lm=stub_lm, cfg=OracleConfig(state_path="oracle.json"))
    pred = o.predict("step-1", "About to run solver.py which I wrote last cycle.")
    check("forecast captures high confidence", abs(pred.confidence - 0.9) < 1e-6)

    report = o.reconcile(pred, "ERROR: Traceback ... ValueError: shapes not aligned")
    check("confident-and-wrong yields high surprise", report.magnitude > 0.7)
    check("bad outcome yields negative valence", report.valence < 0)
    check("regime is classified", report.regime in ("confused", "nominal", "flow"))

    nudge = report.affect_nudge()
    check("affect nudge depresses valence", nudge["valence"] < 0)
    check("salience multiplier > 1 for surprise", report.salience_multiplier() > 1.0)
    check("evidence weight in (0,1]", 0 < report.as_evidence_weight() <= 1.0)

    def stub_lm_good(prompt, system=None, temp=0.7):
        if "commit to a forecast" in prompt:
            return '{"expectation": "it succeeds and prints results", "confidence": 0.9}'
        if "measure the gap" in (system or "").lower():
            return '{"mismatch": 0.05, "good": true}'
        return "{}"

    o2 = PredictiveOracle(query_lm=stub_lm_good, cfg=OracleConfig(state_path="oracle2.json"))
    p2 = o2.predict("step-2", "Re-running the fixed solver.")
    r2 = o2.reconcile(p2, "SUCCESS. Output: eigenvalues [1.0, 2.0, 3.0]")
    check("confident-and-right yields low surprise", r2.magnitude < 0.2)
    check("good outcome yields positive valence", r2.valence > 0)

    o3 = PredictiveOracle(query_lm=None, cfg=OracleConfig(state_path="oracle3.json"))
    p3 = o3.predict("s3", "irrelevant", ask_llm=False)
    p3.expectation = "alpha beta gamma delta"
    r3 = o3.reconcile(p3, "completely unrelated words here error")
    check("lexical fallback flags high mismatch", r3.mismatch > 0.8)
    check("lexical fallback detects bad outcome (error kw)", r3.valence < 0)

    check("baseline is finite and in range", 0.0 <= o.baseline <= 1.0)
    o_reload = PredictiveOracle(query_lm=stub_lm, cfg=OracleConfig(state_path="oracle.json"))
    check("baseline persists across reload", abs(o_reload.baseline - o.baseline) < 1e-9)


# ------------------------------------------------------------------------------------
# CALIBRATION
# ------------------------------------------------------------------------------------
def test_calibration():
    print("\n[CALIBRATION]")
    bb = BeliefBook(CalibrationConfig(state_path="beliefs.json"))

    bid = "earth_age"
    bb.ensure(bid, "The Earth is ~4.5 billion years old.")
    start = bb.get(bid).confidence
    check("fresh belief starts at 0.5 (uniform prior)", abs(start - 0.5) < 1e-9)

    confs = [start]
    for _ in range(5):
        bb.observe(bid, "...", supporting=True, weight=2.0)
        confs.append(bb.get(bid).confidence)
    check("supporting evidence raises confidence", confs[-1] > confs[0])
    check("confidence increases monotonically", all(b >= a for a, b in zip(confs, confs[1:])))
    check("uncertainty shrinks with evidence", bb.get(bid).uncertainty < 0.05)

    v1 = bb.verdict(bid)
    check("strong belief reads TRUE", v1 == "TRUE")
    bb.observe(bid, "...", supporting=False, weight=1.0)
    v2 = bb.verdict(bid, previous="TRUE")
    check("hysteresis holds TRUE through a minor contradiction", v2 == "TRUE")

    s_confirm = bb.surprise_of(bid, supporting=True, weight=2.0)
    s_contra = bb.surprise_of(bid, supporting=False, weight=2.0)
    check("contradiction more surprising than confirmation", s_contra > s_confirm)
    check("surprise_of did not mutate state", bb.get(bid).trials == 6)

    before = bb.get(bid).confidence
    for _ in range(20):
        bb.decay_toward_prior(bid)
    after = bb.get(bid).confidence
    check("decay pulls confidence toward 0.5", abs(after - 0.5) < abs(before - 0.5))

    bb.observe_jurist("flat_earth", "The Earth is flat.", "FALSE", weight=4.0)
    check("FALSE verdict drives confidence below prior", bb.get("flat_earth").confidence < 0.5)

    bb2 = BeliefBook(CalibrationConfig(state_path="beliefs.json"))
    check("beliefs persist across reload", bb2.get(bid) is not None)


# ------------------------------------------------------------------------------------
# EFFICACY - the headline claim: it LEARNS the better intervention.
# ------------------------------------------------------------------------------------
def test_efficacy():
    print("\n[EFFICACY]")
    rng = random.Random(7)
    policy = EfficacyPolicy(EfficacyConfig(state_path="policy.json"), rng=rng)

    sit = Situation(stuck=True, momentum="stalled", error_freq="high", regime="confused")

    def world_reward(arm):
        p = 0.85 if arm == "CONCEIVE_NEW" else 0.20
        return 1.0 if rng.random() < p else 0.0

    for _ in range(400):
        arm = policy.choose(sit)
        policy.update(sit, arm, world_reward(arm))

    best, mean = policy.best_known(sit)
    check("bandit converges on the truly-best arm", best == "CONCEIVE_NEW")
    check("learned mean for best arm is high", mean > 0.6)

    r_good = policy.shape_reward(surprise_drop=0.8, step_advanced=True)
    r_bad = policy.shape_reward(surprise_drop=-0.8, step_advanced=False)
    check("good outcome shapes higher reward than bad", r_good > r_bad)
    check("rewards bounded in [0,1]", 0.0 <= r_bad <= 1.0 and 0.0 <= r_good <= 1.0)

    p2 = EfficacyPolicy(EfficacyConfig(state_path="policy2.json"), rng=random.Random(1))
    p2.seed_from_heuristics()
    stuck_sit = Situation(stuck=True, momentum="steady", error_freq="low", regime="nominal")
    arm0, _ = p2.best_known(stuck_sit)
    check("warm-start biases stuck->BREAK_LOOP (v2 behaviour on day one)", arm0 == "BREAK_LOOP")

    surging = Situation.from_signals(False, [10, 11, 12, 14], 0, "flow")
    check("from_signals reads surging momentum", surging.momentum == "surging")
    stalled = Situation.from_signals(False, [10, 10, 10], 4, "confused")
    check("from_signals reads stalled+high errors",
          stalled.momentum == "stalled" and stalled.error_freq == "high")

    p3 = EfficacyPolicy(EfficacyConfig(state_path="policy3.json"), rng=random.Random(2))
    chosen = p3.choose(sit, cycle_id="C1")
    before_b = p3.report(sit)[chosen]
    p3.resolve("C1", reward=1.0)
    after_b = p3.report(sit)[chosen]
    check("resolve() updates the chosen arm's posterior", after_b > before_b)


# ------------------------------------------------------------------------------------
# OMEGA FACADE - the full predict->act->reconcile loop, end to end, with a stub body.
# ------------------------------------------------------------------------------------
class _StubBrain:
    def query_lm(self, prompt, system=None, temp=0.7):
        if "commit to a forecast" in prompt:
            return '{"expectation": "the script runs and prints results", "confidence": 0.85}'
        if "measure the gap" in (system or "").lower():
            return '{"mismatch": 0.1, "good": true}'
        return "{}"


class _StubAffect:
    def __init__(self):
        self.calls = []

    def nudge(self, valence=0.0, arousal=0.0, curiosity=0.0):
        self.calls.append((valence, arousal, curiosity))


class _StubSub:
    pass


def test_omega_facade():
    print("\n[OMEGA FACADE]")
    brain = _StubBrain()
    sub = _StubSub()
    affect = _StubAffect()

    omega = Omega.attach(
        brain, sub, affect=affect,
        oracle_cfg=OracleConfig(state_path="f_oracle.json"),
        calibration_cfg=CalibrationConfig(state_path="f_beliefs.json"),
        efficacy_cfg=EfficacyConfig(state_path="f_policy.json"),
    )
    check("attach late-binds onto brain", getattr(brain, "omega", None) is omega)
    check("attach late-binds onto subconscious", getattr(sub, "omega", None) is omega)

    cyc = omega.begin_cycle(
        is_stuck=False, recent_steps=[3, 4, 5], error_count=0,
        situation_text=omega.situation_text({"title": "Collatz", "step": 5}, "previous step ok"),
    )
    check("begin_cycle returns a handle with an arm",
          isinstance(cyc, CycleHandle) and cyc.arm in INTERVENTIONS)
    check("begin_cycle produces a directive sentence", len(cyc.directive) > 10)
    check("begin_cycle commits a prediction", 0.0 <= cyc.prediction.confidence <= 1.0)

    report = omega.end_cycle(cyc, "SUCCESS. Output: 27 reaches 1 in 111 steps", step_advanced=True)
    check("end_cycle returns a SurpriseReport", report is not None)
    check("successful expected outcome => low surprise", report.magnitude < 0.3)
    check("affect received a derived nudge", len(affect.calls) == 1)
    check("salience_for >= base", omega.salience_for(report, base=1.0) >= 1.0)

    status = omega.record_trial("b1", "Collatz holds for all tested n.", "TRUE", report=report)
    check("record_trial returns a verdict string", status in ("TRUE", "FALSE", "INCONCLUSIVE"))

    p = omega.exploration_pressure(lo=0.1, hi=0.6)
    check("exploration_pressure clamped to band", 0.1 <= p <= 0.6)

    info = omega.introspect()
    check("introspect exposes oracle + exploration", "oracle" in info and "exploration_pressure" in info)

    omega2 = Omega(query_lm=brain.query_lm, affect=None,
                   oracle_cfg=OracleConfig(state_path="f2_oracle.json"),
                   calibration_cfg=CalibrationConfig(state_path="f2_beliefs.json"),
                   efficacy_cfg=EfficacyConfig(state_path="f2_policy.json"),
                   seed_heuristics=False)
    c2 = omega2.begin_cycle(is_stuck=True, recent_steps=[1, 1], error_count=4,
                            situation_text="stuck", ask_llm=True)
    r2 = omega2.end_cycle(c2, "ERROR: traceback", step_advanced=False)
    check("facade survives affect=None", r2 is not None)
    check("stuck+bad outcome => negative valence", r2.valence < 0)


if __name__ == "__main__":
    print(f"Running v3-Omega verification in {_TMP}")
    test_oracle()
    test_calibration()
    test_efficacy()
    test_omega_facade()
    print(f"\n{'=' * 48}\nRESULT: {PASS} passed, {FAIL} failed\n{'=' * 48}")
    sys.exit(1 if FAIL else 0)
