"""C2: the game table and the three games.

Neuro-sama's games state themselves in text, list the moves she may make,
and answer a bad pick with the legal ones; every move is recorded first so
it can be learned from later. conftest points the table at a temporary
directory.
"""
from __future__ import annotations

import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_table = pytest.importorskip("astra_tools.games._table")
mastermind = pytest.importorskip("astra_tools.games.mastermind")
sokoban = pytest.importorskip("astra_tools.games.sokoban")
wordle = pytest.importorskip("astra_tools.games.wordle")
_runner = pytest.importorskip("astra_tools.games._runner")
game_state = pytest.importorskip("game_state")


@pytest.fixture(autouse=True)
def _clean():
    shutil.rmtree(_table.DIR, ignore_errors=True)
    yield


# ------------------------------------------------------------ mastermind
def test_mastermind_feedback_on_known_cases():
    assert mastermind.feedback(["red", "blue", "green", "yellow"], ["red", "blue", "green", "yellow"]) == (4, 0)
    assert mastermind.feedback(["red", "blue", "green", "yellow"], ["yellow", "green", "blue", "red"]) == (0, 4)
    assert mastermind.feedback(["red", "red", "blue", "blue"], ["red", "blue", "red", "red"]) == (1, 2)
    assert mastermind.feedback(["red", "red", "blue", "blue"], ["green", "green", "green", "green"]) == (0, 0)


def test_mastermind_is_deterministic_by_seed_and_won_by_the_secret():
    a, b = mastermind.new(7), mastermind.new(7)
    assert a["secret"] == b["secret"] and len(a["secret"]) == 4
    st, text, outcome = mastermind.act(a, ["guess"] + a["secret"])
    assert outcome == "won" and "4 exact" in text


def test_mastermind_refuses_a_bad_colour_or_count():
    st = mastermind.new(1)
    with pytest.raises(_table.Illegal):
        mastermind.act(st, ["guess", "red", "blue", "green"])
    with pytest.raises(_table.Illegal):
        mastermind.act(st, ["guess", "red", "blue", "green", "teal"])
    st2, text, _ = mastermind.act(st, ["Red", "BLUE", "gre", "yel"])
    assert "red blue green yellow" in text


# ---------------------------------------------------------------- sokoban
def test_sokoban_level_one_is_won_in_two_moves():
    st = sokoban.new(0)
    assert st["level"] == 1
    st, text, outcome = sokoban.act(st, ["move", "right"])
    assert outcome is None and text == "Moved right."
    st, text, outcome = sokoban.act(st, ["right"])
    assert outcome == "won" and "pushed the box" in text
    assert st["grid"][1] == "#  @*#"


def test_sokoban_walls_undo_and_reset():
    st = sokoban.new(0)
    with pytest.raises(_table.Illegal):
        sokoban.act(st, ["move", "up"])
    st1, _, _ = sokoban.act(st, ["right"])
    st2, text, _ = sokoban.act(st1, ["undo"])
    assert st2["grid"] == st["grid"] and "Took back" in text
    st3, _, _ = sokoban.act(st1, ["reset"])
    assert st3["grid"] == st["start"] and st3["history"] == []


def test_every_sokoban_level_is_solvable():
    solutions = {
        0: ["right", "right"],
        1: ["right", "right", "right"],
        2: ["down", "right", "up"],
        3: ["left", "up", "right", "right", "down", "right", "right"],
        4: ["left", "up", "right", "up", "left"],
    }
    for seed, moves in solutions.items():
        st = sokoban.new(seed)
        outcome = None
        for m in moves:
            st, _, outcome = sokoban.act(st, [m])
        assert outcome == "won", (seed, st["grid"])


# ----------------------------------------------------------------- wordle
def test_wordle_scores_like_wordle():
    assert wordle.score("crane", "crane") == "====="
    assert wordle.score("crane", "nacre") == "~~~~="
    assert wordle.score("allee", "eagle") == "~~.~="
    assert wordle.score("crane", "xxxxx") == "....."


def test_wordle_is_won_by_the_word_and_refuses_non_words():
    st = wordle.new(3)
    st2, text, outcome = wordle.act(st, ["guess", st["secret"].upper()])
    assert outcome == "won" and "= = = = =" in text
    with pytest.raises(_table.Illegal):
        wordle.act(st, ["guess", "four"])
    with pytest.raises(_table.Illegal):
        wordle.act(st, ["guess", "12345"])


# -------------------------------------------------------------- the table
def test_the_table_opens_records_refuses_and_finishes():
    out = _table.open_game("sokoban", 0)
    assert out.startswith("Opened sokoban (seed 0).") and "WHAT I CAN DO NEXT" in out
    assert "PLAY: move up" in out and "PLAY: resign" in out
    text, outcome = _table.play("move up")
    assert outcome is None and text.startswith("A wall is there.") and "Legal:" in text
    text, outcome = _table.play("**move right**")
    assert outcome is None and text.startswith("Moved right.")
    text, outcome = _table.play("right")
    assert outcome == "won" and "pushed the box" in text and "GAME OVER: won." in text
    rows = _table.moves()
    assert [r["outcome"] for r in rows] == ["illegal", "ok", "won"]
    # n_moves on a taken move counts that move; on a refused one it does not
    assert rows[1]["action"] == "move right" and rows[1]["n_moves"] == 1
    assert rows[0]["n_moves"] == 0
    assert rows[2]["state_after"].count("*") == 1
    for k in ("game", "seed", "state_before", "legal", "ts", "prompt_version"):
        assert k in rows[0]
    assert _table.summary()["open"] is False and _table.summary()["outcome"] == "won"


def test_one_game_at_a_time_and_resign():
    _table.open_game("wordle", 1)
    again = _table.open_game("mastermind", 2)
    assert again.startswith("I am already playing wordle")
    text, outcome = _table.play("resign")
    assert outcome == "resigned"
    assert _table.open_game("mastermind", 2).startswith("Opened mastermind")


def test_the_state_text_is_short_enough_to_read_every_round():
    for game, seed in (("mastermind", 1), ("sokoban", 3), ("wordle", 2)):
        _table.open_game(game, seed, force=True)
        assert len(_table.status_text()) <= 700, game


def test_a_lost_game_ends_at_the_move_cap():
    _table.open_game("mastermind", 5)
    outcome = None
    for _ in range(10):
        _, outcome = _table.play("guess red red red red")
        if outcome:
            break
    assert outcome in ("lost", "won")


# -------------------------------------------------------------- the runner
def test_the_runner_plays_her_play_lines_and_stops_at_the_end():
    replies = iter(["PLAY: move right", "some prose first\n**PLAY: move right**"])
    prompts = []

    def ask(p):
        prompts.append(p)
        return next(replies)

    r = _runner.run_puzzle("sokoban", 0, ask, max_rounds=10)
    assert r["outcome"] == "won" and r["moves"] == 2 and r["illegal"] == 0
    assert r["rounds"] == 2 and "WHAT I CAN DO NEXT" in prompts[0]
    assert "PLAY: resign" in prompts[0]


def test_the_runner_feeds_back_a_refusal_and_counts_it():
    replies = iter(["PLAY: move up", "PLAY: move right\nPLAY: move right"])
    prompts = []
    r = _runner.run_puzzle("sokoban", 0, lambda p: (prompts.append(p) or next(replies)), max_rounds=5)
    assert r["outcome"] == "won" and r["illegal"] == 1
    assert "What I wrote last was not taken: A wall is there." in prompts[1]


def test_the_runner_gives_up_after_three_rounds_of_prose():
    r = _runner.run_puzzle("wordle", 1, lambda p: "I would rather talk.", max_rounds=10)
    assert r["outcome"] == "abandoned" and r["moves"] == 0


def test_actions_in_reads_only_play_lines():
    assert _runner.actions_in("PLAY: guess crane\nI think that is right.\n`PLAY: resign`") == ["guess crane", "resign"]
    assert _runner.actions_in("Let me play it safe.") == []


# ----------------------------------------------------------- the block
def test_the_block_offers_without_choosing(monkeypatch):
    monkeypatch.setattr(game_state, "_OFFER", os.path.join(_table.DIR, "table_offered.json"))
    assert game_state.block() == ""
    game_state.offer()
    b = game_state.block()
    assert b.startswith("THE GAME TABLE IS OPEN TO ME.")
    assert "mastermind, sokoban, wordle" in b and "Nobody has asked me for anything" in b
    _table.open_game("wordle", 1)
    assert game_state.block().startswith("I AM PLAYING WORDLE RIGHT NOW.")
    game_state.withdraw()
    _table.play("resign")
    assert game_state.block() == ""
