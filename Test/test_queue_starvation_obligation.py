# -*- coding: utf-8 -*-
"""Gradient B4: empty SI queue → GENERATE_SI_CANDIDATES, never EXPERIMENT."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

from continuity import resolve_obligation, _si_queue_starvation  # noqa: E402


def test_empty_queue_obligates_generate_si_candidates(tmp_path: Path):
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "self_improve_queue.json").write_text("[]", encoding="utf-8")
    # no in-flight snapshot
    history = [
        "Step 1 [EXPERIMENT] ran something",
        "Step 2 [RESEARCH] more science thrash",
    ]
    ob = resolve_obligation(history, workspace=str(tmp_path))
    assert ob is not None
    assert ob.get("required_next_move") == "GENERATE_SI_CANDIDATES"
    assert ob.get("error_type") == "QueueStarvation"
    assert "EXPERIMENT" not in str(ob.get("required_next_move"))


def test_open_queue_task_beats_starvation(tmp_path: Path):
    tools = tmp_path / "tools"
    tools.mkdir()
    tgt = tmp_path / "coping.py"
    tgt.write_text("hello unique open task bytes xyz\n", encoding="utf-8")
    (tools / "self_improve_queue.json").write_text(
        json.dumps([{
            "id": "T-open",
            "title": "open task",
            "target_file": "coping.py",
            "old_text": "unique open task bytes xyz",
            "status": "pending",
            "author": "astra",
        }]),
        encoding="utf-8",
    )
    ob = resolve_obligation([], workspace=str(tmp_path))
    assert ob is not None
    assert ob.get("error_type", "").startswith("QueueTask")
    assert "SELF_IMPROVE" in str(ob.get("required_next_move") or "")


def test_done_queue_still_starves(tmp_path: Path):
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "self_improve_queue.json").write_text(
        json.dumps([{
            "id": "P4-1",
            "status": "done",
            "done": "2026-07-26T20:29:08",
            "target_file": "continuity.py",
            "old_text": "x",
        }]),
        encoding="utf-8",
    )
    ob = resolve_obligation(["Step 1 [EXPERIMENT] x"], workspace=str(tmp_path))
    assert ob is not None
    assert ob.get("required_next_move") == "GENERATE_SI_CANDIDATES"


def test_starvation_helper_direct(tmp_path: Path):
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "self_improve_queue.json").write_text("[]", encoding="utf-8")
    s = _si_queue_starvation(str(tmp_path))
    assert s is not None
    assert s["required_next_move"] == "GENERATE_SI_CANDIDATES"
