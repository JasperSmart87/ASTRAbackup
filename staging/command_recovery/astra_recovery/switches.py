"""Versioned recovery-switch snapshots.

A snapshot lists every recovery-relevant switch. ``null`` means the variable
is unset. A string is an explicit value. Unset is not the same thing as the
code default: ``her_way.on`` and ``choice_runs.on`` treat an unset name as on,
while ``ASTRA_RECORD_PARSE_SOFT`` and ``ASTRA_SELF_MODEL`` stay off until the
value is exactly ``"1"``.

The shell is not a historical record. Replay compares the process values of
this allowlist with the snapshot and refuses a mismatch. Keys outside the
allowlist are not read, copied, or hashed.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from astra_recovery.flags import IMPORT_TIME_FLAGS

SNAPSHOT_VERSION = 1
_MISSING = object()
KEEP_FOR_TESTS = frozenset({"ASTRA_RECOVERY_SCRATCH", "ASTRA_RECOVERY_KEEP_SWITCHES"})
_INSTALLED = False

# predicate, default used when the variable is unset, when the switch is read.
# Predicates match the readers in the uploaded modules. They are not a second policy.
_SPECS: dict[str, tuple[str, str, str]] = {
    # import-time: command_model.KNOWN_VERBS
    "ASTRA_TIMELINE_NOTEBOOK": ("not_zero", "1", "import"),
    "ASTRA_TIMELINE_ASK": ("not_zero", "1", "import"),
    "ASTRA_OPEN_TOOLS": ("not_zero", "1", "import"),
    "ASTRA_SELF_JUDGMENT": ("not_zero", "1", "import"),
    "ASTRA_SELF_MODEL": ("exact_one", "0", "import"),
    # dream recovery and the actor
    "ASTRA_EMPTY_MONOLOGUE_HONEST": ("exact_one", "1", "call"),
    "ASTRA_JSON_CMD_SHAPES": ("exact_one", "1", "call"),
    "ASTRA_EXP_NAME_ONLY_OWN_CODE": ("exact_one", "", "call"),
    "ASTRA_EXP_TRUE_FACTS": ("exact_one", "", "call"),
    "ASTRA_ACTOR_COUPLING": ("exact_one", "1", "call"),
    "ASTRA_ACTOR_EXPERIMENT_FEASIBLE": ("not_zero", "1", "call"),
    "ASTRA_FINAL_COMMAND_RUNS": ("choice_runs", "1", "call"),
    "ASTRA_SELF_EDIT_OPEN": ("her_way", "1", "call"),
    "ASTRA_ARCH_PROSE_FIRST": ("her_way", "1", "call"),
    "ASTRA_DREAM_NATIVE_TOOLS": ("exact_one", "1", "call"),
    "ASTRA_RESOLVE_FINAL_COMMAND": ("exact_one_strip", "0", "call"),
    "ASTRA_CAPTURE_RAW_ANSWERS": ("exact_one_strip", "", "call"),
    # thought frame, lift, preflight, receipts, tool reconstruction
    "ASTRA_FRAME_MD_HEADINGS": ("not_zero", "1", "call"),
    "ASTRA_CMD_PIPED_BODY": ("exact_one_strip", "0", "call"),
    "ASTRA_LIFT_SKIP_HEADINGS": ("not_zero", "1", "call"),
    "ASTRA_JSON_CMD_LENIENT": ("not_zero", "1", "call"),
    "ASTRA_JSON_COMMAND": ("forge_on", "1", "call"),
    "ASTRA_EXP_NAME_ONLY_FACT": ("exact_one", "", "call"),
    "ASTRA_EXP_PATH_NOT_CODE": ("exact_one", "", "call"),
    "ASTRA_EXP_HELP_RELEVANT": ("exact_one", "", "call"),
    "ASTRA_RECORD_PARSE_SOFT": ("exact_one", "0", "call"),
    "ASTRA_TEMPLATE_FIELD_GUARD": ("not_exact_zero", "1", "call"),
    "ASTRA_NO_PREFLIGHT_REPEAT_WARN": ("her_way", "1", "call"),
    "ASTRA_GATES_LET_RUN": ("choice_runs", "1", "call"),
    "ASTRA_PATCH_WHOLEFILE": ("not_zero", "1", "call"),
    "ASTRA_ROOT_PATCH_TRUE": ("exact_one", "0", "call"),
    "ASTRA_HER_COMMAND_LANDS": ("her_way", "1", "call"),
    "ASTRA_RECORD_BINDS_RUN": ("her_way", "1", "call"),
    "ASTRA_RECORD_FINDS_RUN_BY_NAME": ("her_way", "1", "call"),
    "ASTRA_LABELLED_MEASUREMENTS": ("not_zero", "1", "call"),
    "ASTRA_TOOL_VERB_ALIASES": ("not_zero", "1", "call"),
    "ASTRA_SI_SNAPSHOT_ROOT": ("raw", "", "call"),
    "ASTRA_SI_QUEUE_CLAIMS_FREE_TIME": ("exact_one", "0", "call"),
    "ASTRA_LIFECYCLE_PROTECT_BOOT": ("exact_one", "0", "call"),
    "ASTRA_LIFECYCLE_CHECKED_BOOT": ("exact_one", "0", "call"),
    "ASTRA_SELF_EDIT_LIFECYCLE": ("exact_one", "0", "call"),
}

ALLOWLIST = tuple(sorted(_SPECS))
CALL_TIME_NAMES = tuple(name for name, spec in _SPECS.items() if spec[2] == "call")
IMPORT_TIME_NAMES = tuple(name for name, spec in _SPECS.items() if spec[2] == "import")


def _enabled(predicate: str, raw: str | None, default: str) -> bool | None:
    if predicate == "raw":
        return None
    value = default if raw is None else raw
    if predicate == "exact_one":
        return value == "1"
    if predicate == "exact_one_strip":
        return value.strip() == "1"
    if predicate == "not_zero":
        return value != "0"
    if predicate == "not_exact_zero":
        return value != "0"
    if predicate == "her_way":
        return value.strip().lower() not in ("0", "off", "false", "no")
    if predicate == "choice_runs":
        return value.strip() != "0"
    if predicate == "forge_on":
        return value != "0"
    raise ValueError(f"unknown switch predicate {predicate}")


@dataclass(frozen=True)
class SwitchSnapshot:
    version: int
    name: str
    switches: dict[str, str | None]
    note: str = ""

    def canonical(self) -> bytes:
        payload = {
            "version": self.version,
            "name": self.name,
            "switches": {key: self.switches[key] for key in ALLOWLIST},
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")

    def sha256(self) -> str:
        return hashlib.sha256(self.canonical()).hexdigest()

    def effective(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for name in ALLOWLIST:
            predicate, default, when = _SPECS[name]
            raw = self.switches[name]
            out[name] = {
                "raw": raw,
                "unset": raw is None,
                "reader": predicate,
                "when": when,
                "enabled": _enabled(predicate, raw, default),
            }
        return out

    def explicit_strings(self) -> dict[str, str]:
        return {key: value for key, value in self.switches.items() if value is not None}

    def import_time(self) -> dict[str, str | None]:
        return {name: self.switches[name] for name in IMPORT_TIME_FLAGS}


def _validate(switches: Mapping[str, Any]) -> dict[str, str | None]:
    unknown = sorted(set(switches) - set(ALLOWLIST))
    missing = sorted(set(ALLOWLIST) - set(switches))
    if unknown or missing:
        raise ValueError(
            "switch snapshot must name exactly the recovery allowlist; "
            f"unknown={unknown} missing={missing}"
        )
    cleaned: dict[str, str | None] = {}
    for name in ALLOWLIST:
        value = switches[name]
        if value is None:
            cleaned[name] = None
        elif isinstance(value, str):
            cleaned[name] = value
        else:
            raise ValueError(f"{name} must be a string or null, got {type(value).__name__}")
    return cleaned


def snapshot_from_mapping(
    switches: Mapping[str, Any],
    *,
    name: str,
    note: str = "",
    version: int = SNAPSHOT_VERSION,
) -> SwitchSnapshot:
    if version != SNAPSHOT_VERSION:
        raise ValueError(f"unsupported switch snapshot version {version}")
    return SwitchSnapshot(version=version, name=name, switches=_validate(switches), note=note)


def load_snapshot(path: str | os.PathLike[str]) -> SwitchSnapshot:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("switch snapshot must be a JSON object")
    switches = data.get("switches")
    if not isinstance(switches, dict):
        raise ValueError("switch snapshot needs a switches object")
    return snapshot_from_mapping(
        switches,
        name=str(data.get("name") or ""),
        note=str(data.get("note") or ""),
        version=int(data.get("version") or 0),
    )


def dump_snapshot(snapshot: SwitchSnapshot) -> str:
    payload = {
        "version": snapshot.version,
        "name": snapshot.name,
        "note": snapshot.note,
        "sha256": snapshot.sha256(),
        "switches": {key: snapshot.switches[key] for key in ALLOWLIST},
    }
    return json.dumps(payload, indent=2, ensure_ascii=True) + "\n"


def code_defaults() -> SwitchSnapshot:
    return snapshot_from_mapping(
        {name: None for name in ALLOWLIST},
        name="code-defaults",
        note=(
            "Every recovery switch unset. Code defaults apply: her_way and "
            "choice_runs read unset as on; exact-1 switches such as "
            "ASTRA_SELF_MODEL and ASTRA_RECORD_PARSE_SOFT stay off. This is "
            "not a copy of a live process."
        ),
    )


def jaspie_observed() -> SwitchSnapshot:
    switches: dict[str, str | None] = {name: None for name in ALLOWLIST}
    switches["ASTRA_SELF_MODEL"] = "1"
    switches["ASTRA_EXP_NAME_ONLY_OWN_CODE"] = "1"
    switches["ASTRA_EXP_TRUE_FACTS"] = "1"
    return snapshot_from_mapping(
        switches,
        name="jaspie-observed-2026-11-08",
        note=(
            "Explicit values reported for the live recovery flags. "
            "ASTRA_RESOLVE_FINAL_COMMAND, ASTRA_CAPTURE_RAW_ANSWERS, "
            "ASTRA_JSON_CMD_SHAPES, and ASTRA_ARCH_PROSE_FIRST were unset. "
            "Unset her_way switches stay at their default, so prose-first is on. "
            "Unset ASTRA_JSON_CMD_SHAPES uses dream's default of 1. "
            "Other allowlisted switches were not reported as explicit and are null. "
            "Null is unset, not a guessed historical value."
        ),
    )


def inherited_allowlist() -> dict[str, str | None]:
    """Current process values for the allowlist only."""
    return {name: os.environ.get(name) for name in ALLOWLIST}


def mismatches(snapshot: SwitchSnapshot, inherited: Mapping[str, str | None] | None = None) -> list[str]:
    current = inherited_allowlist() if inherited is None else inherited
    found = []
    for name in ALLOWLIST:
        if current.get(name) != snapshot.switches[name]:
            found.append(
                f"{name}: process={current.get(name)!r} snapshot={snapshot.switches[name]!r}"
            )
    return found


def overlay(snapshot: SwitchSnapshot, flags: Mapping[str, str] | None) -> SwitchSnapshot:
    if not flags:
        return snapshot
    import_keys = set(IMPORT_TIME_FLAGS)
    illegal = sorted(set(flags) & import_keys)
    if illegal:
        raise ValueError(
            "import-time switches belong in the snapshot, not a per-call overlay: "
            + ", ".join(illegal)
        )
    unknown = sorted(set(flags) - set(ALLOWLIST))
    if unknown:
        raise ValueError("overlay keys are outside the recovery allowlist: " + ", ".join(unknown))
    merged = dict(snapshot.switches)
    for key, value in flags.items():
        if not isinstance(value, str):
            raise ValueError(f"{key} overlay must be a string")
        merged[key] = value
    return snapshot_from_mapping(
        merged,
        name=snapshot.name + "+overlay",
        note=snapshot.note,
        version=snapshot.version,
    )


@contextmanager
def applied_names(values: Mapping[str, str | None]) -> Iterator[None]:
    """Set exactly these names. None removes the name. Restore afterwards."""
    saved: dict[str, object] = {}
    try:
        for name, raw in values.items():
            if not isinstance(name, str) or not name:
                raise ValueError("switch names must be non-empty strings")
            if raw is not None and not isinstance(raw, str):
                raise ValueError(f"{name} must be a string or null")
            saved[name] = os.environ[name] if name in os.environ else _MISSING
            if raw is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = raw
        yield
    finally:
        for name, old in saved.items():
            if old is _MISSING:
                os.environ.pop(name, None)
            else:
                os.environ[name] = str(old)


@contextmanager
def applied(snapshot: SwitchSnapshot) -> Iterator[None]:
    """Set the allowlist to the snapshot. Restore every previous value."""
    saved: dict[str, object] = {}
    try:
        for name in ALLOWLIST:
            saved[name] = os.environ[name] if name in os.environ else _MISSING
            raw = snapshot.switches[name]
            if raw is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = raw
        yield
    finally:
        for name, old in saved.items():
            if old is _MISSING:
                os.environ.pop(name, None)
            else:
                os.environ[name] = str(old)


def install_test_isolation() -> dict[str, str]:
    """Drop inherited ASTRA_* names so the suite does not read the shell.

    ``ASTRA_RECOVERY_KEEP_SWITCHES=1`` skips this. The snapshot driver sets
    that in a fresh interpreter whose environment was built from a snapshot.
    Idempotent. Keys outside ``ASTRA_`` are left alone.
    """
    global _INSTALLED
    if os.environ.get("ASTRA_RECOVERY_KEEP_SWITCHES") == "1":
        return {}
    if _INSTALLED:
        return {}
    saved: dict[str, str] = {}
    for key in list(os.environ):
        if key.startswith("ASTRA_") and key not in KEEP_FOR_TESTS:
            saved[key] = os.environ.pop(key)
    _INSTALLED = True
    return saved
