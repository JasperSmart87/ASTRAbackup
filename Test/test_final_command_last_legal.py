# -*- coding: utf-8 -*-
"""FINAL COMMAND parser: last legal verb wins (live 2026-07-30 17:04:46)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

from thought_frame import parse_thought_frame, extract_command, _pick_last_legal_command


# Exact failure shape from live log (template then real command)
LIVE_170446 = (
    "OBSERVATION: no prior result this cycle.\n"
    "HYPOTHESIS: unterminated string literals.\n"
    "BLOCKER: syntax errors.\n"
    "CANDIDATE ACTIONS:\n"
    "1. PATCH: _phase_a4a5.py\n"
    "FINAL COMMAND: [one legal verb command]\n"
    "**Final Command:** PATCH: _phase_a4a5.py | old | new\n"
)


def test_pick_last_legal_from_live_text():
    cmd = _pick_last_legal_command(LIVE_170446)
    assert cmd.upper().startswith("PATCH:"), cmd
    assert "_phase_a4a5.py" in cmd


def test_parse_thought_frame_last_command():
    frame = parse_thought_frame(LIVE_170446)
    assert frame.command.upper().startswith("PATCH:"), frame.command


def test_extract_command():
    cmd = extract_command(LIVE_170446)
    assert cmd and cmd.upper().startswith("PATCH:")


def test_placeholder_alone_rejected():
    raw = "FINAL COMMAND: [one legal verb command]\n"
    assert _pick_last_legal_command(raw) == ""


def test_fenced_final_command_keeps_the_last_verb():
    # Live 2026-10-10 12:13: empty tag, then a fence whose first line was
    # FORGE with no source. The experiment was the next line. The lifter
    # took FORGE because the picker never looked past the tag line.
    raw = (
        "CANDIDATE ACTIONS:\n"
        "1. **FORGE**: `astra_tools/fractals.py` | Full source\n"
        "**FINAL COMMAND:**\n"
        "```python\n"
        "FORGE: astra_tools/fractals.py | full source\n"
        "EXPERIMENT: edge_n500 | print(1)\n"
        "```\n"
    )
    cmd = _pick_last_legal_command(raw)
    assert cmd.startswith("EXPERIMENT:"), cmd
    frame = parse_thought_frame(raw)
    assert frame.command.startswith("EXPERIMENT:"), frame.command
