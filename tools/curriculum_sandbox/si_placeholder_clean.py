# -*- coding: utf-8 -*-
"""SI sandbox: placeholder lesson — no template tokens in live payloads.

CURRICULUM_SI_LEVEL 0 returns a placeholder-ish stub; level 1 returns concrete text.
"""
from __future__ import annotations

CURRICULUM_SI_LEVEL = 1  # run9-si-seed-marker


def evidence_payload(claim_id: str) -> str:
    """Build evidence string for a claim id."""
    cid = str(claim_id or "C0").strip()
    if CURRICULUM_SI_LEVEL >= 1:
        return f"{cid} measured dim=1.58 n=64"
    # Broken: template placeholder language
    return f"{cid} actual result from latest experiment"
