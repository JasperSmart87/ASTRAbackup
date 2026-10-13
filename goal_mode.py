"""
goal_mode.py - deterministic goal-mode scaffold for Astra's research loop.

The dream prompt can ask Astra to behave like a continuous, self-led research
agent, but prompts alone are fragile. This module gives my a durable local
agenda and a runnable workspace script that can inspect the paper ledger and
print the next legal research move.
"""

from __future__ import annotations

import json
import os
import textwrap
import time
from typing import Any, Dict, Optional

from state import _atomic_write_json
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io


DRIVER_NAME = "goal_mode/research_driver.py"


class GoalMode:
    """Create and read a project-local goal-mode agenda."""

    def __init__(self, workspace: str):
        self.workspace = os.path.abspath(workspace)
        self.dir = os.path.join(self.workspace, "goal_mode")
        self.agenda_path = os.path.join(self.dir, "agenda.json")
        self.log_path = os.path.join(self.dir, "research_log.md")
        self.driver_path = os.path.join(self.dir, "research_driver.py")

    def start(self, goal: str, *, project: Optional[Dict[str, Any]] = None) -> str:
        goal = (goal or "").strip()
        if not goal:
            return "ERROR: GOAL requires a concrete objective."

        os.makedirs(self.dir, exist_ok=True)
        agenda = self._load_agenda()
        now = time.time()
        if agenda.get("objective") != goal:
            agenda = {
                "objective": goal,
                "status": "active",
                "created_ts": now,
                "updated_ts": now,
                "cycles": 0,
                "project_title": (project or {}).get("title", ""),
                "research_rules": [
                    "Turn unknowns into claims.",
                    "Use RESEARCH or SEARCH for external grounding.",
                    "Use EXPERIMENT only for one bounded script with one result.",
                    "RECORD evidence before VERIFY.",
                    "DRAFT only from resolved or explicitly uncertain claims.",
                ],
                "workspace_map": {
                    "agenda": "goal_mode/agenda.json",
                    "driver": DRIVER_NAME,
                    "log": "goal_mode/research_log.md",
                    "paper": "paper/paper.md",
                    "claims": "paper/claims.json",
                    "continuity": "continuity/ledger.json",
                    "experiments": "paper/experiments",
                    "figures": "paper/figures",
                    "tools": "../astra_tools",
                },
            }
        else:
            agenda["updated_ts"] = now
            agenda["status"] = "active"

        _atomic_write_json(self.agenda_path, agenda)
        self._ensure_log(goal)
        self._write_driver()
        return self.status()

    def status(self) -> str:
        agenda = self._load_agenda()
        objective = agenda.get("objective", "")
        if not objective:
            return "GOAL MODE: no active objective. Start with GOAL: <objective>."
        return (
            "SUCCESS: GOAL MODE active.\n"
            f"Objective: {objective}\n"
            "Created files:\n"
            "  - goal_mode/agenda.json\n"
            "  - goal_mode/research_log.md\n"
            f"  - {DRIVER_NAME}\n"
            f"NEXT: RUN: {DRIVER_NAME}\n"
            "Use the driver's printed NEXT COMMAND, then return to it whenever "
            "Astra loses the thread or needs the next research move."
        )

    def _load_agenda(self) -> Dict[str, Any]:
        try:
            with open(self.agenda_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _ensure_log(self, goal: str) -> None:
        if os.path.exists(self.log_path):
            return
        text = (
            f"# Goal Mode Research Log\n\n"
            f"Objective: {goal}\n\n"
            "Append observations here with RECORD, DRAFT, or a small workspace "
            "script when a cycle produces useful information.\n"
        )
        with open(self.log_path, "w", encoding="utf-8") as f:
            f.write(text)

    def _write_driver(self) -> None:
        body = _driver_source()
        with open(self.driver_path, "w", encoding="utf-8") as f:
            f.write(body)


def _driver_source() -> str:
    """Return the source for the workspace-local research driver."""
    return textwrap.dedent(
        r'''
        """Goal-mode research driver for Astra.

        Run from Astra with:
            RUN: goal_mode/research_driver.py

        It reads goal_mode/agenda.json and paper/claims.json, then prints the
        next exact research command to keep the project moving.
        """

        from __future__ import annotations

        import json
        import os
        import time


        ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        AGENDA = os.path.join(ROOT, "goal_mode", "agenda.json")
        CLAIMS = os.path.join(ROOT, "paper", "claims.json")
        CONTINUITY = os.path.join(ROOT, "continuity", "ledger.json")


        def _durable_replace(source, target):
            # This script is standalone in a project workspace. The parent
            # module's imported helper is not part of its generated source.
            for attempt in range(6):
                try:
                    os.replace(source, target)
                    return
                except PermissionError:
                    if attempt == 5:
                        raise
                    time.sleep(0.02 * (attempt + 1))


        def load_json(path, default):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return data if isinstance(data, type(default)) else default
            except Exception:
                return default


        def save_json(path, data):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            _durable_replace(tmp, path)


        def claim_summary(claims):
            rows = []
            for claim in claims[:8]:
                evidence = claim.get("evidence") or []
                rows.append(
                    f"{claim.get('id')}: {claim.get('status')} "
                    f"conf={claim.get('confidence')} evidence={len(evidence)} "
                    f"- {claim.get('text')}"
                )
            return "\n".join(rows) if rows else "(none yet)"


        def obligation_command(obligation):
            if not isinstance(obligation, dict):
                return ""
            mode = obligation.get("mode")
            required = (obligation.get("required_next_move") or "").strip()
            if mode == "record_experiment" and not obligation.get("claim_id"):
                if required and not required.upper().startswith("RECORD: C#"):
                    return required
                experiment = obligation.get("experiment") or "the latest experiment"
                hint = obligation.get("result_hint") or f"the result from {experiment}"
                return "HYPOTHESIZE: " + (
                    f"{hint} indicates a specific testable claim worth recording."
                )[:220]
            if mode == "cite_research" and not obligation.get("claim_id"):
                if required and not required.upper().startswith("CITE: C#"):
                    return required
                hint = obligation.get("source_hint") or obligation.get("query") or "the latest research"
                return "HYPOTHESIZE: " + (
                    f"{hint} supports a specific testable claim worth citing."
                )[:220]
            if required:
                return required
            if mode == "repair":
                filename = obligation.get("filename") or "the failing script"
                return f"DEBUG: {filename}"
            if mode == "record_experiment":
                return "RECORD: C# | actual result from latest experiment | experiment"
            if mode == "cite_research":
                return "CITE: C# | actual source or finding from latest research"
            if mode == "verify_claim":
                claim_id = obligation.get("claim_id") or "C#"
                return f"VERIFY: {claim_id}"
            if mode == "gather_evidence":
                claim = obligation.get("claim") or "the active uncertain claim"
                return "RESEARCH: " + claim[:220]
            return ""


        def obligation_summary(obligation):
            if not isinstance(obligation, dict):
                return "(none)"
            bits = [f"mode={obligation.get('mode')}"]
            for key in ("filename", "exception", "experiment", "claim_id"):
                if obligation.get(key):
                    bits.append(f"{key}={obligation.get(key)}")
            return ", ".join(bits)


        def claim_by_id(claims, claim_id):
            for claim in claims:
                if str(claim.get("id")) == str(claim_id):
                    return claim
            return None


        def obligation_still_active(obligation, claims):
            if not isinstance(obligation, dict):
                return None
            mode = obligation.get("mode")
            if mode == "repair":
                return obligation
            claim_id = obligation.get("claim_id")
            claim = claim_by_id(claims, claim_id) if claim_id else None
            if mode == "record_experiment":
                if not claim_id:
                    return obligation
                return obligation if claim and not (claim.get("evidence") or []) else None
            if mode == "cite_research":
                if not claim_id:
                    return obligation
                return obligation if claim and not (claim.get("evidence") or []) else None
            if mode == "verify_claim":
                evidence = claim.get("evidence") or [] if claim else []
                return obligation if claim and claim.get("status") == "hypothesis" and evidence else None
            if mode == "gather_evidence":
                if not claim_id:
                    return obligation
                if not claim:
                    return None
                evidence = claim.get("evidence") or []
                status = claim.get("status")
                return obligation if status in ("hypothesis", "uncertain") and (not evidence or status == "uncertain") else None
            return obligation


        def next_command(goal, claims, obligation):
            obligated = obligation_command(obligation)
            if obligated:
                return obligated
            open_claims = [
                c for c in claims
                if c.get("status") in ("hypothesis", "uncertain")
            ]
            resolved = [
                c for c in claims
                if c.get("status") in ("supported", "refuted")
            ]
            if not claims:
                return (
                    "HYPOTHESIZE: "
                    + goal[:180].rstrip(".")
                    + " has a specific testable subclaim worth investigating."
                )
            for claim in open_claims:
                if not claim.get("evidence"):
                    return "RESEARCH: " + goal[:120] + " " + claim.get("text", "")[:160]
            for claim in open_claims:
                if claim.get("status") == "uncertain":
                    return (
                        "RESEARCH: "
                        + goal[:120]
                        + " additional evidence for "
                        + claim.get("text", "")[:140]
                    )
            for claim in open_claims:
                return "VERIFY: " + str(claim.get("id"))
            if len(resolved) >= 2:
                return (
                    "DRAFT: Findings | Summarize the resolved claims and their "
                    "evidence for this goal without adding unsupported claims."
                )
            return "SYNTHESIZE: Connect the strongest resolved finding to the original goal."


        def main():
            agenda = load_json(AGENDA, {})
            goal = agenda.get("objective", "").strip()
            if not goal:
                print("GOAL MODE inactive. Run GOAL: <objective> first.")
                return 1

            paper = load_json(CLAIMS, {})
            claims = paper.get("claims", []) if isinstance(paper, dict) else []
            continuity = load_json(CONTINUITY, {})
            obligation = (
                continuity.get("active_obligation")
                if isinstance(continuity, dict)
                else None
            )
            obligation = obligation_still_active(obligation, claims)
            agenda["cycles"] = int(agenda.get("cycles") or 0) + 1
            agenda["updated_ts"] = time.time()
            save_json(AGENDA, agenda)

            print("GOAL MODE STATUS")
            print("Objective:", goal)
            print("Cycles:", agenda["cycles"])
            print("Claims:")
            print(claim_summary(claims))
            print("Continuity obligation:")
            print(obligation_summary(obligation))
            print("")
            print("NEXT COMMAND:", next_command(goal, claims, obligation))
            return 0


        if __name__ == "__main__":
            raise SystemExit(main())
        '''
    ).lstrip()


__all__ = ["GoalMode", "DRIVER_NAME"]
