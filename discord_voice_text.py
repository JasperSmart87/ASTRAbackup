"""Canonical Discord spoken reply text; no audio environment dependencies."""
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
    if not sents:
        return ""
    sents = sents[:max(1, int(max_sentences))]
    while len(sents) > 1 and estimate_seconds(" ".join(sents)) > max_seconds:
        sents.pop()
    out = " ".join(sents)
    if estimate_seconds(out) <= max_seconds:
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
    return cut.rstrip(" ,;:-") + "."


