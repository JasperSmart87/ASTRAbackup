"""The loop closes: she reads her own record and what she takes reaches her.

    she plays  ->  it is recorded  ->  she reads the record  ->  she names
    one thing  ->  that reaches her next game  ->  the bench says whether
    she was right

Built on _humour_reflection: read her own record, ask her in her own words,
take one tagged line, write it. No code is modified and nothing is applied
on her behalf. What she changes is what she tells herself.

The write path has existed since this morning and nothing read one back,
which made a lesson a diary. Both halves are here.
"""
from __future__ import annotations

import io
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

dream = pytest.importorskip("dream")
gr = pytest.importorskip("game_record")
noted = pytest.importorskip("noted")
_table = pytest.importorskip("astra_tools.games._table")


class _LLM:
    def __init__(self, reply):
        self.reply, self.prompt, self.system, self.asked = reply, None, None, 0

    def query(self, prompt, system=None, max_tokens=None, allow_type_fallback=True, **kw):
        self.prompt, self.system, self.asked = prompt, system, self.asked + 1
        return self.reply


def _scored(tmp_path, rows):
    """Bench runs on her record: (note, solved, deduction)."""
    with io.open(str(tmp_path / "history.jsonl"), "w", encoding="utf-8") as fh:
        for note, total, ded in rows:
            fh.write(json.dumps({"note": note, "total": total, "deduction": ded,
                                 "think": False, "progress": 0.5, "canary": 0.0,
                                 "n": 25, "n_canary": 5, "per_game": {},
                                 "date": "2026-09-02", "seconds": 1.0}) + chr(10))


def _her(reply):
    d = dream.Subconscious.__new__(dream.Subconscious)
    d.brain = type("_B", (), {"llm": _LLM(reply)})()
    return d


@pytest.fixture
def table(tmp_path, monkeypatch):
    """Her record and her marker, nowhere near the real ones."""
    monkeypatch.setenv("ASTRA_PLAYING_REFLECTION", "1")
    monkeypatch.setattr(noted, "PATH", str(tmp_path / "noted.jsonl"))
    monkeypatch.setattr(gr, "MOVES_MINE", str(tmp_path / "mine.jsonl"))
    monkeypatch.setattr(gr, "MOVES_BENCH", str(tmp_path / "bench.jsonl"))
    monkeypatch.setattr(gr, "HISTORY", str(tmp_path / "history.jsonl"))
    monkeypatch.setattr(_table, "DIR", str(tmp_path / "games"))
    monkeypatch.setattr(dream, "PLAYING_MARK", str(tmp_path / "reflected.json"))
    with io.open(str(tmp_path / "bench.jsonl"), "w", encoding="utf-8") as fh:
        for i in range(60):
            fh.write(json.dumps({"game": "wordle", "action": "crunch",
                                 "outcome": "illegal", "seed": 1}) + "\n")
    return tmp_path


def test_she_reads_her_record_and_keeps_one_line(table):
    d = _her("KEEP: wordle | Check the length is five before I write a word.")
    d._playing_reflection()
    rows = noted.rows()
    assert len(rows) == 1
    assert rows[0]["about"] == "game:wordle" and rows[0]["source"] == "reflection"
    assert rows[0]["fact"].startswith("Check the length")


def test_what_she_was_asked_carries_the_error_bars(table):
    _scored(table, [("first", 0.08, 0.06), ("now", 0.36, 0.44)])
    d = _her("NOTHING")
    d._playing_reflection()
    p = d.brain.llm.prompt
    assert "My own record at the table" in p
    assert "When NOTHING changes" in p, "she is shown the noise before any change"
    assert "Real, and better." in p, "and what rose past it"
    assert "a change smaller than the noise is not a change" in p
    assert "NOTHING is a real answer" in d.brain.llm.system


def test_with_nothing_scored_yet_there_is_no_noise_to_warn_about(table):
    """No scored run means no number she could misread, so the reading
    gives counts and fixations and claims nothing about a trend."""
    d = _her("NOTHING")
    d._playing_reflection()
    p = d.brain.llm.prompt
    assert "When NOTHING changes" not in p
    assert "moves on record" in p


def test_nothing_is_an_answer_and_keeps_nothing(table):
    for reply in ("NOTHING", "Nothing stands out to me tonight.",
                  "I read it and I am not sure yet."):
        d = _her(reply)
        d._playing_reflection()
    assert noted.rows() == []


def test_a_game_she_does_not_have_is_not_kept(table):
    d = _her("KEEP: chess | Open with the queen's gambit.")
    d._playing_reflection()
    assert noted.rows() == []


def test_the_ask_names_her_games_instead_of_saying_game(table):
    """Live 2026-09-03: the reflection fired for the first time and she
    wrote KEEP: **first game**. The ask said "KEEP: <game>" and never said
    what the games ARE, so the guard was right and the ask was wrong. The
    same fault I spent the evening fixing in Wordle: a vocabulary that is
    not stated is not a rule."""
    d = _her("NOTHING")
    d._playing_reflection()
    p = d.brain.llm.prompt
    assert "the game must be one of: mastermind, sokoban, wordle" in p
    assert "KEEP: <game>" not in p, "the placeholder told her nothing"
    assert "KEEP: mastermind | " in p


def test_a_rejected_lesson_leaves_its_words_in_the_log(table, capsys):
    """Her lesson went nowhere and left no trace of what she had worked
    out. The label was logged; the thought was not.

    Read from stdout, not caplog: her DREAM logger writes through its own
    handler and does not propagate to pytest's."""
    d = _her("KEEP: **first game** | Check the length before I write a word.")
    d._playing_reflection()
    said = capsys.readouterr().out
    assert "is not one of my games" in said
    assert "mastermind, sokoban, wordle" in said, "and what the legal ones are"
    assert "Check the length before I write a word." in said
    assert noted.rows() == []


def test_a_line_without_the_form_is_not_kept(table):
    d = _her("KEEP: I should probably be more careful about word lengths")
    d._playing_reflection()
    assert noted.rows() == []


def test_a_stand_in_reply_keeps_nothing(table):
    import llm as llm_mod
    d = _her(llm_mod.OFFLINE_REPLY)
    d._playing_reflection()
    assert noted.rows() == []


def test_too_few_moves_is_a_superstition_not_a_diagnosis(table, monkeypatch):
    """A diagnosis drawn from a handful of moves is a superstition, and a
    loop that manufactures those is worse than no loop."""
    with io.open(str(table / "bench.jsonl"), "w", encoding="utf-8") as fh:
        for _ in range(5):
            fh.write(json.dumps({"game": "wordle", "action": "crunch",
                                 "outcome": "illegal"}) + "\n")
    d = _her("KEEP: wordle | Something.")
    d._playing_reflection()
    assert d.brain.llm.asked == 0, "she was not even asked"
    assert noted.rows() == []


def test_it_does_not_become_a_tic(table):
    d = _her("KEEP: wordle | Check the length first.")
    d._playing_reflection()
    assert d.brain.llm.asked == 1
    d2 = _her("KEEP: wordle | Something else entirely.")
    d2._playing_reflection()
    assert d2.brain.llm.asked == 0, "asked again inside the interval"
    assert len(noted.rows()) == 1


def test_with_the_flag_off_she_is_not_asked(table, monkeypatch):
    monkeypatch.setenv("ASTRA_PLAYING_REFLECTION", "0")
    d = _her("KEEP: wordle | Check the length first.")
    d._playing_reflection()
    assert d.brain.llm.asked == 0 and noted.rows() == []


# ------------------------------------------- and it reaches the next game
def test_what_she_kept_reaches_the_table_she_kept_it_about(table):
    noted.keep("game:wordle", "Check the length is five before I write a word.",
               source="reflection")
    noted.keep("game:mastermind", "Take one of the codes I am handed.",
               source="reflection")
    _table.open_game("wordle", 201, force=True)
    said = _table.status_text()
    assert "What I kept about wordle:" in said
    assert "Check the length is five" in said
    assert "Take one of the codes" not in said, "another table's lesson is not context"
    _table.open_game("mastermind", 101, force=True)
    assert "Take one of the codes" in _table.status_text()


def test_a_table_with_nothing_kept_says_nothing(table):
    _table.open_game("sokoban", 0, force=True)
    assert "What I kept" not in _table.status_text()


def test_the_lesson_is_capped_so_it_cannot_crowd_out_the_board(table):
    noted.keep("game:wordle", "x" * 400, source="reflection")
    _table.open_game("wordle", 201, force=True)
    said = _table.status_text()
    line = [ln for ln in said.splitlines() if ln.strip().startswith("x")][0]
    assert len(line.strip()) <= 90
    assert len(said) <= 900, "the round prompt still fits"


def test_her_free_time_calls_it_beside_the_other_reflections():
    """_pursue_hobby is the free-time path -- where the consent question,
    the person reflection and the humour reflection already live. This is
    a thing she does when nothing is asked of her, which is the point."""
    import inspect
    src = inspect.getsource(dream.Subconscious._pursue_hobby)
    assert "_playing_reflection()" in src
    assert "[PLAYING] reflection skipped" in src
    assert src.index("_humour_reflection()") < src.index("_playing_reflection()")


def test_the_marker_can_be_pointed_somewhere_else(tmp_path, monkeypatch):
    """A path a test cannot move is a path a test writes to for real: the
    first version was built inline from __file__ and mine wrote into her
    live astra_workspace before I noticed."""
    assert dream.PLAYING_MARK.endswith("reflected.json")
    monkeypatch.setattr(dream, "PLAYING_MARK", str(tmp_path / "elsewhere.json"))
    import inspect
    assert "_mark = PLAYING_MARK" in inspect.getsource(
        dream.Subconscious._playing_reflection)
