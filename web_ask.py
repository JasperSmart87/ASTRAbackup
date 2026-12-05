"""web_ask.py -- ASTRA_WEB_ASK_WHOLE (Wren for Jasper, 1 Dec 2026; default "1" = on, "0" = as before).

Live 1 Dec 18:14-18:15: a long Wren message described a step format as "one line: SEARCH, READ, COMPUTE or ANSWER".
tool_words' anchored web test counts a word after a colon as an order, so the capital SEARCH made
memory_agent.wants_web_search() True for the whole turn. That one word (a) restricted the turn to web tools,
(b) pushed the message's capital words into her own web query ("READ COMPUTE ANSWER Read read compute answer ..."),
and (c) replaced her reply with web_answer's quote-only answer, which looked for "wren", "here", "testing" in the
pages and shipped "I couldn't find a passage I could quote that answers your question."

is_request(text, patterns) asks a narrower question of a message that already tripped the web test: does any web
word that fired actually ask her to look something up? A web word does NOT count when it is
  - written in capitals as a label or step name (SEARCH, LOOK UP),
  - an item in a list ("SEARCH, READ", "search/read", "search | read", "SEARCH or ANSWER"),
  - under a "no searching needed" / "don't search" / "without searching" note in the same message.
Callers keep offering the web tools (her choice to search stays hers); only the steering and the reply replacement
need a real ask. With the switch off, is_request() is always True: every caller behaves exactly as before.
"""
from __future__ import annotations

import os
import re
from typing import Iterable

_WEB_WORD = re.compile(r"\b(?:search(?:ing|es|ed)?|look(?:ing)?\s+(?:it\s+)?up|google|browse|find\s+out|"
                       r"(?:check|search|look)\s+online|fact[-\s]?check|research|papers?|studies|study|articles?|"
                       r"news|headlines?|latest)\b", re.I)
_NO_SEARCH = re.compile(
    r"\bno\s+(?:tools?\s+(?:or|and|/)\s+)?(?:web\s+)?(?:search(?:ing|es)?|look(?:ing)?[\s-]?ups?|browsing)"
    r"(?:\s+(?:or|and|/)\s+(?:tools?|search(?:ing)?))?\s+(?:is\s+|are\s+)?(?:needed|necessary|required)\b|"
    r"\b(?:don'?t|do\s+not|no\s+need\s+to|without|not\s+asking\s+you\s+to|please\s+don'?t)\s+"
    r"(?:\w+\s+){0,2}?(?:search(?:ing)?|look(?:ing)?\s+(?:it\s+|anything\s+)?up|googl(?:e|ing)|brows(?:e|ing))\b",
    re.I)
_LIST_AFTER = re.compile(r"^\s*(?:[/|]|,\s*(?!please\b)\w+\s*(?:,|\bor\b|\band\b)|,\s*[A-Z]{3,}\b|(?:or|and)\s+[A-Z]{3,}\b)")
_LIST_BEFORE = re.compile(r"(?:\b[A-Z]{3,}\s*[,/|]\s*|\b[A-Z]{3,}\s+(?:or|and)\s+)$")


def on() -> bool:
    return os.environ.get("ASTRA_WEB_ASK_WHOLE", "1").strip().lower() not in ("0", "off", "no", "false")


def told_not_to_search(text: str) -> bool:
    return bool(_NO_SEARCH.search(str(text or "")))


def _counts(text: str, start: int, end: int) -> bool:
    """One fired span: does it hold a web word that is a real ask (not a label, not a list item)?"""
    span = text[start:end]
    words = list(_WEB_WORD.finditer(span))
    if not words:
        return True   # the span fired on wording this module does not judge: leave it as an ask
    for w in words:
        a, b = start + w.start(), start + w.end()
        word = text[a:b]
        letters = re.sub(r"[^A-Za-z]", "", word)
        if len(letters) > 1 and letters.isupper():
            continue                      # SEARCH as a label / step name
        if _LIST_AFTER.match(text[b:b + 20]) or _LIST_BEFORE.search(text[max(0, a - 24):a]):
            continue                      # an item in a list of steps or options
        return True
    return False


def is_request(text: str, patterns: Iterable["re.Pattern[str]"]) -> bool:
    """True when the message asks her to look something up. Switch off: always True (the caller's old test stands)."""
    if not on():
        return True
    s = str(text or "")
    if not s.strip():
        return False
    try:
        import tool_words as _tw  # noqa: PLC0415
        t = _tw.intent_text(s) or s
    except Exception:  # noqa: BLE001
        t = s
    if told_not_to_search(t) or told_not_to_search(s):
        return False
    fired = False
    for pat in patterns:
        for m in pat.finditer(t):
            fired = True
            if _counts(t, m.start(), m.end()):
                return True
    return False if fired else True   # nothing we can judge fired: keep the caller's verdict
