"""The baseline was allowed to see the answer first.

Her log, over and over: "[CRITIC] calibration: MAE=0.492 vs constant-mean
baseline 0.470 over 220 resolutions (NOT beating baseline)".

resolve_pending ran in this order:

    for ctx, verb in (...):
        self._cell_update(self._cell(ctx, verb, create=True), actual)  # learns
    base_cell = self._cell(_GLOBAL, _ALL) or {"mean": 0.5}             # reads

So `actual` was folded into the all-verbs mean, and THEN the baseline was
graded against that just-updated mean -- while her own prediction was made
before the outcome existed. An in-sample baseline against an out-of-sample
prediction is not a comparison, and the standing "NOT beating baseline"
verdict was partly that artefact.

Nothing else changes. The predictions are correct and untouched: a Welford
running mean of a near-Bernoulli outcome IS the right estimator for
E[reward | context, verb], which is what `advantage = actual - expected`
needs. Only the snapshot moved.
"""
from __future__ import annotations

import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

critic_mod = pytest.importorskip("critic")


def test_the_baseline_is_read_before_the_learning_loop():
    src = io.open(critic_mod.__file__, encoding="utf-8").read()
    seg = src[src.index("def resolve_pending"):]
    seg = seg[:seg.index("\n    def ", 10)]
    i_snap = seg.index("_base_mean = float(")
    i_learn = seg.index("self._cell_update(")
    assert i_snap < i_learn, (
        "reading the baseline after the update lets it see the answer")
    assert "base_cell" not in seg, "the stale in-sample read is gone"
    assert "abs(actual - _base_mean)" in seg


def _fresh(tmp_path):
    """A critic with its own state file, nowhere near hers.

    note_command refuses to arm a forecast without a context, so set one:
    that is what begin_cycle does for her every cycle."""
    c = critic_mod.TableCritic(state_path=str(tmp_path / "critic_state.json"))
    c.set_context("stalled|low|nominal")
    return c


def test_the_baseline_error_uses_the_mean_from_before_this_outcome(tmp_path):
    """A surprising outcome must cost the baseline too. With the old order
    the baseline had already absorbed it and was scored near zero."""
    c = _fresh(tmp_path)
    for _ in range(12):
        c.note_command("EXPERIMENT")
        c.resolve_pending(0.0)
    before = float(c.calib.get("baseline_abs_err_sum", 0.0))
    n_before = int(c.calib.get("n", 0))
    c.note_command("EXPERIMENT")
    c.resolve_pending(1.0)          # the surprise
    added = float(c.calib["baseline_abs_err_sum"]) - before
    assert int(c.calib["n"]) == n_before + 1
    assert added > 0.5, (
        "a mean sitting near 0 must be charged for an outcome of 1; it was "
        "charged %.3f, which means it had already learned from it" % added)


def test_the_predictions_themselves_are_untouched(tmp_path):
    """Only the snapshot moved. advantage = actual - expected still grades
    the forecast that was made before the outcome existed."""
    c = _fresh(tmp_path)
    p = c.note_command("EXPERIMENT")
    adv = c.resolve_pending(1.0)
    assert adv == pytest.approx(1.0 - p.expected)
