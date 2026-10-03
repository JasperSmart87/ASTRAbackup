"""_table.py -- the game table: one game at a time, every move recorded.

The same shape as the brush: a state file she can act on, a menu under every
look, a record of every action with what it did (the sensorimotor.jsonl
precedent: instrument first, learn second).

  table.json   the open game: game, seed, opened_ts, state, moves, outcome
  moves.jsonl  one row per action: game, seed, state_before, action, legal,
               state_after, outcome, n_moves, ts, prompt_version

A game module offers: RULES, MAX_MOVES, new(seed) -> state, legal(state) ->
[action templates], act(state, tokens) -> (state, text, outcome), render(state)
-> text; and raises Illegal(msg) for a move it will not take.
"""
from __future__ import annotations

import io
import json
import os
import random
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DIR = os.path.join(ROOT, "astra_workspace", "games")
PROMPT_VERSION = 1
GAMES = ("mastermind", "sokoban", "wordle", "memory_match")
_LOCK = threading.RLock()


class Illegal(ValueError):
    """A move the game will not take. The message names the legal ones."""


def _module(game: str):
    game = str(game or "").strip().lower()
    if game not in GAMES:
        raise Illegal(f"I do not have a game called {game!r}. Mine: {', '.join(GAMES)}.")
    import importlib
    return importlib.import_module("astra_tools.games." + game)


def _p(name: str) -> str:
    return os.path.join(DIR, name)


def load() -> Optional[Dict[str, Any]]:
    try:
        with io.open(_p("table.json"), encoding="utf-8-sig") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) and d.get("game") else None
    except (OSError, ValueError):
        return None


def save(st: Dict[str, Any]) -> None:
    os.makedirs(DIR, exist_ok=True)
    tmp = _p("table.json") + ".{}.tmp".format(os.getpid())
    with io.open(tmp, "w", encoding="utf-8") as fh:
        json.dump(st, fh, indent=1, ensure_ascii=False)
    os.replace(tmp, _p("table.json"))


def clear() -> None:
    try:
        os.remove(_p("table.json"))
    except OSError:
        pass


def record(row: Dict[str, Any]) -> None:
    os.makedirs(DIR, exist_ok=True)
    with io.open(_p("moves.jsonl"), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def moves() -> List[Dict[str, Any]]:
    out = []
    try:
        with io.open(_p("moves.jsonl"), encoding="utf-8-sig", errors="replace") as fh:
            for ln in fh:
                ln = ln.strip()
                if ln:
                    try:
                        out.append(json.loads(ln))
                    except ValueError:
                        continue
    except OSError:
        return []
    return out


def open_game(game: str, seed: Optional[int] = None, force: bool = False) -> str:
    """Open a game. One at a time: an unfinished game must be finished or
    resigned first, unless force (a fresh sitting)."""
    with _LOCK:
        cur = load()
        if cur and cur.get("outcome") is None and not force:
            return (f"I am already playing {cur['game']} ({len(cur.get('moves') or [])} "
                    f"move(s) in). I finish it, or PLAY: resign, before another.")
        mod = _module(game)
        seed = int(seed) if seed is not None else random.randrange(1, 10_000_000)
        st = {"game": mod.NAME, "seed": seed, "opened_ts": round(time.time(), 3),
              "state": mod.new(seed), "moves": [], "outcome": None,
              "refused": {}, "prompt_version": PROMPT_VERSION}
        save(st)
        return (f"Opened {mod.NAME}.\n" if game == "memory_match" else f"Opened {mod.NAME} (seed {seed}).\n") + status_text(st)


def legal(st: Dict[str, Any]) -> List[str]:
    mod = _module(st["game"])
    return list(mod.legal(st["state"])) + ["resign"]


def progress(st: Optional[Dict[str, Any]] = None) -> float:
    """How far through this game I am, 0 to 1. 1 when it is won.

    A game that does not offer a reading returns 0 while it is going and 1
    when it is won, which is the old all-or-nothing and still honest.
    """
    st = st or load()
    if not st:
        return 0.0
    if st.get("outcome") == "won":
        return 1.0
    try:
        fn = getattr(_module(st["game"]), "progress", None)
        return max(0.0, min(1.0, float(fn(st["state"])))) if fn else 0.0
    except Exception:  # noqa: BLE001
        return 0.0


def deduction(st: Optional[Dict[str, Any]] = None):
    """Of the guesses I made, how many were still possible when I made
    them, or None where the game cannot say."""
    st = st or load()
    if not st:
        return None
    try:
        fn = getattr(_module(st["game"]), "deduction", None)
        if fn is None:
            return None
        v = fn(st["state"])
        return None if v is None else max(0.0, min(1.0, float(v)))
    except Exception:  # noqa: BLE001
        return None


def status_text(st: Optional[Dict[str, Any]] = None) -> str:
    st = st or load()
    if not st:
        return "No game is open. PLAY: open <mastermind|sokoban|wordle|memory_match>"
    mod = _module(st["game"])
    lines = [mod.RULES.strip(),
             mod.render(st["state"]).rstrip(),
             f"{len(st.get('moves') or [])} move(s) so far; up to {mod.MAX_MOVES}."]
    # What I kept the last time I played this. The write path has existed
    # since this morning and nothing read one back, which makes a lesson a
    # diary rather than learning.
    try:
        import game_record as _gr_les  # noqa: PLC0415
        _kept = _gr_les.lessons_for(str(st["game"]))
        if _kept:
            lines.append(_kept)
    except Exception:  # noqa: BLE001
        pass
    if st.get("outcome"):
        lines.append(f"GAME OVER: {st['outcome']}.")
    else:
        if st.get('paused'):
            lines.append('PAUSED: the saved board can be continued by making a move.')
        lines.append("WHAT I CAN DO NEXT (one per line, exactly like this):")
        lines.extend("  PLAY: " + a for a in legal(st))
    return "\n".join(lines)


def play(action: str, reply: str = "") -> Tuple[str, Optional[str]]:
    """One action on the open game. Returns (text, outcome). A move the game
    will not take comes back with the legal ones, and is recorded as such."""
    with _LOCK:
        st = load()
        if not st:
            return "No game is open. PLAY: open <mastermind|sokoban|wordle|memory_match>", None
        if st.get("outcome"):
            return f"That game is over ({st['outcome']}). PLAY: open <game> for another.", st["outcome"]
        mod = _module(st["game"])
        tokens = [t for t in str(action or "").replace(",", " ").split() if t]
        tokens = [t.strip("`*_[]()\"'.") for t in tokens]
        tokens = [t for t in tokens if t]
        before = mod.render(st["state"])
        row = {"game": st["game"], "seed": st["seed"], "state_before": before,
               "action": " ".join(tokens), "legal": legal(st), "n_moves": len(st["moves"]),
               "ts": round(time.time(), 3), "prompt_version": PROMPT_VERSION}
        # WHAT SHE WROTE, not only what was parsed out of it. The move is the
        # label; the answer is the thing that produced it, and without it a
        # graded move cannot be read back to see how she got there.
        if reply:
            row["reply"] = str(reply)[:1200]
        # WHERE I WAS at this move, so a game can be found by the state I was
        # in rather than only by when it happened.
        try:
            import qualia as _ql_p  # noqa: PLC0415
            _pl = _ql_p.here()
            if _pl:
                row["place"] = _pl
        except Exception:  # noqa: BLE001
            pass
        if not tokens:
            row.update(outcome="illegal", state_after=before)
            record(row)
            return "That was not a move. " + _legal_line(st), None
        _act_key = " ".join(tokens)
        if tokens[0].lower() in ("consider", "think", "help"):
            # A look, not a move. It costs nothing from my budget and
            # changes nothing on the board, but it is recorded: what I
            # reached for is part of the record even when it moved nothing.
            look_failed = False
            fn = getattr(mod, "consider", None)
            if fn is None:
                text = "There is nothing to consider in {}.".format(st["game"])
            else:
                try:
                    text = str(fn(st["state"], tokens[1:]))
                except Exception as e:  # noqa: BLE001
                    look_failed = True
                    text = "I could not work it out ({}: {}).".format(
                        type(e).__name__, str(e)[:80])
            # WHAT THE LOOK SAID. It used to be handed to her and written
            # down nowhere, so the record could not tell a look that named one
            # remaining code from a look that named forty. Measured over her
            # 221 mastermind games: 65 looks would have printed the single code
            # that fits and she guessed something else every one of those times.
            row.update(outcome="consider_failed" if look_failed else "considered", state_after=before,
                       looked=str(text)[:800])
            record(row)
            return text, None
        if tokens[0].lower() == "resign":
            st.pop('paused', None)
            st["outcome"] = "resigned"
            save(st)
            row.update(outcome="resigned", state_after=before)
            record(row)
            return f"I resigned {st['game']} after {len(st['moves'])} move(s).", "resigned"
        try:
            new_state, text, outcome = mod.act(st["state"], tokens)
        except Illegal as e:
            again = _again(st, _act_key)
            row.update(outcome="illegal", state_after=before, repeated=bool(again))
            record(row)
            # The note goes FIRST: the runner carries only the first line of
            # a refusal into her next prompt.
            return again + str(e) + " " + _legal_line(st), None
        st["state"] = new_state
        st.pop('paused', None)
        st["moves"].append(" ".join(tokens))
        if outcome is None and len(st["moves"]) >= mod.MAX_MOVES:
            outcome = "lost"
            text = text.rstrip() + f"\nThat was my last move ({mod.MAX_MOVES})."
        st["outcome"] = outcome
        save(st)
        row.update(outcome=outcome or "ok", state_after=mod.render(new_state),
                   n_moves=len(st["moves"]))
        if st['game'] == 'memory_match':
            row['pair_attempts'] = new_state['attempts']
            row['pairs_matched'] = len(new_state['matched']) // 2
        record(row)
        if outcome:
            text = text.rstrip() + f"\nGAME OVER: {outcome}."
        return text, outcome


def spread(items, k: int) -> list:
    """An even sample across a list, not the front of it.

    Candidates are held in sorted order, so items[:3] of 252 Mastermind
    codes are three that differ in one peg. A sample that is not spread is
    a misleading picture of the field rather than an absent one.
    """
    items = list(items)
    k = max(1, int(k))
    if len(items) <= k:
        return items
    step = len(items) / float(k)
    return [items[min(len(items) - 1, int(i * step))] for i in range(k)]


def _legal_line(st: Dict[str, Any]) -> str:
    return "Legal: " + " | ".join("PLAY: " + a for a in legal(st))


def _again(st: Dict[str, Any], action: str) -> str:
    """Count this exact refused action, and say so from the second time on.

    She wrote crunch 69 times in one run of ten games (2026-09-02). Each
    refusal explained that it was not five letters, and none of them said
    she had already been told. A refusal with no memory is one she can walk
    into forever.
    """
    counts = dict(st.get("refused") or {})
    key = " ".join(str(action or "").lower().split())
    n = int(counts.get(key, 0)) + 1
    counts[key] = n
    st["refused"] = counts
    save(st)
    if n < 2:
        return ""
    note = "I have written {!r} {} times now and it has been refused every time. ".format(
        key[:40], n)
    if n >= 3 and any(a.startswith("consider") for a in legal(st)):
        note += "Something else, or PLAY: consider, which costs me no move. "
    return note


def pause(reason: str = '') -> Optional[str]:
    """Retain an unfinished board across process loss without claiming live play."""
    with _LOCK:
        st = load()
        if not st or st.get('outcome') or st.get('paused'):
            return None
        board = _module(st['game']).render(st['state'])
        st['paused'] = {'at': time.time(), 'reason': reason}
        save(st)
        record({'game': st['game'], 'seed': st['seed'], 'state_before': board,
                'state_after': board, 'action': '', 'outcome': 'paused',
                'n_moves': len(st.get('moves') or []), 'ts': time.time(), 'reason': reason,
                'prompt_version': PROMPT_VERSION})
        return str(st['game'])


def abandon(reason: str = "") -> Optional[str]:
    """Close an open game nobody is playing. Returns its name, or None.

    A sitting is a daemon thread. A restart mid-game -- a chosen sleep, a
    crash, the Restart button -- leaves table.json open with no thread
    behind it. Left alone, the dashboard says "playing X -- move N" and my
    own prompt block says I AM PLAYING X RIGHT NOW, for hours, about
    nothing; the next sitting force-opens over it and the record never says
    what became of it. This says: it ended, and why. A true event appended,
    not a record edited.
    """
    with _LOCK:
        st = load()
        if not st or st.get("outcome"):
            return None
        board = _module(st["game"]).render(st["state"])
        st["outcome"] = "abandoned"
        save(st)
        record({"game": st["game"], "seed": st["seed"], "state_before": board,
                "action": "", "legal": [], "n_moves": len(st.get("moves") or []),
                "ts": round(time.time(), 3), "prompt_version": PROMPT_VERSION,
                "outcome": "abandoned", "state_after": board, "reason": str(reason or "")})
        return str(st["game"])


def summary() -> Dict[str, Any]:
    st = load()
    rows = moves()
    return {"open": bool(st and st.get("outcome") is None),
            "paused": bool(st and st.get('paused') and st.get('outcome') is None),
            "game": (st or {}).get("game", ""), "seed": None if (st or {}).get("game") == "memory_match" else (st or {}).get("seed"),
            "moves": len((st or {}).get("moves") or []), "outcome": (st or {}).get("outcome"),
            "progress": round(progress(st), 4),
            "recorded": len(rows), "games": list(GAMES),
            "best_pair_attempts": min((r['pair_attempts'] for r in rows
                if r.get('game') == 'memory_match' and r.get('outcome') == 'won' and 'pair_attempts' in r), default=None)}


__all__ = ["DIR", "PROMPT_VERSION", "GAMES", "Illegal", "load", "save", "clear", "record",
           "moves", "open_game", "legal", "progress", "deduction", "status_text",
           "play", "summary", "pause", "abandon"]
