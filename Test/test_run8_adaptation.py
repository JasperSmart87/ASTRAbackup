# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN8: identical-fail block, post-error OBSERVATION/BLOCKER,
loop escalate (no wipe)."""
from __future__ import annotations

import dataclasses
from pathlib import Path

import dream as dream_module
from config import AstraConfig


class _State:
    def __init__(self):
        self.project = {
            "title": "Run8 Adaptation Test",
            "step": 2,
            "history": [
                "Step 1 [EXPERIMENT]: EXPERIMENT: box | code -> "
                "ERROR: GUARANTEED to crash -- astra_tools undefined "
                "[OUTCOME]: RUNTIME_FAILED"
            ],
            "active": True,
        }

    def load_project(self):
        return dict(self.project)

    def save_project(self, title=None, step=None, history=None, active=None):
        if title is not None:
            self.project["title"] = title
        if step is not None:
            self.project["step"] = step
        if history is not None:
            self.project["history"] = history
        if active is not None:
            self.project["active"] = active

    def get_ego(self):
        return "ego"


class _Vessel:
    def add_memory(self, *a, **k):
        return "m1"

    def reinforce_by(self, *a, **k):
        return None

    def get_by_status(self, status, limit=10):
        return {"ids": [], "documents": [], "metadatas": []}

    def search_memory(self, *a, **k):
        return ""


class _Art:
    def __init__(self, ws, tools):
        self.workspace = str(ws)
        self.tools_dir = str(tools)
        Path(ws).mkdir(parents=True, exist_ok=True)
        Path(tools).mkdir(parents=True, exist_ok=True)

    def get_tool_manual(self, **k):
        return "none"

    def append_journal(self, t):
        pass

    def write_document(self, f, c):
        return f"SUCCESS: Wrote {f}"

    def install_package(self, n):
        return "SUCCESS"


class _Coder:
    def read_code(self, f):
        return "ok"

    def run(self, t, args=""):
        return "ok"

    def research(self, t):
        return "ok"

    def debug(self, t):
        return "ok"


class _Brain:
    def __init__(self, ws, tools, monologue: str):
        self.state = _State()
        self.vessel = _Vessel()
        self.artificer = _Art(ws, tools)
        self.coder = _Coder()
        self.persona = None
        self.reasoner = None
        self.coping = None
        self.compass = None
        self.affect = None
        self.omega = None
        self._mono = monologue

    def query_lm(self, prompt, system=None, temp=0.7, history=None, max_tokens=None):
        st = (system or "").lower()
        if "proofreader" in st:
            return "KEEP"
        if "research scientist" in st or "engineer repairing" in st:
            # The architect call, in either of its rooms (2026-08-07: SI-claimed
            # cycles render the engineer's prompt with an engineer system
            # string; the run8 refusal machinery under test is room-agnostic,
            # and which room fires here depends on the live repo's SI queue
            # state, not on anything this test controls).
            return self._mono
        return "ok"


def _cfg(tmp):
    cfg = AstraConfig()
    project = dataclasses.replace(
        cfg.project,
        project_path=str(tmp / "state" / "project.json"),
        goal_stack_path=str(tmp / "state" / "goal_stack.json"),
        lessons_path=str(tmp / "state" / "lessons.txt"),
        reasoner_memory_path=str(tmp / "state" / "rm.json"),
        workspace=str(tmp / "ws"),
        tools_dir=str(tmp / "tools"),
        archives_dir=str(tmp / "archives"),
    )
    memory = dataclasses.replace(cfg.memory, chroma_path=str(tmp / "chroma"))
    return dataclasses.replace(cfg, project=project, memory=memory)


FAIL_CMD = (
    "EXPERIMENT: box_dimension_scaling | "
    "from astra_tools.fractals import sierpinski; "
    "dim = astra_tools.fractals.box_count_dimension(sierpinski(40000)); "
    "print(dim)"
)


def test_identical_command_after_failure_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    mono = (
        "OBSERVATION: last run crashed on astra_tools.\n"
        "BLOCKER: undefined name astra_tools.\n"
        f"FINAL COMMAND: {FAIL_CMD}"
    )
    brain = _Brain(tmp_path / "ws", tmp_path / "tools", mono)
    sub = dream_module.Subconscious(brain, cfg=_cfg(tmp_path))
    sub._last_failed_command = FAIL_CMD
    sub._last_failed_error = (
        "ERROR: this code is GUARANTEED to crash -- astra_tools"
    )
    Path(tmp_path / "ws" / "roadmap.txt").write_text(
        "[ ] Step 1: go\n", encoding="utf-8"
    )
    out = sub._advance_project()
    assert "exact command and it failed" in out, out
    assert "IDENTICAL_FAIL" in str(brain.state.project["history"][-1])


def test_bare_final_command_after_error_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    # bare FINAL COMMAND only — no OBSERVATION/BLOCKER after a failed last step
    mono = f"FINAL COMMAND: EXPERIMENT: other | print(1)"
    brain = _Brain(tmp_path / "ws", tmp_path / "tools", mono)
    sub = dream_module.Subconscious(brain, cfg=_cfg(tmp_path))
    Path(tmp_path / "ws" / "roadmap.txt").write_text(
        "[ ] Step 1: go\n", encoding="utf-8"
    )
    out = sub._advance_project()
    assert "OBSERVATION" in out and "BLOCKER" in out, out
    assert "POST_ERROR" in str(brain.state.project["history"][-1])


def test_loop_escalate_keeps_error_not_wipe():
    """Static pin: loop path must use LOOP ESCALATE, not Error Wiping."""
    src = Path("dream.py").read_text(encoding="utf-8")
    assert "LOOP ESCALATE" in src
    assert "Escalating last error" in src
    assert "Error Wiping" not in src or "not wiping" in src.lower()


def test_markdown_observation_blocker_accepted(tmp_path, monkeypatch):
    """Live 15:15: **OBSERVATION:** must count (not only bare OBSERVATION:)."""
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    mono = (
        "**OBSERVATION:** EXPERIMENT failed: under-sampled n=3 needs n>=1024.\n"
        "**HYPOTHESIS:** need more points.\n"
        "**BLOCKER:** None\n"
        "FINAL COMMAND: EXPERIMENT: larger_sierpinski | "
        "from astra_tools.fractals import sierpinski, box_count_dimension; "
        "pts = sierpinski(40000); dim = box_count_dimension(pts); "
        "print(f'dim={dim:.4f}')"
    )
    brain = _Brain(tmp_path / "ws", tmp_path / "tools", mono)
    sub = dream_module.Subconscious(brain, cfg=_cfg(tmp_path))
    Path(tmp_path / "ws" / "roadmap.txt").write_text(
        "[ ] Step 1: go\n", encoding="utf-8"
    )
    out = sub._advance_project()
    assert "post-error bare monologue" not in out.lower()
    assert "POST_ERROR_REASONING_REQUIRED" not in str(brain.state.project["history"][-1])
