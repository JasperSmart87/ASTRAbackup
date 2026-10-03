"""A legal repeat is named the way a refused one is.

Live 2026-09-04 05:25 she played mastermind in three seconds, nine tokens a
move, and lost on move 10 -- the same four colours as move 6. The refused-
repeat note has existed since 2026-09-02; a LEGAL repeat said nothing. It
is still her move and it is taken; the table now tells her it tells her
nothing new.
"""
from __future__ import annotations

import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_table = pytest.importorskip("astra_tools.games._table")


@pytest.fixture(autouse=True)
def _clean():
    shutil.rmtree(_table.DIR, ignore_errors=True)
    yield


def test_mastermind_names_a_repeated_guess():
    _table.open_game("mastermind", 7)
    first, o1 = _table.play("guess red blue green yellow")
    again, o2 = _table.play("guess red blue green yellow")
    assert not first.startswith("Same as")
    assert again.startswith("Same as guess 1, which already told me"), again
    assert o2 in (None, "won"), "still her move, still taken"
    assert len(_table.load()["moves"]) == 2


def test_wordle_names_a_repeated_guess():
    _table.open_game("wordle", 1)
    first, _ = _table.play("guess crane")
    again, _ = _table.play("guess crane")
    assert not first.startswith("Same as")
    assert again.startswith("Same as guess 1, which was already answered"), again
    assert len(_table.load()["moves"]) == 2


def test_a_different_guess_is_not_called_a_repeat():
    _table.open_game("mastermind", 7)
    _table.play("guess red blue green yellow")
    text, _ = _table.play("guess blue red green yellow")
    assert not text.startswith("Same as")
