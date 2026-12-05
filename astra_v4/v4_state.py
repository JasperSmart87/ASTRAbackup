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
import threading

_FILENAME = "v4_state.json"
_LOCK = threading.RLock()


class V4StateUnavailable(ValueError):
    """An existing v4 book cannot safely be hydrated or replaced."""


def _path(workspace: str) -> str:
    return os.path.join(os.path.abspath(workspace), _FILENAME)


def _counter(value, label: str) -> int:
    # Keep the old forecast-counter compatibility with decimal integer strings.
    if isinstance(value, str):
        try:
            value = int(value)
        except ValueError as exc:
            raise V4StateUnavailable(f"Invalid {label}") from exc
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise V4StateUnavailable(f"Invalid {label}")
    return value


def _hydrate(data: dict) -> dict:
    """Validate all known fields before changing any attribute of the core."""
    if not isinstance(data, dict):
        raise V4StateUnavailable("v4 state must be a JSON object")
    fields = {}
    for name in ("downgrade_counts", "claim_families", "ran_signature_names"):
        value = data.get(name)
        if value is None:
            value = {}
        if not isinstance(value, dict) or any(not isinstance(k, str) for k in value):
            raise V4StateUnavailable(f"Invalid {name}")
        fields[name] = dict(value)
    for key, value in fields["downgrade_counts"].items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise V4StateUnavailable(f"Invalid downgrade count: {key}")
    for family in fields["claim_families"].values():
        if not isinstance(family, dict):
            raise V4StateUnavailable("Invalid claim family")
        if "hyps" in family:
            value = family["hyps"]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise V4StateUnavailable("Invalid claim family count")
        if "exemplar" in family and not isinstance(family["exemplar"], str):
            raise V4StateUnavailable("Invalid claim family exemplar")
        if "drafted" in family and not isinstance(family["drafted"], bool):
            raise V4StateUnavailable("Invalid claim family drafted flag")
    if any(not isinstance(v, str) for v in fields["ran_signature_names"].values()):
        raise V4StateUnavailable("Invalid signature name")
    for name in ("retired_experiments", "missing_files", "tool_facts", "ran_signatures"):
        value = data.get(name)
        if value is None:
            value = []
        if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
            raise V4StateUnavailable(f"Invalid {name}")
        fields[name] = list(value) if name == "tool_facts" else set(value)
    for name in ("forecast_hits", "forecast_misses"):
        value = data.get(name)
        fields[name] = _counter(0 if value is None else value, name)
    return fields


def _read_existing(path: str):
    """None means genuinely absent; unreadable/invalid existing books raise."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            def reject_constant(value):
                raise V4StateUnavailable(f"Nonfinite JSON value: {value}")
            data = json.load(f, parse_constant=reject_constant)
    except FileNotFoundError:
        if not os.path.lexists(path):
            return None
        raise V4StateUnavailable("Existing v4 state is unavailable")
    except (OSError, UnicodeError, ValueError) as exc:
        raise V4StateUnavailable("Existing v4 state is unreadable or invalid") from exc
    _hydrate(data)
    return data


def load(core) -> None:
    """Restore valid state. Failures leave every core attribute unchanged."""
    try:
        with _LOCK:
            data = _read_existing(_path(core.workspace))
            if data is None:
                return
            fields = _hydrate(data)
            for name, value in fields.items():
                setattr(core, name, value)
    except Exception:  # noqa: BLE001
        pass


def save(core) -> None:
    """Persist valid state atomically; preserve any unavailable existing book."""
    tmp = None
    try:
        with _LOCK:
            path = _path(core.workspace)
            existing = _read_existing(path)
            payload = dict(existing or {})  # retain unknown compatible fields
            payload.update({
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
            })
            _hydrate(payload)
            encoded = json.dumps(payload, indent=2, allow_nan=False)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(encoded)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            tmp = None
    except Exception:  # noqa: BLE001
        pass
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass
