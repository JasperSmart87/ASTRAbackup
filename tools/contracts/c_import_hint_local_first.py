# -*- coding: utf-8 -*-
"""Contract: tools/curriculum_sandbox/si_import_hint.py stays FIXED.

si_import_hint is the one SI target she has actually carried to an accepted
self-mod (tools/self_mod_history.json, 2026-09-01, delta +0.0118): flipping
CURRICULUM_SI_LEVEL 0 -> 1 so import_hint() gives local-first guidance.

That work has been silently undone before -- the module's own docstring
records the golden-path fixture incident of 2026-08-05 reverting it, after
which it had to be restored by hand. Nothing in the tree asserted the fixed
state, so the revert was invisible until someone read the file.

This contract asserts it, at both levels:
  * the source constant is >= 1 (a revert to 0 is caught even if some other
    code path happens to return the right string), and
  * import_hint() actually returns the local-first phrase and never the vague
    "missing:" message the lessons say to avoid.

The module is loaded from its path, not from sys.path, so the contract is
independent of how pytest is rooted.

Regression contract: passes on the current tree (must_fail_before=False).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

_CONTRACTS_DIR = Path(__file__).resolve().parent
_TOOLS = _CONTRACTS_DIR.parent
SI_IMPORT_HINT_PATH = _TOOLS / "curriculum_sandbox" / "si_import_hint.py"


def _load_si_import_hint():
    assert SI_IMPORT_HINT_PATH.is_file(), (
        "si_import_hint.py missing at {}".format(SI_IMPORT_HINT_PATH)
    )
    spec = importlib.util.spec_from_file_location(
        "_contract_si_import_hint", SI_IMPORT_HINT_PATH
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_curriculum_si_level_stays_flipped():
    """The accepted self-mod must not be silently reverted to 0."""
    mod = _load_si_import_hint()
    level = getattr(mod, "CURRICULUM_SI_LEVEL", None)
    assert isinstance(level, int), (
        "CURRICULUM_SI_LEVEL missing or not an int: {!r}".format(level)
    )
    assert level >= 1, (
        "CURRICULUM_SI_LEVEL is {} -- her accepted self-mod on "
        "si_import_hint.py has been reverted".format(level)
    )
    src = SI_IMPORT_HINT_PATH.read_text(encoding="utf-8")
    assert "CURRICULUM_SI_LEVEL = 0" not in src, (
        "source still assigns CURRICULUM_SI_LEVEL = 0"
    )


def test_import_hint_is_local_first():
    """Behaviour, not just the marker: the hint says check local first."""
    mod = _load_si_import_hint()
    out = mod.import_hint("numpy")
    assert out == "check local before install: numpy", out
    assert "missing:" not in out


def test_import_hint_never_emits_the_vague_message():
    """The weak 'missing: <name>' path must be unreachable at level >= 1."""
    mod = _load_si_import_hint()
    for name in ("numpy", "  torch  ", "a-b_c"):
        out = mod.import_hint(name)
        assert out.startswith("check local before install: "), (name, out)
        assert not out.startswith("missing:"), (name, out)


def test_import_hint_handles_empty_and_none_names():
    """Degenerate input still produces guidance, not a crash or bare colon."""
    mod = _load_si_import_hint()
    for bad in ("", "   ", None):
        out = mod.import_hint(bad)
        assert out == "check local before install: module", (bad, out)
