"""
families.py - cross-rotation claim-family ledger (the Groundhog Day fix).

Live 2026-06-11, runs 4-6: C22-C39 are ALL restatements of one idea
("bridging tension") re-hypothesized after every project rotation. Dedup
catches exact restatements within a paper, but nothing measured progress
ACROSS rotations, so the same theme was re-synthesized five times over ~15h.

A family is a cluster of claim texts (token-jaccard >= SIMILARITY against the
family exemplar). Persisted in v4_state. Two teeth:
  * note_hypothesis(): a family with > SATURATION hypotheses and no drafted
    section refuses further restatements with teaching ([SATURATED]).
  * saturated_exemplars(): fed into the grand-design synthesizer's AVOID
    block so the next project must be genuinely new.
And one exit: note_draft() marks a family drafted, which silences both teeth
- writing the paper section is how a family closes.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

SATURATION = 5      # hypotheses across all rotations before the gate closes
SIMILARITY = 0.35   # same paraphrase tier the dedup warning uses

_STOP = {"the", "a", "an", "of", "to", "is", "that", "and", "by", "as", "in",
         "must", "be", "which", "with", "for", "this", "it", "its", "are",
         "on", "or", "at", "we", "our", "such"}
_CLAIM_ID_RE = re.compile(r"\bC\d+\b")


def _tokens(text: str) -> set:
    return {t for t in re.findall(r"[a-z0-9_]+", str(text or "").lower())
            if t not in _STOP and len(t) > 2}


def _jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _match(families: Dict[str, dict], text: str) -> Optional[str]:
    best, best_score = None, 0.0
    for fid, fam in families.items():
        score = _jaccard(text, str(fam.get("exemplar") or ""))
        if score >= SIMILARITY and score > best_score:
            best, best_score = fid, score
    return best


def family_of(core, text: str) -> str:
    """Match-or-create. The exemplar is the FIRST phrasing of the idea."""
    fid = _match(core.claim_families, text)
    if fid is None:
        fid = f"F{len(core.claim_families) + 1}"
        core.claim_families[fid] = {"exemplar": str(text)[:240], "hyps": 0,
                                    "drafted": False}
    return fid


def would_saturate(core, text: str) -> Optional[str]:
    """Pure peek (no mutation) - used by the inner-retry predictor."""
    fid = _match(core.claim_families, text)
    if fid is None:
        return None
    fam = core.claim_families[fid]
    if fam.get("hyps", 0) >= SATURATION and not fam.get("drafted"):
        return _refusal(fid, fam)
    return None


def note_hypothesis(core, text: str) -> Optional[str]:
    """Count the restatement; refuse past saturation (unless drafted)."""
    fid = family_of(core, text)
    fam = core.claim_families[fid]
    fam["hyps"] = int(fam.get("hyps", 0)) + 1
    if fam["hyps"] > SATURATION and not fam.get("drafted"):
        return _refusal(fid, fam)
    return None


def _refusal(fid: str, fam: dict) -> str:
    return (f"[SATURATED] This is restatement #{fam.get('hyps', 0)} of one idea "
            f"family ({fid}: \"{str(fam.get('exemplar') or '')[:120]}...\") across "
            f"project rotations. No new claim was created and no further "
            f"rephrasings of this idea will be accepted. Exits: VERIFY an "
            f"existing claim in this family, DRAFT the paper section that "
            f"argues it from recorded evidence (this re-opens the family), or "
            f"choose a genuinely DIFFERENT question.")


def note_draft(core, payload: str, claims: Optional[List[dict]] = None) -> None:
    """A successful DRAFT/SYNTHESIZE closes the families it covers.

    If a claim referenced in the payload has no family entry (it was supported
    before the families system tracked it, so HYPOTHESIZE was never called),
    create a family and immediately mark it drafted — otherwise _draft_candidate
    refires the same claim every cycle forever.
    """
    by_id = {str(c.get("id") or "").upper(): str(c.get("text") or "")
             for c in (claims or [])}
    # Collect claim texts referenced by ID in the payload
    claim_texts = []
    for cid in _CLAIM_ID_RE.findall(str(payload or "")):
        ct = by_id.get(cid.upper(), "")
        if ct:
            claim_texts.append(ct)

    # First pass: mark any existing families as drafted
    for text in [payload] + claim_texts:
        fid = _match(core.claim_families, text)
        if fid is not None:
            core.claim_families[fid]["drafted"] = True

    # Second pass: for claim texts still not in any family, create-and-mark.
    # This prevents the infinite draft_section loop for claims that were
    # never run through note_hypothesis().
    for text in claim_texts:
        if text.strip() and _match(core.claim_families, text) is None:
            new_fid = f"F{len(core.claim_families) + 1}"
            core.claim_families[new_fid] = {
                "exemplar": str(text)[:240],
                "hyps": 0,
                "drafted": True,
            }


def is_drafted(core, claim_text: str) -> bool:
    fid = _match(core.claim_families, claim_text)
    return bool(fid and core.claim_families[fid].get("drafted"))


def saturated_exemplars(core) -> List[str]:
    return [str(f.get("exemplar") or "")[:80]
            for f in core.claim_families.values()
            if f.get("hyps", 0) > SATURATION and not f.get("drafted")]
