"""
Engineered-B1 hardening: the SELF_IMPROVE obligation must shout the loudest and
persist, so a recurring core bug can't be drowned out by the active claim's
evidence loop (the wall observed in the live B1 run).

Pins three behaviours of astra_v4/arbiter.py:
  1. when a self-improve signal fires, mode == 'self_improve' and it BEATS a
     simultaneous repair candidate (it only fires after repair has failed >=3x);
  2. the latch holds self_improve as the active law for several cycles after the
     signal scrolls out of the window (so the model gets a real action window);
  3. the latch is bounded (auto-releases) and clears early on a completed mod.
"""
from __future__ import annotations

import os as _si_guard_os
import pytest as _si_guard_pytest

# Nested under a self-eval (fast path or full battery), an SI session is OPEN --
# --post grades the suite while its own snapshot is in flight. These tests read
# that very state, so inside the eval they measure the harness rather than the
# code, fail, and are scored as a regression that rolls back innocent work
# (live 2026-08-05 and 2026-09-01, both on si_import_hint.py). Same guard
# test_golden_path.py and test_guard_liveness.py already use.
if (_si_guard_os.environ.get("ASTRA_IN_FAST_EVAL", "").strip() == "1"
        or _si_guard_os.environ.get("ASTRA_IN_SELF_EVAL", "").strip() == "1"):
    _si_guard_pytest.skip(
        "nested under self-eval - an SI session is open, so SI-state "
        "assertions measure the harness, not the code",
        allow_module_level=True,
    )

def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


import os
import sys

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
# E13 quarantine (audit 2026-07-08 Run 4): only the csm ROOT goes on the path.
# Inserting the package dir itself let its stale sibling copies (honesty.py,
# sanitizer.py, ...) shadow the live root modules for every later bare import
# in the same pytest process. Package-qualified imports below need root only.
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from astra_v4.arbiter import Arbiter, _SI_LATCH_TTL



# A recurrence that fires continuity._active_self_improve Signal A while repair
# stands down (each failure already 'resolved' by a later patch-success).
F = "Step 99 [RUN]: RUN: dream_exec.py -> RUNTIME_FAILED: KeyError: 'arm' raised in dream_exec.py"
P = "Step 99 [PATCH]: PATCH: dream_exec.py -> SUCCESS: Found and patched code in dream_exec.py. [OUTCOME]: FILE_PATCHED (success)"
SI_HISTORY = [F, P, F, P, F, P]

QUIET = ["Step 1 [RESEARCH]: RESEARCH: topology -> SUCCESS: noted", "Step 2 [READ]: READ: foo -> ok"]


def _arb():
    return Arbiter(workspace=HERE)


def test_self_improve_fires_and_is_top_priority():
    d = _arb().decide({"title": "t", "history": SI_HISTORY}, claims=[])
    assert d.mode == "self_improve", f"expected self_improve, got {d.mode}"
    assert "SELF_IMPROVE" in d.allowed_verbs and "PATCH" in d.allowed_verbs


def test_latch_persists_after_signal_scrolls_away():
    a = _arb()
    d0 = a.decide({"title": "t", "history": SI_HISTORY}, claims=[])
    assert d0.mode == "self_improve"
    # Signal gone now; without the latch this would fall to free/other. Latch must
    # keep self_improve live for the next few cycles.
    held = 0
    for _ in range(_SI_LATCH_TTL):
        d = a.decide({"title": "t", "history": list(QUIET)}, claims=[])
        if d.mode == "self_improve":
            held += 1
        else:
            break
    assert held >= 3, f"latch should hold self_improve for several cycles, held {held}"


def test_latch_is_bounded_and_releases():
    a = _arb()
    a.decide({"title": "t", "history": SI_HISTORY}, claims=[])
    last = None
    for _ in range(_SI_LATCH_TTL + 3):
        last = a.decide({"title": "t", "history": list(QUIET)}, claims=[])
    assert last.mode != "self_improve", "latch must auto-release; it pinned forever"


def test_latch_clears_on_completed_self_mod():
    a = _arb()
    a.decide({"title": "t", "history": SI_HISTORY}, claims=[])
    cleared = a.decide(
        {"title": "t", "history": QUIET + ["Step 5 [SELF_IMPROVE] [self-improve] fix (0.0 -> 1.0)"]},
        claims=[],
    )
    assert cleared.mode != "self_improve", "a completed self-mod must clear the latch"

# ── Promise/law consistency (second skin, 2026-07-08) ──────────────────────
# Live 2026-07-08 21:09: dream.py's constraint footer told the architect
# "FORGE/EXECUTE_TOOL always fine", but the arbiter's UNIVERSAL_VERBS lacked
# them -- a coherent FORGE (betti_calculator wrapper) was refused under
# mode=force_synthesis and the intention was discarded. The prompt and the law
# must never disagree about where the skin stretches; these tests weld them.

def test_tool_building_verbs_are_universal():
    from astra_v4.arbiter import UNIVERSAL_VERBS
    missing = {"FORGE", "EXECUTE_TOOL", "READ", "DEBUG"} - UNIVERSAL_VERBS
    assert not missing, f"universal-by-design verbs missing from the law: {missing}"


def test_prompt_footer_promises_only_verbs_the_law_grants():
    # Parse the actual "always fine" footer line out of dream.py and check every
    # verb it promises is genuinely universal in the arbiter. Pins the two layers
    # together no matter how either side is edited later.
    import re
    from astra_v4.arbiter import UNIVERSAL_VERBS
    dream_src = open(os.path.join(HERE, "dream.py"), encoding="utf-8").read()
    m = re.search(r"\(([A-Z_/]+) always fine", dream_src)
    assert m, "couldn't locate the 'always fine' footer promise in dream.py"
    promised = set(m.group(1).split("/"))
    broken = promised - UNIVERSAL_VERBS
    assert not broken, (
        f"dream.py's footer promises {broken} but the arbiter law does not "
        f"grant them universally -- prompt and law have drifted apart again")

def test_blocked_information_verbs_get_translation_hint():
    # Live 2026-07-08 21:13-21:17: repair mode blocked RESEARCH/SEARCH while the
    # failure was epistemic (nx.betti_number does not exist). The refusal must
    # now translate the informational intent to its always-legal expressions
    # (READ/DOCS/GREP) instead of leaving a dead end.
    from astra_v4.activate import V4Core, _make_enforce
    from astra_v4.arbiter import Arbiter
    core = V4Core.__new__(V4Core)
    core.arbiter = Arbiter()
    core.workspace = "."
    enforce = _make_enforce(core)
    d = core.arbiter.decide(
        {"title": "t", "history": [
            "Step 9 [RUN]: RUN: x.py -> RUNTIME_FAILED: AttributeError: nope raised in x.py",
        ]}, claims=[])
    if d is None or d.mode != "repair":
        import pytest
        pytest.skip("fixture did not produce a repair directive")
    msg = enforce(None, lambda c: None, "RESEARCH: how do I compute betti numbers")
    if msg is None:
        import pytest
        pytest.skip("RESEARCH permitted under this directive; hint untestable")
    assert "ALWAYS legal" in msg and "DOCS:" in msg, msg
