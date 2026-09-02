"""Mastermind: four pegs, six colours, ten guesses. Every guess is answered
with how many pegs are the right colour in the right place, and how many
are the right colour in the wrong place. Inference from explicit feedback."""
from __future__ import annotations

import random
from typing import Any, Dict, List, Tuple

from ._table import Illegal

NAME = "mastermind"
COLOURS = ("red", "blue", "green", "yellow", "orange", "purple")
MAX_MOVES = 10
RULES = ("MASTERMIND. A secret of 4 colours, repeats allowed, from: "
         + ", ".join(COLOURS) + ". I guess 4 colours; I am told how many are the "
         "right colour in the right place (exact) and how many are the right "
         "colour in the wrong place (moved). 10 guesses.")


def new(seed: int) -> Dict[str, Any]:
    rng = random.Random(int(seed))
    return {"secret": [rng.choice(COLOURS) for _ in range(4)], "history": []}


def feedback(secret: List[str], guess: List[str]) -> Tuple[int, int]:
    exact = sum(1 for s, g in zip(secret, guess) if s == g)
    common = sum(min(secret.count(c), guess.count(c)) for c in COLOURS)
    return exact, common - exact


def legal(state: Dict[str, Any]) -> List[str]:
    return ["guess <colour> <colour> <colour> <colour>   (colours: " + ", ".join(COLOURS) + ")"]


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
    exact, moved = feedback(state["secret"], guess)
    hist = list(state["history"]) + [{"guess": guess, "exact": exact, "moved": moved}]
    st = {"secret": state["secret"], "history": hist}
    text = f"Guess {len(hist)}: {' '.join(guess)} -> {exact} exact, {moved} moved."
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
