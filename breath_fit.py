"""ASTRA_BREATH_FIT (fix174, Wren for Jasper, 30 Nov 2026; only "1" = on).

Live 30 Nov 2026 02:29: a three-part question (what she wants, what worries her, what she would add) got a 1358-char
draft clipped to the fixed "brief" budget (640 chars) mid-sentence at "(e." - the sentence splitter took the "e." of
"e.g." (with its opening bracket) for a full stop. The voice had already said 43 chars past the cut; they were saved
as a second chat line. The breath "continue" then asked the model for new words and got a fresh, unrelated passage,
and the 754 cut chars were in no record at all. Only the first of the three questions was answered.

With the switch on (brain.py think(), chat path):
  * the budget follows the message: an explicit [CharLim=N] / [TokenLim=N] tag sets it; otherwise each explicit
    question gets room (QUESTION_TOKENS each after the first, up to "long"); one plain question stays "brief";
  * the clip keeps whole sentences: no cut after an abbreviation (e.g., i.e., etc., Mr., Dr., vs., No. 3), an
    initial, a decimal, or inside an open bracket or quote; the last complete sentence before the budget wins;
  * the written reply always covers what the voice already said (extended to the end of that sentence), so the
    chat shows one message that matches the voice;
  * a continuation after a cut is the next part of her own cut text, verbatim, not a new generation;
  * every cut is logged in full ([BREATH] cut ...) and appended to logs/breath_cuts.jsonl.
Off: brain.py never imports this module; the breath path is exactly as before.
"""
import json
import os
import re
import time

BRIEF_TOKENS = 160
LONG_TOKENS = 1400
QUESTION_TOKENS = 140
CHARS_PER_TOKEN = 4

_TAG = re.compile(r"\[\s*(char|token)\s*lim(?:it)?\s*[=:]\s*(\d{1,6})\s*\]", re.I)
_ABBREV = {"e.g", "i.e", "cf", "vs", "viz", "approx", "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "sgt",
           "capt", "lt", "dept", "ph.d", "eg", "ie", "etc", "a.m", "p.m", "u.s", "u.k", "a.i", "inc", "ltd"}
# abbreviations that often END a sentence too: a boundary only when the next word starts with a capital (or nothing)
_MAYBE_END = {"etc", "a.m", "p.m", "u.s", "u.k", "a.i", "inc", "ltd"}
# words that are abbreviations only before a number ("No. 3", "Fig. 2", "Nov. 30"); otherwise ordinary words
_BEFORE_NUMBER = {"no", "nos", "vol", "fig", "figs", "p", "pp", "ch", "art", "sec", "jan", "feb", "mar", "apr",
                  "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}
_WH = (r"what|how|why|which|who|whom|whose|where|when|whether|is|are|am|was|were|do|does|did|can|could|would|"
       r"will|shall|should|may|might|have|has|had|any|anything|is there|are there")
_Q_CLAUSE_HEAD = re.compile(r"^\W*(?:and|or|but|also|so|plus)?\s*(?:" + _WH + r")\b", re.I)
_OPENERS = {"(": ")", "[": "]", "{": "}", "\u201c": "\u201d"}


def on():
    return os.environ.get("ASTRA_BREATH_FIT", "0") == "1"


# ---------------------------------------------------------------- what the message asks for
def length_tag(text):
    """(chars, kind) from the last [CharLim=N] / [TokenLim=N] in the message, or None."""
    m = None
    for m in _TAG.finditer(str(text or "")):
        pass
    if not m:
        return None
    n = int(m.group(2))
    return (n * CHARS_PER_TOKEN if m.group(1).lower() == "token" else n), m.group(1).lower()


def count_questions(text):
    """Explicit questions: each '?' sentence counts at least once; a sentence that lists several questions
    ("What would you want, what worries you, and is there anything to add?") counts each clause that starts
    like a question."""
    t = _TAG.sub(" ", str(text or ""))
    n = 0
    for sent in re.findall(r"[^.!?\n]*\?", t):
        clauses = [c for c in re.split(r"[,;:]|\s-\s|\u2014", sent) if c.strip()]
        heads = sum(1 for c in clauses if _Q_CLAUSE_HEAD.match(c.strip()))
        n += max(1, heads)
    return n


def plan(user_text):
    """Budget for this reply: {"tokens", "chars", "questions", "why", "label"}."""
    q = count_questions(user_text)
    tag = length_tag(user_text)
    if tag:
        chars = max(BRIEF_TOKENS * CHARS_PER_TOKEN, min(LONG_TOKENS * CHARS_PER_TOKEN, int(tag[0])))
        tokens = (chars + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN
        why = f"{tag[1]} limit tag"
    elif q >= 2:
        tokens = min(LONG_TOKENS, BRIEF_TOKENS + QUESTION_TOKENS * (q - 1))
        chars = tokens * CHARS_PER_TOKEN
        why = f"{q} questions"
    else:
        tokens, chars, why = BRIEF_TOKENS, BRIEF_TOKENS * CHARS_PER_TOKEN, "one plain turn"
    label = "brief" if tokens <= BRIEF_TOKENS else ("ordinary" if tokens <= 480 else "long")
    return {"tokens": int(tokens), "chars": int(chars), "questions": q, "why": why, "label": label}


def prompt_note(fit):
    """One plain line for her system text when the message asks several things (no numbers: counts in the prompt
    get recited)."""
    if fit and fit.get("questions", 0) >= 2:
        return f" They asked {fit['questions']} things in this message; answer each of them."
    return ""


# ---------------------------------------------------------------- where a sentence really ends
def _token_before(text, i):
    """The word that ends at the stop at text[i] (without the stop), lower-case, outer punctuation stripped."""
    j = i
    while j > 0 and not text[j - 1].isspace():
        j -= 1
    tok = text[j:i].lower()
    return tok.lstrip("(\"'\u201c\u2018[*_")


def _next_word(text, k):
    m = re.match(r"\s*[\"'\u201c\u2018(\[*_]*(\S)", text[k:])
    return m.group(1) if m else ""


def sentence_ends(text):
    """Offsets just past each real sentence end, as (offset, balanced). balanced = no bracket or quote open there."""
    t = str(text or "")
    out = []
    depth = {")": 0, "]": 0, "}": 0, "\u201d": 0}
    straight_q = 0
    i, n = 0, len(t)
    while i < n:
        ch = t[i]
        if ch in _OPENERS:
            depth[_OPENERS[ch]] += 1
        elif ch in depth:
            depth[ch] = max(0, depth[ch] - 1)
        elif ch == '"':
            straight_q += 1
        if ch in ".!?\u2026":
            k = i + 1
            while k < n and t[k] in ".!?\u2026":
                k += 1
            stop_end = k
            # closing marks that belong to the sentence: ) ] " ” ’ ' *
            while k < n and t[k] in ")]}\"\u201d\u2019'*_":
                c = t[k]
                if c in depth:
                    depth[c] = max(0, depth[c] - 1)
                elif c == '"':
                    straight_q += 1
                k += 1
            if k >= n or t[k].isspace():
                real = True
                if t[i] == "." and stop_end == i + 1:
                    tok = _token_before(t, i)
                    nxt = _next_word(t, k)
                    if re.fullmatch(r"[a-z]", tok):                       # an initial: "J. Smith", "(e."
                        real = False
                    elif tok in _ABBREV or tok.rstrip(".") in _ABBREV:
                        real = tok.rstrip(".") in _MAYBE_END and (nxt.isupper() or not nxt)
                    elif tok in _BEFORE_NUMBER and nxt[:1].isdigit():
                        real = False
                    elif re.fullmatch(r"[a-z](?:\.[a-z])+", tok):          # e.g / i.e / u.s written without the end
                        real = False
                    elif tok.isdigit() and nxt[:1].isdigit():              # "No. 3. 5" style lists stay whole
                        real = False
                if real and k > stop_end and nxt.islower():
                    real = False                                           # "(one. two.) we went on": same sentence
                if real:
                    balanced = all(v == 0 for v in depth.values()) and straight_q % 2 == 0
                    out.append((k, balanced))
            i = k
            continue
        i += 1
    return out


def _word_cut(t, cap):
    cut = t[:cap]
    sp = cut.rfind(" ")
    if sp > 8:
        cut = cut[:sp]
    return cut.rstrip(" ,;:(\u2014-")


def _spoken_end(text, spoken):
    """Index in text where the already-spoken words end, or 0 when the voice said something else."""
    if not spoken:
        return 0
    try:
        from speech_early import _walk  # noqa: PLC0415
        status, i, _j = _walk(text, spoken)
        if status in ("head_exhausted", "full_exhausted"):
            return i
    except Exception:  # noqa: BLE001
        pass
    return 0


def clip(text, cap_chars, spoken=""):
    """(kept, remainder). kept = whole sentences up to cap_chars, never ending on an abbreviation or inside an open
    bracket/quote, and never shorter than what the voice already said (extended to that sentence's end)."""
    t = str(text or "").strip()
    cap = max(24, int(cap_chars or 0))
    ends = sentence_ends(t)
    sp_end = _spoken_end(t, spoken)
    if len(t) <= cap and sp_end <= len(t):
        return t, ""
    cut = 0
    fit = [e for e, bal in ends if e <= cap]
    good = [e for e, bal in ends if e <= cap and bal]
    if good:
        cut = good[-1]
    elif fit:
        cut = fit[-1]
    if sp_end > cut:
        later = [e for e, bal in ends if e >= sp_end and bal] or [e for e, _b in ends if e >= sp_end]
        cut = later[0] if later else len(t)
    if cut <= 0:
        kept = _word_cut(t, cap)
        return kept, t[len(kept):].strip()
    return t[:cut].strip(), t[cut:].strip()


# ---------------------------------------------------------------- the record of what was cut
def record_cut(before, kept, remainder, fit, log=None, path=None):
    if not remainder:
        return
    if log is not None:
        log.info(f"[BREATH] cut {len(remainder)} chars (kept {len(kept)} of {len(before)}; budget "
                 f"{fit.get('chars')} chars for {fit.get('why')}); the cut text: {remainder!r}")
    try:
        p = path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "breath_cuts.jsonl")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": round(time.time(), 1), "budget_chars": fit.get("chars"),
                                 "why": fit.get("why"), "kept_chars": len(kept), "draft_chars": len(before),
                                 "cut": remainder}, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001
        if log is not None:
            log.debug(f"[BREATH] cut not written to breath_cuts.jsonl: {e}")


def continuation(remainder, cap_chars):
    """The next part of her own cut text (whole sentences up to cap_chars), verbatim."""
    nxt, _rest = clip(remainder, cap_chars)
    return nxt
