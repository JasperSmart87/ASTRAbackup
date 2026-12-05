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
import math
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


class StateStoreUnavailable(ValueError):
    """An existing state book cannot safely participate in an update."""


def _reject_constant(value):
    raise ValueError("nonfinite JSON constant")


def _validate_state_book(data, kind):
    if not isinstance(data, dict):
        raise StateStoreUnavailable("state book must be an object")
    if kind == "traits":
        for name, row in data.items():
            if (not isinstance(name, str) or not isinstance(row, dict)
                    or row.get("type") not in ("core", "transient")
                    or isinstance(row.get("score"), bool)
                    or not isinstance(row.get("score"), (int, float))
                    or not math.isfinite(row["score"])):
                raise StateStoreUnavailable("trait matrix is invalid")
    else:
        if "history" in data and not isinstance(data["history"], list):
            raise StateStoreUnavailable("project history is invalid")
        if "title" in data and not isinstance(data["title"], str):
            raise StateStoreUnavailable("project title is invalid")
        if "step" in data and (isinstance(data["step"], bool)
                or not isinstance(data["step"], (int, float)) or not math.isfinite(data["step"])):
            raise StateStoreUnavailable("project step is invalid")
        if "active" in data and not isinstance(data["active"], bool):
            raise StateStoreUnavailable("project active flag is invalid")
    try:
        json.dumps(data, allow_nan=False)
    except (TypeError, ValueError, OverflowError) as error:
        raise StateStoreUnavailable("state book is not finite JSON") from error
    return data


def _read_state_book(path, kind, *, for_update=False):
    """Missing is new; unreadable is unavailable. Never repairs a file in place."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = handle.read()
    except FileNotFoundError as error:
        if os.path.lexists(path):
            raise StateStoreUnavailable("existing state book unavailable; original retained") from error
        return None, False
    except (OSError, UnicodeError) as error:
        raise StateStoreUnavailable("existing state book unavailable; original retained") from error
    try:
        return _validate_state_book(json.loads(raw, parse_constant=_reject_constant), kind), False
    except (ValueError, TypeError) as error:
        # A usable valid JSON prefix is a read-only recovery observation. Its
        # damaged suffix remains on disk and cannot be replaced by merge-save.
        if kind == "project":
            try:
                obj, end = json.JSONDecoder(parse_constant=_reject_constant).raw_decode(raw.lstrip())
                if isinstance(obj, dict) and "history" in obj:
                    _validate_state_book(obj, kind)
                    if not for_update:
                        return obj, True
            except (ValueError, TypeError):
                pass
        raise StateStoreUnavailable("existing state book invalid; original retained and writes refused") from error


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
            data, _ = _read_state_book(self.traits_path, "traits")
            if data is None:
                _atomic_write_json(self.traits_path, _seed_traits())
                log.info("Seeded fresh personality matrix.")

    def load_traits(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            data, _ = _read_state_book(self.traits_path, "traits")
            if data is None:
                data = _seed_traits()
                _atomic_write_json(self.traits_path, data)
            return data

    def save_traits(self, traits_dict: Dict[str, Dict[str, Any]]) -> None:
        with self._lock:
            _read_state_book(self.traits_path, "traits", for_update=True)
            _validate_state_book(traits_dict, "traits")
            _atomic_write_json(self.traits_path, traits_dict)

    def update_traits(self, mutator) -> Dict[str, Dict[str, Any]]:
        """Read, validate, mutate and save under the native instance lock."""
        with self._lock:
            traits, _ = _read_state_book(self.traits_path, "traits", for_update=True)
            if traits is None:
                traits = _seed_traits()
            result = mutator(traits)
            if isinstance(result, dict):
                traits = result
            _validate_state_book(traits, "traits")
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
        # sustained drift between my recent self and my settled baseline, name it
        # in the ego header so I can notice it — a guard against being slowly
        # argued/looped out of who I am over a long session. Read-only + best-effort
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
        one-line drift warning if I am currently drifting, else None. Decoupled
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
            data, salvaged = _read_state_book(self.project_path, "project")
            if data is None:
                return {"title": "None", "step": 0, "history": [], "active": False}
            if salvaged and not getattr(self, "_warned_project_salvage", False):
                log.warn("project.json usable prefix read; original bytes retained, updates refused until explicit recovery.")
                self._warned_project_salvage = True
            return data

    def save_project(self, title: Optional[str] = None, step: Optional[int] = None,
                     history: Optional[List[Any]] = None, active: Optional[bool] = None,
                     **extra: Any) -> None:
        """
        Merge-save: only the fields explicitly provided are updated, so a partial save can
        never blank out the others. The whole read-modify-write happens under the lock,
        which is what makes it safe against the concurrent writers the original lacked.
        """
        with self._lock:
            data, _ = _read_state_book(self.project_path, "project", for_update=True)
            if data is None:
                data = {"title": "None", "step": 0, "history": [], "active": False}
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
            _validate_state_book(data, "project")
            try:
                _atomic_write_json(self.project_path, data)
                log.debug(f"project.json saved (step {data.get('step')}).")
            except Exception as e:  # noqa: BLE001
                log.error(f"Failed to save project.json: {e}")

    def update_project(self, title: Optional[str] = None, step: Optional[int] = None,
                       log_entry: Optional[str] = None) -> None:
        """Compatibility shim: append a single log entry without rewriting history wholesale."""
        with self._lock:
            data, _ = _read_state_book(self.project_path, "project", for_update=True)
            if data is None:
                data = {"title": "None", "step": 0, "history": [], "active": False}
            if title:
                data["title"] = title
            if step is not None:
                data["step"] = step
            if log_entry:
                data.setdefault("history", []).append(log_entry)
            _validate_state_book(data, "project")
            _atomic_write_json(self.project_path, data)
