"""
goal_stack.py - Durable active goal/subgoal memory for Astra's dream cycle.

Roadmap text gives Astra a plan, but it is not explicit state. The goal stack stores
the current project goal, subgoals, blockers, evidence, and recent classified
outcomes as JSON so every cycle can reason from structured progress instead of only
from prose history.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from config import CONFIG
from outcome import Outcome
from state import _atomic_write_json
from thought_frame import ThoughtFrame


@dataclass
class Subgoal:
    id: str
    title: str
    status: str = "pending"
    evidence: List[str] = field(default_factory=list)
    blockers: List[str] = field(default_factory=list)
    next_action: str = ""
    created_ts: float = field(default_factory=time.time)
    updated_ts: float = field(default_factory=time.time)


class GoalStack:
    def __init__(self, path: Optional[str] = None, cfg=CONFIG):
        if path is None:
            project_path = getattr(cfg.project, "project_path", "")
            if project_path:
                path = os.path.join(os.path.dirname(project_path), "goal_stack.json")
            else:
                path = getattr(cfg.project, "goal_stack_path", "goal_stack.json")
        self.path = path
        self.data = self._load()

    def _empty(self) -> Dict[str, Any]:
        return {
            "active_goal": "",
            "project_step": 0,
            "subgoals": [],
            "recent_outcomes": [],
            "updated_ts": time.time(),
        }

    def _load(self) -> Dict[str, Any]:
        if not os.path.exists(self.path):
            return self._empty()
        try:
            import json
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            base = self._empty()
            base.update(data if isinstance(data, dict) else {})
            return base
        except Exception:
            return self._empty()

    def save(self) -> None:
        self.data["updated_ts"] = time.time()
        _atomic_write_json(self.path, self.data)

    def sync_project(self, project: Dict[str, Any], roadmap_text: str = "") -> None:
        title = (project.get("title") or "").strip()
        step = int(project.get("step") or 0)
        if title != self.data.get("active_goal"):
            self.data = self._empty()
            self.data["active_goal"] = title
            self.data["project_step"] = step
            self.data["subgoals"] = [asdict(sg) for sg in self._subgoals_from_roadmap(roadmap_text, title)]
            if self.data["subgoals"]:
                self.data["subgoals"][0]["status"] = "active"
            self.save()
            return
        self.data["project_step"] = step
        if not self.data.get("subgoals"):
            self.data["subgoals"] = [asdict(sg) for sg in self._subgoals_from_roadmap(roadmap_text, title)]
            if self.data["subgoals"]:
                self.data["subgoals"][0]["status"] = "active"
        self.save()

    def format_for_prompt(self) -> str:
        title = self.data.get("active_goal") or "(none)"
        lines = [f"Active goal: {title}", f"Project step: {self.data.get('project_step', 0)}"]
        subgoals = self.data.get("subgoals") or []
        if not subgoals:
            lines.append("Subgoals: (none recorded yet)")
        else:
            lines.append("Subgoals:")
            for sg in subgoals[:7]:
                marker = {"active": ">", "completed": "x", "blocked": "!", "pending": "-"}.get(
                    sg.get("status"), "-"
                )
                detail = sg.get("title", "")
                next_action = sg.get("next_action") or ""
                suffix = f" | next: {next_action[:90]}" if next_action else ""
                lines.append(f"  {marker} {sg.get('id')}: {sg.get('status')} - {detail}{suffix}")
        outcomes = self.data.get("recent_outcomes") or []
        if outcomes:
            lines.append("Recent classified outcomes:")
            for item in outcomes[-3:]:
                lines.append(f"  - {item.get('label')}: {item.get('summary')}")
        return "\n".join(lines)

    def record_action(
        self,
        *,
        command: str,
        frame: Optional[ThoughtFrame],
        outcome: Outcome,
    ) -> None:
        subgoals = self.data.setdefault("subgoals", [])
        active = self._active_subgoal(subgoals)
        if active is None and subgoals:
            active = subgoals[0]
            active["status"] = "active"

        if active is not None:
            active["updated_ts"] = time.time()
            active["next_action"] = command[:240]
            if frame and frame.expected_outcome:
                _append_limited(active.setdefault("evidence", []), f"Expected: {frame.expected_outcome}", 5)
            if outcome.success:
                _append_limited(active.setdefault("evidence", []), outcome.line(), 8)
                if outcome.step_advanced or outcome.label in {
                    "FILE_READ", "FILE_WRITTEN", "FILE_PATCHED",
                    "FILE_ARCHIVED", "FILE_RESTORED",
                    "CODE_RAN", "EXPERIMENT_RAN", "PACKAGE_INSTALLED", "PAPER_UPDATED",
                    "LITERATURE_FOUND", "LITERATURE_CITED",
                    "TOOL_FORGED", "GOAL_ADVANCED", "LIMITATION_RECORDED",
                }:
                    active["status"] = "completed"
                    self._activate_next(subgoals)
            else:
                _append_limited(active.setdefault("blockers", []), outcome.line(), 6)
                if len(active.get("blockers", [])) >= 3:
                    active["status"] = "blocked"
                    self._activate_next(subgoals)

        _append_limited(
            self.data.setdefault("recent_outcomes", []),
            {
                "ts": time.time(),
                "command": command[:260],
                "label": outcome.label,
                "success": outcome.success,
                "summary": outcome.summary,
                "step_advanced": outcome.step_advanced,
                "thought": frame.summary(260) if frame else "",
            },
            12,
        )
        self.save()

    @staticmethod
    def _subgoals_from_roadmap(roadmap_text: str, fallback_title: str) -> List[Subgoal]:
        out: List[Subgoal] = []
        for line in (roadmap_text or "").splitlines():
            m = re.match(r"\s*\[[ xX]\]\s*Step\s+(\d+)\s*:\s*(.+)", line)
            if not m:
                continue
            out.append(Subgoal(id=f"g{m.group(1)}", title=m.group(2).strip()[:220]))
        if not out and fallback_title:
            out.append(Subgoal(id="g1", title=f"Clarify and advance: {fallback_title[:180]}"))
        return out

    @staticmethod
    def _active_subgoal(subgoals: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        for sg in subgoals:
            if sg.get("status") == "active":
                return sg
        for sg in subgoals:
            if sg.get("status") == "pending":
                sg["status"] = "active"
                return sg
        return None

    @staticmethod
    def _activate_next(subgoals: List[Dict[str, Any]]) -> None:
        if any(sg.get("status") == "active" for sg in subgoals):
            return
        for sg in subgoals:
            if sg.get("status") == "pending":
                sg["status"] = "active"
                sg["updated_ts"] = time.time()
                return


def _append_limited(items: List[Any], item: Any, limit: int) -> None:
    items.append(item)
    del items[:-limit]


__all__ = ["GoalStack", "Subgoal"]
