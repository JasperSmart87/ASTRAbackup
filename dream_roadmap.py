"""
dream_roadmap.py — ASTRA Subconscious: project roadmap scaffold (mixin).

Extracted verbatim from dream.py (truncation-threshold hygiene). RoadmapMixin
owns the durable per-project to-do list at <workspace>/paper/roadmap.txt: scaffolding
it on project synthesis (_initialize_roadmap), reading it into the Architect
prompt each cycle (_load_roadmap). Ticking steps on milestones is
dream.Subconscious._update_roadmap_on_milestone (the mixin's own copy was never
reached through the MRO and was removed 2026-10-12). Uses only self.brain.* and
self._roadmap_path.
"""

from __future__ import annotations

import os
import datetime
import tempfile

from log import get_logger
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

log = get_logger("DREAM")


def _atomic_write_text(path: str, text: str) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        prefix=f".{os.path.basename(path)}.",
        suffix=".tmp",
        dir=directory,
        text=True,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        _durable_replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class RoadmapMixin:
    """The persistent project roadmap (scaffold / load / milestone-tick)."""

    # ─────────────────────────────────────────────────────── PROJECT ROADMAP
    # A persistent to-do list scaffold for the active project. Lives at
    # astra_workspace/paper/roadmap.txt as a simple `[ ]` / `[x]` checklist. It
    # gets created ONCE when a new project is synthesized, gets ticked off
    # on milestones, and is surfaced into the Architect prompt every cycle
    # so I have a durable goal hierarchy instead of stutter-rebuilding the
    # same first step over and over.

    def _roadmap_path(self) -> str:
        """Absolute path of the project's roadmap file."""
        return os.path.join(self.brain.artificer.workspace, "paper", "roadmap.txt")

    def _legacy_roadmap_path(self) -> str:
        """Old roadmap location kept as a read/migration fallback."""
        return os.path.join(self.brain.artificer.workspace, "roadmap.txt")

    def _roadmap_existing_path(self) -> str:
        """Prefer the paper roadmap, migrating a legacy roadmap if needed."""
        preferred = self._roadmap_path()
        if os.path.lexists(preferred):
            return preferred
        legacy = self._legacy_roadmap_path()
        if os.path.lexists(legacy):
            try:
                with open(legacy, "r", encoding="utf-8") as f:
                    legacy_text = f.read()
                _atomic_write_text(preferred, legacy_text)
                log.info(f"Roadmap migrated from {legacy} to {preferred}")
                return preferred
            except Exception as e:  # noqa: BLE001
                log.debug(f"roadmap migration skipped: {type(e).__name__}: {e}")
                return legacy
        return preferred

    def _initialize_roadmap(self, project_title_and_goal: str) -> None:
        """Scaffold roadmap.txt for a freshly-synthesized project.

        Asks the LLM for 5-7 concrete actionable steps and writes them with
        `[ ]` checkboxes plus a project-name + timestamp header. Idempotent:
        if roadmap.txt already references THIS project, we leave it alone
        so subsequent project-synthesis triggers (e.g. on app restart with
        the same active project) don't clobber progress.
        """
        path = self._roadmap_existing_path()
        # Idempotency check — if a roadmap for this project already exists,
        # don't overwrite. Use a stable prefix of the title (first ~40 chars)
        # so cosmetic punctuation differences don't make us regenerate.
        title_prefix = project_title_and_goal.split(":")[0].strip()[:100]
        if os.path.lexists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    existing = f.read()
                if title_prefix and title_prefix in existing:
                    log.info(f"Roadmap already exists for "
                             f"'{title_prefix[:100]}…'; preserving its state.")
                    return
            except Exception as e:  # noqa: BLE001
                log.warning(f"existing roadmap unavailable; preserving it: {type(e).__name__}: {e}")
                return

        prompt = (
            "I just synthesized a new project:\n\n"
            f"  {project_title_and_goal}\n\n"
            "Produce a CONCRETE roadmap of 5–7 actionable steps that take "
            "the project from 'just synthesized' to 'demonstrably working'. "
            "Each step must be a single action I can execute as an "
            "architect command (WRITE / RUN / PATCH / FORGE / etc.) — not "
            "a vague aspiration. Make later steps build on the artefacts "
            "created by earlier steps.\n\n"
            "Output format EXACTLY this, one step per line, no preamble, "
            "no commentary:\n\n"
            "[ ] Step 1: <concrete first action — usually a WRITE>\n"
            "[ ] Step 2: <concrete next action — usually a RUN of step 1>\n"
            "[ ] Step 3: ...\n"
            "...\n\n"
            "Keep each line under ~100 chars. Begin with `[ ] Step 1:`."
        )
        # ASTRA_PROGRESS_FROM_EVIDENCE (default 1; 0 = the generic planner prompt):
        # plan only with my real research verbs and tool signatures, and the claim
        # this project continues, so every step can end in a real result.
        try:
            import research_loop as _rl
            if _rl.progress_on():
                _claim = None
                try:
                    _claim = _rl.project_claim(self._open_paper(),
                                               self.brain.state.load_project())
                except Exception as _ce:  # noqa: BLE001
                    log.debug(f"roadmap claim unavailable: {_ce}")
                _tools = getattr(self.brain.artificer, "tools_dir", "") or ""
                if not _tools or not os.path.isdir(_tools):
                    _tools = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "astra_tools")
                prompt = _rl.roadmap_prompt(project_title_and_goal,
                                            _rl.roadmap_grounding(_tools, _claim))
        except Exception as e:  # noqa: BLE001
            log.warning(f"roadmap grounding unavailable, generic planner prompt used: {e}")
        try:
            roadmap_text = self.brain.query_lm(
                prompt,
                system="I am a careful planner producing concrete steps.",
                temp=0.4,
            ).strip()
        except Exception as e:  # noqa: BLE001
            # Fallback so we always have a roadmap, even if the LM is down.
            log.warn(f"Roadmap LLM call failed ({e}); using "
                     f"generic fallback.")
            roadmap_text = (
                "[ ] Step 1: WRITE the first source file for the project\n"
                "[ ] Step 2: RUN it and observe the output\n"
                "[ ] Step 3: PATCH or extend based on what RUN revealed\n"
                "[ ] Step 4: Add a concrete demonstration of the core idea\n"
                "[ ] Step 5: RUN again and verify the demo produces "
                "meaningful output"
            )

        header = (
            f"# ROADMAP — {project_title_and_goal[:400]}\n"
            f"# Created {datetime.datetime.now():%Y-%m-%d %H:%M}\n"
            f"# Tick boxes ([ ] -> [x]) as each step is completed.\n"
            f"# This file is my durable plan; consult it before every "
            f"WRITE/RUN.\n\n"
        )
        try:
            _atomic_write_text(path, header + roadmap_text + "\n")
            log.info(f"Roadmap scaffolded at {path}")
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not write roadmap: {e}")

    def _load_roadmap(self) -> str:
        """Return current roadmap.txt contents, or empty string if absent.

        Used to inject the roadmap into the Architect prompt every cycle so
        I always has the plan visible.
        """
        path = self._roadmap_existing_path()
        if not os.path.exists(path):
            return ""
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read().strip()
        except Exception:  # noqa: BLE001
            return ""
