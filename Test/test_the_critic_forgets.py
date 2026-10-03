"""The critic forgets, so it can see a world that changed.

Measured 2026-09-04: the cell EXPERIMENT@1|stalled|low|nominal|nov=1 held
n=374 with mean 0.40 while 389 of 389 outcomes that day were 0.00. A
cumulative mean moves by 1/n a sample; at n=374 that is 0.001 a cycle, so
the critic forecast 0.40, was wrong by 0.40 every time, and could not
learn. Past _CELL_N_CAP samples each new one now weighs 1/_CELL_N_CAP.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

critic = pytest.importorskip("critic")


def _update():
    """The cell update, wherever it lives on the class."""
    cls = next(v for v in vars(critic).values() if isinstance(v, type) and hasattr(v, "_cell_update"))
    return cls._cell_update


def test_a_cell_that_saw_the_world_change_follows_it_within_fifty_cycles():
    up = _update()
    cell = {"n": 374, "mean": 0.40, "m2": 0.0}
    for _ in range(50):
        up(cell, 0.0)
    assert cell["n"] == critic._CELL_N_CAP == 50
    assert cell["mean"] < 0.15, cell["mean"]
    for _ in range(50):
        up(cell, 0.0)
    assert cell["mean"] < 0.06


def test_a_young_cell_is_the_plain_mean_it_always_was():
    up = _update()
    cell = {"n": 0, "mean": 0.0, "m2": 0.0}
    for x in (1.0, 0.0, 1.0, 0.0):
        up(cell, x)
    assert cell["n"] == 4 and abs(cell["mean"] - 0.5) < 1e-9
