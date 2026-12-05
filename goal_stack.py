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


# ASTRA_VERDICT_SAYS_CUT (Wren, 24 Oct 2026; cut_note.py; 0 = exactly as before). Her last command on a step was
# stored cut at 240/260 chars and shown cut at 90/160 with nothing to say so. On: it is stored whole, with its
# length, so a shown cut can truthfully say the whole command is in goal_stack.json. An entry stored before is
# claimed whole only if it is shorter than the old storage cut; otherwise its cut names no place ("not kept here").
def _kept(d: dict, key: str, command: str, old_limit: int) -> str:
    return __import__("cut_note").keep(d, key, command, old_limit)


def _whole_in(d: dict, key: str, old_limit: int = 240) -> Optional[str]:
    return "goal_stack.json" if __import__("cut_note").stored_whole(d, key, old_limit) else None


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
            self.data["subgoals"] = _plan_from(roadmap_text, title)  # ASTRA_PLAN_FROM_ROADMAP: off = asdict list as before
            if self.data["subgoals"]:
                self.data["subgoals"][0]["status"] = "active"
            self._status_from_ticks(roadmap_text)  # ASTRA_STEP_FROM_ROADMAP
            self.save()
            return
        self.data["project_step"] = step
        # ASTRA_PLAN_FROM_ROADMAP (Jasper, 23 Oct 2026 23:41 BST; 0 = as before): when the step lines of her roadmap
        # no longer read the same as the plan steps (ids and text, tick boxes not compared), the plan steps are made
        # again from her roadmap, in her words. The steps they replace are kept under "earlier_plans", unchanged.
        if _on("ASTRA_PLAN_FROM_ROADMAP") or _step_on():  # ASTRA_STEP_FROM_ROADMAP: her roadmap's step lines are the plan
            fresh = _plan_from(roadmap_text, "")
            now_steps = [(sg.get("id"), sg.get("title")) for sg in (self.data.get("subgoals") or [])]
            if fresh and [(sg["id"], sg["title"]) for sg in fresh] != now_steps:
                self.data.setdefault("earlier_plans", []).append(
                    {"replaced_ts": time.time(), "subgoals": self.data.get("subgoals") or []})
                self.data["subgoals"] = fresh
                self.data["subgoals"][0]["status"] = "active"
        if not self.data.get("subgoals"):
            self.data["subgoals"] = _plan_from(roadmap_text, title)  # ASTRA_PLAN_FROM_ROADMAP: off = asdict list as before
            if self.data["subgoals"]:
                self.data["subgoals"][0]["status"] = "active"
        self._status_from_ticks(roadmap_text)  # ASTRA_STEP_FROM_ROADMAP
        self.save()

    def _status_from_ticks(self, roadmap_text: str) -> None:
        """ASTRA_STEP_FROM_ROADMAP: each step's status is its tick box in her roadmap ([x] completed, first [ ] active,
        later [ ] pending) and project_step is the current step's number (her_step.number). Off: nothing changes."""
        if not _step_on():
            return
        hs = __import__("her_step")
        steps = hs.parse(roadmap_text)
        if not steps:
            return
        cur = next((st for st in steps if not st["done"]), None)
        by_id = {st["id"]: st for st in steps}
        for sg in self.data.get("subgoals") or []:
            st = by_id.get(sg.get("id"))
            if st is not None:
                sg["status"] = "completed" if st["done"] else ("active" if cur is st else "pending")
        self.data["project_step"] = hs.number({"steps": steps, "current": cur})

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
                if sg.get("source") == "roadmap" and (_on("ASTRA_PLAN_FROM_ROADMAP") or _step_on()):  # ASTRA_PLAN_FROM_ROADMAP: her words, labelled
                    detail = __import__("her_way").hers("roadmap", None, detail)
                next_action = sg.get("next_action") or ""
                # ASTRA_VERDICT_SAYS_CUT (cut_note): a cut says so, how much, and where the whole command is (0: [:90])
                _cn = __import__("cut_note")
                suffix = f" | next: {_cn.cut(next_action, 90, _whole_in(sg, 'next_action'))}" if next_action else ""
                if _step_on():  # ASTRA_STEP_FROM_ROADMAP: her last command on this step, named as what it is
                    tried = sg.get("last_tried") or ""
                    suffix = f" | last tried: {_cn.cut(tried, 90, _whole_in(sg, 'last_tried'))}" if tried else ""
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
        step_id: Optional[str] = None,
        ticked: bool = False,
    ) -> None:
        subgoals = self.data.setdefault("subgoals", [])
        if step_id is not None and _step_on():  # ASTRA_STEP_FROM_ROADMAP: recorded against the step current when she acted
            self._record_on_step(subgoals, step_id, command, frame, outcome, ticked)
            return
        active = self._active_subgoal(subgoals)
        if active is None and subgoals:
            active = subgoals[0]
            active["status"] = "active"

        if active is not None:
            active["updated_ts"] = time.time()
            active["next_action"] = _kept(active, "next_action", command, 240)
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
            elif not neutral_status(outcome):  # ASTRA_PLAN_NEUTRAL_NOT_FAIL: a neutral status check is not a blocker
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

    def _record_on_step(self, subgoals, step_id, command, frame, outcome, ticked) -> None:
        """ASTRA_STEP_FROM_ROADMAP: the action, its result and its blockers go on the step it was taken on. Status is
        not set here: it is the step's tick box (_status_from_ticks), and dream.py ticks a done step."""
        sg = next((x for x in subgoals if x.get("id") == step_id), None)
        if sg is not None:
            sg["updated_ts"] = time.time()
            sg["last_tried"] = _kept(sg, "last_tried", command, 240)
            if frame and frame.expected_outcome:
                _append_limited(sg.setdefault("evidence", []), f"Expected: {frame.expected_outcome}", 5)
            if outcome.success or ticked:
                _append_limited(sg.setdefault("evidence", []), outcome.line(), 8)
            elif not neutral_status(outcome):
                _append_limited(sg.setdefault("blockers", []), outcome.line(), 6)
        self.data["last_step_action"] = {"ts": time.time(), "step": int(step_id[1:]) if step_id[1:].isdigit() else step_id,
                                         "command": command[:260], "label": outcome.label, "ticked": bool(ticked)}
        if __import__("cut_note").on():  # ASTRA_VERDICT_SAYS_CUT: kept whole, so her_step's cut can point here
            self.data["last_step_action"]["command"] = _kept(self.data["last_step_action"], "command", command, 260)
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
                "step": step_id,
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
            title = m.group(2).strip() if (_on("ASTRA_PLAN_FROM_ROADMAP") or _step_on()) else m.group(2).strip()[:220]  # ASTRA_PLAN_FROM_ROADMAP: verbatim
            out.append(Subgoal(id=f"g{m.group(1)}", title=title))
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


def _plan_from(roadmap_text: str, title: str) -> List[Dict[str, Any]]:
    """ASTRA_PLAN_FROM_ROADMAP: plan steps as dicts from her roadmap's step lines. Off: exactly the old
    [asdict(sg) for sg in _subgoals_from_roadmap(...)]. On: steps read from her roadmap carry source="roadmap"
    so the plan shows them as her words."""
    out = [asdict(sg) for sg in GoalStack._subgoals_from_roadmap(roadmap_text, title)]
    if (_on("ASTRA_PLAN_FROM_ROADMAP") or _step_on()) and re.search(_STEP_LINE, roadmap_text or "", re.M):
        for sg in out:
            sg["source"] = "roadmap"
    return out


_STEP_LINE = r"^\s*\[[ xX]\]\s*Step\s+(\d+)\s*:\s*(.+)"  # ASTRA_PLAN_FROM_ROADMAP: same pattern _subgoals_from_roadmap reads


def _step_on() -> bool:
    """ASTRA_STEP_FROM_ROADMAP (Jasper, 24 Oct 2026 08:12 BST): her roadmap is the one source of the current step."""
    return _on("ASTRA_STEP_FROM_ROADMAP")


def _on(name: str) -> bool:
    """A package switch (her_way.on): on unless set to 0/off/false/no."""
    return __import__("her_way").on(name)


def neutral_status(outcome: Outcome) -> bool:
    """ASTRA_PLAN_NEUTRAL_NOT_FAIL (Jasper, 23 Oct 2026 23:41 BST; 0 = as before, always False): True for a status
    check that found nothing new -- its receipt grade is neutral, or reappraise.ungraded_status reads it as a status
    check with nothing new (UNCHANGED SINCE THE PREVIOUS STATUS CHECK / CONTINUITY_RECHECKED)."""
    if not _on("ASTRA_PLAN_NEUTRAL_NOT_FAIL"):
        return False
    if (outcome.flags or {}).get("grade") == "neutral":
        return True
    # read as the receipt the critic reads: "[OUTCOME]: <label> (" then the outcome line
    return bool(__import__("reappraise").ungraded_status(f"[OUTCOME]: {outcome.label} (\n{outcome.line()}"))


def _append_limited(items: List[Any], item: Any, limit: int) -> None:
    items.append(item)
    del items[:-limit]


__all__ = ["GoalStack", "Subgoal"]
