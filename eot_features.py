"""Timing and ASR-shape features for the end-of-turn shadow scorer (Stage A).

Features are numbers only. Transcript text may be read to build shape flags
(question mark, conjunction, filler, word count) and is then discarded — it is
never stored in the harvest archive or the shadow log. Raw Discord ids are
hashed. Raw audio is never read.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

# Astra (23 Nov 2026): mid-thought = same speaker resumes after a 2–5 s pause.
MID_THOUGHT_MIN_S = 2.0
MID_THOUGHT_MAX_S = 5.0
# Astra: a true end is a pause ≥5 s where no speech follows for 10+ s.
TRUE_END_SILENCE_S = 10.0
EARLY_CUT_MAX_S = MID_THOUGHT_MIN_S  # same-speaker resume sooner than 2 s

_CONJ_END = re.compile(r"(?i)\b(and|but|or|so|because|if|when|that|then|though|although)\s*[,.]?\s*$")
_CONT_START = re.compile(r"(?i)^\s*(and|but|or|so|also|then|yeah|yes|i mean|like|uh|um)\b")
_FILLER = re.compile(r"(?i)^\s*((yeah|yep|yup|yes|ok|okay|right|sure|uh|um|mm|mhm|hmm|ah)[.!?]?)\s*$")
_ELLIPSIS = re.compile(r"(\.\.\.|…|—|--)\s*$")

EOT_FEATURES = [
    "dur_s",
    "n_words",
    "n_chars",
    "ends_question",
    "ends_ellipsis",
    "ends_comma",
    "ends_conj",
    "starts_cont",
    "is_short",
    "is_filler",
    "avg_logprob",
    "no_speech_prob",
    "overlapped",
    "dropped_before",
    "gap_prev_same_s",
    "gap_prev_any_s",
    "spk_prior_n",
    "spk_prior_median_gap_s",
    "has_prev_same",
]


def _mono(row: Dict[str, Any], *keys: str) -> Optional[float]:
    for k in keys:
        if row.get(k) is not None:
            try:
                return float(row[k])
            except (TypeError, ValueError):
                pass
    return None


def _f(x: Any, default: float = 0.0) -> float:
    try:
        if x is None:
            return default
        return float(x)
    except (TypeError, ValueError):
        return default


def _b(x: Any) -> float:
    return 1.0 if x else 0.0


def _median(xs: List[float]) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    n = len(s)
    mid = n // 2
    if n % 2:
        return float(s[mid])
    return 0.5 * (s[mid - 1] + s[mid])


def shape_flags(text: Any) -> Dict[str, float]:
    raw = str(text or "")
    words = raw.split()
    stripped = raw.strip()
    return {
        "n_words": float(len(words)),
        "n_chars": float(len(stripped)),
        "ends_question": _b(stripped.endswith("?")),
        "ends_ellipsis": _b(bool(_ELLIPSIS.search(stripped))),
        "ends_comma": _b(stripped.endswith(",")),
        "ends_conj": _b(bool(_CONJ_END.search(stripped))),
        "starts_cont": _b(bool(_CONT_START.search(stripped))),
        "is_short": _b(len(words) <= 2),
        "is_filler": _b(bool(_FILLER.match(stripped))),
    }


def prior_gaps(row: Dict[str, Any], prior: Iterable[Dict[str, Any]]) -> Dict[str, float]:
    """Gaps and this-call speaker history using only rows that ended before this one."""
    t0 = _mono(row, "t0", "t") or 0.0
    uid = row.get("user_id")
    prev_same = prev_any = None
    same_gaps: List[float] = []
    last_same_t1 = None
    n_same = 0
    for p in prior:
        if p is row:
            continue
        if p.get("k") not in (None, "utt"):
            # her/ev/join are "any speech" for gap_prev_any, but speaker history is utt-only
            if p.get("k") not in ("utt", "her"):
                continue
        pt1 = _mono(p, "t1", "t")
        if pt1 is None or pt1 > t0 + 1e-9:
            continue
        if prev_any is None or pt1 > prev_any:
            prev_any = pt1
        if p.get("k") == "utt" and p.get("user_id") == uid and uid is not None:
            n_same += 1
            if last_same_t1 is not None:
                g = (_mono(p, "t0", "t") or pt1) - last_same_t1
                if g >= 0:
                    same_gaps.append(g)
            last_same_t1 = pt1
            if prev_same is None or pt1 > prev_same:
                prev_same = pt1
    return {
        "gap_prev_same_s": (t0 - prev_same) if prev_same is not None else 0.0,
        "gap_prev_any_s": (t0 - prev_any) if prev_any is not None else 0.0,
        "has_prev_same": _b(prev_same is not None),
        "spk_prior_n": float(n_same),
        "spk_prior_median_gap_s": _median(same_gaps),
    }


def eot_features(row: Dict[str, Any], prior: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, float]:
    """P(turn complete) features available at the moment the segment closed."""
    t0 = _mono(row, "t0", "t") or 0.0
    t1 = _mono(row, "t1", "t") or t0
    f: Dict[str, float] = {
        "dur_s": max(0.0, t1 - t0),
        "avg_logprob": _f(row.get("avg_logprob")),
        "no_speech_prob": _f(row.get("no_speech_prob")),
        "overlapped": _b(row.get("overlapped")),
        "dropped_before": _f(row.get("dropped_before")),
    }
    f.update(shape_flags(row.get("text")))
    f.update(prior_gaps(row, prior or []))
    # drop anything not in the pinned name list (keeps the archive numeric and stable)
    return {k: float(f.get(k, 0.0) or 0.0) for k in EOT_FEATURES}


def label_eot(row: Dict[str, Any], others: Iterable[Dict[str, Any]], *,
              end_t: Optional[float] = None, last_mono: Optional[float] = None) -> Dict[str, Any]:
    """Heuristic labels from later events in the same call. Never uses raw text.

    y=0 mid_thought: same speaker resumes after a pause in [2, 5) s (Astra).
    y=0 early_cut: same speaker resumes sooner than 2 s.
    y=1 true_end: no speech from anyone for ≥10 s (Astra).
    y=1 weak_complete: someone else (or her) starts after ≥5 s and the original speaker does not resume.
    y=None: not yet knowable (call still open / no horizon).
    """
    t1 = _mono(row, "t1", "t")
    uid = row.get("user_id")
    if t1 is None:
        return {"y": None, "label_src": "no_t1", "gap_same_s": None, "gap_any_s": None}
    next_same = next_any = None
    for o in others:
        if o is row:
            continue
        k = o.get("k")
        if k not in ("utt", "her"):
            continue
        ot0 = _mono(o, "t0", "t")
        if ot0 is None or ot0 < t1 - 1e-9:
            continue
        if next_any is None or ot0 < next_any:
            next_any = ot0
        if k == "utt" and uid is not None and o.get("user_id") == uid:
            if next_same is None or ot0 < next_same:
                next_same = ot0
    gap_same = None if next_same is None else float(next_same - t1)
    gap_any = None if next_any is None else float(next_any - t1)
    out = {"gap_same_s": gap_same, "gap_any_s": gap_any}
    if next_any is None:
        horizon = end_t if end_t is not None else last_mono
        if horizon is None:
            return dict(out, y=None, label_src="no_outcome")
        silence = float(horizon) - t1
        if end_t is not None and silence + 1e-9 >= TRUE_END_SILENCE_S:
            return dict(out, y=1, label_src="true_end")
        return dict(out, y=None, label_src="no_outcome")
    if gap_same is not None and 0 <= gap_same < EARLY_CUT_MAX_S:
        return dict(out, y=0, label_src="early_cut")
    if gap_same is not None and EARLY_CUT_MAX_S <= gap_same < MID_THOUGHT_MAX_S:
        return dict(out, y=0, label_src="mid_thought")
    if gap_any is not None and gap_any + 1e-9 >= TRUE_END_SILENCE_S:
        return dict(out, y=1, label_src="true_end")
    if gap_same is None and gap_any is not None and gap_any + 1e-9 >= MID_THOUGHT_MAX_S:
        return dict(out, y=1, label_src="weak_complete")
    return dict(out, y=None, label_src="unlabelled")
