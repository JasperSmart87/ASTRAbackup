"""
reasoner.py — The meta-cognitive supervisor (fully local, zero external dependencies).

Keeps a rolling trajectory of Astra's project work across cycles in reasoner_memory.json,
runs lightweight pattern detection (project drift, step stagnation, momentum, error
frequency), then asks the local model for a single strategic directive to inject into the
next Architect prompt.

Change from the original: it takes the shared LLMClient directly instead of a Brain
reference. Same reasoning quality (same local model), one fewer circular edge.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from typing import Any, Dict, List

from config import CONFIG
from log import get_logger
from state import _atomic_write_json

log = get_logger("REASONER")


class BackgroundReasoner:
    MAX_ENTRIES = 60
    CONTEXT_WINDOW = 12

    def __init__(self, llm, cfg=CONFIG, workspace: str = ""):
        self.llm = llm
        self.memory_file = cfg.project.reasoner_memory_path
        self.temp = cfg.temp.reasoner
        self.workspace = workspace  # path to astra_workspace; enables roadmap reading
        self.is_online = True
        self.lock = threading.Lock()
        self.memory: List[Dict[str, Any]] = self._load_memory()
        log.info(f"Meta-cognitive supervisor online ({len(self.memory)} historical entries).")

    # ------------------------------------------------------------- persistence
    def _load_memory(self) -> List[Dict[str, Any]]:
        if not os.path.exists(self.memory_file):
            return []
        try:
            with open(self.memory_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            return []

    def _save_memory(self) -> None:
        self.memory = self.memory[-self.MAX_ENTRIES:]
        try:
            _atomic_write_json(self.memory_file, self.memory)
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not save reasoner memory: {e}")

    def _read_roadmap(self) -> str:
        """Return contents of the current project roadmap, or empty string if unavailable."""
        if not self.workspace:
            return ""
        candidates = [
            os.path.join(self.workspace, "paper", "roadmap.txt"),
            os.path.join(self.workspace, "roadmap.txt"),
        ]
        for p in candidates:
            if os.path.exists(p):
                try:
                    with open(p, "r", encoding="utf-8", errors="replace") as f:
                        return f.read(3000)  # cap so it doesn't swamp the prompt
                except Exception:  # noqa: BLE001
                    pass
        return ""

    # ------------------------------------------------------------- interface
    def get_meta_directive(self, project_title: str, current_step: int,
                           recent_history: List[Any], relevant_lessons: str) -> str:
        with self.lock:
            self.memory.append({
                "ts": time.time(),
                "date": datetime.now().strftime("%d/%m %H:%M"),
                "project": str(project_title)[:80],
                "step": current_step,
                "history": str(recent_history)[:350],
                "lessons": str(relevant_lessons)[:200],
            })
            self._save_memory()

            recent = self.memory[-self.CONTEXT_WINDOW:]
            trajectory = "\n".join(
                f"[{e['date']}] Project: {e['project']} | Step {e['step']} | {e['history'][:120]}"
                for e in recent
            )
            pattern_notes = self._detect_patterns(recent)

            roadmap_block = self._read_roadmap()
            directive = self.llm.query(
                self._directive_prompt(trajectory, relevant_lessons, pattern_notes, roadmap_block),
                system=("You are a meta-cognitive strategic supervisor for an autonomous AI agent. "
                        "You observe her work across many cycles and give precise, targeted advice. "
                        "Output only a single directive sentence. No preamble, no explanation."),
                temp=self.temp,
            ).strip().strip("\"'")

            if directive and len(directive) > 10:
                log.info(f"Directive → {directive[:80]}…")
                return directive
            return "Keep iterating forward — re-read your roadmap and choose the next concrete step."

    @staticmethod
    def _directive_prompt(trajectory: str, lessons: str, patterns: str, roadmap: str = "") -> str:
        roadmap_section = f"\n=== CURRENT PROJECT ROADMAP ===\n{roadmap}" if roadmap.strip() else ""
        return f"""
You are observing an autonomous AI agent's project history across multiple work cycles.

=== CROSS-CYCLE TRAJECTORY (oldest to newest) ===
{trajectory}

=== ACTIVE LESSONS LEARNED ===
{lessons if lessons else "None recorded yet."}

=== DETECTED PATTERNS ===
{patterns}{roadmap_section}

IMPORTANT DISTINCTIONS (do not confuse these):
- FORGE: creates a file in astra_tools/ — it does NOT execute it. NOT a successful execution.
- WRITE: creates a file in astra_workspace/ — also NOT an execution.
- PYTHON or EXECUTE_TOOL: these ACTUALLY run code. Only these count as successful execution.
- A step truly progresses only if PYTHON/EXECUTE_TOOL returned SUCCESS with real output.

OUTPUT RULES:
- Output EXACTLY ONE sentence of strategic advice for this agent's NEXT action.
- Be direct and specific. Name the pattern you see if relevant.
- If she FORGED a tool, tell her to run it with EXECUTE_TOOL. If she WROTE a script, tell her to run it with PYTHON.
- If she is repeating commands without running code: tell her to PYTHON-execute her latest script.
- If she is making steady progress: encourage building a permanent reusable tool.
- If she accumulated useful lessons: tell her to apply a specific one right now.
- If she just hit a milestone (PYTHON returned real output): push her to document and move on.
- If she seems stuck on the same project too long: suggest she CONCEIVE a fresh direction.
Do NOT explain your reasoning. Output ONLY the directive sentence.
"""

    # ------------------------------------------------------------- patterns
    def _detect_patterns(self, recent: List[Dict[str, Any]]) -> str:
        if not recent:
            return "No patterns detected (early in project lifecycle)."
        notes: List[str] = []

        projects = [e["project"] for e in recent]
        if len(set(projects)) == 1 and len(recent) >= 8:
            notes.append(f"She has worked on '{projects[0]}' for at least {len(recent)} "
                         f"consecutive cycles — consider whether a CONCEIVE is warranted.")

        steps = [e["step"] for e in recent[-6:]]
        if len(steps) >= 4 and max(steps) - min(steps) <= 1:
            notes.append(f"Step count barely moved ({min(steps)}→{max(steps)}) over the last "
                         f"{len(steps)} cycles — possible logic loop.")
        if len(steps) >= 4 and steps[-1] - steps[0] >= 4:
            notes.append(f"Strong momentum: advanced {steps[-1] - steps[0]} steps in the last "
                         f"{len(steps)} cycles. Good time to forge a permanent tool.")

        error_count = sum(
            1 for e in recent[-5:]
            if any(kw in e["history"].lower()
                   for kw in ("error", "failed", "traceback", "exception"))
        )
        if error_count >= 3:
            notes.append(f"High error frequency: {error_count}/5 recent cycles contained failures. "
                         f"She should ENSHRINE the root cause once found.")

        return "\n".join(notes) if notes else "No strong patterns detected."
