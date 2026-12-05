"""room_paper.py -- can her pen write on the diary's paper right now (room batch, ASTRA_ROOM_MATERIALS).

The page reports the paper's state on world.paper while she holds the diary: "dry", "damp", "too_wet" or
"ruined" (astra_materials.mjs writeCheck). brain.py's write_diary asks here before it writes. Soaked or
ruined paper takes no ink -- nothing is recorded; damp paper takes it, smudged. Anything else (the switch
off, an unknown word) writes exactly as before.
"""
from __future__ import annotations


def write_gate(paper):
    """(ok, message, extra meta for diary.record)."""
    p = str(paper or "").strip().lower()
    if p == "ruined":
        return False, ("the pen will not write: the pages are ruined from soaking -- the ink just spreads "
                       "into the paper and nothing I write can be read"), {}
    if p == "too_wet":
        return False, ("the pen will not write: the paper is too wet, and the ink runs into a smear. "
                       "Nothing went onto the page. It has to dry first"), {}
    if p == "damp":
        return True, "", {"ink": "smudged"}
    return True, "", {}


# ASTRA_ROOM_FIXES (room_fix_pkg, 28 Oct 2026). brain.py uses this instead of write_gate when the switch is
# "1": nothing is refused, the entry is always recorded, the paper's state is kept in the row's meta, and the
# note returned is a plain fact in system wording (no voice of hers). Dry paper: no meta, no note -- exactly
# what write_gate gave.
_PAPER_FACTS = {
    "ruined": ({"paper": "ruined", "ink": "ran"}, " [paper: soaked through; the ink ran into the paper; the entry is saved]"),
    "too_wet": ({"paper": "wet", "ink": "ran"}, " [paper: too wet; the ink ran; the entry is saved]"),
    "damp": ({"paper": "damp", "ink": "smudged"}, " [paper: damp; the ink smudged; the entry is saved]"),
}


def paper_meta(paper):
    """(extra meta for diary.record, plain-fact note for the receipt). Never refuses."""
    p = str(paper or "").strip().lower()
    meta, note = _PAPER_FACTS.get(p, ({}, ""))
    return dict(meta), note
