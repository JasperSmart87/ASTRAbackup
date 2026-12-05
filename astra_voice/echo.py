"""echo.py -- keep her own voice out of the call log as if it were a person.

Discord does not hand a bot's audio back to the bot, so there is no digital
echo. The echo that happens is ACOUSTIC: a participant plays her through
speakers, their microphone picks her up, Discord carries it as THEIR stream,
and the segmenter and Whisper write her words down under their account. The
plan names it in the failure list (Stage 3: "false-address replies; echo") and
the owner's rule is that her own voice transcribed as a person is one of the
few failures worth guarding against even in a hobby build: it would be filed
under a friend's name, answered by her, and (Stage 3) start a loop.

    guard = EchoGuard(clock)
    guard.she_spoke("I liked the ending best.", t0, t1)     # per clause she plays
    guard.is_echo(transcript.text, transcript.start, transcript.end)

A transcript is an echo when BOTH hold:
  (1) it falls inside the time a line of hers was playing, the mute tail after
      it (default 1.5 s: room reverb, the segmenter's hangover, the network),
      or (stricter) a few seconds later; and
  (2) its words are, to a similarity threshold, words she said.
Time alone would swallow a person's quick "yes" right after her; text alone
would swallow a person who really repeats her line a minute later. Neither
alone is enough, so both are asked.

All times (t0, t1, t, t_end) are in ONE time base, whatever the caller uses (the
Segmenter's clock, time.monotonic, in practice). `clock` is only the default
for a missing time and is injectable so tests never sleep.

THE THRESHOLDS (tuned on the noise corpus in tests/echo_corpus.py, 20 lines of
hers x 10 simulated noisy copies per noise level, against 30 ordinary human
lines x her 20 lines = 600 pairs; the simulation is word drops, near-spellings,
a cut fragment and a filler, NOT a recording of a room). The measure is the
share of the transcript's words found in her line, where a run of two or more
words counts in full, a lone word of five letters or more in full and a lone
short word half (two unrelated sentences share scattered function words; a
copy shares runs), and a word counts as matching when it is the same or a near
spelling (difflib ratio >= 0.8: Whisper writes "astro" for "astra"):

    zone  when the transcript begins                           needs score >=
    live  while a line of hers plays (0.3 s early slack)        0.65
    tail  within the mute tail after the line                   0.70
    late  up to `window` (6 s) after the line                   0.80

Measured at the live threshold: 0 of 600 ordinary pairs flagged; of the noisy
copies 100% (light noise), 95% (medium) and 91% (heavy) are flagged; at the
late threshold 98%, 89% and 67%. A person who REPEATS her words back ("that is
a good question") scores 1.0 and is flagged: text cannot tell a parrot from an
echo, only the time window can, which is why the late zone is the strictest.
A flagged line is not lost: calllog files it as k="echo" with its text.

The score divides by max(words in transcript, min(4, words in her line)): a
one-word "yes" that is also in her line scores 0.25, not 1.0, so a person's
short answer is not eaten; a line of hers that is itself one or two words is
still matched whole ("hmm okay" back to her scores 1.0).
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from difflib import SequenceMatcher
from typing import Any, Callable, Deque, Dict, List, Optional, Sequence, Tuple

MUTE_TAIL_S = 1.5
WINDOW_S = 6.0
LEAD_S = 0.3
THR_LIVE = 0.65
THR_TAIL = 0.70
THR_LATE = 0.80
FUZZY_TOKEN = 0.80
MIN_DENOM_CAP = 4
LONE_WORD_MIN_LEN = 5
LONE_SHORT_WEIGHT = 0.5
_SECONDS_PER_WORD = 0.4          # an estimate of her speaking time when t1 is not given

_WORD_RE = re.compile(r"[a-z0-9']+")
# curly single quotes to a straight one (ordinals: this file stays ASCII)
_APOSTROPHES = {0x2018: 39, 0x2019: 39}


def tokens(text: Any) -> List[str]:
    """Lowercase words, apostrophes dropped ("don't" and "dont" are one word:
    Whisper is not consistent about them)."""
    t = str(text or "").lower().translate(_APOSTROPHES)
    return [w for w in (m.replace("'", "") for m in _WORD_RE.findall(t)) if w]


def _same_word(a: str, b: str) -> bool:
    if a == b:
        return True
    if min(len(a), len(b)) < 4:
        return False
    if 2.0 * min(len(a), len(b)) / (len(a) + len(b)) < FUZZY_TOKEN:
        return False                               # the ratio cannot reach the bar at these lengths
    return SequenceMatcher(None, a, b).ratio() >= FUZZY_TOKEN


def score(transcript_tokens: Sequence[str], her_tokens: Sequence[str]) -> float:
    """Share of the transcript's words found, in order, in her line (see the
    module docstring for the denominator). 0.0 for an empty side."""
    if not transcript_tokens or not her_tokens:
        return 0.0
    canon: List[str] = []
    for w in transcript_tokens:
        pick = w
        if w not in her_tokens:
            for h in her_tokens:
                if _same_word(w, h):
                    pick = h
                    break
        canon.append(pick)
    sm = SequenceMatcher(None, canon, list(her_tokens), autojunk=False)
    matched = 0
    for b in sm.get_matching_blocks():
        # A copy of her line, even a noisy one, shares RUNS of words with it. Two
        # unrelated sentences share function words scattered along it ("can you
        # say that again" against "I can see why you would say that" is four
        # shared words in order and none of them a run). So a run counts in full,
        # a lone content-length word counts in full, and a lone short word
        # counts half (it is how a noisy copy breaks up, and also how
        # coincidence looks).
        if b.size >= 2:
            matched += b.size
        elif b.size == 1:
            if len(canon[b.a]) >= LONE_WORD_MIN_LEN or len(her_tokens) == 1:
                matched += 1                         # (her whole line being one word: "hmm")
            else:
                matched += LONE_SHORT_WEIGHT
    denom = max(len(transcript_tokens), min(MIN_DENOM_CAP, len(her_tokens)))
    return matched / float(denom)


class EchoGuard:
    """What she said and when, and whether a transcript is that coming back.
    Thread-safe: the player thread calls she_spoke, the STT thread is_echo."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, *,
                 mute_tail: float = MUTE_TAIL_S, window: float = WINDOW_S, lead: float = LEAD_S,
                 thr_live: float = THR_LIVE, thr_tail: float = THR_TAIL, thr_late: float = THR_LATE,
                 keep: int = 16):
        self._clock = clock
        self.mute_tail = float(mute_tail)
        self.window = max(float(window), self.mute_tail)
        self.lead = float(lead)
        self.thr = {"live": float(thr_live), "tail": float(thr_tail), "late": float(thr_late)}
        self._lines: Deque[Tuple[float, float, List[str], str]] = deque(maxlen=max(1, int(keep)))
        self._lock = threading.Lock()

    # -- what she said
    def she_spoke(self, text: Any, t0: Optional[float] = None, t1: Optional[float] = None) -> None:
        """Record a line of hers that played from t0 to t1. t1 may be missing
        (estimated from the word count); never raises."""
        try:
            toks = tokens(text)
            if not toks:
                return
            a = float(self._clock() if t0 is None else t0)
            b = float(a + _SECONDS_PER_WORD * len(toks) if t1 is None else t1)
            if b < a:
                b = a
            with self._lock:
                self._lines.append((a, b, toks, str(text)[:200]))
        except Exception:  # noqa: BLE001 -- the guard failing must not stop her speaking
            return

    def clear(self) -> None:
        with self._lock:
            self._lines.clear()

    # -- is this her coming back?
    def _zone(self, a0: float, a1: float, l0: float, l1: float) -> Optional[str]:
        if a1 >= l0 - self.lead and a0 <= l1:
            return "live"
        if a1 >= l0 - self.lead and a0 <= l1 + self.mute_tail:
            return "tail"
        if l1 + self.mute_tail < a0 <= l1 + self.window:
            return "late"
        return None

    def explain(self, text: Any, t: Optional[float] = None, t_end: Optional[float] = None) -> Dict[str, Any]:
        """The decision and what it rests on: {echo, score, zone, threshold,
        line}. For tests, tuning and the log; is_echo is its boolean."""
        out: Dict[str, Any] = {"echo": False, "score": 0.0, "zone": None, "threshold": None, "line": None}
        try:
            tt = tokens(text)
            if not tt:
                return out
            a0 = float(self._clock() if t is None else t)
            a1 = a0 if t_end is None else max(float(t_end), a0)
            with self._lock:
                lines = list(self._lines)
            hits = []
            for (l0, l1, toks, raw) in lines:
                z = self._zone(a0, a1, l0, l1)
                if z:
                    hits.append((l0, l1, toks, raw, z))
            if not hits:
                return out
            hits.sort(key=lambda h: h[0])
            cands = [(h[2], h[3], h[4]) for h in hits]
            if len(hits) > 1:
                # a segment can span two clauses of hers with no gap between them
                cands.append((sum((h[2] for h in hits), []), " ".join(h[3] for h in hits),
                              _loosest(h[4] for h in hits)))
            for toks, raw, z in cands:
                s = score(tt, toks)
                thr = self.thr[z]
                if s >= thr and s > out["score"]:
                    out.update(echo=True, score=round(s, 3), zone=z, threshold=thr, line=raw)
                elif not out["echo"] and s > out["score"]:
                    out.update(score=round(s, 3), zone=z, threshold=thr, line=raw)
            return out
        except Exception:  # noqa: BLE001 -- unsure means "a person said it": never drop a person
            return out

    def is_echo(self, text: Any, t: Optional[float] = None, t_end: Optional[float] = None) -> bool:
        """True when the transcript is her own line coming back (see the module
        docstring). t is when the transcript's speech BEGAN, t_end when it
        ended (optional); both in the base of she_spoke."""
        return bool(self.explain(text, t, t_end)["echo"])

    def is_muted(self, t: Optional[float] = None) -> bool:
        """Is `t` inside a line of hers or its mute tail? Time only, no text:
        for the part that must not take "somebody is speaking" at face value
        while she is the one speaking (barge-in)."""
        try:
            a = float(self._clock() if t is None else t)
            with self._lock:
                lines = list(self._lines)
            return any(l0 - self.lead <= a <= l1 + self.mute_tail for (l0, l1, _, _) in lines)
        except Exception:  # noqa: BLE001
            return False


def _loosest(zones) -> str:
    """The most lenient zone of a set (live < tail < late in strictness)."""
    order = {"live": 0, "tail": 1, "late": 2}
    return min(zones, key=lambda z: order[z])
