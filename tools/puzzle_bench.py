"""tools/puzzle_bench.py -- the standing puzzle test.

Vedal uses one puzzle game as the regression test across Neuro-sama's
upgrades: the same puzzles, before and after, so "she got smarter" is a
number and not a feeling. This is Astra's: a fixed set of Mastermind,
Sokoban and Wordle puzzles, played through the same runner she plays with
live, scored, and appended to a history so a model swap, a prompt change or
an adapter can be compared like with like.

    python -m tools.puzzle_bench --list
    python -m tools.puzzle_bench --score            # the real model, recorded
    python -m tools.puzzle_bench --score --limit 5  # a quick look, recorded

Not wired into self_eval or self_checkpoint: it needs the model and is not
deterministic. It plays in its own directory, never at her live table.
Five canary puzzles are distinct from this benchmark's main bank and scored
separately. Their prior live/model exposure is unknown: random live seeds do
not establish a fresh holdout or a generalization result.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import time
from typing import Any, Callable, Dict, List, Optional

_TOOLS = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_TOOLS)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

PUZZLES_JSON = os.path.join(_TOOLS, "puzzle_bench.json")
SCORE_JSON = os.path.join(_TOOLS, "puzzle_score.json")
HISTORY_JSONL = os.path.join(_TOOLS, "puzzle_bench_history.jsonl")
WORK_DIR = os.path.join(_TOOLS, "puzzle_bench_work")

DEFAULT_PUZZLES: List[Dict[str, Any]] = (
    [{"game": "mastermind", "seed": s} for s in range(101, 111)]
    + [{"game": "sokoban", "seed": s} for s in range(0, 5)]
    + [{"game": "wordle", "seed": s} for s in range(201, 211)]
    + [{"game": "mastermind", "seed": 901, "canary": True},
       {"game": "wordle", "seed": 903, "canary": True},
       {"game": "mastermind", "seed": 905, "canary": True},
       {"game": "wordle", "seed": 907, "canary": True},
       {"game": "mastermind", "seed": 909, "canary": True}]
)


def validate_canaries(puzzles: List[Dict[str, Any]]) -> None:
    """Reject shared seeds and actual initial-state aliases without playing.

    Sokoban's seeds wrap over five fixed boards; different seeds alone do not
    establish puzzle separation. This check establishes bank separation only,
    and makes no assertion about prior exposure or future task competence.
    """
    if not any(row.get("canary") for row in puzzles):
        return
    from astra_tools.games import mastermind, sokoban, wordle
    games = {"mastermind": mastermind, "sokoban": sokoban, "wordle": wordle}
    main, canary = set(), set()
    for row in puzzles:
        game, seed = row.get("game"), row.get("seed")
        if game not in games or type(seed) is not int:
            raise ValueError("Canary bank requires a supported game and fixed integer seed")
        state = json.dumps(games[game].new(seed), sort_keys=True, separators=(",", ":"))
        identity = (game, state)
        group = canary if row.get("canary") else main
        if row.get("canary") and identity in group:
            raise ValueError("Canary puzzles overlap each other")
        group.add(identity)
    if main & canary:
        raise ValueError("Canary puzzles overlap the main bank (seed or initial-state alias)")


def load_puzzles(path: Optional[str] = None) -> List[Dict[str, Any]]:
    path = path or PUZZLES_JSON
    try:
        with io.open(path, encoding="utf-8") as fh:
            rows = json.load(fh)
        out = [r for r in rows if isinstance(r, dict) and r.get("game")]
    except (OSError, ValueError):
        out = []
    selected = out if out else list(DEFAULT_PUZZLES)
    # Outside the legacy file-read fallback: invalid separation is a refusal,
    # never a silently substituted bank or rewrite of historical configuration.
    validate_canaries(selected)
    return selected


def run_bench(ask_fn: Callable[[str], str], puzzles: List[Dict[str, Any]],
              max_rounds: int = 30, work_dir: Optional[str] = None,
              include_canaries: bool = True, verbose: bool = False,
              think: bool = False) -> Dict[str, Any]:
    """Play every puzzle with ask_fn and score it. The table is pointed at
    work_dir for the run and put back after, so her live table is untouched."""
    validate_canaries(puzzles)
    from astra_tools.games import _runner, _table
    work_dir = work_dir or WORK_DIR
    old_dir = _table.DIR
    _table.DIR = work_dir
    rows: List[Dict[str, Any]] = []
    t0 = time.time()
    try:
        for p in puzzles:
            if p.get("canary") and not include_canaries:
                continue
            r = _runner.run_puzzle(str(p["game"]), p.get("seed"), ask_fn,
                                   max_rounds=max_rounds, think=think)
            row = {"game": r["game"], "seed": r["seed"], "canary": bool(p.get("canary")),
                   "outcome": r["outcome"], "solved": r["outcome"] == "won",
                   "progress": round(_table.progress(), 4),
                   "deduction": _table.deduction(),
                   "considered": r.get("considered", 0),
                   "moves": r["moves"], "illegal": r["illegal"], "rounds": r["rounds"],
                   "seconds": r["seconds"]}
            rows.append(row)
            if verbose:
                sys.stdout.write("  {game:10s} seed {seed:<5} {outcome:10s} {progress:5.2f} through, "
                                 "{moves:2d} move(s), {illegal} refused, "
                                 "{considered} considered, {seconds}s\n".format(
                                     **dict(row, progress=row["progress"])))
                sys.stdout.flush()
    finally:
        _table.DIR = old_dir
    return score_rows(rows, seconds=round(time.time() - t0, 1))


def score_rows(rows: List[Dict[str, Any]], seconds: float = 0.0) -> Dict[str, Any]:
    main = [r for r in rows if not r.get("canary")]
    canary = [r for r in rows if r.get("canary")]

    def _rate(rs):
        return round(sum(1 for r in rs if r["solved"]) / len(rs), 4) if rs else None

    def _prog(rs):
        return round(sum(float(r.get("progress") or 0.0) for r in rs) / len(rs), 4) if rs else None

    def _ded(rs):
        vals = [float(r["deduction"]) for r in rs if r.get("deduction") is not None]
        return round(sum(vals) / len(vals), 4) if vals else None

    per_game: Dict[str, Dict[str, Any]] = {}
    for g in sorted({r["game"] for r in main}):
        rs = [r for r in main if r["game"] == g]
        tries = sum(r["moves"] + r["illegal"] for r in rs)
        per_game[g] = {"n": len(rs), "solved": sum(1 for r in rs if r["solved"]),
                       "solve_rate": _rate(rs), "progress": _prog(rs),
                       "deduction": _ded(rs),
                       "considered": sum(int(r.get("considered") or 0) for r in rs),
                       "mean_moves": round(sum(r["moves"] for r in rs) / len(rs), 2),
                       "illegal_rate": round(sum(r["illegal"] for r in rs) / tries, 4) if tries else 0.0}
    return {"total": _rate(main) if main else 0.0, "n": len(main),
            "progress": _prog(main) if main else 0.0,
            "deduction": _ded(main),
            "canary": _rate(canary), "canary_progress": _prog(canary),
            "n_canary": len(canary),
            "per_game": per_game, "rows": rows, "seconds": seconds,
            "canary_exposure": "unknown",
            "canary_scope": "benchmark bank separation only; prior experience unverified"}


def record(result: Dict[str, Any], model: str, prompt_version: int,
           score_path: Optional[str] = None, history_path: Optional[str] = None,
           note: str = "", think: bool = False) -> Dict[str, Any]:
    payload = {"model": model, "prompt_version": int(prompt_version),
               "think": bool(think),
               "date": time.strftime("%Y-%m-%d %H:%M:%S"), "total": result["total"],
               "progress": result.get("progress"),
               "deduction": result.get("deduction"),
               "canary": result["canary"],
               "canary_progress": result.get("canary_progress"),
               "n": result["n"], "n_canary": result["n_canary"],
               "per_game": result["per_game"], "seconds": result.get("seconds", 0.0),
               "canary_exposure": "unknown",
               "canary_scope": "benchmark bank separation only; prior experience unverified"}
    if note:
        payload["note"] = note
    sp = score_path or SCORE_JSON
    hp = history_path or HISTORY_JSONL
    tmp = sp + ".{}.tmp".format(os.getpid())
    with io.open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)
    os.replace(tmp, sp)
    with io.open(hp, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload) + "\n")
    return payload


def model_ask_fn(think: bool = False) -> Callable[[str], str]:
    """Her real model, through the same system line the live sitting uses.

    think: the reasoning line, and the tokens to use it. 120 was enough for
    a bare move and not for a thought, so the two go together or neither
    does.
    """
    from astra_tools.games import _runner
    from llm import LLMClient, is_stand_in
    client = LLMClient()
    system = _runner.SYSTEM_THINK if think else _runner.SYSTEM
    # 320 was not enough: she reasoned past it and never reached the move
    # (measured 2026-09-02). Room to finish, with the system line asking her
    # to be brief; the env var is so the two can be compared without an edit.
    budget = int(os.environ.get("ASTRA_PUZZLE_MAX_TOKENS", "480" if think else "120"))

    def ask(prompt: str) -> str:
        out = client.query(prompt, system=system, temp=0.6, max_tokens=budget,
                           allow_type_fallback=False) or ""
        return "" if is_stand_in(out) else str(out)
    return ask


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="ASTRA puzzle bench: the standing puzzle test")
    ap.add_argument("--score", action="store_true", help="play every puzzle with her real model and record the score")
    ap.add_argument("--json", dest="json_out", action="store_true", help="print the result as JSON")
    ap.add_argument("--list", action="store_true", help="list the puzzles")
    ap.add_argument("--limit", type=int, default=0, help="only the first N puzzles (a quick look)")
    ap.add_argument("--no-canaries", action="store_true")
    ap.add_argument("--think", action="store_true",
                    help="let her reason before the move (SYSTEM_THINK, 320 tokens)")
    ap.add_argument("--note", default="", help="a word on what changed, kept with the row")
    a = ap.parse_args(argv)
    if not a.list and not a.score:
        ap.print_help()
        return 0
    try:
        puzzles = load_puzzles()
    except ValueError as error:
        sys.stderr.write("REFUSED puzzle bank: {}\n".format(error))
        return 2
    if a.limit:
        puzzles = puzzles[: a.limit]
    if a.list:
        for p in puzzles:
            sys.stdout.write("  {:10s} seed {:<5}{}\n".format(
                p["game"], p.get("seed"), "  (canary)" if p.get("canary") else ""))
        return 0
    if not a.score:
        return 0
    from astra_tools.games import _table
    from config import CONFIG
    result = run_bench(model_ask_fn(a.think), puzzles, include_canaries=not a.no_canaries,
                       verbose=not a.json_out, think=a.think)
    payload = record(result, model=str(CONFIG.llm.model), prompt_version=_table.PROMPT_VERSION,
                     note=a.note, think=a.think)
    if a.json_out:
        sys.stdout.write(json.dumps(payload, indent=2) + "\n")
    else:
        _ded = payload.get("deduction")
        sys.stdout.write("\nPuzzle bench: solved {:.4f}, got {:.4f} of the way through, "
                         "used what she was told {} of the time, over {} puzzle(s)".format(
                             payload["total"], payload.get("progress") or 0.0,
                             "{:.0%}".format(_ded) if _ded is not None else "(not measured)",
                             payload["n"]))
        sys.stdout.write("  [thinking before the move]" if a.think else "  [move only]")
        if payload["canary"] is not None:
            sys.stdout.write("; canaries {:.4f} over {} (prior exposure unknown)".format(payload["canary"], payload["n_canary"]))
        sys.stdout.write("  [{} / prompt v{}]\n".format(payload["model"], payload["prompt_version"]))
        for g, d in payload["per_game"].items():
            _dg = d.get("deduction")
            sys.stdout.write("  {:10s} {}/{} solved, {:.2f} through, used {} of what she was "
                             "told, {} move(s) on average, {:.0%} refused, considered {}x\n".format(
                                 g, d["solved"], d["n"], d.get("progress") or 0.0,
                                 "{:.0%}".format(_dg) if _dg is not None else "n/a",
                                 d["mean_moves"], d["illegal_rate"], d.get("considered", 0)))
        sys.stdout.write("recorded: {} and {}\n".format(SCORE_JSON, HISTORY_JSONL))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
