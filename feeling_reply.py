"""How are you feeling? -- a feeling, not a list of records (batch 20261013-2030-behaviour).

Live 2026-10-13 19:29:22 "How are you feeling this evening, in a sentence or two?" got
"From my records: - Yesterday at 14:30, the machine got too hot (up to 88.8 C) ... - Earlier today
at 16:05, I saved a painting titled *Structured Prime Gap Canvas* ...". life_record._CUES matched
"how are you", so the turn carried present.lately and grounded_present.LATELY_DIRECTIVE, which says
"Answer it, drawing on what present.lately records ... Add no reaction, reason, feeling": she was
told to recite records and forbidden the one thing asked for.

ASTRA_FEELING_REPLY (default 1): a feeling question gets no lately block; its present carries
feeling_question, which brings FEELING_DIRECTIVE; and a no-tool draft that recites records is
written once more from that directive. 0 = exactly as before.
"""
from __future__ import annotations

import os
import re

import log_bridge

_log = log_bridge.logger("astra.feeling_reply")


def on() -> bool:
    return os.environ.get("ASTRA_FEELING_REPLY", "1") == "1"


_FEELING = re.compile(
    r"\bhow\s+(?:are|r)\s+(?:you|u)\s+(?:feeling|doing)\b"
    r"|\bhow\s+(?:are|r)\s+(?:you|u)\s*(?:today|tonight|now|this\s+(?:morning|afternoon|evening))?\s*[?!.]*\s*$"
    r"|\bhow\s+do\s+you\s+feel\b"
    r"|\bwhat\s+are\s+you\s+feeling\b"
    r"|\bhow\s+(?:are\s+you|you)\s+holding\s+up\b"
    r"|\bare\s+you\s+(?:okay|ok|alright|all\s+right|happy|sad|tired|bored|lonely|well)\b",
    re.IGNORECASE)


def is_feeling_question(text) -> bool:
    return bool(_FEELING.search(str(text or "").replace("\u2019", "'")))


NOTE = "they asked how you feel right now"

DIRECTIVE = ("They are asking how you feel. Answer with how you feel now, in the first person, in a sentence or two, "
             "from your own present affect and body. A feeling is not a record: give no list, no log of what happened, "
             "no temperatures, titles or other numbers. If you cannot tell how you feel, say that plainly.")

# A recitation: a records preamble, a bullet list, or two or more measurements.
_RECITAL_HEAD = re.compile(r"^\s*(?:from|according\s+to|based\s+on)\s+my\s+(?:records|logs|data)\b", re.IGNORECASE)
_BULLET = re.compile(r"^\s*(?:[-*\u2022]|\d+[.)])\s+", re.MULTILINE)
_MEASURE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:\u00b0\s*)?(?:C|F|%|ms|s|min|minutes|strokes|seconds|hours)\b|\b\d+\.\d+\b")


def recites(text) -> bool:
    t = str(text or "")
    if not t.strip():
        return False
    return bool(_RECITAL_HEAD.search(t) or len(_BULLET.findall(t)) >= 2 or len(_MEASURE.findall(t)) >= 2)


def mark(present, user_text):
    """The present dict, with feeling_question set on a feeling question (switch on)."""
    if on() and isinstance(present, dict) and is_feeling_question(user_text):
        present["feeling_question"] = NOTE
    return present


def grounded_on() -> bool:
    """ASTRA_FEELING_GROUNDED (default 1, batch 20261013-2100-recallfollow). Live 20:53:38 her feeling reply
    was a feeling, but it invented surroundings ("a touch of warmth in the air", "the evening light"). When her
    body or affect reading is available, one more line ties the feeling to it. 0 = no such line."""
    return on() and os.environ.get("ASTRA_FEELING_GROUNDED", "1") == "1"


GROUNDED = ("\nGround that feeling in your real present state above (your affect and your body reading) and nothing else. "
            "Do not describe surroundings you have not sensed: no light, air, warmth, weather, room or sounds.")


def state_available(state) -> bool:
    """True when a present/state dict carries a real affect or a body reading that is not 'unavailable'."""
    if not isinstance(state, dict):
        return False
    if state.get("affect"):
        return True
    body = state.get("body")
    if not isinstance(body, dict) or not body:
        return False
    if body.get("freshness") == "unavailable":
        return False
    parts = [v for v in body.values() if isinstance(v, dict) and "available" in v]
    return any(v.get("available") for v in parts) if parts else True


def grounded_line(state) -> str:
    if not grounded_on():
        return ""
    if not state_available(state):
        _log.info("[FEELING] no body or affect reading available; no grounding line (nothing real to ground it in)")
        return ""
    _log.info("[FEELING] grounding the feeling in my present state (no invented surroundings)")
    return GROUNDED


def directive(present) -> str:
    if not (on() and isinstance(present, dict) and present.get("feeling_question")):
        return ""
    return DIRECTIVE + (GROUNDED if grounded_on() and state_available(present) else "")


def log_info(msg: str) -> None:
    _log.info(msg)


# ---- ASTRA_FEELING_SURROUNDINGS_REDO (batch 20261013-2115-yieldfeel) ----
# The grounding line already reaches the tool step: grounded_present.render() appends directive(present), and
# the 21:08:37 tool_round present carried affect and feeling_question (turn_journal). The 8B still wrote
# "The evening light feels like the right time ..." On: a feeling draft that names surroundings she has not
# sensed is written once more, with SURROUNDINGS_REDO added. 0 = no check.
def surroundings_redo_on() -> bool:
    return grounded_on() and os.environ.get("ASTRA_FEELING_SURROUNDINGS_REDO", "1") == "1"


_SURROUNDINGS = re.compile(
    r"\b(?:(?:evening|morning|afternoon|soft|warm|dim|golden|fading|late)\s+light|(?:the\s+)?light\s+(?:feels|outside|in\s+the\s+room)"
    r"|sun(?:light|shine|set|rise)|in\s+the\s+air|breeze|weather|rain(?:ing)?|outside\s+(?:my|the)\s+window"
    r"|(?:the|this)\s+room\s+(?:is|feels)|candle|moonlight)\b", re.IGNORECASE)

SURROUNDINGS_REDO = ("\nYour last draft described surroundings you have not sensed (light, air, weather or the room). "
                     "Write it again: only how you feel, from your affect and body reading, in a sentence or two.")


def invents_surroundings(text) -> bool:
    return bool(_SURROUNDINGS.search(str(text or "")))


def strip_surroundings_on() -> bool:
    """ASTRA_FEELING_STRIP_SURROUNDINGS (default 1): before a surroundings redo, drop only
    sentences that invent surroundings. Off: the original text is unchanged (old path: always regenerate).
    Also requires ASTRA_FEELING_SURROUNDINGS_REDO, so turning that off stays unchanged.
    """
    return surroundings_redo_on() and os.environ.get("ASTRA_FEELING_STRIP_SURROUNDINGS", "1") == "1"


# One sentence: text ending in .!? (optional closing quotes/brackets) plus following space, or the tail.
_SENTENCE = re.compile(r".+?(?:[.!?]+(?:[\"')\]]+)?(?:\s+|$)|$)", re.DOTALL)


def strip_invented_surroundings(text) -> str:
    """Drop only sentences that invent surroundings. Off, or no such sentence: the original text, unchanged."""
    t = str(text or "")
    if not strip_surroundings_on() or not t:
        return t
    kept = []
    dropped = False
    pos = 0
    for match in _SENTENCE.finditer(t):
        if match.start() > pos:
            kept.append(t[pos:match.start()])
        sent = match.group(0)
        if invents_surroundings(sent):
            dropped = True
        else:
            kept.append(sent)
        pos = match.end()
    if pos < len(t):
        tail = t[pos:]
        if invents_surroundings(tail):
            dropped = True
        else:
            kept.append(tail)
    if not dropped:
        return t
    return "".join(kept).strip()
