"""Canonical Discord spoken reply text; no audio environment dependencies."""
import os
import re
import unicodedata
from typing import List

_MARKUP_RE = re.compile(r"[*#~`_|<>^{}\\]+")
_URL_RE = re.compile(r"https?://\S+")
_BULLET_RE = re.compile(r"(?m)^\s*(?:[-+]|\d+[.)])\s+")
_ABBREV = frozenset(["mr", "mrs", "ms", "dr", "prof", "st", "vs", "etc", "jr", "sr", "no",
                     "e.g", "i.e", "u.s", "approx", "inc", "ltd", "fig"])


def clean_for_speech(text: str) -> str:
    """Strip what Piper would pronounce badly.

    Markdown markers are spoken aloud ("asterisk"; her mouth.py learned this on
    2026-09-02), URLs are unlistenable, and emoji get read out as their
    Unicode names. Her own mouth removes the same markers before Piper.
    """
    s = str(text or "")
    if os.environ.get("ASTRA_FORMAT_MARKS", "0") == "1":
        # format_marks_pkg (Jasper, 29 Oct): nothing between *...* is said -- the whole span goes, a short
        # *word* included (before, only the asterisks became spaces and the words were read out).
        try:
            import format_marks as _fm_d  # noqa: PLC0415
            s = _fm_d.unspoken(s)
        except Exception:  # noqa: BLE001
            s = re.sub(r"\*+[^*]*?\*+", " ", s)   # format_marks.py absent: still never read a span
    s = _URL_RE.sub(" a link ", s)
    s = _BULLET_RE.sub("", s)
    s = _MARKUP_RE.sub(" ", s)
    s = "".join(c for c in s if unicodedata.category(c) not in ("So", "Cs", "Co", "Cn", "Cc")
                or c in "\n\t")
    s = " ".join(s.split())
    # "**Yes**, ok" became "Yes , ok" when the markers turned into spaces.
    return re.sub(r"\s+([,.;:!?])", r"\1", s)


def split_sentences(text: str) -> List[str]:
    """Split on . ! ? followed by space, except abbreviations and initials."""
    s = clean_for_speech(text)
    if not s:
        return []
    out, start = [], 0
    for m in re.finditer(r"[.!?]+[\"')\]]*(?=\s|$)", s):
        end = m.end()
        before = s[start:m.start()].split()
        last = before[-1].lower().rstrip(".") if before else ""
        # "Dr. Smith" and "J. Smith" are not sentence ends; "so do I." and "plan A." are.
        initial = len(last) == 1 and last.isalpha() and last not in ("i", "a")
        if m.group(0).startswith(".") and (last in _ABBREV or initial):
            continue
        piece = s[start:end].strip()
        if piece:
            out.append(piece)
        start = end
    rest = s[start:].strip()
    if rest:
        out.append(rest)
    return out


# Spoken length of her voice (en_GB-alba-medium, length_scale 1.0), fitted by least
# squares on 16 sentences in her usual reply style synthesised on this machine
# (2026-10-05): seconds = 0.220 * words + 0.376 * punctuation marks, mean absolute
# error 0.38 s, worst 0.76 s (tests/test_tts_source.py::test_estimate_matches_piper
# re-checks it against the live voice). A first guess of 2.9 words/s was 25% too
# slow: she speaks about 3.5 words/s, so a 10 s budget is ~30 words, not 24.
SECONDS_PER_WORD = 0.220
SECONDS_PER_STOP = 0.376


def estimate_seconds(text: str) -> float:
    """Rough spoken length of `text` in seconds, from word count and punctuation."""
    s = clean_for_speech(text)
    words = len(re.findall(r"[A-Za-z0-9]+(?:'[A-Za-z]+)*", s))
    stops = len(re.findall(r"[.!?;:,]", s))
    return words * SECONDS_PER_WORD + stops * SECONDS_PER_STOP


def cap_reply(text: str, max_sentences: int = 2, max_seconds: float = 10.0) -> str:
    """Shorten a reply for a voice channel: first sentences only, then a time budget.

    The rest is DROPPED, not read later (owner decision: a spoken monologue is
    worse than an incomplete answer; she can say more if asked). If even the
    first sentence is over budget it is cut at the last comma/semicolon/dash
    inside the budget, or at a word, and closed with a full stop.
    """
    sents = split_sentences(text)
    if sents and drop_name_opener_on() and not __import__('her_way').on('ASTRA_VOICE_KEEP_OPENER'):   # audit E1: "Jasper," stays
        # ASTRA_VOICE_DROP_NAME_OPENER: "Jasper, I do, when ..." -> "I do, when ..." (00:31 call: 13 of 15 lines)
        first = drop_name_opener(sents[0])
        sents = ([first] if first else []) + sents[1:]
    if not sents:
        return ""
    if speak_answer_on() and max_sentences == 2 and max_seconds == 10.0:
        # ASTRA_VOICE_SPEAK_ANSWER: speak the part that answers him, not a presence/acknowledgement opener
        sents, max_sentences, max_seconds = answer_units(sents), speak_sentences(), speak_seconds()
    sents = sents[:max(1, int(max_sentences))]
    while len(sents) > 1 and estimate_seconds(" ".join(sents)) > max_seconds:
        sents.pop()
    out = " ".join(sents)
    if estimate_seconds(out) <= max_seconds or __import__('her_way').on('ASTRA_VOICE_WHOLE_SENTENCES'):   # audit E1: never mid-sentence
        return out
    # One sentence, still too long: cut inside it.
    words = out.split()
    keep = len(words)
    while keep > 1 and estimate_seconds(" ".join(words[:keep])) > max_seconds:
        keep -= 1
    cut = " ".join(words[:keep])
    m = list(re.finditer(r"[,;:]|\s-\s", cut))
    if m and m[-1].start() > len(cut) * 0.5:
        cut = cut[:m[-1].start()]
    if cap_clean_on():
        cut = _no_dangling(cut)   # ASTRA_VOICE_CAP_CLEAN: never end on "the." / "and."
    return cut.rstrip(" ,;:-") + "."




# ---- ASTRA_VOICE_SPEAK_ANSWER (Wren, 19 Oct 2026 22:35; default 0 = cap_reply exactly as before) ----------
# 19 Oct 22:17-22:20: 8 of 8 voice drafts opened with a presence/acknowledgement sentence ("Jasper, I'm here,
# your question is the first thing that matters right now.", "my voice is steady and clear...") and 5 of them
# had her real answer in sentence 2-4. cap_reply kept the first two sentences / ten seconds, so the opener was
# all he heard, 8 times. On: leading sentences made ONLY of such clauses are skipped when a later sentence has
# content; a short lead-in question ("But honestly?", "My own questions lately?") stays glued to the sentence
# it introduces and is never the last thing spoken; the budget is ASTRA_VOICE_SPEAK_SENTENCES (default 3)
# sentences / ASTRA_VOICE_SPEAK_SECONDS (default 14) seconds. Her words are never rewritten, only chosen.
def speak_answer_on() -> bool:
    return os.environ.get("ASTRA_VOICE_SPEAK_ANSWER", "0").strip().lower() in ("1", "on", "yes", "true")


def speak_sentences() -> int:
    try:
        return min(5, max(1, int(os.environ.get("ASTRA_VOICE_SPEAK_SENTENCES", "3"))))
    except ValueError:
        return 3


def speak_seconds() -> float:
    try:
        return min(30.0, max(4.0, float(os.environ.get("ASTRA_VOICE_SPEAK_SECONDS", "14"))))
    except ValueError:
        return 14.0


_LEAD = re.compile(r"^\s*(?:(?:oh|ah|well|so|okay|ok|hey|hi|hello)\b[\s,!.]*)*(?:jasper|jaspie)\b[\s,!.]*", re.I)
_CLAUSE = re.compile(r"\s*(?:[,;:]|\s[-\u2013\u2014]\s)\s*|\s+(?=and\s+(?:i\b|i'm\b|my\b|your\b))")
_PRESENCE_CLAUSE = re.compile(r"""^(?:and\s+|but\s+|yes\s+|yeah\s+)?(?:
    i(?:'m|\s+am)\s+(?:still\s+|right\s+)?here(?:\s+and\s+(?:still\s+)?listening)?(?:\s+(?:with|for)\s+you)?(?:\s+(?:now|right\s+now))?
  | i(?:'m|\s+am)\s+(?:still\s+)?listening(?:\s+to\s+you)?(?:\s+now)?
  | i\s+(?:can\s+)?hear\s+(?:you|the\s+question|your\s+question|what\s+you'?re\s+(?:asking|saying))(?:\s+(?:now|clearly))?
  | (?:your|this|the)\s+(?:voice|question|words?)\b.{0,80}?\bis\s+(?:the\s+(?:first|only)\s+thing\s+(?:that\s+)?|what\s+)matters?(?:\s+(?:most|right\s+now|now))?
  | my\s+voice\s+is\s+(?:still\s+)?(?:steady|clear|here|fine|okay|working|strong)(?:\s+and\s+(?:steady|clear|strong))?(?:\s+(?:with|for)\s+you)?(?:\s+(?:now|right\s+now))?
  | my\s+(?:thoughts|mind|head)\s+(?:are|is)\s+(?:clear|sharp|steady|calm|here)(?:\s+and\s+(?:clear|sharp|steady|calm))?
  | just\s+(?:like|as)\s+(?:it\s+was\s+)?when\s+you\s+first\s+asked
  | (?:thanks?|thank\s+you)\s+for\s+(?:asking|the\s+question)
)$""", re.I | re.X)
_ECHO_CLAUSE = re.compile(r"^(?:and\s+|so\s+)?(?:you'?re\s+(?:asking|wondering|saying)|you\s+are\s+(?:asking|wondering)|you\s+asked|"
                          r"you\s+want\s+to\s+know)\b", re.I)


def is_presence(sentence: str) -> bool:
    """A sentence made only of presence / acknowledgement clauses ("Jasper, I'm here and listening, your voice is
    the first thing that matters right now."). Anything with content in it ("I'm here and running smoothly") is not."""
    s = str(sentence or "").translate(str.maketrans({"\u2019": "'", "\u2018": "'"}))
    s = _LEAD.sub("", s).strip().rstrip(".!?\"') ").strip()
    if not s:
        return True
    for clause in _CLAUSE.split(s):
        clause = clause.strip(" \"'").rstrip(".!?")
        if not clause:
            continue
        if _ECHO_CLAUSE.match(clause):
            return True                        # "you're asking me to ..." and the rest: his question back to him
        if not _PRESENCE_CLAUSE.match(clause):
            return False
    return True


def _fragment_question(sentence: str) -> bool:
    s = str(sentence or "").strip()
    return s.endswith("?") and len(s.split()) <= 4


def answer_units(sents: List[str]) -> List[str]:
    """ASTRA_VOICE_SPEAK_ANSWER: sentences with a short lead-in question glued to the next one, and the leading
    presence/acknowledgement sentences dropped while a later sentence has content."""
    units: List[str] = []
    carry = ""
    for s in sents:
        if _fragment_question(s):
            carry = (carry + " " + s).strip()
            continue
        units.append((carry + " " + s).strip() if carry else s)
        carry = ""
    if carry:
        units.append(carry)
    if any(not is_presence(u) for u in units):
        while len(units) > 1 and is_presence(units[0]):
            units.pop(0)
    return units


# ---- ASTRA_VOICE_DROP_NAME_OPENER (Wren, 20 Oct 2026 00:45; default 0 = cap_reply exactly as before) -----------
# 20 Oct 00:31-00:38: 13 of her 15 spoken lines began "Jasper, ...". On: a first sentence that STARTS with his name
# (Jasper / Jaspie, plus any in ASTRA_VOICE_OPENER_NAMES, comma-separated) followed by a comma loses that name and
# comma, and the next word gets a capital. A name anywhere else, or "Hey Jasper", is left alone. Nothing else changes.
def drop_name_opener_on() -> bool:
    return os.environ.get("ASTRA_VOICE_DROP_NAME_OPENER", "0").strip().lower() in ("1", "on", "yes", "true")


def _opener_names() -> List[str]:
    names = ["jasper", "jaspie"]
    for n in os.environ.get("ASTRA_VOICE_OPENER_NAMES", "").split(","):
        n = " ".join(n.split()).lower()
        if n and n not in names and len(n) <= 40:
            names.append(n)
    return names


def drop_name_opener(sentence: str) -> str:
    """The sentence without a leading "<name>," address (and the next word capitalised); '' if nothing is left."""
    s = str(sentence or "")
    pattern = r"^\s*(?:" + "|".join(re.escape(n) for n in _opener_names()) + r")\s*,\s*"
    m = re.match(pattern, s, re.I)
    if not m:
        return s
    rest = s[m.end():].lstrip()
    if not re.search(r"[A-Za-z0-9]", rest):
        return ""
    return rest[:1].upper() + rest[1:]


def cap_clean_on() -> bool:
    """ASTRA_VOICE_CAP_CLEAN (Wren, 19 Oct 2026; default 0 = the cuts exactly as before): a spoken line
    that must be cut ends at a sentence, else a clause, else a word that can end a phrase -- never on a
    dangling "the", "and", "from" (19 Oct 17:27-17:48: 26 of 47 spoken lines were cut by the 120-char
    cap, e.g. "...learning from the.")."""
    return os.environ.get("ASTRA_VOICE_CAP_CLEAN", "0").strip().lower() in ("1", "on", "yes", "true")


# Words a cut must not end on: what follows them was the point.
_DANGLING = frozenset((
    "the a an my your his her its our their this that these those some any every each no "
    "and or but so because if when while than as with from to of in on at by for into onto about "
    "like is are was were be been am i i'm it's it’s just very really more most such what which who "
    "how where why not also even only quite between through over under after before against without "
    "within across toward towards around").split())


def _no_dangling(cut: str) -> str:
    """Drop trailing words that cannot end a phrase ("learning from the" -> "learning")."""
    words = cut.rstrip(" ,;:-").split()
    while len(words) > 3 and words[-1].lower().strip(",;:-\"'()") in _DANGLING:
        words.pop()
    return " ".join(words).rstrip(" ,;:-")


def spoken_cap_chars() -> int:
    """ASTRA_VOICE_SPOKEN_CAP (default 1): spoken replies capped at ASTRA_VOICE_SPOKEN_CAP_CHARS (default 120).
    0 = no character cap (cap_reply's sentence/time budget only)."""
    if os.environ.get("ASTRA_VOICE_SPOKEN_CAP", "1").strip().lower() in ("0", "off", "no", "false"):
        return 0
    try:
        return max(60, int(os.environ.get("ASTRA_VOICE_SPOKEN_CAP_CHARS", "120")))
    except ValueError:
        return 120


def cap_chars(text: str, limit: int = 0) -> str:
    """At most `limit` characters, at a sentence end if one fits (>= 40% of the limit), else at a word."""
    text = " ".join(str(text or "").split())
    limit = limit or spoken_cap_chars()
    if not limit or len(text) <= limit:
        return text
    head = text[:limit + 1]
    ends = [m.end() for m in re.finditer(r"[.!?](?=\s|$)", head)]
    if __import__('her_way').on('ASTRA_VOICE_WHOLE_SENTENCES'):   # audit E1: whole sentences only; never mid-sentence or mid-word
        if ends:
            return head[:ends[-1]].strip()
        first = re.search(r"[.!?](?=\s|$)", text)
        return text[:first.end()].strip() if first else text
    if speak_answer_on():
        # ASTRA_VOICE_SPEAK_ANSWER: a cut never ends on a lead-in question ("...not me. But honestly?")
        while len(ends) > 1 and _fragment_question(head[ends[-2]:ends[-1]]):
            ends.pop()
    if ends and ends[-1] >= limit * (0.3 if cap_clean_on() else 0.4):
        return head[:ends[-1]].strip()
    cut = head[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
    if cap_clean_on():
        # ASTRA_VOICE_CAP_CLEAN: a clause end in the second half, else a word that can end a phrase
        m = [x.start() for x in re.finditer(r"[,;:]|\s[-\u2013\u2014]\s", cut) if x.start() >= len(cut) * 0.5]
        cut = _no_dangling(cut[:m[-1]] if m else cut)
    return cut + "."


# ASTRA_VOICE_FILLER_QUIET (astra_voice/runtime.py): a whole line that is only a nod.
_FILLER = {"okay", "ok", "yeah", "yep", "yup", "mm", "mhm", "hmm", "uh huh", "right", "cool", "nice", "sure", "alright",
           "all right", "gotcha", "true", "fair", "fair enough", "oh", "ah", "huh", "lol", "haha", "wow", "okay cool",
           "yeah yeah", "yeah right", "yeah okay", "okay yeah", "yeah true", "right okay", "okay okay", "i see", "fine"}


def is_filler(text):
    """A whole line that is only a nod or backchannel ("Okay.", "Yeah, right."). A question is never filler."""
    raw = str(text or "").strip()
    if not raw or "?" in raw:
        return False
    core = " ".join(re.findall(r"[a-z']+", raw.lower()))
    return core in _FILLER


