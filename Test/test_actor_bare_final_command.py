# -*- coding: utf-8 -*-
"""Actor accepts bare FINAL COMMAND without CANDIDATE ACTIONS."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

os.environ["ASTRA_ACTOR_COUPLING"] = "1"

from dream import Subconscious


def test_bare_final_command_accepted():
    stub = SimpleNamespace()
    stub.brain = SimpleNamespace(omega=SimpleNamespace(critic=SimpleNamespace(last_context_key="x")))
    raw = "FINAL COMMAND: EXPERIMENT: foo | print(1)\n"
    out = Subconscious._actor_select_command(stub, raw, "EXPERIMENT: foo | print(1)")
    assert out.startswith("EXPERIMENT:")
