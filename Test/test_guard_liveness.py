# -*- coding: utf-8 -*-
"""Guard-graph reachability: every legal verb has at least one executing state.

SPEC_GOLDEN_PATH_TEST §5 / ADVICE run7.

Rule encoded:
  A guard may not substitute verb B for verb A when B's precondition is
  satisfied by A.

RECORD's precondition is "a successful experiment exists". Replacing
EXPERIMENT with RECORD removes the thing that satisfies RECORD.
"""
from __future__ import annotations

import os

import pytest

if os.environ.get("ASTRA_IN_FAST_EVAL", "").strip() == "1":
    pytest.skip(
        "nested under SI evaluate_fast — guard liveness not re-entered",
        allow_module_level=True,
    )

from astra_v4.arbiter import UNIVERSAL_VERBS, _MODE_VERBS, Directive
from continuity import (
    take_committed_next_step,
    _is_placeholder_record_evidence,
    record_handoff_allowed,
)


# Core verbs the Architect may emit (union of mode verbs + universals).
LEGAL_VERBS = frozenset().union(*_MODE_VERBS.values()) | UNIVERSAL_VERBS


def _modes_allowing(verb: str) -> list:
    """Return mode names where verb is executable (including free)."""
    out = []
    for mode, verbs in _MODE_VERBS.items():
        d = Directive(mode=mode, required="", allowed_verbs=verbs)
        if d.permits(f"{verb}: x"):
            out.append(mode)
    # free mode: empty allowed_verbs => no gate (permits always True)
    free = Directive(mode="free", required="", allowed_verbs=frozenset())
    if free.permits(f"{verb}: x"):
        out.append("free")
    return sorted(set(out))


def test_every_legal_verb_has_reachable_mode():
    """For each verb in the legal set, at least one mode permits it."""
    missing = []
    for verb in sorted(LEGAL_VERBS):
        modes = _modes_allowing(verb)
        # free always listed; require at least one concrete mode OR free for universals
        if not modes:
            missing.append(verb)
    assert not missing, (
        f"verbs with no reachable arbiter mode: {missing}"
    )


def test_experiment_legal_in_free_and_science_modes():
    modes = set(_modes_allowing("EXPERIMENT"))
    assert "free" in modes or "gather_evidence" in modes or "verify_claim" in modes
    assert "EXPERIMENT" in (
        _MODE_VERBS.get("gather_evidence", frozenset())
        | _MODE_VERBS.get("verify_claim", frozenset())
        | _MODE_VERBS.get("force_synthesis", frozenset())
        | _MODE_VERBS.get("repair", frozenset())
    )


def test_record_legal_when_record_experiment_mode():
    d = Directive(
        mode="record_experiment",
        required="RECORD: C1 | box_dim=1.59 | experiment",
        allowed_verbs=_MODE_VERBS["record_experiment"],
    )
    assert d.permits("RECORD: C1 | box_dim=1.59 | experiment")
    assert "RECORD" in d.allowed_verbs


def test_self_improve_is_universal():
    assert "SELF_IMPROVE" in UNIVERSAL_VERBS
    for mode, verbs in _MODE_VERBS.items():
        d = Directive(mode=mode, required="", allowed_verbs=verbs)
        assert d.permits("SELF_IMPROVE: continuity.py | fix"), (
            f"SELF_IMPROVE blocked in mode={mode}"
        )


def test_guard_must_not_swap_experiment_for_placeholder_record():
    """Run-7 class: handoff must not force RECORD with empty/placeholder evidence.

    EXPERIMENT is what satisfies RECORD's precondition. Replacing it with a
    placeholder RECORD leaves zero progress.
    """
    led = {
        "active_obligation": {
            "mode": "record_experiment",
            "claim_id": "C1",
            "result_hint": "result from latest experiment",
            "required_next_move": (
                "RECORD: C1 | result from latest experiment | experiment"
            ),
        }
    }
    # Proposed EXPERIMENT (creates the evidence RECORD needs)
    out = take_committed_next_step(
        "EXPERIMENT: golden_box_dim | print(1)",
        workspace="",
        ledger_data=led,
    )
    # Must not force placeholder RECORD over a real EXPERIMENT
    assert out is None, (
        f"handoff substituted placeholder RECORD for EXPERIMENT: {out!r}"
    )
    assert not record_handoff_allowed("result from latest experiment")
    assert _is_placeholder_record_evidence("result from latest experiment")


def test_guard_may_force_record_with_real_evidence():
    """When evidence is real, taking RECORD over thrash is allowed."""
    led = {
        "active_obligation": {
            "mode": "record_experiment",
            "claim_id": "C1",
            "result_hint": "box_dim=1.5901",
            "required_next_move": "RECORD: C1 | box_dim=1.5901 | experiment",
        }
    }
    out = take_committed_next_step(
        "HYPOTHESIZE: something else",
        workspace="",
        ledger_data=led,
    )
    # Thrash HYPOTHESIZE may be rewritten to real RECORD
    if out is not None:
        assert out.upper().startswith("RECORD:")
        assert "1.5901" in out or "box_dim" in out


def test_no_mode_makes_all_science_illegal():
    """Every science mode must keep at least one productive verb."""
    productive = {"EXPERIMENT", "RECORD", "HYPOTHESIZE", "VERIFY", "CITE", "DRAFT", "PATCH"}
    for mode, verbs in _MODE_VERBS.items():
        d = Directive(mode=mode, required="", allowed_verbs=verbs)
        allowed = set(d.allowed_verbs)
        if mode == "self_improve":
            # SI mode is intentionally narrow: PATCH + SELF_IMPROVE
            assert "PATCH" in allowed or "SELF_IMPROVE" in allowed
            continue
        assert allowed & productive or allowed & UNIVERSAL_VERBS, (
            f"mode={mode} has no productive or universal verb: {sorted(allowed)}"
        )
