"""Score what a segmenter produced against the scenario's answer sheet.

Three questions, in the order they matter for her:
  1. ATTRIBUTION - did every segment land on the account that really spoke? (wrong_user)
  2. COVERAGE    - was every sentence heard, and was nothing invented? (missed, false_segments)
  3. BOUNDARIES  - how far are the segment edges from the true edges? (start_err_ms, end_err_ms)

`offset_s` is the nominal network delay the frames carry (0.04 s with the default
impairments in arrival mode; capture-time frames already include it): truth times are
shifted by it before comparing. Errors are signed: positive start error = the segment began
LATE (the first soft sounds are in the pre-roll, not in `start`), positive end error = it ended LATE.

A truth is "heard" when the segments of ITS user overlapping it cover at least `cover` of it.
`expect` says which truth kinds are supposed to produce a segment: by default only real
speech, so a segment on an 'echo' or a 'clip' is a false segment for coverage purposes (it is
still listed under by_kind so an echo test can find it).
"""
from __future__ import annotations

import dataclasses
from typing import Dict, Iterable, List, Sequence

from .scenario import Truth

DEFAULT_COVER = 0.5
_TOUCH = 0.05            # seconds of overlap that count as "touching"


@dataclasses.dataclass
class Match:
    truth: Truth
    segment: object
    start_err_ms: float
    end_err_ms: float


@dataclasses.dataclass
class Score:
    truths: List[Truth]
    segments: List[object]
    matches: List[Match] = dataclasses.field(default_factory=list)       # 1 segment <-> 1 sentence, clean
    merged: List[object] = dataclasses.field(default_factory=list)       # segments holding 2+ sentences of one user
    split: List[Truth] = dataclasses.field(default_factory=list)         # sentences spread over 2+ segments
    missed: List[Truth] = dataclasses.field(default_factory=list)        # sentences not covered enough
    false_segments: List[object] = dataclasses.field(default_factory=list)   # touch no sound that should be heard
    wrong_user: List[object] = dataclasses.field(default_factory=list)       # touch only OTHER users' speech
    by_kind: Dict[str, List[object]] = dataclasses.field(default_factory=dict)  # segments touching a truth of that kind

    @property
    def start_err_ms(self) -> List[float]:
        return [m.start_err_ms for m in self.matches]

    @property
    def end_err_ms(self) -> List[float]:
        return [m.end_err_ms for m in self.matches]


def _ov(a0: float, a1: float, b0: float, b1: float) -> float:
    return min(a1, b1) - max(a0, b0)


def _covered(intervals) -> float:
    """Length of the interval union; overlapping/duplicate samples count once."""
    total, end = 0.0, None
    for start, stop in sorted(intervals):
        if stop <= start:
            continue
        if end is None or start > end:
            total += stop - start
            end = stop
        elif stop > end:
            total += stop - end
            end = stop
    return total


def score(truths: Iterable[Truth], segments: Sequence, *, offset_s: float = 0.0,
          expect: Sequence[str] = ("speech",), cover: float = DEFAULT_COVER) -> Score:
    # A bot's speech is its own kind ('bot'): nobody expects a transcript of it (the receiver is
    # meant to drop it), so a segment on it is a false segment unless `expect` says 'bot'.
    truths = [dataclasses.replace(t, kind="bot") if (t.bot and t.kind != "her") else t
              for t in truths if t.kind != "her"]      # she is in nobody's stream
    segs = list(segments)
    sc = Score(truths=truths, segments=segs)
    span = [(t.t0 + offset_s, t.t1 + offset_s) for t in truths]

    # who touches whom
    touch = [[_ov(s.start, s.end, *span[ti]) for ti in range(len(truths))] for s in segs]

    for si, s in enumerate(segs):
        own_exp = [ti for ti, t in enumerate(truths)
                   if t.user_id == s.user_id and t.kind in expect and touch[si][ti] > _TOUCH]
        foreign = [ti for ti, t in enumerate(truths)
                   if t.user_id != s.user_id and t.kind in expect and t.kind != "clip" and touch[si][ti] > _TOUCH]
        for ti, t in enumerate(truths):
            if touch[si][ti] > _TOUCH:
                sc.by_kind.setdefault(t.kind, []).append(s)
        if own_exp:
            if len(own_exp) >= 2:
                sc.merged.append(s)
        elif foreign:
            sc.wrong_user.append(s)
        else:
            sc.false_segments.append(s)

    for ti, t in enumerate(truths):
        if t.kind not in expect:
            continue
        mine = [si for si, s in enumerate(segs) if s.user_id == t.user_id and touch[si][ti] > _TOUCH]
        d = span[ti][1] - span[ti][0]
        got = _covered((max(segs[si].start, span[ti][0]),
                        min(segs[si].end, span[ti][1])) for si in mine)
        if got < cover * d:
            sc.missed.append(t)
            continue
        if len(mine) >= 2:
            sc.split.append(t)
            continue
        s = segs[mine[0]]
        others = [tj for tj, u in enumerate(truths)
                  if tj != ti and u.user_id == s.user_id and u.kind in expect and touch[mine[0]][tj] > _TOUCH]
        if not others:
            sc.matches.append(Match(t, s, (s.start - span[ti][0]) * 1000.0, (s.end - span[ti][1]) * 1000.0))
    return sc
