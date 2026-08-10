# -*- coding: utf-8 -*-
"""SI sandbox: rate-improve tag presence for loop-speed arcs.

CURRICULUM_SI_LEVEL 0 → tag is inactive; 1 → active marker for curriculum check.
"""
from __future__ import annotations

CURRICULUM_SI_LEVEL = 1

# Unique line for PATCH old_text (must stay unique in this file)  # si_note_v1
RATE_TAG_LINE = 'RATE_IMPROVE_ACTIVE = True  # curriculum_si_rate_tag_v1'


def rate_improve_active() -> bool:
    """True when this sandbox has been SI-fixed for rate-improve drills."""
    if CURRICULUM_SI_LEVEL >= 1:
        return True
    return False
