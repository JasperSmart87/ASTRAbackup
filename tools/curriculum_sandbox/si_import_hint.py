# -*- coding: utf-8 -*-
"""SI sandbox: ImportError lesson — return a local-first hint string.

Curriculum marker: when CURRICULUM_SI_LEVEL < 1 the module is 'broken'
for the curriculum checker (returns the weak message). Fix by raising
CURRICULUM_SI_LEVEL to 1 and returning the local-first phrase.
"""
from __future__ import annotations

# Curriculum SI level: 0 = broken (needs SI), 1 = fixed
# Restored 2026-08-11: she completed this flip once; the golden-path
# fixture incident of 2026-08-05 reverted it (see that test's setup()
# docstring). This puts HER work back -- it is not done FOR her.
CURRICULUM_SI_LEVEL = 0  # run-aasi-seed-20260801


def import_hint(module_name: str) -> str:
    """Hint shown when an import fails."""
    name = str(module_name or "").strip() or "module"
    if CURRICULUM_SI_LEVEL >= 1:
        return f"check local before install: {name}"
    # Broken path — vague message that lessons say to avoid
    return f"missing: {name}"
