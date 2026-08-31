"""Measure the thin default system vs WORKING."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

import token_account as ta  # noqa: E402
from config import CONFIG  # noqa: E402
from charter import identity_prompt  # noqa: E402
from lookup import look, BOOKS  # noqa: E402
import calling  # noqa: E402


def row(name, text):
    t = str(text or "")
    n = ta.estimate(t)
    print("{0:28} {1:6d} tok  {2:7d} chars".format(name, n, len(t)))
    return n


HOW = """
        HOW I ANSWER:
        Working context is 2048 tokens (prompt + answer). This spoken turn is at most 640 characters. Finish every sentence. If you have more, stop; a silent breath is offered.
        Talk like someone in the room. Short. Plain. No lecture. No stage directions.
        Facts not already in this prompt: CALL look_up. Books: learned, wondering, questions, people, places, friction, sleep, diary, experiments, moves, watch, body. Search returns a short summary, not a dump.
        WATCH HIT IS A FACT. If look_up or a MEMORY PROBE contains WATCH events, that sitting happened. Answer from SOUNDTRACK. live_now is the live soundtrack. I do not deny a sitting that is in that block.
        If look_up says I looked nothing up, I looked nothing up.
        WHISPER: [[WHISPER: note]] is silent to Jasper. Do not caption it.
        """


def main():
    ident = identity_prompt(CONFIG)
    print("=== KEPT (thin default) ===")
    s = 0
    s += row("identity_prompt", ident)
    s += row("HOW I ANSWER thin", HOW)
    s += row("breath_manual", calling.breath_manual(None))
    print("kept core                     {0:6d}".format(s))
    print()
    print("BOOKS", ", ".join(BOOKS))
    res = look("book=body | limit=3")
    print("look_up book=body outcome", res.outcome, "chars", len(str(res)))
    row("look_up body summary", str(res))
    print()
    print("WORKING", ta.WORKING, "room after core", ta.WORKING - s)
    ld, mx = ta._lm_studio_context()
    print("LM Studio loaded", ld, "of", mx, "(VRAM, not this request)")


if __name__ == "__main__":
    main()
