# -*- coding: utf-8 -*-
"""Demo contract (X2): empty SI queue elevates GENERATE_SI_CANDIDATES.

This is a *property* of continuity.resolve_obligation. Used to exercise the
contract harness; already true after Gradient B4 — so must_fail_before is
False for live use on current tree. Tests that need fail-before use a
synthetic failing contract instead.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path


def test_empty_queue_requires_generate_si_candidates():
    from continuity import resolve_obligation

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        tools = root / "tools"
        tools.mkdir()
        (tools / "self_improve_queue.json").write_text("[]", encoding="utf-8")
        ob = resolve_obligation(
            ["Step 1 [EXPERIMENT] thrash"],
            workspace=str(root),
        )
        assert ob is not None
        assert ob.get("required_next_move") == "GENERATE_SI_CANDIDATES"
        assert ob.get("error_type") == "QueueStarvation"
