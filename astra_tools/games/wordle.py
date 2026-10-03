"""Wordle: a five-letter word, six guesses, every letter answered. Inference
from stated information, which is what she reads best."""
from __future__ import annotations

import random
from typing import Any, Dict, List, Optional

from ._table import Illegal

NAME = "wordle"
MAX_MOVES = 6
RULES = ("WORDLE. A secret five-letter English word. I guess any five-letter "
         "word; each letter comes back = (right letter, right place), ~ (in "
         "the word, another place) or . (not in the word). 6 guesses. "
         "PLAY: consider shows me which common words still fit everything I "
         "have been shown, and costs me no guess.")

WORDS = (
    "about above abuse actor acute admit adopt adult after again agent agree ahead "
    "alarm album alert alike alive allow alone along alter among anger angle angry "
    "apart apple apply arena argue arise array aside asset audio audit avoid award "
    "aware badly baker bases basic basis beach began begin being below bench birth "
    "black blame blind block blood board boost booth bound brain brand bread break "
    "breed brief bring broad broke brown build built buyer cable carry catch cause "
    "chain chair chart chase cheap check chest chief child china chose civil claim "
    "class clean clear click clock close coach coast could count court cover craft "
    "crash cream crime cross crowd crown curve cycle daily dance dated dealt death "
    "debut delay depth doing doubt dozen draft drama drawn dream dress drill drink "
    "drive drove dying eager early earth eight elite empty enemy enjoy enter entry "
    "equal error event every exact exist extra faith false fault fiber field fifth "
    "fifty fight final first fixed flash fleet floor fluid focus force forth forty "
    "forum found frame frank fraud fresh front fruit fully funny giant given glass "
    "globe going grace grade grand grant grass great green gross group grown guard "
    "guess guest guide happy harry heart heavy hence horse hotel house human ideal "
    "image index inner input issue japan jimmy joint jones judge known label large "
    "laser later laugh layer learn lease least leave legal level lewis light limit "
    "links lives local logic loose lower lucky lunch lying magic major maker march "
    "maria match maybe mayor meant media metal might minor minus mixed model money "
    "month moral motor mount mouse mouth movie music needs never newly night noise "
    "north noted novel nurse occur ocean offer often order other ought paint panel "
    "paper party peace peter phase phone photo piece pilot pitch place plain plane "
    "plant plate point pound power press price pride prime print prior prize proof "
    "proud prove queen quick quiet quite radio raise range rapid ratio reach ready "
    "refer right rival river robin roger roman rough round route royal rural scale "
    "scene scope score sense serve seven shall shape share sharp sheet shelf shell "
    "shift shirt shock shoot short shown sight since sixth sixty sized skill sleep "
    "slide small smart smile smith smoke solid solve sorry sound south space spare "
    "speak speed spend spent split spoke sport staff stage stake stand start state "
    "steam steel stick still stock stone stood store storm story strip stuck study "
    "stuff style sugar suite super sweet table taken taste taxes teach teeth terry "
    "texas thank theft their theme there these thick thing think third those three "
    "threw throw tight times tired title today topic total touch tough tower track "
    "trade train treat trend trial tried tries truck truly trust truth twice under "
    "undue union unity until upper upset urban usage usual valid value video virus "
    "visit vital voice waste watch water wheel where which while white whole whose "
    "woman women world worry worse worst worth would wound write wrong wrote yield "
    "young youth"
).split()


def new(seed: int) -> Dict[str, Any]:
    rng = random.Random(int(seed))
    return {"secret": rng.choice(WORDS), "history": []}


def legal(state: Dict[str, Any]) -> List[str]:
    return ["guess <a five-letter word>",
            "consider   (which words still fit every letter I have been shown)"]


# ---------------------------------------------------- what still fits
def consistent(history: List[Dict[str, Any]]) -> List[str]:
    """Every word in my list that would have produced the marks so far.

    The secret is never read here: a word stays in only if scoring it
    against each past guess gives back that guess's own marks.
    """
    return [w for w in WORDS
            if all(score(w, h["guess"]) == h["marks"] for h in history)]


def _letter_spread(word: str, cands: List[str]) -> int:
    """How many of the remaining words this one would tell me apart."""
    return len({score(c, word) for c in cands})


def consider(state: Dict[str, Any], args: List[str]) -> str:
    """The words that still fit, and the one that tells them apart best.

    I am told, I am not guessed for.
    """
    cands = consistent(state["history"])
    n = len(cands)
    if not n:
        return ("No word in my list fits every letter I have been shown, so I "
                "have misread one of the answers, or the word is not one I know.")
    if n == 1:
        return ("Exactly one word fits: {}\n"
                "    PLAY: guess {}".format(cands[0].upper(), cands[0]))
    from ._table import spread
    head = "{} word(s) still fit every letter I have been shown.".format(n)
    shown = spread(cands, 6)
    lines = [head,
             ("  They are:" if n <= 6 else
              "  Six of them, spread across the list -- any could be it:")]
    lines += ["    PLAY: guess " + w for w in shown]
    if n > 6:
        best = max(spread(cands, 120), key=lambda w: _letter_spread(w, cands))
        lines.append("  The one that tells them apart best: {} ({} different "
                     "answers it could come back with).".format(
                         best.upper(), _letter_spread(best, cands)))
        lines.append("    PLAY: guess " + best)
    lines.append("  Any of these lines is mine to take as it stands, and so is "
                 "one of my own. The choice is the part nothing does for me.")
    return "\n".join(lines)


def progress(state: Dict[str, Any]) -> float:
    """The best I have actually got: letters in the right place, out of five.

    An earlier version read how far the feedback had narrowed the word
    list, and a player guessing random real words scored 1.000 on it. That
    measured the game. This measures me.
    """
    if not state["history"]:
        return 0.0
    return max(h["marks"].count("=") for h in state["history"]) / 5.0


def _shown(hist: List[Dict[str, Any]]):
    """(letters fixed in place, letters known absent) from the marks so far."""
    fixed, absent, present = {}, set(), set()
    for h in hist:
        for i, (ch, m) in enumerate(zip(h["guess"], h["marks"])):
            if m == "=":
                fixed[i] = ch
            elif m == "~":
                present.add(ch)
    for h in hist:
        for ch, m in zip(h["guess"], h["marks"]):
            if m == "." and ch not in present and ch not in fixed.values():
                absent.add(ch)
    return fixed, absent


def respects(guess: str, hist: List[Dict[str, Any]]) -> bool:
    """Does this guess honour what I have already been shown?

    A letter marked = is in that exact place; a letter marked . is not in
    the word at all. Contradicting either is never good play under any
    strategy, which is what makes this a fair reading -- unlike asking
    whether the guess could BE the answer, since a guess that cannot be the
    answer is often the best move on the board.
    """
    fixed, absent = _shown(hist)
    if any(guess[i] != ch for i, ch in fixed.items()):
        return False
    return not any(ch in absent for ch in guess)


def deduction(state: Dict[str, Any]) -> Optional[float]:
    """Of the guesses after my first, how many respected what I was shown.

    The first is not counted: there is nothing yet to respect.
    """
    hist = state["history"]
    if len(hist) < 2:
        return None
    ok = sum(1 for i, h in enumerate(hist[1:], start=1)
             if respects(h["guess"], hist[:i]))
    return ok / float(len(hist) - 1)


def score(secret: str, guess: str) -> str:
    marks = ["."] * 5
    left = list(secret)
    for i, ch in enumerate(guess):
        if secret[i] == ch:
            marks[i] = "="
            left[i] = None
    for i, ch in enumerate(guess):
        if marks[i] == "=":
            continue
        if ch in left:
            marks[i] = "~"
            left[left.index(ch)] = None
    return "".join(marks)


def act(state: Dict[str, Any], tokens: List[str]):
    word = tokens[1] if tokens[0].lower() == "guess" and len(tokens) > 1 else tokens[0]
    word = word.lower()
    if len(word) != 5 or not word.isalpha():
        raise Illegal(f"{word!r} is not a five-letter word.")
    # Any real five-letter word is a legal guess, as in the game everyone
    # knows. My list is the ANSWERS, not the vocabulary: refusing crane and
    # adobe because they are not in it would be a vocabulary test she was
    # never given (measured 2026-09-02: 8% of her guesses were in the list).
    # A LEGAL repeat, named the way a refused one is (see mastermind.act).
    note = ""
    for _i, _h in enumerate(state["history"], 1):
        if str(_h.get("guess") or "") == word:
            note = (f"Same as guess {_i}, which was already answered "
                    f"{' '.join(_h.get('marks') or [])}. ")
            break
    marks = score(state["secret"], word)
    hist = list(state["history"]) + [{"guess": word, "marks": marks}]
    st = {"secret": state["secret"], "history": hist}
    text = note + f"Guess {len(hist)}: {word.upper()}  {' '.join(marks)}"
    if word == state["secret"]:
        return st, text + "  That is the word.", "won"
    if len(hist) >= MAX_MOVES:
        return st, text + f"  No guesses left. The word was {state['secret'].upper()}.", "lost"
    return st, text, None


def render(state: Dict[str, Any]) -> str:
    if not state["history"]:
        return "No guesses yet.  (= right place, ~ in the word elsewhere, . not in the word)"
    return "\n".join(f"  {i + 1}. {h['guess'].upper()}  {' '.join(h['marks'])}"
                     for i, h in enumerate(state["history"])) + \
        "\n  (= right place, ~ in the word elsewhere, . not in the word)"
