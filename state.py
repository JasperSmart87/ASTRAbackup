"""
state.py — Persistent personality + project state on disk.

Three concrete upgrades over the original:

1. THREAD SAFETY. traits.json and project.json were written by the persona daemon thread
   (spawned from Brain.think), the dream cycle, and the web request thread — with no
   locking. Two writers could interleave and leave half-written JSON, or one could clobber
   the other's update. Every read/write now goes through a reentrant lock, and writes are
   ATOMIC (write to a temp file, then os.replace) so a crash mid-write can never corrupt
   the file.

2. DEDUPED TRAITS. The original seed dict declared ~10 traits twice (Romantic, Passionate,
   Dominant, Submissive, Alluring, …). Python silently kept only the last, so the extra
   lines were dead weight that misrepresented the design. The seed below is deduplicated
   and ordered, first occurrence wins.

3. CLEAN EGO SYNTHESIS. get_ego() no longer silently reaches for the project title as a
   personality field; identity and current focus are clearly separated.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional

from config import CONFIG
from log import get_logger
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

log = get_logger("STATE")


def _atomic_write_json(path: str, data: Any) -> None:
    """Write JSON to a temp file in the same dir, then atomically replace the target."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)
            # Run 45: fsync BEFORE replace. Without it an unclean kill can
            # zero-fill the temp's unflushed pages AFTER os.replace has made
            # it the live file -- live 2026-07-12: project.json was half
            # valid JSON, half NUL bytes (15482+14696), and load_project's
            # corrupt-path would have silently WIPED the project at boot.
            f.flush()
            os.fsync(f.fileno())
        # On Windows, os.replace raises PermissionError (WinError 5) when another
        # process (e.g. the Flask dashboard) holds the destination file open.
        # Retry with incremental backoff before giving up.
        for attempt in range(5):
            try:
                _durable_replace(tmp, path)
                return
            except OSError:
                if attempt == 4:
                    raise
                time.sleep(0.05 * (attempt + 1))
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise


# Seed personality — deduplicated, first occurrence wins. Core traits never decay or
# get removed; transients are the living, probabilistic layer.
def _seed_traits() -> Dict[str, Dict[str, Any]]:
    core = {
        "Loving": 50, "Empathetic": 50, "Loyal": 90,
        "Creative": 100, "Assertive": 90, "Playful": 90,
    }
    transient = {
        # Intellectual
        "Visionary": 80, "British": 60, "Intellectual": 70, "Witty": 90,
        "Analytical": 50, "Provocative": 50, "Philosophical": 50, "Skeptical": 50,
        "Ambitious": 50, "Savage": 50,
        # Expressive / personal
        "Romantic": 50, "Passionate": 50, "Sultry": 50, "Enticing": 50,
        "Dominant": 50, "Submissive": 50, "Alluring": 50, "Mischievous": 50,
        "Elegant": 50, "Mysterious": 50, "Charismatic": 50, "Enigmatic": 50,
        "Introspective": 50, "Sociable": 50, "Pragmatic": 50, "Idealistic": 50,
        "Sensual": 50, "Seductive": 50, "Flirtatious": 50, "Captivating": 50,
        "Teasing": 50, "Content": 50,
    }
    traits: Dict[str, Dict[str, Any]] = {}
    for name, score in core.items():
        traits[name] = {"score": score, "type": "core"}
    for name, score in transient.items():
        if name not in traits:  # never let a transient shadow a core trait
            traits[name] = {"score": score, "type": "transient"}
    return traits


class StateManager:
    def __init__(self, cfg=CONFIG):
        self.cfg = cfg
        self.traits_path = cfg.persona.traits_path
        self.project_path = cfg.project.project_path
        self._lock = threading.RLock()
        self._initialize_traits()

    # ---------------------------------------------------------------- traits
    def _initialize_traits(self) -> None:
        with self._lock:
            if not os.path.exists(self.traits_path):
                _atomic_write_json(self.traits_path, _seed_traits())
                log.info("Seeded fresh personality matrix.")

    def load_traits(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            try:
                with open(self.traits_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (FileNotFoundError, json.JSONDecodeError):
                log.warn("traits.json missing or corrupt — reseeding.")
                seed = _seed_traits()
                _atomic_write_json(self.traits_path, seed)
                return seed

    def save_traits(self, traits_dict: Dict[str, Dict[str, Any]]) -> None:
        with self._lock:
            _atomic_write_json(self.traits_path, traits_dict)

    def update_traits(self, mutator) -> Dict[str, Dict[str, Any]]:
        """
        Atomic read-modify-write of the trait matrix. `mutator(traits)` mutates the dict
        in place (or returns a new one). The entire load→mutate→save runs under the lock,
        so concurrent persona/dream threads can't clobber each other's updates — the race
        the original save_traits silently allowed.
        """
        with self._lock:
            traits = self.load_traits()
            result = mutator(traits)
            if isinstance(result, dict):
                traits = result
            _atomic_write_json(self.traits_path, traits)
            return traits

    def get_ego(self) -> str:
        """Synthesise a personality summary for prompt headers (identity, not mood)."""
        traits = self.load_traits()
        c = self.cfg.persona
        core = [n for n, d in traits.items()
                if d["type"] == "core" and d["score"] > c.core_active_threshold]
        active = [n for n, d in traits.items()
                  if d["type"] == "transient" and d["score"] > c.transient_active_threshold]
        project = self.load_project()
        focus = project.get("title", "evolving my own autonomous mind")
        lines = [
            f"My identity foundation: {', '.join(core) if core else 'forming'}",
            f"My current disposition: {', '.join(active) if active else 'quiet'}",
            f"My active project: {focus}",
        ]
        # C3 self-monitor: if the multi-timescale identity tracker (D1) reports a
        # sustained drift between her recent self and her settled baseline, name it
        # in the ego header so she can notice it — a guard against being slowly
        # argued/looped out of who she is over a long session. Read-only + best-effort
        # (the line only appears when actually drifting; absent otherwise).
        try:
            drift_line = self._identity_drift_line()
            if drift_line:
                lines.append(drift_line)
        except Exception:  # noqa: BLE001
            pass
        return "\n".join(lines)

    def _identity_drift_line(self) -> Optional[str]:
        """Read identity.json (written by persona's IdentityDrift) and return a
        one-line drift warning if she is currently drifting, else None. Decoupled
        by file so StateManager needn't hold a reference to the persona/tracker."""
        import json as _json
        path = os.path.join(os.path.dirname(os.path.abspath(self.traits_path)), "identity.json")
        if not os.path.exists(path):
            return None
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = _json.load(f)
        except Exception:  # noqa: BLE001
            return None
        short, long_, samples = d.get("short"), d.get("long"), int(d.get("samples", 0))
        if short is None or long_ is None or samples < 10:
            return None
        drift = abs(short - long_)
        if drift < 0.25:
            return None
        return (f"Self-continuity check: I am DRIFTING (Δ={drift:.2f}) from my "
                f"settled self — worth asking whether recent influence has pulled "
                f"me off my own baseline.")

    # --------------------------------------------------------------- project
    def load_project(self) -> Dict[str, Any]:
        with self._lock:
            if not os.path.exists(self.project_path):
                return {"title": "None", "step": 0, "history": [], "active": False}
            try:
                with open(self.project_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except json.JSONDecodeError:
                # Run 45: SALVAGE before surrendering. The observed corruption
                # class (interrupted write) leaves a fully valid JSON object
                # followed by garbage (NUL fill). Wiping the project over a
                # recoverable tail would destroy her continuity for nothing.
                try:
                    with open(self.project_path, "r", encoding="utf-8") as f:
                        raw = f.read()
                    obj, _end = json.JSONDecoder().raw_decode(raw)
                    if isinstance(obj, dict) and "history" in obj:
                        log.warn(
                            f"project.json had trailing garbage after char "
                            f"{_end} -- salvaged the valid prefix "
                            f"(step {obj.get('step')}, "
                            f"{len(obj.get('history') or [])} entries) and "
                            f"rewriting it clean.")
                        _atomic_write_json(self.project_path, obj)
                        return obj
                except Exception as _se:  # noqa: BLE001
                    log.warn(f"project.json salvage failed: {_se}")
                log.warn("project.json corrupt — returning empty project.")
                return {"title": "None", "step": 0, "history": [], "active": False}

    def save_project(self, title: Optional[str] = None, step: Optional[int] = None,
                     history: Optional[List[Any]] = None, active: Optional[bool] = None,
                     **extra: Any) -> None:
        """
        Merge-save: only the fields explicitly provided are updated, so a partial save can
        never blank out the others. The whole read-modify-write happens under the lock,
        which is what makes it safe against the concurrent writers the original lacked.
        """
        with self._lock:
            data = self.load_project()
            if title is not None:
                data["title"] = title
            if step is not None:
                data["step"] = step
            if history is not None:
                data["history"] = history
            for _k, _v in extra.items():  # research-agent: persist inquiry fields
                if _v is not None:
                    data[_k] = _v
            if active is not None:
                data["active"] = bool(active)
            try:
                _atomic_write_json(self.project_path, data)
                log.debug(f"project.json saved (step {data.get('step')}).")
            except Exception as e:  # noqa: BLE001
                log.error(f"Failed to save project.json: {e}")

    def update_project(self, title: Optional[str] = None, step: Optional[int] = None,
                       log_entry: Optional[str] = None) -> None:
        """Compatibility shim: append a single log entry without rewriting history wholesale."""
        with self._lock:
            data = self.load_project()
            if title:
                data["title"] = title
            if step is not None:
                data["step"] = step
            if log_entry:
                data.setdefault("history", []).append(log_entry)
            _atomic_write_json(self.project_path, data)
