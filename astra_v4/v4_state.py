"""
v4_state.py - tiny persistent store for v4's cross-session memory.

Holds what must survive a restart but belongs to the v4 layer, not the paper:
experiment retirement (a Limitation should stay dead after a reboot - the
fourth live run showed instruments resurrecting across rotations, and the
in-memory ledger dies with the process) and the foresight calibration tally
(her forecast hit-rate is meaningless if it resets every session).

Atomic write (tempfile -> fsync -> os.replace), the house style.
"""
from __future__ import annotations

import json
import os
import tempfile

_FILENAME = "v4_state.json"


def _path(workspace: str) -> str:
    return os.path.join(os.path.abspath(workspace), _FILENAME)


def load(core) -> None:
    """Restore retirement + calibration onto the core. Best-effort."""
    try:
        with open(_path(core.workspace), "r", encoding="utf-8") as f:
            data = json.load(f)
        core.downgrade_counts = dict(data.get("downgrade_counts") or {})
        core.retired_experiments = set(data.get("retired_experiments") or [])
        core.forecast_hits = int(data.get("forecast_hits") or 0)
        core.forecast_misses = int(data.get("forecast_misses") or 0)
        core.claim_families = dict(data.get("claim_families") or {})
        core.missing_files = set(data.get("missing_files") or [])
        # Tool facts survive restart + project rotation (behaviour fix #5)
        core.tool_facts = list(data.get("tool_facts") or [])
        # ADVICE_FOR_GROK_RUN20: measured signatures survive restart + rotation
        core.ran_signatures = set(data.get("ran_signatures") or [])
        core.ran_signature_names = dict(data.get("ran_signature_names") or {})
    except FileNotFoundError:
        pass
    except Exception:  # noqa: BLE001
        pass


def save(core) -> None:
    """Persist retirement + calibration. Best-effort, atomic."""
    try:
        path = _path(core.workspace)
        payload = {
            "downgrade_counts": core.downgrade_counts,
            "retired_experiments": sorted(core.retired_experiments),
            "forecast_hits": core.forecast_hits,
            "forecast_misses": core.forecast_misses,
            "claim_families": getattr(core, "claim_families", {}),
            "missing_files": sorted(getattr(core, "missing_files", set())),
            "tool_facts": list(getattr(core, "tool_facts", None) or [])[-24:],
            "ran_signatures": sorted(
                getattr(core, "ran_signatures", None) or []
            )[-200:],
            "ran_signature_names": dict(
                list(
                    (getattr(core, "ran_signature_names", None) or {}).items()
                )[-200:]
            ),
        }
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:  # noqa: BLE001
        pass
