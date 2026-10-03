"""Phase 3 acceptance tests: advantage-shaped, clipped policy updates and
the anti-superstition lesson gate (Run 46).

Plan acceptance: 'new rule shows lower arm saturation and no update on
zero-advantage cycles; existing efficacy tests still green; kill-switch
clean.'
"""
import os
import random

import pytest

from efficacy import EfficacyConfig, EfficacyPolicy, Situation


@pytest.fixture()
def policy(tmp_path):
    cfg = EfficacyConfig(state_path=str(tmp_path / "p.json"), forget_rate=0.0)
    return EfficacyPolicy(cfg, rng=random.Random(0))


SIT = Situation(False, "steady", "low", "nominal")


def _evidence(policy, arm):
    a, b = policy.arms[SIT.key()][arm]
    return a + b


def test_zero_advantage_teaches_nothing(policy):
    policy.update(SIT, "PUSH_FORWARD", 0.9, advantage=0.0)
    # prior evidence is alpha+beta = 2.0; a zero-advantage cycle adds ~0
    assert _evidence(policy, "PUSH_FORWARD") == pytest.approx(2.0, abs=1e-6)


def test_positive_advantage_clipped_to_eps(policy):
    a0, b0 = policy.arms.get(SIT.key(), {}).get("PUSH_FORWARD", [1.0, 1.0])
    policy.update(SIT, "PUSH_FORWARD", 0.9, advantage=0.8)   # clip at 0.25
    a1, b1 = policy.arms[SIT.key()]["PUSH_FORWARD"]
    assert a1 - 1.0 == pytest.approx(0.25)
    assert b1 == pytest.approx(1.0)


def test_negative_advantage_feeds_beta(policy):
    policy.update(SIT, "BREAK_LOOP", 0.1, advantage=-0.6)
    a, b = policy.arms[SIT.key()]["BREAK_LOOP"]
    assert b - 1.0 == pytest.approx(0.25)
    assert a == pytest.approx(1.0)


def test_saturation_much_lower_than_legacy(tmp_path):
    """Replay acceptance: 50 routine 'successes' (reward .8, advantage ~0)
    must NOT pin the arm the way raw-reward updates did."""
    adv_p = EfficacyPolicy(EfficacyConfig(state_path=str(tmp_path / "a.json"),
                                          forget_rate=0.0), rng=random.Random(1))
    leg_p = EfficacyPolicy(EfficacyConfig(state_path=str(tmp_path / "l.json"),
                                          forget_rate=0.0), rng=random.Random(1))
    for _ in range(50):
        adv_p.update(SIT, "BREAK_LOOP", 0.8, advantage=0.02)
        leg_p.update(SIT, "BREAK_LOOP", 0.8)          # legacy raw reward
    adv_a, adv_b = adv_p.arms[SIT.key()]["BREAK_LOOP"]
    leg_a, leg_b = leg_p.arms[SIT.key()]["BREAK_LOOP"]
    assert (adv_a + adv_b) < (leg_a + leg_b)
    assert adv_a / (adv_a + adv_b) < leg_a / (leg_a + leg_b)


def test_kill_switch_restores_legacy(policy, monkeypatch):
    monkeypatch.setenv("ASTRA_ADVANTAGE_UPDATES", "0")
    policy.update(SIT, "DOCUMENT", 0.9, advantage=0.0)
    a, b = policy.arms[SIT.key()]["DOCUMENT"]
    # legacy: evidence grows by a full trial despite zero advantage
    assert (a + b) == pytest.approx(3.0, abs=1e-6)


def test_no_advantage_falls_back_to_legacy(policy):
    policy.update(SIT, "EXPLORE", 0.6)   # critic absent -> advantage None
    a, b = policy.arms[SIT.key()]["EXPLORE"]
    assert (a + b) == pytest.approx(3.0, abs=1e-6)


# ── the anti-superstition lesson gate ────────────────────────────────────

class _StateProbe:
    def __init__(self):
        self.called = False
    def load_project(self):
        self.called = True
        return {"history": []}


def _bare_coping(provider):
    from coping import CopingStrategies
    c = CopingStrategies.__new__(CopingStrategies)
    c._last_learn_ts = 0.0
    c._learn_cooldown_s = 0.0
    c.advantage_provider = provider
    c.state = _StateProbe()
    return c


def test_lesson_gated_on_low_advantage():
    c = _bare_coping(lambda: 0.03)
    assert c.record_success_after_failure() is None
    assert c.state.called is False    # gate fired BEFORE any history read


def test_lesson_allowed_on_high_advantage():
    c = _bare_coping(lambda: 0.6)
    assert c.record_success_after_failure() is None   # empty history path
    assert c.state.called is True     # gate let it through to the learner


def test_coping_does_not_learn_when_outcome_signal_is_missing():
    c = _bare_coping(lambda: None)
    c.record_success_after_failure()
    assert c.state.called is False


# ── Run 47: the Curator side door gets the same gate ─────────────────────

def _bare_curator(provider):
    from curator import Curator
    cu = Curator.__new__(Curator)
    cu._cycle_count = 0
    cu._cycles_since_write = 999
    cu.min_cycles_between_writes = 3
    cu.advantage_provider = provider
    cu.picked = False
    def pick():
        cu.picked = True
        return None
    cu._pick_candidate = pick
    return cu


def test_curator_gated_on_low_advantage():
    cu = _bare_curator(lambda: 0.02)
    assert cu.tick() is None
    assert not cu.picked


def test_curator_passes_on_high_advantage():
    cu = _bare_curator(lambda: 0.9)
    assert cu.tick() is None
    assert cu.picked


@pytest.mark.parametrize('provider', [None, lambda: None, lambda: float('nan')])
def test_curator_does_not_promote_without_measured_advantage(provider):
    cu = _bare_curator(provider)
    assert cu.tick() is None
    assert not cu.picked


def test_curator_does_not_promote_when_advantage_provider_fails():
    def failed():
        raise RuntimeError('critic unavailable')
    cu = _bare_curator(failed)
    assert cu.tick() is None
    assert not cu.picked
