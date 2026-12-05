"""Source bank separation is not evidence of fresh human/model exposure."""
import json

import pytest

from tools import puzzle_bench as bench
from astra_tools.games import mastermind, sokoban, wordle

GAMES = {"mastermind": mastermind, "sokoban": sokoban, "wordle": wordle}


def identity(row):
    return row["game"], json.dumps(GAMES[row["game"]].new(row["seed"]), sort_keys=True)


def test_defaults_have_distinct_actual_main_and_canary_puzzles():
    main = {identity(row) for row in bench.DEFAULT_PUZZLES if not row.get("canary")}
    canary = [identity(row) for row in bench.DEFAULT_PUZZLES if row.get("canary")]
    assert len(canary) == 5
    assert len(set(canary)) == 5
    assert not main.intersection(canary)


@pytest.mark.parametrize("alias", [2, 7, 12])
def test_configured_same_board_canary_is_refused_without_rewriting_file(tmp_path, alias):
    path = tmp_path / "bank.json"
    raw = json.dumps([{"game": "sokoban", "seed": 2},
                      {"game": "sokoban", "seed": alias, "canary": True}])
    path.write_text(raw)
    with pytest.raises(ValueError, match="overlap"):
        bench.load_puzzles(str(path))
    assert path.read_text() == raw


def test_benchmark_refuses_overlap_before_opening_table_or_calling_model(tmp_path, monkeypatch):
    from astra_tools.games import _table
    def forbidden(*args, **kwargs):
        raise AssertionError("Fixture bank must be refused before any effects")
    monkeypatch.setattr(_table, "open_game", forbidden)
    before = _table.DIR
    with pytest.raises(ValueError, match="overlap"):
        bench.run_bench(forbidden, [{"game": "sokoban", "seed": 0},
                        {"game": "sokoban", "seed": 5, "canary": True}],
                        work_dir=str(tmp_path))
    assert _table.DIR == before


def test_unknown_exposure_is_preserved_in_new_report(tmp_path):
    result = bench.score_rows([{"game": "mastermind", "seed": 901,
                               "canary": True, "solved": True}])
    assert result["canary_exposure"] == "unknown"
    recorded = bench.record(result, "fixture only", 1,
                            score_path=str(tmp_path / "score.json"),
                            history_path=str(tmp_path / "history.jsonl"))
    assert recorded["canary_exposure"] == "unknown"
    assert "prior experience" in recorded["canary_scope"]


def test_cli_overlap_refuses_with_clear_non_success_without_rewriting(tmp_path, monkeypatch, capsys):
    path = tmp_path / "historical-bank.json"
    text = json.dumps([{"game": "sokoban", "seed": 0},
                       {"game": "sokoban", "seed": 5, "canary": True}])
    path.write_text(text)
    monkeypatch.setattr(bench, "PUZZLES_JSON", str(path))
    assert bench.main(["--list"]) == 2
    assert "REFUSED puzzle bank" in capsys.readouterr().err
    assert path.read_text() == text
