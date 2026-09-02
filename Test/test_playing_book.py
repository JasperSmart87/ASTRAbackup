"""Her own record at the table, read back to her, with its error bars.

She had 7226 moves on disk and had never read one. This is the reading, and
the part that makes it a signal rather than a number is that it says how
much each figure moves when NOTHING has changed. On 2026-09-02 the same
code scored 0.28 and 0.20, then 0.32 and 0.36, with nothing altered between
the pairs; the deduction read 33 and 36, then 44 and 44. So eight points of
solve rate is weather and three points of deduction is the floor. A signal
without that carried alongside it teaches her to chase noise and call it
getting better, which is worse than teaching her nothing.
"""
from __future__ import annotations

import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

gr = pytest.importorskip("game_record")
lookup = pytest.importorskip("lookup")


def _write(path, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with io.open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r) + "\n")


@pytest.fixture
def record(tmp_path, monkeypatch):
    """A small record of her own, nowhere near her real one."""
    mine = str(tmp_path / "mine.jsonl")
    bench = str(tmp_path / "bench.jsonl")
    hist = str(tmp_path / "history.jsonl")
    for p in (gr, ):
        monkeypatch.setattr(p, "MOVES_MINE", mine)
        monkeypatch.setattr(p, "MOVES_BENCH", bench)
        monkeypatch.setattr(p, "HISTORY", hist)
    return {"mine": mine, "bench": bench, "hist": hist}


def _move(game, action, outcome):
    return {"game": game, "action": action, "outcome": outcome, "seed": 1}


def _run(note, total, ded, think=False):
    return {"note": note, "total": total, "deduction": ded, "think": think,
            "progress": 0.5, "canary": 0.0, "n": 25, "n_canary": 5,
            "per_game": {}, "date": "2026-09-02", "seconds": 1.0}


# ------------------------------------------------------------ the counting
def test_an_empty_record_says_so_and_judges_nothing(record):
    said = gr.digest()
    assert "no record of playing anything yet" in said
    assert "nothing written down" in said
    assert gr.summary()["moves"] == 0


def test_it_counts_her_own_table_apart_from_the_bench(record):
    _write(record["mine"], [_move("wordle", "guess about", "won")])
    _write(record["bench"], [_move("wordle", "guess above", "lost"),
                             _move("wordle", "crunch", "illegal")])
    s = gr.summary()
    assert s["moves"] == 3 and s["at_my_own_table"] == 1
    assert s["games_finished"] == 2 and s["won"] == 1
    assert s["refused"] == 1
    assert gr.moves(mine_only=True) == [_move("wordle", "guess about", "won")]


# --------------------------------------------------------- what is repeated
def test_a_fixation_is_counted_per_game_and_sokoban_is_not_one(record):
    """A refused word in Wordle is a word she keeps believing in. A refused
    move in Sokoban is usually a wall she found by walking into it, which
    is how a board gets read."""
    _write(record["bench"],
           [_move("wordle", "crunch", "illegal")] * 5
           + [_move("sokoban", "move right", "illegal")] * 9
           + [_move("wordle", "crispy", "illegal")] * 2
           + [_move("wordle", "guess about", "ok")])
    fx = gr.fixations(limit=5)
    assert ("wordle", "crunch", 5) in fx and ("wordle", "crispy", 2) in fx
    assert fx[0][0] == "wordle", "sokoban sorts last, not first"
    assert ("sokoban", "move right", 9) in fx, "still counted, just not first"
    assert "sokoban" not in gr.digest(), "and never shown as a fixation"
    said = gr.digest()
    assert "'crunch' 5x" in said and "only this says I keep making it" in said


def test_a_move_made_once_is_not_a_fixation(record):
    _write(record["bench"], [_move("wordle", "crunch", "illegal"),
                             _move("wordle", "cradle", "illegal")])
    assert gr.fixations() == []


# ------------------------------------------------------------- the error bars
def test_a_change_smaller_than_the_noise_is_called_weather(record):
    _write(record["hist"], [_run("first", 0.30, 0.40), _run("second", 0.34, 0.41)])
    said = gr.trend()
    assert "inside the 0.08 it moves on its own" in said
    assert "I cannot tell them apart" in said
    assert "Real," not in said


def test_a_change_bigger_than_the_noise_is_called_real(record):
    _write(record["hist"], [_run("first", 0.08, 0.06), _run("now", 0.36, 0.44)])
    said = gr.trend()
    assert "+0.38, past the 0.03 it moves on its own. Real, and better." in said
    assert "solved: 0.08 then 0.36, +0.28, past the 0.08" in said


def test_a_fall_is_called_worse_and_still_real(record):
    _write(record["hist"], [_run("first", 0.40, 0.44), _run("now", 0.40, 0.20)])
    assert "Real, and worse." in gr.trend()


def test_the_comparison_skips_runs_that_predate_the_reading(record):
    """The earliest runs have no deduction. Skipping the comparison for a
    None would drop the only change that is real."""
    _write(record["hist"], [_run("baseline", 0.08, None),
                            _run("first reading", 0.08, 0.06),
                            _run("now", 0.36, 0.44)])
    said = gr.trend()
    assert "Since my first reading" in said and "0.06 then 0.44" in said


def test_the_thinking_runs_are_kept_out_of_the_comparison(record):
    _write(record["hist"], [_run("a", 0.30, 0.40), _run("b", 0.99, 0.99, think=True)])
    assert "I have not been scored twice yet" in gr.trend()


def test_one_run_says_there_is_nothing_to_compare(record):
    _write(record["hist"], [_run("only", 0.30, 0.40)])
    assert "not been scored twice yet" in gr.trend()


# ------------------------------------------------------------ on the shelf
def test_the_reading_leads_with_the_error_bars(record):
    _write(record["bench"], [_move("wordle", "crunch", "illegal")] * 3)
    _write(record["hist"], [_run("first", 0.08, 0.06), _run("now", 0.36, 0.44)])
    said = gr.digest()
    lines = [ln.strip() for ln in said.splitlines() if ln.strip()]
    assert lines[0].startswith("Last scored:")
    assert "When NOTHING changes" in lines[1], "the noise is said before any change"
    assert lines[1].index("weather") > 0


def test_the_book_is_on_the_shelf_and_fits_the_page(record):
    _write(record["bench"], [_move("wordle", "crunch", "illegal")] * 3
           + [_move("wordle", "guess about", "won")])
    _write(record["hist"], [_run("first", 0.08, 0.06), _run("now", 0.36, 0.44)])
    assert "playing" in lookup.BOOKS
    res = lookup.look("book=playing | limit=3")
    assert res.outcome == "HIT", str(res)
    said = str(res)
    assert "When NOTHING changes" in said
    assert "Real, and better." in said
    # lookup caps a result at 800 characters. What must survive is HER
    # reading; the cut may land in lookup's own trailing note about
    # inference, and that is the right thing to lose first.
    last = [ln for ln in gr.digest().splitlines() if ln.strip()][-1].strip()
    assert last in said, "the cut took part of her reading: " + last[:60]


def test_asking_how_she_is_doing_opens_this_book():
    brain_mod = pytest.importorskip("brain")
    hints = dict(brain_mod.Brain._BOOK_HINTS)
    assert "playing" in hints
    for w in ("wordle", "mastermind", "getting better", "at games"):
        assert w in hints["playing"], w


def test_the_noise_is_a_measurement_not_a_guess():
    """Both numbers came from running identical code twice, twice over."""
    assert gr.SOLVE_NOISE == 0.08 and gr.DEDUCTION_NOISE == 0.03
    src = io.open(gr.__file__, encoding="utf-8").read()
    assert "0.28 and 0.20" in src and "33 and 36" in src, "the working is shown"
