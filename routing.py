"""routing.py -- which instrument could actually settle this question.

She has three: her own 48-hour record, the literature, and asking a person.

WHAT WAS ACTUALLY WRONG, once measured. Not the routing. The ORDER.

_pursue_curiosity persisted her answer and let the jurist grade it, and only
THEN fetched the literature -- seventy lines later. So the reading could not
affect a verdict even in principle, and over her live store it never once did:
2099 questions, and her answer equals the reading in exactly 0 of them. Every
question she has ever asked paid for a literature search that arrived after
the grade. That is fixed by moving the call, and it needs no classifier at
all: the instrument that was never allowed to speak now speaks first.

WHAT I TRIED AND HAD TO THROW AWAY, recorded here so it is not rebuilt.

The plan was to route by topic, on the premise that "58% of her abstentions
are questions her body could never answer -- genes, oxytocin, childhood,
other people's insides". Her own record says that premise is false:

    oxytocin    3 of 514 abstentions     childhood   1
    cortisol    1                        hormone     1
    brain      29                        neural     14

About 11% at the outside, not 58%. Two classifiers were built and both failed
against her 1816 graded questions:

  1. "her record cannot settle a question naming a term her record does not
     hold". It routed 1729 of 1816 to the literature and 3 to her body -- a
     constant function wearing a rule's clothing. Ordinary words like
     "tension", "specific" and "internal" are not subjects outside her record,
     and stripping them needs exactly the list of my own taste this was
     supposed to avoid.

  2. "a question whose [checks:] name real channels is body-answerable".
     Measured: checks all real -> 58.8% abstention. Checks naming NOTHING her
     record holds -> 58.2%. No signal whatsoever.

Nine features were then scored against her real outcomes -- question length,
mechanism-seeking phrasing, comparative form, whether it names a live channel.
The largest effect was +6.1%, against a base abstention rate of 82.1%. THE
TEXT OF HER QUESTION DOES NOT PREDICT WHETHER SHE CAN ANSWER IT. A content
router cannot lower her abstention rate, and building one anyway would have
produced a confident-looking mechanism measuring nothing.

WHAT SURVIVED. Exactly one signal, and it is the strongest thing in the data:

    questions naming a person she knows abstain at 95.2%
    against a base of                                82.1%

She has 8 recorded facts about Jasper. Asked something about him, she has
almost nothing to answer from -- so the remedy is not routing but
conversation_log.py and the distiller that now reads it. This function marks
those questions so the effect of that record can be measured as it arrives.

classify() is deliberately small. It answers one question -- is this about a
person? -- because that is the only question the evidence supports answering.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set

try:
    from logging_setup import get_logger  # noqa: PLC0415
    log = get_logger("ROUTE")
except Exception:  # noqa: BLE001
    import logging
    log = logging.getLogger("ROUTE")


def known_people() -> Set[str]:
    """The people she actually knows, from her own file -- not a word list."""
    try:
        import people as _p  # noqa: PLC0415
        return {str(n).strip().lower() for n in (_p.known_names() or [])
                if str(n).strip() and len(str(n).strip()) > 2}
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[ROUTE] people unavailable: {_e}")
        return set()


def _mentions(text: str, names: Set[str]) -> str:
    """The known person this question is about, or ''."""
    low = " " + re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()) + " "
    for n in sorted(names, key=len, reverse=True):
        if f" {n} " in low:
            return n
    return ""


def classify(question: str, checks: Optional[List[str]] = None,
             people_names: Optional[Set[str]] = None) -> Dict[str, Any]:
    """Is this a question only a person can answer?

    Returns {"instrument": "testimony"|"self", "person": str, "why": str}.

    "self" is not a claim that her record CAN settle it -- nothing in her
    store supports such a claim, and saying otherwise would be inventing a
    confidence the measurement does not license. It means only: no person is
    named, so there is nobody to ask.

    Never raises. A routing failure degrades to "self", which is the behaviour
    this sits beside rather than replaces.
    """
    out: Dict[str, Any] = {"instrument": "self", "person": "", "why": ""}
    try:
        P = known_people() if people_names is None else people_names
        hay = str(question or "") + " " + " ".join(str(c) for c in (checks or []))
        person = _mentions(hay, P)
        if person:
            out["instrument"] = "testimony"
            out["person"] = person
            out["why"] = (
                f"it is about {person}, and questions naming someone she "
                f"knows abstain at 95.2% against a base of 82.1% -- her "
                f"record cannot answer for another person's insides")
        else:
            out["why"] = "no person is named, so there is nobody to ask"
        return out
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[ROUTE] classify fell back to self: {_e}")
        out["why"] = f"routing failed ({_e})"
        return out


__all__ = ["classify", "known_people"]
