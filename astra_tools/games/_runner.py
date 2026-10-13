"""_runner.py -- one sitting at the game table, shared by the app and the bench.

Look, play, look again. Each round she is shown the game as it stands and the
moves she may make, and answers with PLAY lines. What the game would not take
comes back with the legal moves. The loop ends when the game does, when she
resigns, or at max_rounds; it never plays for her.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable, Dict, List, Optional

from . import _table

_PLAY_RE = re.compile(r"[*_`]*\s*PLAY\s*[*_`]*\s*:\s*[*_`]*\s*(.+)", re.IGNORECASE)

SYSTEM = ("I am playing a game. I answer ONLY with PLAY lines, one per line, and "
          "nothing else: no explanation, no commentary, no markdown. A line is a "
          "move from WHAT I CAN DO NEXT, for example "
          "PLAY: guess red blue green yellow -- or, when I have looked and been "
          "handed candidates, one of those lines exactly as written. Taking one "
          "of them is a move like any other. If I want to stop, PLAY: resign.")

# Room to think. Measured 2026-09-02: under SYSTEM she answered about eight
# tokens a move -- a legal move with nowhere to reason, and 0.08 on the
# bench. actions_in() has always ignored prose, so thinking cost nothing to
# allow; it was only ever forbidden. The last line still has to be the move,
# because a round with no PLAY line in it is a round she did not play.
SYSTEM_THINK = (
    "I am playing a game. I think first, then I move.\n"
    "THINKING: two short sentences at most -- what the last answer told "
    "me, and what I will try. Plain sentences: no headings, no bullets, "
    "no bold, no lists. Given a page to fill I fill it and run out of "
    "words before the move, and a reply with no move in it is a turn I "
    "did not play.\n"
    "THEN THE MOVE, alone on the last line: a move from WHAT I CAN DO "
    "NEXT, or -- when I have looked and been handed candidates -- one of "
    "those lines exactly as written, which is a move like any other.\n"
    "    PLAY: guess red blue green yellow\n"
    "That line is the last thing I write, every time. If I want to stop, "
    "PLAY: resign.")

# What the prompt asks for at the end of each round, per system line.
TAIL = ("\n\nI play now, as PLAY lines. Looking with PLAY: consider costs me "
        "no move. If I want to stop, PLAY: resign.")
TAIL_THINK = ("\n\nTwo short sentences at most, then my move alone on the "
              "last line, as PLAY: <move>. Looking with PLAY: consider costs "
              "me no move.")


# A one-word action, written bare. She wrote `consider` with no prefix on
# 2026-09-02 and it was dropped in silence, so she had to reach twice for
# one look. These four are unambiguous -- nothing else in any game is a
# single word -- and forgiving them costs nothing. Forgive how it is
# written, never what is missing.
_BARE = ("consider", "resign", "undo", "reset", "think", "help")


def actions_in(text: str) -> List[str]:
    """Every PLAY line she wrote, in order. Prose is not a move."""
    out = []
    for line in str(text or "").splitlines():
        m = _PLAY_RE.search(line)
        if m:
            a = m.group(1).strip().strip("`*_").strip()
            if a:
                out.append(a)
            continue
        bare = line.strip().strip("`*_.:-").strip().lower()
        if bare in _BARE:
            out.append(bare)
    return out


def run_puzzle(game: str, seed: Optional[int], ask_fn: Callable[[str], str],
               max_rounds: int = 40, on_move: Optional[Callable[[Dict[str, Any]], None]] = None,
               think: bool = False, resume: bool = False,
               cancelled: Optional[Callable[[], bool]] = None) -> Dict[str, Any]:
    """Play one game to its end. ask_fn(prompt) -> her reply. Returns what
    happened: outcome, moves, illegal, rounds, seconds, transcript.

    think: ask her to reason before the move. The caller sets the matching
    system line (SYSTEM_THINK); this only changes what the prompt asks for
    at the end of each round.
    """
    t0 = time.time()
    opened = _table.open_game(game, seed, force=not resume)
    st = _table.load() or {}
    transcript: List[Dict[str, Any]] = []
    illegal = 0
    considered = 0
    outcome: Optional[str] = None
    rounds = 0
    spent = 0          # rounds that cost her: a look does not
    free_run = 0       # looks in a row, so circling still ends
    back = ""
    while spent < int(max_rounds):
        if cancelled and cancelled():
            outcome = "paused"
            break
        rounds += 1
        prompt = _table.status_text() + back + (TAIL_THINK if think else TAIL)
        reply = str(ask_fn(prompt) or "")
        if cancelled and cancelled():
            outcome = "paused"
            break
        acts = actions_in(reply)
        transcript.append({"round": rounds, "reply": reply[:600], "actions": acts})
        if not acts:
            spent += 1
            back = ("\n\nMy last answer had no PLAY line in it. Whatever else I "
                    "write, the LAST line must be PLAY: <move>.")
            if rounds >= 3 and all(not t["actions"] for t in transcript[-3:]):
                outcome = "abandoned"
                break
            continue
        back = ""
        looked_only = True
        for a in acts:
            if cancelled and cancelled():
                outcome = "paused"
                break
            is_look = a.split()[0].lower() in ("consider", "think", "help")
            if is_look:
                considered += 1
            else:
                looked_only = False
            text, outcome = _table.play(a, reply=reply)
            transcript[-1].setdefault("results", []).append(text[:300])
            if is_look:
                # What I asked for, put where I will actually see it. It went
                # into the transcript and nowhere else until 2026-09-02, so
                # every one of 160 looks came back silent.
                back += "\n\nWhat I found when I looked:\n" + text
                continue
            if text.startswith(("That was not a move", "Legal:")) or "Legal:" in text and outcome is None \
                    and not text.startswith(("Moved", "Guess", "Took back", "Back to")):
                illegal += 1
                back += "\n\nWhat I wrote last was not taken: " + text.splitlines()[0][:160]
            if on_move:
                try:
                    on_move({"action": a, "text": text, "outcome": outcome})
                except Exception:  # noqa: BLE001
                    pass
            if outcome:
                break
        if outcome:
            break
        # A look costs no move, and now costs no round either -- but three
        # in a row is circling, and then she is asked to move.
        if looked_only and free_run < 2:
            free_run += 1
        else:
            free_run = 0
            spent += 1
    if resume and not (_table.load() or {}).get("outcome"):
        _table.pause("Human interruption or sitting ended; saved for later.")
        outcome = "paused"
    st = _table.load() or st
    return {"game": st.get("game", game), "seed": st.get("seed", seed),
            "think": bool(think), "considered": considered,
            "outcome": outcome or st.get("outcome") or "unfinished",
            "moves": len(st.get("moves") or []), "illegal": illegal, "rounds": rounds,
            "seconds": round(time.time() - t0, 2), "transcript": transcript,
            "opened": opened.splitlines()[0]}


__all__ = ["actions_in", "run_puzzle", "SYSTEM", "SYSTEM_THINK",
           "TAIL", "TAIL_THINK"]
