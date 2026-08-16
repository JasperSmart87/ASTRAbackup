#!/usr/bin/env python3
"""
body_jurist.py -- checking what she says about herself against what happened.

WHY HER OWN RECORD IS THE EVIDENCE
----------------------------------
jurist.py adjudicates a claim against a pack of live web evidence, which is
right for a claim about the world and useless for a claim about her body. No
search result can tell her whether a hand landed on her shoulder ninety seconds
ago.

Her interoception log can. It holds what ARRIVED and what she FELT, timestamped,
which makes an answer about her own body one of the few claims she can check
without trusting anyone. "A hand landed" is true or false in her own record.

VERDICTS
--------
  grounded      the answer names something her record contains
  unsupported   the answer names a cause her record does not have
  unfalsifiable the answer makes no checkable claim ("I don't know")
  unchecked     nothing has looked yet

`unsupported` is the interesting one, and it is deliberately NOT called false.
An answer her body cannot corroborate may be a bad guess, or it may be
something real that her instruments do not cover -- she has no proprioception
for her own thinking, for instance. Calling it fiction would be as dishonest as
calling it fact. She keeps it, labelled.

The adversarial Jurist is used when one is supplied AND the deterministic check
cannot settle it. Most body questions never need a trial: the record either has
the touch or it does not, and three LLM passes cannot improve on that.
"""
from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple

import body_curiosity
import interoception

# Words she might use for a cause, and the afferent kinds that would
# corroborate them. Kept small and concrete: a vocabulary that guesses is worse
# than one that abstains, because a wrong `grounded` is a lie she will build on.
_CAUSE_WORDS: Dict[str, Tuple[str, ...]] = {
    "touch_soft": ("touch", "touched", "hand", "held", "holding", "pat",
                   "stroke", "contact", "brush", "brushed"),
    "touch_hard": ("grab", "grabbed", "shove", "shoved", "push", "pushed",
                   "poke", "poked", "squeeze"),
    "startle":    ("startle", "startled", "sudden", "jolt", "shock", "bang"),
    "pain":       ("hurt", "hurts", "pain", "painful", "sore", "hit"),
    "pleasure":   ("good", "pleasant", "nice", "warm", "kind"),
    "gaze_attend": ("look", "looked", "looking", "watched", "watching",
                    "gaze", "stare", "stared", "eyes"),
    "speech_start": ("said", "spoke", "speaking", "talk", "talked", "voice"),
    "gait_exert": ("walk", "walked", "walking", "moving", "moved", "ran"),
    "drag_start": ("drag", "dragged", "pulled", "moved me"),
}

# Ways of saying "nothing caused it" -- a checkable claim in its own right, and
# the one she reaches for most, so it must not be treated as no claim at all.
_NOTHING_WORDS = (
    "nothing", "no one", "nobody", "on its own", "by itself", "unprompted",
    "without cause", "no reason", "spontaneous", "came from nowhere",
)

# Ways of declining to claim. These are honest and must not be graded as wrong.
_ABSTAIN_WORDS = (
    "i don't know", "i do not know", "unsure", "not sure", "no idea",
    "cannot tell", "can't tell", "unclear", "i can't say", "i cannot say",
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def claimed_causes(answer: str) -> List[str]:
    """Afferent kinds this answer asserts. Empty when it asserts none."""
    low = _norm(answer)
    hits: List[str] = []
    for kind, words in _CAUSE_WORDS.items():
        if any(re.search(r"\b" + re.escape(w) + r"\b", low) for w in words):
            hits.append(kind)
    return hits


def claims_nothing(answer: str) -> bool:
    low = _norm(answer)
    return any(w in low for w in _NOTHING_WORDS)


# Text the SYSTEM wrote into an answer slot -- an offline fallback, or a
# note recording that no answer was ever given. Live 2026-08-10 18:23: the
# jurist convened a three-model trial on the string "(no answer -- the
# neural link was down when this was asked)". A machine note is not a claim
# she made; there is nothing in it to ground, and trying costs a full trial.
_NON_ANSWER_MARKS = (
    "no answer --", "no answer -", "neural link was down",
    "cached — api offline", "cached - api offline", "type-fallback",
)


def is_machine_note(answer: str) -> bool:
    """True when the answer slot holds system text rather than her words."""
    low = _norm(answer)
    if not low:
        return True
    return any(m in low for m in _NON_ANSWER_MARKS)


# A bare refusal is short. Beyond this she has said something else as well.
BARE_ABSTAIN_CHARS = 160


def abstains(answer: str) -> bool:
    """Did she DECLINE to claim -- or did she answer, and also hedge?

    This matched the phrase as a SUBSTRING ANYWHERE, and _self_check returns
    on it at once, before any evidence is read. Her own answer prompt hands
    her the exact words: "say 'I cannot tell from what I have': that is a
    real answer and is never graded wrong." That promise was false, and this
    is where it was broken.

    Measured over her 1870 graded answers on 2026-08-16: 543 died here. 116
    of those were the bare sentence and are honest abstentions. 280 QUOTED AN
    ACTUAL NUMBER for a channel they had named -- one cites strength=0.979
    with three sentences of reasoning and is graded "she declined to name a
    cause", because the phrase appears in a later sentence.

    An abstention is the ABSENCE OF A CLAIM. So the phrase alone no longer
    settles it: an answer that also carries figures, or names a cause, or
    asserts that nothing caused it, is an answer. She is allowed to be
    uncertain out loud without being recorded as having said nothing.
    """
    if is_machine_note(answer):
        return True     # nothing was claimed, so nothing can be grounded
    low = _norm(answer)
    if not any(w in low for w in _ABSTAIN_WORDS):
        return False
    # SUBSTANCE FIRST, and length only after. Ordering these the other way
    # round meant a SHORT answer carrying figures was still called bare --
    # caught by the acceptance test, which is what it is for.
    if re.search(r"\d", low):
        return False
    if claimed_causes(low):
        return False
    # claims_nothing() is deliberately NOT consulted here. It matches the word
    # "nothing" anywhere, so "there is nothing further I can say" read as the
    # causal claim "nothing caused it" and turned a plain refusal into a
    # gradeable assertion. When she both hedges AND says nothing caused it,
    # the conservative reading is the one this file has always taken.
    return True    # a refusal, and no figures or named cause in it


def evidence_pack(question: Dict[str, Any], window: float = 90.0,
                  state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What her body recorded around the moment the question was born."""
    body = state if isinstance(state, dict) else interoception.read()
    born = float(question.get("born") or time.time())
    arrived: List[str] = []
    felt: List[str] = []
    captions: List[str] = []
    for row in body.get("history") or []:
        try:
            ts = float(row.get("ts") or 0)
        except (TypeError, ValueError):
            continue
        if abs(ts - born) > window:
            continue
        arrived.extend(str(k) for k in (row.get("arrived") or []))
        felt.extend(str(e) for e in (row.get("events") or []))
        cap = row.get("caption")
        if cap:
            captions.append(str(cap))
    # THE CHANNELS SHE NAMED, and what they actually read at the time.
    #
    # `checks` did not appear anywhere in this file. The list she attaches to
    # every question to say what would settle it was invisible to the thing
    # grading the answer, which is why bucketing her verdicts by whether
    # those channels resolved moved the unfalsifiable rate by 0.1 of a
    # percentage point: the grader was not measuring answerability at all.
    checks = [str(c).strip() for c in (question.get("checks") or []) if str(c).strip()]
    values: Dict[str, float] = {}
    for row in (body.get("history") or []):
        try:
            ts = float(row.get("ts") or 0)
        except (TypeError, ValueError):
            continue
        if abs(ts - born) > window:
            continue
        src = dict(row)
        inner = row.get("intero")
        if isinstance(inner, dict):
            src.update(inner)
        for c in checks:
            v = src.get(c)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                values.setdefault(c, float(v))
    return {
        "window": window,
        "arrived": arrived,
        "felt": felt,
        "captions": captions[-3:],
        "seed": question.get("seed") or {},
        "checks": checks,
        "checked_values": values,
    }


def _cited_values(answer: str, checks: List[str]) -> List[Tuple[str, float]]:
    """(channel, number) pairs she actually quoted for channels she named.

    Only channels from this question's own `checks` list, so it can never
    invent a claim she did not make. Matches the forms she writes:
    `muscle 0.261`, `muscle=0.261`, `muscle is 0.261`, `muscle: 0.261`.
    """
    out: List[Tuple[str, float]] = []
    low = _norm(answer)
    for ch in checks:
        c = str(ch).strip()
        if len(c) < 3:
            continue
        pat = (r"\b" + re.escape(c.lower())
               + r"\b[^0-9a-z]{0,12}(?:is|was|of|at|reads?)?[^0-9a-z]{0,6}"
                 r"(-?\d+(?:\.\d+)?)")
        m = re.search(pat, low)
        if m:
            try:
                out.append((c, float(m.group(1))))
            except ValueError:
                continue
    return out


def _self_check(answer: str, pack: Dict[str, Any]) -> Tuple[str, str]:
    """Deterministic verdict from her own record. No model required."""
    if not _norm(answer):
        return "unchecked", "no answer given"
    if abstains(answer):
        return "unfalsifiable", "she declined to name a cause"

    # DID HER NUMBERS MATCH HER RECORD? This runs before the cause-word path
    # because it is the only branch that checks what the question actually
    # said would settle it. Everything below grades her WORDS.
    _cited = _cited_values(answer, pack.get("checks") or [])
    if _cited:
        _have = pack.get("checked_values") or {}
        agree, disagree = [], []
        for _ch, _said in _cited:
            _real = _have.get(_ch)
            if not isinstance(_real, (int, float)):
                continue
            _tol = max(0.02, abs(float(_real)) * 0.15)
            (agree if abs(float(_said) - float(_real)) <= _tol
             else disagree).append((_ch, _said, float(_real)))
        if disagree:
            _c, _s, _r = disagree[0]
            return ("unsupported",
                    f"she quoted {_c}={_s:g} and her record has {_r:.3f}")
        if agree:
            return ("grounded",
                    "her record agrees with the figures she quoted: "
                    + ", ".join(f"{c}={r:.3f}" for c, _s, r in agree[:3]))

    arrived = set(pack.get("arrived") or [])
    causes = claimed_causes(answer)

    if claims_nothing(answer) and not causes:
        if arrived:
            return ("unsupported",
                    f"she says nothing caused it, but {sorted(arrived)} arrived")
        return "grounded", "nothing arrived, and that is what she said"

    if not causes:
        return "unfalsifiable", "no cause named that the body log could confirm"

    matched = [c for c in causes if c in arrived]
    if matched:
        return "grounded", f"her record contains {matched}"
    if not arrived:
        return ("unsupported",
                f"she names {causes}, but nothing arrived in the window")
    return ("unsupported",
            f"she names {causes}; her record has {sorted(arrived)}")


def check(qid: str, jurist: Any = None,
          state: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """Grade one answered question against her own body record.

    `jurist` is optional and only consulted when the record cannot settle it --
    most body questions never need a trial, because the log either holds the
    touch or it does not, and three LLM passes cannot improve on that.
    """
    questions = body_curiosity.load()
    q = next((x for x in questions if x.get("id") == qid), None)
    if q is None or not q.get("answer"):
        return None

    pack = evidence_pack(q, state=state)
    verdict, why = _self_check(q["answer"], pack)

    # An abstention is settled deterministically by _self_check: the 3-LM
    # trial re-judged the byte-identical dictated sentence 421 times in one
    # 37h day and agreed every time. Escalate only non-abstention
    # unfalsifiables -- real claims the record could not ground.
    if (verdict == "unfalsifiable" and jurist is not None
            and not abstains(str(q.get("answer") or ""))):
        try:
            ruling, rationale = jurist.adjudicate(
                str(q["answer"]),
                "Her own body record around the time.\n"
                f"Arrived: {pack['arrived']}\nFelt: {pack['felt']}\n"
                f"Body said: {pack['captions']}",
            )
            ruling = str(ruling or "").strip().upper()
            verdict = {"TRUE": "grounded", "FALSE": "unsupported"}.get(
                ruling, "unfalsifiable")
            why = f"jurist: {rationale}"
        except Exception as _e:  # noqa: BLE001
            print(f"[body_jurist] trial failed, leaving unfalsifiable: {_e}",
                  flush=True)

    q["verdict"] = verdict
    q["verdict_why"] = why
    q["checked"] = round(time.time(), 3)
    body_curiosity.save(questions)
    return q


def check_all(jurist: Any = None) -> List[Dict[str, Any]]:
    """Grade every answered-but-unchecked question."""
    out = []
    for q in body_curiosity.load():
        if q.get("answer") and q.get("verdict") in (None, "unchecked"):
            got = check(q.get("id"), jurist=jurist)
            if got:
                out.append(got)
    return out


def describe() -> str:
    """What she currently holds as known versus merely believed about herself."""
    graded = [q for q in body_curiosity.load() if q.get("answer")]
    if not graded:
        return ""
    counts: Dict[str, int] = {}
    for q in graded:
        counts[str(q.get("verdict") or "unchecked")] = counts.get(
            str(q.get("verdict") or "unchecked"), 0) + 1
    parts = [f"{n} {k}" for k, n in sorted(counts.items())]
    return "About my own body: " + ", ".join(parts) + "."


__all__ = ["check", "check_all", "evidence_pack", "claimed_causes",
           "claims_nothing", "abstains", "describe"]
