"""ASTRA_DREAM_NATIVE_TOOLS: the command arrives as a tool call and
the whole existing pipeline executes it; flag off is byte-identical
prose."""
from __future__ import annotations

import dataclasses
import json
import os
import sys
from pathlib import Path

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import continuity as continuity_module  # noqa: E402
import dream as dream_module  # noqa: E402
import test_dream_cycle_lifecycle as TL  # noqa: E402

FRAME = "\n".join([
    "OBSERVATION: Need a concrete saved artifact.",
    "HYPOTHESIS: A small file proves write lifecycle wiring.",
    "KNOWN FACTS: None.",
    "BLOCKER: None.",
    "CANDIDATE ACTIONS: WRITE demo.py.",
    "EXPECTED OUTCOME: demo.py exists and goal evidence records "
    "FILE_WRITTEN.",
])


class ToolBrain(TL.CycleBrain):
    """The lifecycle fake plus the native-tools seam."""

    def __init__(self, workspace, tools_dir):
        super().__init__(workspace, tools_dir)
        self.tool_calls_served = 0

    def query_lm_tools(self, prompt, system=None, tools=None,
                       temp=0.4, max_tokens=None):
        self.tool_calls_served += 1
        assert tools, "seam must pass schemas"
        call = {"function": {"name": "WRITE", "arguments": json.dumps(
            {"file": "demo.py", "content": "print('ok')"})}}
        return FRAME, [call]


class ForbiddenToolBrain(TL.CycleBrain):
    def query_lm_tools(self, *a, **k):  # pragma: no cover - must not run
        raise AssertionError("tools path used while flag off")


def _setup(tmp_path, monkeypatch, brain_cls):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    monkeypatch.setattr(continuity_module, "_si_queue_starvation",
                        lambda workspace="": None)
    cfg = TL._cycle_config(tmp_path)
    brain = brain_cls(Path(cfg.project.workspace),
                      Path(cfg.project.tools_dir))
    Path(cfg.project.workspace, "roadmap.txt").write_text(
        "# ROADMAP\n[ ] Step 1: Write demo artifact\n", encoding="utf-8")
    return cfg, brain


def test_tool_call_command_executes_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_DREAM_NATIVE_TOOLS", "1")
    cfg, brain = _setup(tmp_path, monkeypatch, ToolBrain)
    sub = dream_module.Subconscious(brain, cfg=cfg)

    result = sub._advance_project()

    assert brain.tool_calls_served == 1
    assert "SUCCESS: Wrote demo.py." in result
    assert Path(cfg.project.workspace, "demo.py").read_text(
        encoding="utf-8") == "print('ok')"
    assert brain.state.project["step"] == 2


def test_flag_off_never_touches_tools(tmp_path, monkeypatch):
    monkeypatch.delenv("ASTRA_DREAM_NATIVE_TOOLS", raising=False)
    cfg, brain = _setup(tmp_path, monkeypatch, ForbiddenToolBrain)
    sub = dream_module.Subconscious(brain, cfg=cfg)

    result = sub._advance_project()

    assert "SUCCESS: Wrote demo.py." in result
    assert brain.state.project["step"] == 2
