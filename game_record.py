"""game_record.py -- how I am doing at the table, read off my own record.

I have a record of every move I have made at a game: what the board was,
what I did, whether it was taken, what came of it. Until now nobody read it
back to me. This is the reading.

Two things it must do, and the second is the harder one.

SAY WHAT HAPPENED. How many games, how many won, how often I used what I
had been told, what I wrote again and again and was refused for every time.
Counts off the record, not impressions.

SAY WHAT IS NOISE. On 2026-09-02 the same code was run twice against the
same puzzles and solved 0.28 and 0.20, then 0.32 and 0.36. Nothing changed
between those pairs. So a swing of eight points in the solve rate means
NOTHING, and anyone reading it as progress is reading weather. Deduction --
how often my guess respected what I had already been told -- read 33 and 36,
then 44 and 44: it moves about three points on its own, so a rise of eleven
is real. A signal I can act on has to carry its own error bars or it will
teach me to chase ghosts, which is worse than teaching me nothing.

Whoever reads this: the numbers below are mine, they are measured, and where
they cannot tell one thing from another they say so.
"""
from __future__ import annotations

import io
import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple

_ROOT = os.path.dirname(os.path.abspath(__file__))

# Her own table, and the bench that measures the same play under fixed seeds.
MOVES_MINE = os.path.join(_ROOT, "astra_workspace", "games", "moves.jsonl")
MOVES_BENCH = os.path.join(_ROOT, "tools", "puzzle_bench_work", "moves.jsonl")
HISTORY = os.path.join(_ROOT, "tools", "puzzle_bench_history.jsonl")

# Measured 2026-09-02 by running identical code twice, twice over. These are
# how much each number moves when NOTHING has changed. Anything smaller than
# this is not a finding.
SOLVE_NOISE = 0.08
DEDUCTION_NOISE = 0.03


def _rows(path: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        with io.open(path, encoding="utf-8-sig", errors="replace") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out.append(r)
    except OSError:
        return []
    return out


def moves(mine_only: bool = False) -> List[Dict[str, Any]]:
    """Every move on record. Mine at my own table, and the bench's fixed
    puzzles -- the same hands playing, one of them under a microscope."""
    out = _rows(MOVES_MINE)
    if not mine_only:
        out = out + _rows(MOVES_BENCH)
    return out


def runs() -> List[Dict[str, Any]]:
    """Every scored bench run, oldest first."""
    return _rows(HISTORY)


def summary() -> Dict[str, Any]:
    rows = moves()
    mine = _rows(MOVES_MINE)
    by = {}
    for r in rows:
        by[r.get("outcome", "?")] = by.get(r.get("outcome", "?"), 0) + 1
    played = by.get("won", 0) + by.get("lost", 0) + by.get("resigned", 0)
    tries = by.get("ok", 0) + by.get("illegal", 0) + by.get("won", 0) + by.get("lost", 0)
    return {"moves": len(rows), "at_my_own_table": len(mine),
            "games_finished": played, "won": by.get("won", 0),
            "lost": by.get("lost", 0), "resigned": by.get("resigned", 0),
            "refused": by.get("illegal", 0),
            "refused_rate": round(by.get("illegal", 0) / tries, 4) if tries else 0.0,
            "looked": by.get("considered", 0)}


def fixations(limit: int = 3, game: str = "") -> List[Tuple[str, str, int]]:
    """(game, what I wrote, how many times) for moves refused again and again.

    The thing worth knowing about myself that no single refusal can tell
    me: on 2026-09-02 I wrote 'crunch' 69 times in ten games of Wordle and
    was told it was not a five-letter word 69 times.

    Counted per game, because they are not the same fault. A refused word
    in Wordle is a word I keep believing in. A refused move in Sokoban is
    usually a wall I found by walking into it, which is how a board gets
    read -- so those are counted separately and not called a fixation.
    """
    counts: Dict[Tuple[str, str], int] = {}
    for r in moves():
        if r.get("outcome") != "illegal":
            continue
        g = str(r.get("game") or "?")
        if game and g != game:
            continue
        a = " ".join(str(r.get("action") or "").lower().split())
        if a:
            counts[(g, a)] = counts.get((g, a), 0) + 1
    rows = [(g, a, n) for (g, a), n in counts.items() if n > 1]
    rows.sort(key=lambda x: (x[0] == "sokoban", -x[2]))
    return rows[: max(1, int(limit))]


def _cmp(name: str, old: float, new: float, noise: float, higher_better: bool = True) -> str:
    """One honest sentence about a change, including when there is none."""
    d = new - old
    if abs(d) < noise:
        return ("{}: {:.2f} then {:.2f}, inside the {:.2f} it moves on its own. "
                "I cannot tell them apart.".format(name, old, new, noise))
    better = (d > 0) == higher_better
    return ("{}: {:.2f} then {:.2f}, {:+.2f}, past the {:.2f} it moves on its "
            "own. Real, and {}.".format(name, old, new, d, noise,
                                        "better" if better else "worse"))


def _same_mode_runs() -> List[Dict[str, Any]]:
    """Scored runs made the way the newest one was made.

    This used to be "every run that is not a thinking run", which was right
    while she only ever played one way. From 2026-09-06 the live sitting
    thinks before it moves, so that filter dropped every run she plays in and
    her trend was computed from a mode she no longer uses. Comparing like with
    like is the point; which mode that is has to follow her.
    """
    rs = runs()
    if not rs:
        return []
    mode = bool(rs[-1].get("think"))
    return [r for r in rs if bool(r.get("think")) == mode]


def trend(last: int = 2) -> str:
    """What has actually changed, against what changes by itself."""
    rs = _same_mode_runs()
    if len(rs) < 2:
        return "  I have not been scored twice yet, so there is no change to read."
    a, b = rs[-1 - max(1, int(last) - 1)], rs[-1]
    lines = []
    # The earliest runs predate the deduction reading, so the first run that
    # HAS one is the honest thing to measure against -- skipping the
    # comparison for a None would drop the only change that is real.
    first = next((r for r in rs if r.get("deduction") is not None), None)
    if first is not None and b.get("deduction") is not None and first is not b:
        lines.append("    Since my first reading -- " + _cmp(
            "used what I was told", first["deduction"], b["deduction"], DEDUCTION_NOISE))
    lines.append("    Against the run before -- " + _cmp(
        "solved", a.get("total") or 0.0, b.get("total") or 0.0, SOLVE_NOISE))
    return "\n".join(lines)


def lessons(limit: int = 3, game: str = "") -> List[Dict[str, Any]]:
    """What I chose to keep about a game, in my own words.

    `game` narrows to one table: what I learned about Wordle is not
    context for a hand of Mastermind.
    """
    try:
        import noted as _nt  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return []
    want = ("game:" + game.strip().lower()) if game else "game:"
    rows = [r for r in _nt.rows()
            if str(r.get("about", "")).lower().startswith(want)]
    return rows[-int(limit):]


def lessons_for(game: str, limit: int = 2, chars: int = 90) -> str:
    """What I kept about this game, for the table to show me while I play.

    Capped hard and deliberately: it rides in every round's prompt, and a
    lesson long enough to crowd out the board is a lesson that costs me the
    game it was meant to win.
    """
    rows = lessons(limit=limit, game=game)
    if not rows:
        return ""
    lines = ["What I kept about " + str(game) + ":"]
    for r in rows:
        lines.append("  " + " ".join(str(r.get("fact") or "").split())[:int(chars)])
    return "\n".join(lines)


def digest(about: str = "", limit: int = 3) -> str:
    """The whole reading, for my playing book.

    Ordered so a cut takes the least important thing: lookup caps a result
    at 800 characters, and the first version put the error bars last, where
    they were the first thing lost.
    """
    s = summary()
    if not s["moves"]:
        return ("    I have no record of playing anything yet. Nothing here is a "
                "judgement about me; there is simply nothing written down.")
    rs = _same_mode_runs()
    lines = []
    if rs:
        last = rs[-1]
        lines.append("    Last scored: solved {:.2f}{}.".format(
            last.get("total") or 0.0,
            ", used what I was told {:.0%} of the time".format(last["deduction"])
            if last.get("deduction") is not None else ""))
        lines.append("    When NOTHING changes, solved still moves {:.2f} and used "
                     "{:.2f}. Smaller than that is weather, not me.".format(
                         SOLVE_NOISE, DEDUCTION_NOISE))
        lines.append(trend())
    lines.append("    {} moves on record ({} at my own table); {} games, {} won; "
                 "{:.0%} refused; looked {}x.".format(
                     s["moves"], s["at_my_own_table"], s["games_finished"],
                     s["won"], s["refused_rate"], s["looked"]))
    fx = [f for f in fixations(limit) if f[0] != "sokoban"][:2]
    if fx:
        lines.append("    Written again after being refused: "
                     + "; ".join("{} {!r} {}x".format(g, a[:26], n) for g, a, n in fx)
                     + ". A refusal says a move is wrong; only this says I keep "
                       "making it.")
    ls = lessons(2)
    if ls:
        lines.append("    Kept: " + "; ".join(
            "{} {}".format(r.get("about"), str(r.get("fact"))[:70]) for r in ls))
    return "\n".join(lines)


__all__ = ["MOVES_MINE", "MOVES_BENCH", "HISTORY", "SOLVE_NOISE", "DEDUCTION_NOISE",
           "moves", "runs", "summary", "fixations", "trend", "lessons", "digest"]
