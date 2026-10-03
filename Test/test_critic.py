"""Phase 2 acceptance tests: the numeric critic (Run 46).

Covers: blind day-one prediction, context/verb cell learning (Welford),
prior inheritance (cell -> verb-global -> all-verbs), advantage math,
calibration bookkeeping, persistence roundtrip, non-degeneracy probe,
and the wiring hooks' refuse-with-a-reason behavior.
"""
import os
import tempfile

import pytest

from critic import TableCritic


@pytest.fixture()
def critic(tmp_path):
    return TableCritic(state_path=str(tmp_path / "critic_state.json"))


def test_day_one_blind_prediction(critic):
    p = critic.predict("0|steady|low|nominal", "RESEARCH")
    assert p.expected == 0.5
    assert p.confidence == 0.0


def test_note_without_context_refuses(critic):
    assert critic.note_command("RESEARCH") is None
    assert critic.pending is None


def test_resolve_returns_advantage_and_learns(critic):
    critic.set_context("0|steady|low|nominal")
    critic.note_command("RESEARCH")
    adv = critic.resolve_pending(0.8)
    assert adv == pytest.approx(0.3)          # 0.8 actual - 0.5 blind
    p2 = critic.predict("0|steady|low|nominal", "RESEARCH")
    assert p2.expected == pytest.approx(0.8)  # cell mean after 1 sample
    assert 0.0 < p2.confidence < 1.0


def test_resolve_without_pending_is_none(critic):
    assert critic.resolve_pending(0.9) is None


def test_verb_prior_inheritance_across_contexts(critic):
    critic.set_context("ctxA")
    critic.note_command("PATCH")
    critic.resolve_pending(0.9)
    # Unseen (ctxB, PATCH) inherits PATCH's global prior, not 0.5-blind.
    p = critic.predict("ctxB", "PATCH")
    assert p.expected == pytest.approx(0.9)
    # Unseen verb in unseen context inherits the all-verbs prior.
    p_all = critic.predict("ctxC", "NEVER_SEEN")
    assert p_all.expected == pytest.approx(0.9)


def test_calibration_counters_and_snapshot(critic):
    critic.set_context("ctx")
    for r in (0.2, 0.8, 0.5):
        critic.note_command("RESEARCH")
        critic.resolve_pending(r)
    snap = critic.snapshot()
    assert snap["resolutions"] == 3
    assert snap["mae"] is not None and snap["baseline_mae"] is not None


def test_persistence_roundtrip(tmp_path):
    path = str(tmp_path / "c.json")
    c1 = TableCritic(state_path=path)
    c1.set_context("ctx")
    c1.note_command("FORGE")
    c1.resolve_pending(0.7)
    c2 = TableCritic(state_path=path)
    assert c2.predict("ctx", "FORGE").expected == pytest.approx(0.7)
    assert c2.calib["n"] == 1


def test_non_degeneracy_across_contexts(critic):
    for ctx, reward in (("ctx1", 0.1), ("ctx2", 0.9)):
        critic.set_context(ctx)
        critic.note_command("RESEARCH")
        critic.resolve_pending(reward)
    assert critic.distinct_expected() >= 2


def test_chained_command_overwrites_pending(critic):
    critic.set_context("ctx")
    critic.note_command("READ")
    critic.note_command("PATCH")   # chain: only last is graded
    assert critic.pending.verb == "PATCH"
