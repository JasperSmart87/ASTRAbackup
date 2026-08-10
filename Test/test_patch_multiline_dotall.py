# -*- coding: utf-8 -*-
"""PATCH multi-line old/new must parse (live 2026-07-30 19:12:40)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

from astra_v4.deliberator import _PATCH_RE
from command_model import parse_command


def test_patch_re_has_dotall():
    assert _PATCH_RE.flags & re.DOTALL


def test_live_191240_three_parts():
    cmd = (
        "PATCH: tools/curriculum_sandbox/si_import_hint.py | "
        "# Curriculum SI level: 0 = broken (needs SI), 1 = fixed"
        + chr(10)
        + "CURRICULUM_SI_LEVEL = 0 | "
        + "# Curriculum SI level: 0 = broken (needs SI), 1 = fixed"
        + chr(10)
        + "CURRICULUM_SI_LEVEL = 1"
    )
    m = _PATCH_RE.match(cmd)
    assert m, "regex must match multi-line PATCH"
    parts = m.group(1).split("|")
    assert len(parts) == 3, parts
    assert "si_import_hint.py" in parts[0]
    assert "CURRICULUM_SI_LEVEL = 0" in parts[1]
    assert "CURRICULUM_SI_LEVEL = 1" in parts[2]


def test_command_model_parse_multiline_patch():
    cmd = (
        "PATCH: tools/curriculum_sandbox/si_import_hint.py | "
        "# comment"
        + chr(10)
        + "CURRICULUM_SI_LEVEL = 0 | "
        + "# comment"
        + chr(10)
        + "CURRICULUM_SI_LEVEL = 1"
    )
    c = parse_command(cmd)
    assert c is not None
    assert c.verb == "PATCH"
    assert len(c.args) == 3
    assert "CURRICULUM_SI_LEVEL = 0" in c.args[1]
    assert "CURRICULUM_SI_LEVEL = 1" in c.args[2]


def test_single_line_level_flip_parses():
    cmd = (
        "PATCH: tools/curriculum_sandbox/si_import_hint.py | "
        "CURRICULUM_SI_LEVEL = 0 | CURRICULUM_SI_LEVEL = 1"
    )
    c = parse_command(cmd)
    assert c and len(c.args) == 3
    assert c.args[1] == "CURRICULUM_SI_LEVEL = 0"
    assert c.args[2] == "CURRICULUM_SI_LEVEL = 1"
