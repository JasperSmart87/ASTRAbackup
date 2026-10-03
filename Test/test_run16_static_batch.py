# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN16: batch static EXPERIMENT diagnostics."""
from __future__ import annotations

import re

from dream_exec import (
    collect_experiment_static_issues,
    format_experiment_static_batch,
)
from command_model import preflight_command


LIVE_VARYING = (
    "from astra_tools.topology import dominant_betti; "
    "radii = [0.5, 1, 1.5]; results = []; for r in radii: "
    "n_points = int(80 * r) if n_points > 0 else 1; "
    "theta = np.linspace(0, 2*np.pi, n_points); "
    "points = np.c_[radius * np.cos(theta), radius * np.sin(theta)]; "
    "betti = dominant_betti(points); results.append(betti); "
    "print(results)"
)

LEGAL_LISTCOMP = (
    "from astra_tools.fractals import sierpinski, box_count_dimension; "
    "sizes = (10000, 20000, 40000); "
    "results = [box_count_dimension(sierpinski(n)) for n in sizes]; "
    "print(results)"
)


def test_batch_reports_four_live_bugs():
    issues = collect_experiment_static_issues(LIVE_VARYING)
    blob = "\n".join(issues).lower()
    assert any("for" in i and "while" in i or "comprehension" in i for i in issues)
    assert any("n_points" in i for i in issues)
    assert any("np" in i for i in issues)
    assert any("radius" in i for i in issues)
    assert len(issues) >= 4
    # Must not flood with sequential-binding false positives
    assert not any("'points' is undefined" in i for i in issues)
    assert not any("'theta' is undefined" in i for i in issues)
    assert not any("'r' is undefined" in i for i in issues)


def test_batch_format_shape():
    issues = collect_experiment_static_issues(LIVE_VARYING)
    msg = format_experiment_static_batch(issues)
    assert "Fix them together" in msg
    assert "1." in msg and "2." in msg
    # Her refusal copy is first-person now (dream_exec.py:496, and
    # Test/test_dream_cycle_lifecycle.py:278 pins the same wording), so
    # the second-person literal rotted. The invariant is the SHAPE: the
    # batch leads with the problem count and the single 'fix them
    # together' instruction on the very first line, instead of dribbling
    # one bug per cycle. Anchor on that, not on the pronoun.
    assert re.match(
        r"^\S+ EXPERIMENT has \d+ problems?\. Fix them together:\n", msg
    )


def test_legal_listcomp_clean():
    assert collect_experiment_static_issues(LEGAL_LISTCOMP) == []


def test_preflight_batches():
    r = preflight_command(
        "EXPERIMENT: varying_radii | " + LIVE_VARYING,
        workspace=".",
    )
    assert r.ok is False
    assert "Fix them together" in (r.reason or "")
    assert "np" in (r.reason or "")
    assert "radius" in (r.reason or "")
    assert "n_points" in (r.reason or "")


def test_legal_listcomp_preflight_ok():
    r = preflight_command(
        "EXPERIMENT: box_dimension_scaling | " + LEGAL_LISTCOMP,
        workspace=".",
    )
    assert r.ok is True
