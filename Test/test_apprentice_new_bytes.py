# -*- coding: utf-8 -*-
"""Curriculum SI: new_text_hint must feed apprentice auto-complete."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
sys.path.insert(0, str(ROOT))

import dream_exec as de


def _mixin():
    for name in dir(de):
        obj = getattr(de, name)
        if (
            isinstance(obj, type)
            and hasattr(obj, "_apprentice_replacement")
            and hasattr(obj, "_si_queue_load")
        ):
            return obj
    raise RuntimeError("mixin not found")


def test_queue_new_text_hint_resolves():
    Base = _mixin()

    class S(Base):
        def __init__(self):
            self._root = str(ROOT)

        def _si_looks_like_placeholder(self, s):
            return "<" in str(s) and ">" in str(s)

    s = S()
    q = json.loads(
        (ROOT / "tools" / "self_improve_queue.json").read_text(encoding="utf-8")
    )
    task = next(
        t
        for t in q
        if "si_imp" in str(t.get("id", ""))
        or "si_import" in str(t.get("target_file", ""))
    )
    snap = {
        "task_id": task["id"],
        "task_old_text": task["old_text"],
        "task_instruction": task["instruction"],
        "target_file": task["target_file"],
    }
    repl = s._apprentice_replacement(snap["task_instruction"], snap=snap)
    assert "CURRICULUM_SI_LEVEL = 1" in repl
    assert task["old_text"] != repl


def test_explicit_task_new_text_wins():
    Base = _mixin()

    class S(Base):
        def __init__(self):
            self._root = str(ROOT)

        def _si_looks_like_placeholder(self, s):
            return False

        def _si_queue_load(self):
            return []

    s = S()
    snap = {
        "task_new_text": "NEW_BYTES_HERE = 1\n",
        "task_old_text": "OLD = 0\n",
        "task_instruction": "ignored when task_new_text set",
    }
    assert s._apprentice_replacement("", snap=snap) == "NEW_BYTES_HERE = 1"
