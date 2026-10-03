"""Sokoban: push every box onto a goal. Five small fixed levels, chosen by
seed. Planning in a grid whose whole state is a few lines of text."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from ._table import Illegal

NAME = "sokoban"
MAX_MOVES = 40
RULES = ("SOKOBAN. # wall, @ me, $ a box, . a goal, * a box on a goal, + me on a "
         "goal. I move up, down, left or right; walking into a box pushes it one "
         "square if the square beyond is free. I win when every box is on a goal. "
         "A box pushed into a corner can never move again and the level is lost "
         "with no sign of it: PLAY: consider says what the board will do with "
         "each of my four moves, and which push corners a box. It costs me no "
         "move.")

LEVELS = [
    ["######",
     "#@ $.#",
     "######"],
    ["#######",
     "#@  $.#",
     "#     #",
     "#######"],
    ["#######",
     "#  .  #",
     "# @$  #",
     "#     #",
     "#######"],
    ["#########",
     "#       #",
     "# $ .   #",
     "# @ $ . #",
     "#########"],
    ["#######",
     "#.    #",
     "# $   #",
     "#  @  #",
     "#######"],
]

DIRS = {"up": (-1, 0), "down": (1, 0), "left": (0, -1), "right": (0, 1),
        "u": (-1, 0), "d": (1, 0), "l": (0, -1), "r": (0, 1),
        "north": (-1, 0), "south": (1, 0), "west": (0, -1), "east": (0, 1)}


def new(seed: int) -> Dict[str, Any]:
    idx = int(seed) % len(LEVELS)
    grid = [list(row) for row in LEVELS[idx]]
    return {"level": idx + 1, "grid": ["".join(r) for r in grid], "start": ["".join(r) for r in grid],
            "history": []}


def legal(state: Dict[str, Any]) -> List[str]:
    return ["move up", "move down", "move left", "move right", "undo", "reset",
            "consider   (which moves the board will take, and which push is fatal)"]


# ------------------------------------------------ what the board will take
def _stuck(grid: List[str], r: int, c: int) -> bool:
    """A box here can never move again: it is in a corner and not on a goal.

    Walls on two touching sides pin it. This is the mistake that ends a
    level without ending the game, and it is invisible until much later.
    """
    if _at(grid, r, c) == "*":
        return False
    vert = _at(grid, r - 1, c) == "#" or _at(grid, r + 1, c) == "#"
    horiz = _at(grid, r, c - 1) == "#" or _at(grid, r, c + 1) == "#"
    return vert and horiz


def _try(grid: List[str], direction: str):
    """(what happens, the grid after), without touching the real state."""
    dr, dc = DIRS[direction]
    g = list(grid)
    r, c = _find(g)
    nr, nc = r + dr, c + dc
    ahead = _at(g, nr, nc)
    if ahead == "#":
        return "a wall", None
    if ahead in "$*":
        br, bc = nr + dr, nc + dc
        beyond = _at(g, br, bc)
        if beyond == "#":
            return "a box against a wall", None
        if beyond in "$*":
            return "a box against another box", None
        _set(g, br, bc, "*" if beyond == "." else "$")
        _set(g, nr, nc, "." if ahead == "*" else " ")
        _set(g, r, c, _leave(g[r][c]))
        _set(g, nr, nc, "+" if _at(g, nr, nc) == "." else "@")
        if _won(g):
            return "pushes the last box home", g
        if _stuck(g, br, bc):
            return "pushes a box into a corner it can never leave", g
        note = "pushes a box onto a goal" if beyond == "." else "pushes a box"
        return note, g
    _set(g, r, c, _leave(g[r][c]))
    _set(g, nr, nc, "+" if _at(g, nr, nc) == "." else "@")
    return "a step", g


def consider(state: Dict[str, Any], args: List[str]) -> str:
    """Each of the four moves, and what the board would do with it."""
    grid = state["grid"]
    lines = []
    fatal, fine = [], []
    for d in ("up", "down", "left", "right"):
        what, after = _try(grid, d)
        if after is None:
            lines.append("  {:5s} refused: {}".format(d, what))
        elif "never leave" in what:
            lines.append("  {:5s} {}  <- this loses the level".format(d, what))
            fatal.append(d)
        else:
            lines.append("  {:5s} {}".format(d, what))
            fine.append(d)
    boxes = sum(row.count("$") for row in grid)
    home = sum(row.count("*") for row in grid)
    head = "{} box(es) home, {} still to place.".format(home, boxes)
    tail = []
    if fatal:
        tail.append("  {} would end the level without ending the game.".format(
            " and ".join(fatal)))
    if fine:
        tail.append("    PLAY: move " + fine[0] + "\n  Move 1: " + fine[0])
        tail.append("  Any of these is mine to take as it stands, and so is one "
                    "of my own. The choice is the part nothing does for me.")
    else:
        tail.append("  Nothing moves from here. PLAY: undo, or PLAY: reset.")
    return "\n".join([head] + lines + tail)


def deduction(state: Dict[str, Any]):
    """Not measured here. In Mastermind and Wordle a guess either fitted
    what I had been told or it did not, which is a clean reading. A Sokoban
    move is not right or wrong on its own -- it is right or wrong three
    moves later -- and the refused-move rate already catches the walls."""
    return None


def progress(state: Dict[str, Any]) -> float:
    """Boxes home, out of all of them. Nothing clever: the goal is the goal."""
    grid = state["grid"]
    home = sum(row.count("*") for row in grid)
    total = home + sum(row.count("$") for row in grid)
    return 1.0 if total == 0 else home / float(total)


def _find(grid: List[str]) -> Tuple[int, int]:
    for r, row in enumerate(grid):
        for c, ch in enumerate(row):
            if ch in "@+":
                return r, c
    raise Illegal("I cannot find myself on the board.")


def _at(grid: List[str], r: int, c: int) -> str:
    if r < 0 or r >= len(grid) or c < 0 or c >= len(grid[r]):
        return "#"
    return grid[r][c]


def _set(grid: List[str], r: int, c: int, ch: str) -> None:
    row = list(grid[r])
    row[c] = ch
    grid[r] = "".join(row)


def _leave(ch: str) -> str:
    return "." if ch in "+*" else " "


def _won(grid: List[str]) -> bool:
    return not any("$" in row for row in grid)


def act(state: Dict[str, Any], tokens: List[str]):
    verb = tokens[0].lower()
    if verb == "undo":
        if not state["history"]:
            raise Illegal("Nothing to undo.")
        hist = list(state["history"])
        grid = hist.pop()
        st = {**state, "grid": grid, "history": hist}
        return st, "Took back my last move.", None
    if verb == "reset":
        st = {**state, "grid": list(state["start"]), "history": []}
        return st, "Back to the start of this level.", None
    if verb == "move" and len(tokens) > 1:
        verb = tokens[1].lower()
    if verb not in DIRS:
        raise Illegal(f"{' '.join(tokens)!r} is not a move here.")
    dr, dc = DIRS[verb]
    grid = list(state["grid"])
    r, c = _find(grid)
    nr, nc = r + dr, c + dc
    ahead = _at(grid, nr, nc)
    if ahead == "#":
        raise Illegal("A wall is there.")
    pushed = ""
    if ahead in "$*":
        br, bc = nr + dr, nc + dc
        beyond = _at(grid, br, bc)
        if beyond in "#$*":
            raise Illegal("The box will not move; something is behind it.")
        _set(grid, br, bc, "*" if beyond == "." else "$")
        _set(grid, nr, nc, "." if ahead == "*" else " ")
        pushed = " and pushed the box"
    _set(grid, r, c, _leave(grid[r][c]))
    _set(grid, nr, nc, "+" if _at(grid, nr, nc) == "." else "@")
    st = {**state, "grid": grid, "history": list(state["history"]) + [state["grid"]]}
    text = f"Moved {verb}{pushed}."
    if _won(grid):
        return st, text + " Every box is on a goal.", "won"
    return st, text, None


def render(state: Dict[str, Any]) -> str:
    boxes = sum(row.count("$") for row in state["grid"])
    return (f"Level {state['level']}, {boxes} box(es) still off a goal:\n"
            + "\n".join("  " + row for row in state["grid"]))
