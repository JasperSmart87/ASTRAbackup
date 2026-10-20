"""Distinguish diagnostic findings from requests to allow source edits.

ASTRA_REVIEW_INFORMS (default 1 when ASTRA_SELF_JUDGMENT=1): the review still
records the item for Jasper but does not gate her edit — it informs.
ASTRA_REVIEW_INFORMS=0 restores the old permission-request wording and
can_approve behaviour.
"""
import os
import re
import hashlib


def _informs():
    try:
        import self_judgment as _sj
        return _sj.review_informs()
    except Exception:
        return (os.environ.get("ASTRA_SELF_JUDGMENT", "1") != "0"
                and os.environ.get("ASTRA_REVIEW_INFORMS", "1") != "0")


def review_item(text, index):
    text = str(text)
    diagnostic = text.lstrip().startswith("THRESHOLD HER OWN DATA CANNOT DEFEND")
    target = re.search(r"([\w./-]+\.py)\b", text)
    informs = _informs()
    if diagnostic:
        kind = "diagnostic"
        can_approve = False if not informs else True
        title = "Measurement needs review"
        next_action = (
            "Informational: review the measurement and its evidence. "
            "This does not block her edit (ASTRA_REVIEW_INFORMS=1)."
            if informs else
            "Review the measurement and its evidence before changing a setting. "
            "This is not a permission request."
        )
    else:
        kind = "permission" if not informs else "inform"
        can_approve = True
        title = ("Self-edit notice (informs, does not block)"
                 if informs else "File-edit permission request")
        next_action = (
            "Recorded for Jasper. Her judgment + git autocommit are the gate; "
            "approve here only updates the advisory whitelist."
            if informs else
            "Review the evidence and exact target file before allowing Astra to edit it."
        )
    return {
        "index": index,
        "id": hashlib.sha256(text.encode()).hexdigest(),
        "kind": kind,
        "can_approve": can_approve,
        "title": title,
        "next_action": next_action,
        "target": target[1] if target else "",
        "text": text,
        "informs": informs,
    }
