# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN14: scaffold scope, static-ok allow, named refusals."""
from __future__ import annotations

import ast
import re
from pathlib import Path

from dream_prompts import format_last_action_ground_truth


def test_dream_no_always_on_experiment_scaffold():
    src = Path("dream.py").read_text(encoding="utf-8")
    assert "EXPERIMENT_SCAFFOLD_REQUIRED" not in src
    assert "bare EXPERIMENT scaffold refuse" not in src
    assert "post-error bare monologue refuse" in src
    assert "EXPERIMENT body static-ok" in src


def test_listcomp_scaling_body_static_parses():
    """Live 20:47 / 20:59 body — valid Python; must not be scaffold-blocked."""
    body = (
        "from astra_tools.fractals import sierpinski, box_count_dimension; "
        "sizes = [10000, 20000, 40000]; "
        "results = [box_count_dimension(sierpinski(n)) for n in sizes]; "
        "print(f\"results={results}\")"
    )
    ast.parse(body)


def test_broken_for_loop_body_does_not_static_parse():
    body = (
        "from astra_tools.topology import dominant_betti; "
        "radii = [0.5, 1, 1.5]; results = [] for r in radii: "
        "n_points = int(80 * r)"
    )
    try:
        ast.parse(body)
        ok = True
    except SyntaxError:
        ok = False
    assert ok is False


def test_refusal_history_names_command_not_unknown():
    """Run14 §2.3: history entry with command before -> fills COMMAND field."""
    entry = (
        "Step 2 [POST_ERROR_REASONING_REQUIRED]: "
        "EXPERIMENT: box_dimension_scaling | sizes = [10000]; "
        "print(1) -> ERROR: The previous command failed. Quote the error"
    )
    left, right = entry.split("->", 1)
    cmd = left.split("]:", 1)[1].strip()
    block = format_last_action_ground_truth(
        entry, command=cmd, stdout=right.strip()
    )
    assert "COMMAND: (unknown)" not in block
    assert "box_dimension_scaling" in block
    assert "STATUS: failed" in block


def test_blank_command_side_was_the_bug():
    """Old scaffold refuse wrote ']: -> ERROR' with empty command side."""
    entry = "Step 2 [EXPERIMENT_SCAFFOLD_REQUIRED]: -> ERROR: needs scaffold"
    left = entry.split("->", 1)[0]
    cmd = left.split("]:", 1)[1].strip() if "]:" in left else ""
    block = format_last_action_ground_truth(
        entry, command=cmd, stdout="ERROR: needs scaffold"
    )
    # Documents the bug shape — empty command becomes (unknown)
    assert "COMMAND: (unknown)" in block
