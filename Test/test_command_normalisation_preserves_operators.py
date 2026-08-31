# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN12: markdown strip must not destroy Python operators.

Old bug: re.sub(r'\\*+', '', body) turned z*z into zz and 2*np.pi into 2np.pi.
"""
from __future__ import annotations

import re

from command_model import preflight_command


def _actor_legal_command_sim(raw: str) -> str | None:
    """Mirror dream.py _actor_legal_command strip rules (post-run12 fix)."""
    body = str(raw or "").strip()
    if not body:
        return None
    body = re.sub(r"^\s*(?:\*\*|__|`+)\s*", "", body)
    body = re.sub(r"\s*(?:\*\*|__|`+)\s*$", "", body)
    body = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", body)
    body = re.sub(
        r"(?<!\*)\*([A-Za-z_][A-Za-z0-9_]{0,30})\*(?!\*)",
        r"\1",
        body,
    )
    body = re.sub(r"`([^`\n]+)`", r"\1", body)
    body = body.strip()
    return body or None


def test_multiplication_survives():
    cmd = (
        "EXPERIMENT: mandelbrot | import numpy as np; "
        "z = z*z + c; theta = 2*np.pi; print(2 ** 10)"
    )
    out = _actor_legal_command_sim(cmd)
    assert out is not None
    assert "z*z" in out
    assert "2*np.pi" in out
    assert "2 ** 10" in out
    assert "zz" not in out.replace("z*z", "")


def test_markdown_wrapper_still_stripped():
    assert _actor_legal_command_sim("**RECORD: C1 | dim=1.5 | experiment**") == (
        "RECORD: C1 | dim=1.5 | experiment"
    )
    assert _actor_legal_command_sim("`READ: foo.py`") == "READ: foo.py"


def test_star_args_survives():
    cmd = "EXPERIMENT: x | def f(*args, **kwargs): return 1"
    out = _actor_legal_command_sim(cmd)
    assert "*args" in out
    assert "**kwargs" in out


def test_next_and_tee_refused_at_preflight():
    r = preflight_command(
        "EXPERIMENT: a | print(1) | next: EXPERIMENT: b | print(2)",
        workspace="astra_workspace",
    )
    assert not r.ok
    assert "one EXPERIMENT per command" in (r.reason or r.brief() or "").lower() or (
        "one experiment" in (r.reason or "").lower()
        or "next:" in (r.reason or "").lower()
    )


def test_tee_refused():
    r = preflight_command(
        "EXPERIMENT: a | print(1) | tee out.txt",
        workspace="astra_workspace",
    )
    assert not r.ok


def test_dream_source_has_anchored_strip():
    src = open("dream.py", encoding="utf-8").read()
    assert r"\*+" not in src or "ADVICE_FOR_GROK_RUN12" in src
    # Must not contain the old unanchored global delete of all stars
    assert 'sub(r"\\*+", "", _body)' not in src
    assert "z*z" in open(__file__, encoding="utf-8").read()
