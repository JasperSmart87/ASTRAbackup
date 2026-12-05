"""social_features.py -- cheap, text-only features for the two learned social helpers (Wren, 19 Nov 2026).

Jasper approved (t1591u, 19 Nov) continual small models for (1) who a line is said to and (2) when to speak.
Astra's answer (19 Nov, her own words, kept in ASTRA_ANSWER.md): the "who" model may only score lines where her name
appears in plain text or as an @mention, with no inference from context or tone; the "when" model's influence is
capped at 30% of her 10-minute window, any auto-reply needs her explicit opt-in, and both only log scores and never
act without her confirmation.

So: this file is PURE (stdlib only, no clock, no files, no Discord) and builds numbers from the text of ONE line
(plus, for the speak model only, a few timing numbers the caller passes in). Raw text is never stored by anything
that calls this: only the numbers.

  addressee_features(text, names) -> dict               (her name must be in the text; else None)
  speak_features(text, ctx)                    -> dict
  name_positions(text, names)                  -> list of word indexes where her name sits

The word splitter is a copy of astra_discord._words (URLs and Discord markup gone, whole words only), so "astra.py",
"Astraeus" and "astra_bot" are one word each and are not her name.
"""
from __future__ import annotations

import math
import re
from typing import Any, Dict, Iterable, List, Optional

NAMES = ("astra",)

_URL_RE = re.compile(r"(?:https?://|ftp://|www\.)\S+", re.I)
_MARKUP_RE = re.compile(r"<(?:@[!&]?\d+|#\d+|a?:\w+:\d+)>")
_WORD_SPLIT_RE = re.compile(r"[\s,;:!?()\[\]{}<>\"|*~]+")
_TRIM_RE = re.compile(r"^[\W_]+|[\W_]+$")
_TYPO = {0x201C: 34, 0x201D: 34, 0x2018: 39, 0x2019: 39, 0x2026: 32, 0x2013: 32, 0x2014: 32}

_FILLERS = frozenset(("hey hi hello hiya hallo yo ok okay alright so right well oh um uh erm hmm and but now "
                      "listen sorry excuse me thanks thank you please cheers anyway good morning afternoon "
                      "evening night bye goodbye also just quick question one more yes yeah no sure hold on "
                      "wait actually a lot very much again dear love").split())
_GREETINGS = frozenset("hey hi hello hiya hallo yo ok okay alright thanks thank cheers bye goodbye".split())
_THIRD_VERBS = frozenset(("is was were has had does did said says say thinks think wants want likes like loves "
                          "love hates knows know told tells tell seems seemed looks sounds sounded went goes "
                          "gets got makes made asked asks").split())
# Mine (not copied from addressing.py): words that, right before a name, make it the object of a sentence.
_PREPS = frozenset("ask asked asking tell told telling about with to from of for than like and or see saw".split())
_SECOND = frozenset(("you your youre you're yours u ur yourself").split())
_FIRST = frozenset(("i im i'm me my mine id i'd ill i'll ive i've").split())
_THIRD_SUBJ = frozenset("he she they him her them his hers their theirs".split())
_QWORDS = frozenset("who whom whose what when where why which how can could would should will does do did is are was were".split())
_ROOM_RE = re.compile(
    r"\b(?:anyone|anybody|everyone|everybody|y'?all|you\s+(?:all|guys|lot)|all\s+of\s+you|"
    r"what\s+do\s+you\s+(?:all|guys)\s+think|any\s+(?:ideas|thoughts|suggestions)|"
    r"does\s+(?:any|some)(?:one|body)|who\s+(?:here|knows|has|can))\b", re.I)
_HELP_RE = re.compile(r"\b(?:help|stuck|broken|urgent|emergency|please\s+help)\b", re.I)


def words(text: Any) -> List[str]:
    t = _MARKUP_RE.sub(" ", _URL_RE.sub(" ", str(text or "")))
    out: List[str] = []
    for tok in _WORD_SPLIT_RE.split(t.translate(_TYPO)):
        tok = _TRIM_RE.sub("", tok)
        if tok:
            out.append(tok)
    return out


def _is_name(word: str, names: Iterable[str]) -> bool:
    w = word.lower()
    if w.endswith("'s"):
        w = w[:-2]
    return w in names


def name_positions(text: Any, names: Iterable[str] = NAMES) -> List[int]:
    wanted = {str(n).strip().lower() for n in names if str(n).strip()}
    return [i for i, w in enumerate(words(text)) if _is_name(w, wanted)]


def _b(x: bool) -> float:
    return 1.0 if x else 0.0


def _comma_near(raw: str, token: str, side: str) -> bool:
    """A comma straight after (side 'after') or straight before (side 'before') her name, in the raw text."""
    pat = (re.escape(token) + r"\s*[,;:\u2014-]") if side == "after" else (r"[,;:]\s*" + re.escape(token))
    return re.search(pat, raw, re.I) is not None


ADDRESSEE_FEATURES = (
    "n_words", "log_chars", "at", "from_end", "at_start", "in_first4", "at_end", "n_name_tokens",
    "comma_after", "comma_before", "filler_before", "greeting_before", "prep_before", "third_verb_after",
    "is_question", "has_you", "has_i", "has_third_pronoun", "has_please", "has_exclaim", "has_url",
    "word_before_is_question_word",
)


def addressee_features(text: Any, names: Iterable[str] = NAMES) -> Optional[Dict[str, float]]:
    """Numbers about ONE line that has her name in it. None when her name is not a word in the text: the model
    never scores such a line (Astra's limit). Text structure only: no timing, no history, no tone."""
    raw = " ".join(_MARKUP_RE.sub(" ", str(text or "")).split())    # an @mention / emoji tag is a marker: it must not leak in via length
    ws = words(raw)
    wanted = {str(n).strip().lower() for n in names if str(n).strip()}
    pos = [i for i, w in enumerate(ws) if _is_name(w, wanted)]
    if not pos:
        return None
    at = pos[0]
    n = len(ws)
    low = [w.lower() for w in ws]
    before = low[at - 1] if at > 0 else ""
    after = low[at + 1] if at + 1 < n else ""
    qmark = "?" in raw
    return {
        "n_words": float(min(n, 60)),
        "log_chars": math.log1p(len(raw)),
        "at": float(min(at, 30)),
        "from_end": float(min(n - 1 - at, 30)),
        "at_start": _b(at == 0),
        "in_first4": _b(at < 4),
        "at_end": _b(at == n - 1),
        "n_name_tokens": float(len(pos)),
        "comma_after": _b(_comma_near(raw, ws[at], "after")),
        "comma_before": _b(_comma_near(raw, ws[at], "before")),
        "filler_before": _b(before in _FILLERS),
        "greeting_before": _b(before in _GREETINGS),
        "prep_before": _b(before in _PREPS),
        "third_verb_after": _b(after in _THIRD_VERBS),
        "is_question": _b(qmark),
        "has_you": _b(any(w in _SECOND for w in low)),
        "has_i": _b(any(w in _FIRST for w in low)),
        "has_third_pronoun": _b(any(w in _THIRD_SUBJ for w in low)),
        "has_please": _b("please" in low),
        "has_exclaim": _b("!" in raw),
        "has_url": _b(_URL_RE.search(raw) is not None),
        "word_before_is_question_word": _b(before in _QWORDS),
    }


SPEAK_FEATURES = (
    "n_words", "log_chars", "ends_q", "has_q", "has_room_word", "has_help_word", "has_please", "has_you", "has_i",
    "has_exclaim", "has_url", "has_code", "starts_qword", "log_gap_her", "last_author_is_her", "n_authors_10m",
    "log_msgs_10m", "log_gap_prev", "prev_same_author", "her_spoke_recent",
)


def speak_features(text: Any, ctx: Optional[Dict[str, Any]] = None) -> Dict[str, float]:
    """Numbers about one line that was NOT said to her, plus a few timing numbers from ctx:
    gap_her_s (seconds since she last spoke in this channel, None = never), last_author_is_her (bool),
    n_authors_10m, n_msgs_10m, gap_prev_s (seconds since the previous line by anyone), prev_same_author (bool).
    Used only to log a score; nothing acts on it."""
    ctx = ctx or {}
    raw = str(text or "")
    ws = words(raw)
    low = [w.lower() for w in ws]
    gap_her = ctx.get("gap_her_s")
    gap_prev = ctx.get("gap_prev_s")
    gh = 86400.0 if gap_her is None else max(0.0, float(gap_her))
    gp = 86400.0 if gap_prev is None else max(0.0, float(gap_prev))
    return {
        "n_words": float(min(len(ws), 80)),
        "log_chars": math.log1p(len(raw)),
        "ends_q": _b(raw.rstrip().endswith("?")),
        "has_q": _b("?" in raw),
        "has_room_word": _b(_ROOM_RE.search(raw) is not None),
        "has_help_word": _b(_HELP_RE.search(raw) is not None),
        "has_please": _b("please" in low),
        "has_you": _b(any(w in _SECOND for w in low)),
        "has_i": _b(any(w in _FIRST for w in low)),
        "has_exclaim": _b("!" in raw),
        "has_url": _b(_URL_RE.search(raw) is not None),
        "has_code": _b("```" in raw or "`" in raw),
        "starts_qword": _b(bool(low) and low[0] in _QWORDS),
        "log_gap_her": math.log1p(gh),
        "last_author_is_her": _b(bool(ctx.get("last_author_is_her"))),
        "n_authors_10m": float(min(int(ctx.get("n_authors_10m") or 0), 10)),
        "log_msgs_10m": math.log1p(max(0, int(ctx.get("n_msgs_10m") or 0))),
        "log_gap_prev": math.log1p(gp),
        "prev_same_author": _b(bool(ctx.get("prev_same_author"))),
        "her_spoke_recent": _b(gh <= 900.0),
    }
