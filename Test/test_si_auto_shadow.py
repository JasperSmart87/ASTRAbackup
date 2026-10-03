"""D3 SI auto-shadow: helper is no-op without candidates; flag off is quiet."""
from __future__ import annotations
import json
import os
from pathlib import Path
from types import SimpleNamespace

from dream_exec import ChainExecutorMixin


class _Stub(ChainExecutorMixin):
    def __init__(self, root, workspace):
        self._root = str(root)
        self.brain = SimpleNamespace(
            artificer=SimpleNamespace(workspace=str(workspace))
        )


def test_auto_shadow_flag_off(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_SI_AUTO_SHADOW", "0")
    ws = tmp_path / "ws"
    (ws / "shadow_candidates").mkdir(parents=True)
    stub = _Stub(tmp_path, ws)
    assert stub._si_auto_shadow_merge("outcome.py") == ""


def test_auto_shadow_needs_two_candidates(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_SI_AUTO_SHADOW", "1")
    ws = tmp_path / "ws"
    cand = ws / "shadow_candidates"
    cand.mkdir(parents=True)
    (cand / "a.json").write_text(json.dumps({
        "target_file": "outcome.py", "old_text": "a", "new_text": "b",
        "description": "one",
    }))
    stub = _Stub(tmp_path, ws)
    # only one candidate → no race
    assert stub._si_auto_shadow_merge("outcome.py") == ""
