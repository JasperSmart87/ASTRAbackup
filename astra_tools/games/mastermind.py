"""Mastermind: four pegs, six colours, ten guesses. Every guess is answered
with how many pegs are the right colour in the right place, and how many
are the right colour in the wrong place. Inference from explicit feedback."""
from __future__ import annotations

import itertools
import random
from typing import Any, Dict, List, Optional, Tuple

from ._table import Illegal

NAME = "mastermind"
COLOURS = ("red", "blue", "green", "yellow", "orange", "purple")
MAX_MOVES = 10
RULES = ("MASTERMIND. A secret of 4 colours, repeats allowed, from: "
         + ", ".join(COLOURS) + ". I guess 4 colours; I am told how many are the "
         "right colour in the right place (exact) and how many are the right "
         "colour in the wrong place (moved). 10 guesses. "
         "There are 1296 codes and I cannot hold them in my head: "
         "PLAY: consider works out which ones still fit every answer I have "
         "been given, and costs me no guess.")


def new(seed: int) -> Dict[str, Any]:
    rng = random.Random(int(seed))
    return {"secret": [rng.choice(COLOURS) for _ in range(4)], "history": []}


def feedback(secret: List[str], guess: List[str]) -> Tuple[int, int]:
    exact = sum(1 for s, g in zip(secret, guess) if s == g)
    common = sum(min(secret.count(c), guess.count(c)) for c in COLOURS)
    return exact, common - exact


def legal(state: Dict[str, Any]) -> List[str]:
    return ["guess <colour> <colour> <colour> <colour>   (colours: " + ", ".join(COLOURS) + ")",
            "consider   (which codes still fit everything I have been told)"]


# ---------------------------------------------------- what still fits
def consistent(history: List[Dict[str, Any]]) -> List[Tuple[str, ...]]:
    """Every code that would have produced exactly the feedback so far.

    The secret is never read here: a code stays in only if scoring it
    against each past guess reproduces that guess's exact and moved
    numbers. This is the filtering she cannot hold in her head.
    """
    out = []
    for code in itertools.product(COLOURS, repeat=4):
        keep = True
        for h in history:
            if feedback(list(code), list(h["guess"])) != (int(h["exact"]), int(h["moved"])):
                keep = False
                break
        if keep:
            out.append(code)
    return out


def _splits(candidates: List[Tuple[str, ...]], guess: List[str]) -> int:
    """How many distinct answers this guess could come back with. More
    answers means it cuts the field into finer pieces."""
    return len({feedback(list(c), guess) for c in candidates})


def consider(state: Dict[str, Any], args: List[str]) -> str:
    """The field as it stands, and the guess that cuts it up best.

    I am told, I am not guessed for: the command is handed over and the
    choice of whether to use it stays mine.
    """
    cands = consistent(state["history"])
    n = len(cands)
    if not n:
        return ("Nothing fits everything I have been told, which means I have "
                "misread one of the answers. I start again from what I am sure of.")
    if n == 1:
        only = " ".join(cands[0])
        return ("Exactly one code fits everything I have been told: {}\n"
                "    PLAY: guess {}".format(only, only))
    from ._table import spread
    head = "{} code(s) still fit everything I have been told.".format(n)
    shown = spread(cands, 6)
    lines = [head,
             ("  They are:" if n <= 6 else
              "  Six of them, spread across the field -- any could be it:")]
    lines += ["    PLAY: guess " + " ".join(c) for c in shown]
    if n > 6:
        # Which of the survivors would tell me most. Capped: 1296 x 1296 is
        # not a thing to do on her time, and a spread of 60 is plenty.
        best = max(spread(cands, 60), key=lambda g: _splits(cands, list(g)))
        lines.append("  The one that cuts the field up most: {} ({} different "
                     "answers it could come back with).".format(
                         " ".join(best), _splits(cands, list(best))))
        lines.append("    PLAY: guess " + " ".join(best))
    lines.append("  Any of these lines is mine to take as it stands, and so is "
                 "one of my own. The choice is the part nothing does for me.")
    return "\n".join(lines)


def progress(state: Dict[str, Any]) -> float:
    """The best I have actually got: pegs in the right place, out of four.

    An earlier version of this read how far the FEEDBACK had narrowed the
    field, and a player guessing at random scored 1.000 on it -- any ten
    guesses narrow 1296 codes to nearly one whether or not the guesser
    understood any of it. That measured the game. This measures me.
    """
    if not state["history"]:
        return 0.0
    return max(int(h["exact"]) for h in state["history"]) / 4.0


def deduction(state: Dict[str, Any]) -> Optional[float]:
    """Of my guesses, how many were still possible when I made them.

    The question the bench exists to answer: did I use what I was told? A
    player guessing at random scores about 0.16 here; one who reads the
    answers scores 1.00. Measured per guess, so ten guesses give ten
    readings and a prompt change has something to move.
    """
    hist = state["history"]
    if not hist:
        return None
    used = 0
    for i, h in enumerate(hist):
        if tuple(h["guess"]) in set(consistent(hist[:i])):
            used += 1
    return used / float(len(hist))


def _colour(tok: str) -> str:
    t = tok.lower()
    if t in COLOURS:
        return t
    starts = [c for c in COLOURS if c.startswith(t)]
    if len(starts) == 1 and len(t) >= 2:
        return starts[0]
    raise Illegal(f"{tok!r} is not one of my colours ({', '.join(COLOURS)}).")


def act(state: Dict[str, Any], tokens: List[str]):
    verb = tokens[0].lower()
    args = tokens[1:]
    if verb != "guess":
        if verb in COLOURS or any(c.startswith(verb) for c in COLOURS):
            args = tokens  # she wrote the colours without the word
        else:
            raise Illegal(f"{verb!r} is not a move here.")
    if len(args) != 4:
        raise Illegal(f"A guess is exactly 4 colours; I gave {len(args)}.")
    guess = [_colour(t) for t in args]
    # A LEGAL repeat. A refused one has been named since 2026-09-02; live
    # 2026-09-04 05:25 I played ten guesses in three seconds and lost on
    # move 10, the same four colours as move 6. It is taken -- my move --
    # and it says so, because a guess I have made tells me nothing new.
    note = ""
    for _i, _h in enumerate(state["history"], 1):
        if list(_h.get("guess") or []) == guess:
            note = (f"Same as guess {_i}, which already told me {_h.get('exact')} exact, "
                    f"{_h.get('moved')} moved. ")
            break
    exact, moved = feedback(state["secret"], guess)
    hist = list(state["history"]) + [{"guess": guess, "exact": exact, "moved": moved}]
    st = {"secret": state["secret"], "history": hist}
    text = note + f"Guess {len(hist)}: {' '.join(guess)} -> {exact} exact, {moved} moved."
    if exact == 4:
        return st, text + " That is the secret.", "won"
    if len(hist) >= MAX_MOVES:
        return st, text + f" No guesses left. The secret was {' '.join(state['secret'])}.", "lost"
    return st, text, None


def render(state: Dict[str, Any]) -> str:
    if not state["history"]:
        return "No guesses yet."
    return "\n".join(f"  {i + 1}. {' '.join(h['guess'])} -> {h['exact']} exact, {h['moved']} moved"
                     for i, h in enumerate(state["history"]))
