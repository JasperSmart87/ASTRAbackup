"""C3: the standing puzzle test.

A fixed set of puzzles, played through the runner she plays with live,
scored and recorded, so a model swap, a prompt change or an adapter can be
compared like with like. No model here: a solver that knows the answer
scores 1.0, one that only talks scores 0.0, and the record has the shape the
history needs.
"""
from __future__ import annotations

import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

bench = pytest.importorskip("tools.puzzle_bench")
_table = pytest.importorskip("astra_tools.games._table")
sokoban = pytest.importorskip("astra_tools.games.sokoban")

SOKOBAN = {1: ["right", "right"], 2: ["right", "right", "right"], 3: ["down", "right", "up"],
           4: ["left", "up", "right", "right", "down", "right", "right"],
           5: ["left", "up", "right", "up", "left"]}


def perfect_solver():
    """Reads the table and answers with the winning move."""
    plan = {"moves": []}

    def ask(prompt):
        st = _table.load() or {}
        game, state = st.get("game"), st.get("state") or {}
        if game == "mastermind":
            return "PLAY: guess " + " ".join(state["secret"])
        if game == "wordle":
            return "PLAY: guess " + state["secret"]
        if game == "sokoban":
            if not plan["moves"] or plan.get("level") != state.get("level"):
                plan["level"], plan["moves"] = state.get("level"), list(SOKOBAN[state["level"]])
            return "PLAY: move " + plan["moves"].pop(0)
        return "PLAY: resign"
    return ask


def test_a_solver_that_knows_the_answer_scores_one(tmp_path):
    puzzles = [{"game": "mastermind", "seed": 101}, {"game": "sokoban", "seed": 2},
               {"game": "wordle", "seed": 201}, {"game": "wordle", "seed": 903, "canary": True}]
    r = bench.run_bench(perfect_solver(), puzzles, work_dir=str(tmp_path / "work"))
    assert r["total"] == 1.0 and r["n"] == 3
    assert r["canary"] == 1.0 and r["n_canary"] == 1
    assert set(r["per_game"]) == {"mastermind", "sokoban", "wordle"}
    assert r["per_game"]["sokoban"]["mean_moves"] == 3.0
    assert all(row["illegal"] == 0 for row in r["rows"])
    assert _table.DIR != str(tmp_path / "work"), "the live table is put back"


def test_a_solver_that_only_talks_scores_zero(tmp_path):
    puzzles = [{"game": "wordle", "seed": 201}, {"game": "mastermind", "seed": 101}]
    r = bench.run_bench(lambda p: "I would rather talk about it.", puzzles,
                        work_dir=str(tmp_path / "work"))
    assert r["total"] == 0.0 and r["canary"] is None
    assert all(row["outcome"] == "abandoned" for row in r["rows"])


def test_illegal_moves_are_counted_in_the_rate(tmp_path):
    replies = iter(["PLAY: move up", "PLAY: move right", "PLAY: move right"])
    r = bench.run_bench(lambda p: next(replies), [{"game": "sokoban", "seed": 0}],
                        work_dir=str(tmp_path / "work"))
    assert r["total"] == 1.0
    assert r["per_game"]["sokoban"]["illegal_rate"] == round(1 / 3, 4)


def test_the_record_has_the_shape_the_history_needs(tmp_path):
    puzzles = [{"game": "wordle", "seed": 201}]
    r = bench.run_bench(perfect_solver(), puzzles, work_dir=str(tmp_path / "work"))
    sp, hp = str(tmp_path / "score.json"), str(tmp_path / "history.jsonl")
    p1 = bench.record(r, model="ministral-3-3b", prompt_version=1, score_path=sp, history_path=hp,
                      note="first")
    p2 = bench.record(r, model="ministral-3-3b", prompt_version=1, score_path=sp, history_path=hp)
    for k in ("model", "prompt_version", "date", "total", "canary", "n", "n_canary",
              "per_game", "seconds"):
        assert k in p1, k
    assert p1["note"] == "first" and "note" not in p2
    with io.open(sp, encoding="utf-8") as fh:
        assert json.load(fh)["total"] == 1.0
    with io.open(hp, encoding="utf-8") as fh:
        rows = [json.loads(ln) for ln in fh if ln.strip()]
    assert len(rows) == 2 and rows[0]["model"] == "ministral-3-3b"


def test_the_fixed_list_holds_and_the_canaries_are_marked(tmp_path, monkeypatch):
    # The source fallback bank is the contract; saved historical banks are data
    # and can carry old overlap, which the new dedicated fixtures refuse.
    monkeypatch.setattr(bench, "PUZZLES_JSON", str(tmp_path / "absent-bank.json"))
    puzzles = bench.load_puzzles()
    assert len(puzzles) == 30
    assert sum(1 for p in puzzles if p.get("canary")) == 5
    games = {p["game"] for p in puzzles}
    assert games == {"mastermind", "sokoban", "wordle"}
    assert bench.load_puzzles("no-such-file.json") == bench.DEFAULT_PUZZLES


def test_list_and_help_need_no_model(capsys, tmp_path, monkeypatch):
    monkeypatch.setattr(bench, "PUZZLES_JSON", str(tmp_path / "absent-bank.json"))
    assert bench.main(["--list", "--limit", "3"]) == 0
    out = capsys.readouterr().out
    assert out.count("seed") == 3 and "mastermind" in out
    assert bench.main([]) == 0
    assert "--score" in capsys.readouterr().out
