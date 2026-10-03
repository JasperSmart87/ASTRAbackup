"""
named_groups.py — Permanent registry of graduated frontier groups.

When a frontier sub-group matures and gets named, it is written here and
becomes a first-class influence group, indistinguishable from the original
five (warmth / rigor / creativity / assertiveness / loyalty).

TraitInfluence reads this registry to include graduated group scalars in
its output and to update _all_known_lower() so those traits are excluded
from the frontier going forward.

File format (named_groups.json):
[
  {
    "name": "Contemplative Inquiry",
    "traits": ["Wondering", "Philosophical", "Contemplative"],
    "polarity": "positive",
    "source": "frontier",
    "born_at": 1234567890.0
  },
  {
    "name": "Gritty Persistence",
    "traits": ["Stubbornness", "Frustration-Tolerance"],
    "polarity": "negative",
    "source": "frontier",
    "born_at": 1234567891.0
  }
]

Negative-polarity groups are valid and influence behaviour — they are NOT
suppressed. They contribute their own scalar that can nudge things like
persistence under pressure or structural rigidity when things go wrong.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

try:
    from log import get_logger          # type: ignore
    log = get_logger("NGROUPS")
except Exception:
    import logging
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("NGROUPS")
    if not hasattr(log, "warn"):
        log.warn = log.warning          # type: ignore[attr-defined]


def _atomic_write(path: str, data: Any) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        _durable_replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise


class NamedGroupRegistry:
    """
    Persistent registry of graduated influence groups.
    Thread-safe, atomic writes.
    """

    def __init__(self, path: Optional[str] = None):
        self.path  = path or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "named_groups.json"
        )
        self._lock = threading.RLock()
        self._groups: List[Dict[str, Any]] = self._load()

    def _load(self) -> List[Dict[str, Any]]:
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    return data
            except Exception as e:
                log.warn(f"[NGROUPS] Could not load: {e}")
        return []

    def _persist(self) -> None:
        try:
            _atomic_write(self.path, self._groups)
        except Exception as e:
            log.warn(f"[NGROUPS] Could not persist: {e}")

    def register(self, name: str, traits: List[str],
                 polarity: str = "positive",
                 source: str = "frontier") -> Dict[str, Any]:
        """
        Add a new named group. If a group with the same name already exists,
        update its trait list. Returns the group record.
        """
        with self._lock:
            for g in self._groups:
                if g["name"].lower() == name.lower():
                    g["traits"] = list(set(g["traits"]) | set(traits))
                    self._persist()
                    log.info(f"[NGROUPS] Updated '{name}' ({len(g['traits'])} traits)")
                    return g
            entry = {
                "name":     name,
                "traits":   traits,
                "polarity": polarity,
                "source":   source,
                "born_at":  time.time(),
            }
            self._groups.append(entry)
            self._persist()
            log.info(f"[NGROUPS] Registered '{name}' ({polarity}, {len(traits)} traits)")
            return entry

    def all(self) -> List[Dict[str, Any]]:
        """Return all graduated groups (alias for all_groups)."""
        return self.all_groups()

    def rename(self, old_name: str, new_name: str) -> None:
        """Rename a graduated group in-place."""
        with self._lock:
            for g in self._groups:
                if g["name"].lower() == old_name.lower():
                    g["name"] = new_name
                    self._persist()
                    log.info(f"[NGROUPS] Renamed '{old_name}' -> '{new_name}'")
                    return
        raise KeyError(f"Group '{old_name}' not found in named groups.")

    def all_groups(self) -> List[Dict[str, Any]]:
        """Return all graduated groups."""
        with self._lock:
            return list(self._groups)

    def all_known_lower(self) -> set:
        """Set of all trait names (lowercase) belonging to any graduated group."""
        with self._lock:
            result = set()
            for g in self._groups:
                for t in g.get("traits", []):
                    result.add(t.lower())
            return result

    def scalar_for(self, group: Dict[str, Any],
                   all_traits: Dict[str, Any]) -> float:
        """
        Compute the mean normalised score [0,1] of this group's traits
        from the live trait matrix. 0.5 if none of the traits are present.
        """
        lower_traits = {k.lower(): v for k, v in all_traits.items()}
        scores = []
        for trait_name in group.get("traits", []):
            entry = lower_traits.get(trait_name.lower())
            if entry is not None:
                try:
                    scores.append(float(entry.get("score", 0.0)) / 100.0)
                except (TypeError, ValueError):
                    pass
        return round(sum(scores) / len(scores), 4) if scores else 0.5

    def snapshot(self) -> List[Dict[str, Any]]:
        """Dashboard-friendly view of all named groups."""
        with self._lock:
            return [
                {
                    "name":     g["name"],
                    "traits":   g["traits"],
                    "polarity": g.get("polarity", "positive"),
                    "born_at":  g.get("born_at"),
                }
                for g in self._groups
            ]


__all__ = ["NamedGroupRegistry"]
