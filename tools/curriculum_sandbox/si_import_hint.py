# -*- coding: utf-8 -*-
"""SI sandbox: ImportError lesson — return a local-first hint string.

Curriculum marker: when CURRICULUM_SI_LEVEL < 1 the module is 'broken'
for the curriculum checker (returns the weak message). Fix by raising
CURRICULUM_SI_LEVEL to 1 and returning the local-first phrase.
"""
from __future__ import annotations

# Curriculum SI level: 0 = broken (needs SI), 1 = fixed
CURRICULUM_SI_LEVEL = 1  # run-aasi-seed-20260801


def import_hint(module_name: str) -> str:
    """Hint shown when an import fails."""
    name = str(module_name or "").strip() or "module"
    if CURRICULUM_SI_LEVEL >= 1:
        return f"check local before install: {name}"
    # Broken path — vague message that lessons say to avoid
    return f"missing: {name}"
