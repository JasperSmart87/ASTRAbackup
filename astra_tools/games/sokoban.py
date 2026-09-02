"""Sokoban: push every box onto a goal. Five small fixed levels, chosen by
seed. Planning in a grid whose whole state is a few lines of text."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from ._table import Illegal

NAME = "sokoban"
MAX_MOVES = 40
RULES = ("SOKOBAN. # wall, @ me, $ a box, . a goal, * a box on a goal, + me on a "
         "goal. I move up, down, left or right; walking into a box pushes it one "
         "square if the square beyond is free. I win when every box is on a goal.")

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
    return ["move up", "move down", "move left", "move right", "undo", "reset"]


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
