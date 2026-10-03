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
        assert len(_table.status_text()) <= 900, game


def test_every_game_names_the_tool_in_its_own_rules():
    """Being ON the menu is not being told. The looks in one run went
    wordle 83, sokoban 3, mastermind 0 -- and only Wordle's RULES line
    named consider. The rules are read every round, above the board; the
    menu is a list below it."""
    for game in _table.GAMES:
        mod = _table._module(game)
        assert "PLAY: consider" in mod.RULES, game
        assert "costs me no" in mod.RULES, game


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

# ------------------------------------------------------- consider (C2b)
# She can state the rules and cannot hold 1296 codes in her head to filter
# them. That is enumeration, not reasoning, and enumeration is what a
# machine is for. Same law as the brush's consider: it works out the field
# and hands her the command; it does not play for her.
def test_consider_never_says_the_secret():
    """It filters using only the feedback she has already been given."""
    for game, seed in (("mastermind", 77), ("mastermind", 3), ("wordle", 55), ("wordle", 9)):
        _table.open_game(game, seed, force=True)
        st = _table.load()["state"]
        secret = " ".join(st["secret"]) if isinstance(st["secret"], list) else st["secret"]
        said, outcome = _table.play("consider")
        assert outcome is None
        assert secret.lower() not in said.lower(), (game, seed, secret)


def test_consider_costs_no_move_and_changes_nothing():
    _table.open_game("mastermind", 101)
    before = _table.load()["state"]
    for _ in range(3):
        _table.play("consider")
    st = _table.load()
    assert st["moves"] == [] and st["state"] == before
    assert st["outcome"] is None
    rows = [r for r in _table.moves() if r["outcome"] == "considered"]
    assert len(rows) == 3, "a look is still recorded"
    assert rows[0]["state_before"] == rows[0]["state_after"]


def test_consider_is_offered_in_the_menu_of_every_game():
    for game in _table.GAMES:
        _table.open_game(game, 1, force=True)
        assert any(a.startswith("consider") for a in _table.legal(_table.load())), game
        assert "PLAY: consider" in _table.status_text(), game


def test_mastermind_consider_narrows_the_field_as_she_learns():
    _table.open_game("mastermind", 101)
    assert "1296 code(s) still fit" in _table.play("consider")[0]
    assert _table.progress() == 0.0
    _table.play("guess red blue green yellow")
    said = _table.play("consider")[0]
    n = int(said.split()[0])
    assert 1 <= n < 1296, said
    assert 0.0 < _table.progress() < 1.0
    assert "PLAY: guess " in said and "The choice is the part nothing does for me." in said


def test_mastermind_consider_names_the_one_code_when_one_is_left():
    st = mastermind.new(5)
    secret = st["secret"]
    # every code but the secret ruled out: score the secret against itself
    st["history"] = [{"guess": list(secret), "exact": 4, "moved": 0}]
    assert mastermind.consistent(st["history"]) == [tuple(secret)]
    said = mastermind.consider(st, [])
    assert said.startswith("Exactly one code fits")
    assert "PLAY: guess " + " ".join(secret) in said
    assert mastermind.progress(st) == 1.0


def test_wordle_consider_filters_the_word_list():
    _table.open_game("wordle", 201, force=True)
    _table.play("guess crane")
    said = _table.play("consider")[0]
    n = int(said.split()[0])
    assert 1 <= n < len(wordle.WORDS), said
    for w in wordle.consistent(_table.load()["state"]["history"]):
        assert len(w) == 5 and w in wordle.WORDS


def test_any_five_letter_word_is_a_legal_guess():
    """My list is the ANSWERS, not the vocabulary. Refusing crane, adobe and
    aroma because they are not in it would be a vocabulary test she was
    never given -- measured 2026-09-02, 8% of her guesses were in the list."""
    for w in ("crane", "adobe", "aroma", "brick"):
        assert w not in wordle.WORDS, w
        st, text, _ = wordle.act(wordle.new(201), ["guess", w])
        assert st["history"][0]["guess"] == w and w.upper() in text
    with pytest.raises(_table.Illegal):
        wordle.act(wordle.new(201), ["guess", "crunch"])


def test_wordle_deduction_does_not_punish_a_probing_guess():
    """A guess that CANNOT be the answer is often the best move on the
    board: it splits the field. An earlier version of this asked whether the
    guess was still possible and scored good play as failure. It asks now
    whether the guess respected what she was shown, which no strategy
    contradicts."""
    st = wordle.new(201)
    st, _, _ = wordle.act(st, ["guess", "crane"])
    hist = st["history"]
    cands = set(wordle.consistent(hist))
    probe = next(w for w in wordle.WORDS
                 if w not in cands and wordle.respects(w, hist))
    st2, _, _ = wordle.act(dict(st), ["guess", probe])
    assert wordle.deduction(st2) == 1.0, probe


def test_wordle_deduction_catches_a_guess_that_ignores_the_marks():
    st = wordle.new(201)
    st, _, _ = wordle.act(st, ["guess", "crane"])
    fixed, absent = wordle._shown(st["history"])
    assert absent, "crane should rule some letters out on this seed"
    bad = next(w for w in wordle.WORDS if any(ch in absent for ch in w))
    st2, _, _ = wordle.act(dict(st), ["guess", bad])
    assert wordle.deduction(st2) == 0.0, (bad, absent)
    assert wordle.deduction(wordle.new(201)) is None, "one guess says nothing"


def test_sokoban_consider_says_which_moves_the_board_takes():
    _table.open_game("sokoban", 0, force=True)
    said = _table.play("consider")[0]
    assert "0 box(es) home, 1 still to place." in said
    assert "up    refused: a wall" in said and "right a step" in said
    assert "PLAY: move right" in said
    assert "The choice is the part nothing does for me." in said


def test_sokoban_consider_warns_before_a_push_that_kills_the_level():
    """A box in a corner off a goal can never move again, and nothing on
    the board says so until much later."""
    st = {"level": 9, "history": [],
          "grid": ["#####",
                   "#@$ #",
                   "#  .#",
                   "#####"],
          "start": []}
    said = sokoban.consider(st, [])
    assert "corner it can never leave" in said and "this loses the level" in said
    assert "right would end the level without ending the game." in said
    assert sokoban.progress(st) == 0.0


def test_progress_reads_boxes_home_in_sokoban():
    _table.open_game("sokoban", 0, force=True)
    assert _table.progress() == 0.0
    _table.play("move right")
    assert _table.progress() == 0.0
    _table.play("move right")
    assert _table.progress() == 1.0 and _table.load()["outcome"] == "won"


def test_a_game_that_is_won_is_all_the_way_through():
    _table.open_game("wordle", 3, force=True)
    _table.play("guess " + _table.load()["state"]["secret"])
    assert _table.load()["outcome"] == "won"
    assert _table.progress() == 1.0
    assert _table.summary()["progress"] == 1.0


def test_the_runner_counts_what_she_looked_at():
    replies = iter(["PLAY: consider", "PLAY: move right", "PLAY: move right"])
    r = _runner.run_puzzle("sokoban", 0, lambda p: next(replies), max_rounds=6)
    assert r["outcome"] == "won" and r["considered"] == 1
    assert r["moves"] == 2, "the look did not cost her a move"


def test_both_tails_tell_her_the_look_is_free():
    assert "costs me no move" in _runner.TAIL_THINK
    assert "costs me no move" in _runner.TAIL

# ------------------------------------------- the numbers the bench trusts
# The first progress metric read how far the FEEDBACK had narrowed the
# field. It passed every test written for it, and a player guessing at
# random scored 1.000 on it, because any ten guesses narrow 1296 codes
# whether or not the guesser understood a word. The lesson is the test
# below: a measure of her is worth nothing until something that cannot
# reason has been made to sit it.
def _play(mod, seed, n, pick):
    st = mod.new(seed)
    for _ in range(n):
        cands = mod.consistent(st["history"])
        g = pick(cands, mod)
        st, _, out = mod.act(st, (["guess"] + g) if mod is mastermind else ["guess", g])
        if out == "won":
            break
    return mod.progress(st), mod.deduction(st)


def test_a_random_player_does_not_score_well():
    import random
    rng = random.Random(7)
    for mod, seeds, n in ((mastermind, range(101, 107), 10), (wordle, range(201, 207), 6)):
        def rand(c, m, _rng=rng):
            return ([_rng.choice(m.COLOURS) for _ in range(4)] if m is mastermind
                    else _rng.choice(m.WORDS))
        got = [_play(mod, s, n, rand) for s in seeds]
        prog = sum(g[0] for g in got) / len(got)
        vals = [g[1] for g in got if g[1] is not None]
        ded = sum(vals) / len(vals)
        assert ded < 0.4, (mod.NAME, "deduction", ded)
        assert prog < 0.75, (mod.NAME, "progress", prog)


def test_a_player_who_reads_the_answers_scores_top_marks():
    def reader(c, m):
        return (list(c[0]) if m is mastermind else c[0]) if c else None
    for mod, seeds, n in ((mastermind, range(101, 107), 10), (wordle, range(201, 207), 6)):
        got = [_play(mod, s, n, reader) for s in seeds]
        assert all(g[0] == 1.0 for g in got), (mod.NAME, "progress", got)
        assert all(g[1] in (1.0, None) for g in got), (mod.NAME, "deduction", got)


def test_progress_is_what_she_actually_got():
    st = mastermind.new(11)
    assert mastermind.progress(st) == 0.0
    st["history"] = [{"guess": ["red"] * 4, "exact": 2, "moved": 0},
                     {"guess": ["blue"] * 4, "exact": 1, "moved": 0}]
    assert mastermind.progress(st) == 0.5, "the best I got, not the last"
    w = wordle.new(11)
    assert wordle.progress(w) == 0.0
    w["history"] = [{"guess": "crane", "marks": "==..."},
                    {"guess": "steal", "marks": "=...."}]
    assert wordle.progress(w) == 0.4


def test_deduction_counts_the_guess_against_what_she_knew_then():
    """Each guess is judged against what the answers had already ruled out
    by the time she made it -- not against the finished game."""
    import itertools
    st = mastermind.new(11)
    assert mastermind.deduction(st) is None, "no guesses, nothing to say"
    first = ["red", "blue", "green", "yellow"]
    st, _, _ = mastermind.act(st, ["guess"] + first)
    assert mastermind.deduction(st) == 1.0, "the first guess is always possible"

    still = set(mastermind.consistent(st["history"]))
    impossible = next(list(c) for c in itertools.product(mastermind.COLOURS, repeat=4)
                      if c not in still)
    st, _, _ = mastermind.act(st, ["guess"] + impossible)
    assert mastermind.deduction(st) == 0.5, "one of two guesses used what I was told"

    good = next(list(c) for c in mastermind.consistent(st["history"][:2]))
    st, _, _ = mastermind.act(st, ["guess"] + good)
    assert round(mastermind.deduction(st), 4) == round(2 / 3, 4)


def test_sokoban_says_plainly_that_it_cannot_measure_deduction():
    st = sokoban.new(0)
    assert sokoban.deduction(st) is None
    _table.open_game("sokoban", 0, force=True)
    assert _table.deduction() is None
    _table.open_game("mastermind", 1, force=True)
    assert _table.deduction() is None, "no guesses yet"
    _table.play("guess red blue green yellow")
    assert _table.deduction() == 1.0

# ----------------------------------------- a look she cannot read is nothing
# She called consider 160 times across ten Wordle games on 2026-09-02 and
# saw the answer none of them: the runner carried only refusals into her
# next prompt, and the tool's own words went to the transcript, which only
# I read. A tool whose answer never arrives is not a tool.
def test_what_she_found_when_she_looked_reaches_her():
    seen = []
    replies = iter(["PLAY: consider", "PLAY: guess about"])

    def ask(p):
        seen.append(p)
        return next(replies, "PLAY: resign")

    _runner.run_puzzle("wordle", 201, ask, max_rounds=4)
    assert len(seen) >= 2
    after = seen[1]
    assert "What I found when I looked:" in after
    assert "word(s) still fit every letter I have been shown" in after
    assert "mine to take as it stands" in after


def test_a_refusal_and_a_look_both_come_back_in_the_same_round():
    seen = []
    replies = iter(["PLAY: guess crunch\nPLAY: consider", "PLAY: guess about"])

    def ask(p):
        seen.append(p)
        return next(replies, "PLAY: resign")

    _runner.run_puzzle("wordle", 201, ask, max_rounds=4)
    after = seen[1]
    assert "was not taken" in after and "What I found when I looked:" in after


def test_a_look_costs_no_round_and_circling_still_ends():
    """A look costs no move, which is what she is told, and it cost a round,
    which is the budget that actually runs out: sixteen looks inside thirty
    rounds left her 3.3 guesses in a six-guess game."""
    asks = []

    def only_looks(p):
        asks.append(p)
        return "PLAY: consider"

    r = _runner.run_puzzle("wordle", 201, only_looks, max_rounds=3)
    assert r["moves"] == 0
    assert r["considered"] > 3, "looking is cheap"
    assert len(asks) < 40, "but circling still ends"

    replies = iter(["PLAY: consider", "PLAY: consider", "PLAY: guess about",
                    "PLAY: consider", "PLAY: guess above"])
    r2 = _runner.run_puzzle("wordle", 201, lambda p: next(replies, "PLAY: resign"),
                            max_rounds=3)
    assert r2["considered"] == 3 and r2["moves"] >= 2, r2

# --------------------------------------- a refusal with no memory of its own
# crunch 69 times in one run of ten games, cradle 26, crumble 13. Every
# refusal explained that the word was not five letters, and every one told
# her as if it were the first time. What she needed was not "this is wrong",
# which she had, but "you have already tried this".
def test_a_refusal_says_when_she_has_written_it_before():
    _table.open_game("wordle", 201, force=True)
    first = _table.play("crunch")[0].splitlines()[0]
    assert "not a five-letter word" in first
    assert "times now" not in first, "the first time is not a repeat"

    second = _table.play("crunch")[0].splitlines()[0]
    assert second.startswith("I have written 'crunch' 2 times now")
    assert "refused every time" in second
    assert "not a five-letter word" in second, "it still says what is wrong"


def test_the_third_try_names_the_way_out():
    _table.open_game("wordle", 201, force=True)
    for _ in range(2):
        _table.play("crunch")
    third = _table.play("crunch")[0].splitlines()[0]
    assert "3 times now" in third
    assert "PLAY: consider" in third and "costs me no move" in third


def test_the_note_is_on_the_first_line_because_that_is_all_she_is_shown():
    """The runner carries only the first line of a refusal into her next
    prompt, so a note on line two would never arrive."""
    _table.open_game("wordle", 201, force=True)
    _table.play("crunch")
    text = _table.play("crunch")[0]
    assert "times now" in text.splitlines()[0]

    seen = []
    replies = iter(["PLAY: guess crunch", "PLAY: guess crunch", "PLAY: guess about"])
    _table.open_game("wordle", 201, force=True)

    def ask(p):
        seen.append(p)
        return next(replies, "PLAY: resign")

    _runner.run_puzzle("wordle", 201, ask, max_rounds=4)
    assert any("2 times now" in p for p in seen), "the count reached her"


def test_each_action_is_counted_on_its_own_and_a_new_game_forgets():
    _table.open_game("wordle", 201, force=True)
    _table.play("crunch")
    _table.play("crunch")
    assert "times now" not in _table.play("crispy")[0].splitlines()[0]
    _table.open_game("wordle", 202, force=True)
    assert "times now" not in _table.play("crunch")[0].splitlines()[0]


def test_a_legal_move_is_never_called_a_repeat():
    _table.open_game("sokoban", 0, force=True)
    for _ in range(3):
        text, _ = _table.play("move up")   # a wall: refused every time
    assert "3 times now" in text
    ok, _ = _table.play("move right")
    assert "times now" not in ok and ok.startswith("Moved right")

# --------------------------------- a sample that is not spread is misleading
# Both games held candidates in sorted order and showed the first few, so
# Mastermind offered three codes differing in one peg out of 252 ("red red
# red blue; red red red green; red red blue red") and Wordle offered the
# letter A. That is not an absent picture of the field, it is a wrong one.
def test_spread_takes_from_across_a_list_not_the_front():
    assert _table.spread(list(range(100)), 6) == [0, 16, 33, 50, 66, 83]
    assert _table.spread([1, 2, 3], 6) == [1, 2, 3], "a short list is given whole"
    assert _table.spread([], 6) == []
    assert len(_table.spread(list(range(1296)), 6)) == 6


def test_the_sample_is_spread_across_the_field():
    _table.open_game("mastermind", 101, force=True)
    _table.play("guess red blue green yellow")
    shown = [ln.split("PLAY: guess ")[1] for ln in _table.play("consider")[0].splitlines()
             if "PLAY: guess " in ln]
    assert len(shown) >= 6
    firsts = {c.split()[0] for c in shown[:6]}
    assert len(firsts) >= 3, ("all alike: " + str(shown[:6]))


def test_consider_hands_over_lines_she_can_use():
    """Wordle's help was a list of words she recognises; Mastermind's was
    one recommendation out of 1296 that she had to take on trust. Naming
    the tool took her Mastermind looks from 0 to 9 and she still solved
    0/10, so both now hand over the same shape: lines to copy."""
    for game, seed in (("mastermind", 101), ("wordle", 201)):
        _table.open_game(game, seed, force=True)
        _table.play("guess " + ("red blue green yellow" if game == "mastermind" else "crane"))
        said = _table.play("consider")[0]
        lines = [ln for ln in said.splitlines() if ln.strip().startswith("PLAY: guess ")]
        assert len(lines) >= 6, (game, said)
        assert "any could be it" in said, game
        # The closing line must leave the choice with her WITHOUT telling her
        # to deviate. "This is the field, not my move. I choose." did the
        # second: watched live, she was handed two codes, one of them the
        # answer, and wrote a third. The law is that the tool must not
        # choose, never that she must not accept.
        tail = said.rstrip().splitlines()[-1]
        assert "mine to take as it stands" in tail, game
        assert "one of my own" in tail, game
        assert "not my move" not in said, game


def test_every_line_it_offers_is_a_move_the_game_takes():
    """It hands over commands, so they had better be legal ones."""
    for game, seed, opener in (("mastermind", 101, "guess red blue green yellow"),
                               ("wordle", 201, "guess crane")):
        _table.open_game(game, seed, force=True)
        _table.play(opener)
        said = _table.play("consider")[0]
        offers = [ln.strip()[len("PLAY: "):] for ln in said.splitlines()
                  if ln.strip().startswith("PLAY: guess ")]
        for offer in offers:
            _table.open_game(game, seed, force=True)
            _table.play(opener)
            text, _ = _table.play(offer)
            assert "Legal:" not in text, (game, offer, text[:90])

def test_a_bare_one_word_action_is_not_dropped_in_silence():
    """She wrote `consider` with no PLAY prefix and it matched nothing, so
    nothing ran and nothing was said -- she had to reach twice for one
    look. These four words are unambiguous; nothing else in any game is a
    single word."""
    for w in ("consider", "resign", "undo", "reset"):
        assert _runner.actions_in(w) == [w], w
        assert _runner.actions_in("**%s**" % w) == [w], w
    assert _runner.actions_in("I would consider that") == []
    assert _runner.actions_in("Let me reset my thinking about this") == []


def test_the_system_lines_say_a_handed_line_is_a_move_like_any_other():
    """The system line said "one of the moves under WHAT I CAN DO NEXT",
    and the menu holds the TEMPLATE. So she filled the template in with
    fresh colours while two candidates sat in front of her. She was
    obeying me."""
    for s in (_runner.SYSTEM, _runner.SYSTEM_THINK):
        assert "handed candidates" in s
        assert "a move like any other" in s

