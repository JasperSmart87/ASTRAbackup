"""Explicit flag overrides for leaves that read ``os.environ``.

The authoritative parsers (thought_frame, command_model, forge_facts,
her_way, choice_runs, experiment_receipts) read process environment at call
time, and ``command_model.KNOWN_VERBS`` is fixed when that module is first
imported. A flags dict that the leaves cannot see would silently disagree
with them. ``flag_scope`` applies overrides for the duration of a call and
always restores the previous environment, including keys that were absent.

Keys not listed in the mapping are left alone. Replay clears the known
call-time keys first so an unrecorded flag means the code default, not
whatever the evaluation machine happens to have set.
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager

_MISSING = object()

# Read while a command is recovered. Changing these does not require a reimport.
CALL_TIME_FLAGS = (
    "ASTRA_EMPTY_MONOLOGUE_HONEST",
    "ASTRA_JSON_CMD_SHAPES",
    "ASTRA_EXP_NAME_ONLY_OWN_CODE",
    "ASTRA_EXP_NAME_ONLY_FACT",
    "ASTRA_EXP_PATH_NOT_CODE",
    "ASTRA_EXP_HELP_RELEVANT",
    "ASTRA_FRAME_MD_HEADINGS",
    "ASTRA_CMD_PIPED_BODY",
    "ASTRA_LIFT_SKIP_HEADINGS",
    "ASTRA_JSON_CMD_LENIENT",
    "ASTRA_JSON_COMMAND",
    "ASTRA_FINAL_COMMAND_RUNS",
    "ASTRA_EXP_TRUE_FACTS",
    "ASTRA_ACTOR_COUPLING",
    "ASTRA_ACTOR_EXPERIMENT_FEASIBLE",
    "ASTRA_SELF_EDIT_OPEN",
    "ASTRA_RECORD_PARSE_SOFT",
    "ASTRA_TEMPLATE_FIELD_GUARD",
    "ASTRA_NO_PREFLIGHT_REPEAT_WARN",
    "ASTRA_GATES_LET_RUN",
    "ASTRA_PATCH_WHOLEFILE",
    "ASTRA_ROOT_PATCH_TRUE",
    "ASTRA_HER_COMMAND_LANDS",
    "ASTRA_RECORD_BINDS_RUN",
    "ASTRA_RECORD_FINDS_RUN_BY_NAME",
    "ASTRA_LABELLED_MEASUREMENTS",
    "ASTRA_TOOL_VERB_ALIASES",
    "ASTRA_SI_SNAPSHOT_ROOT",
    "ASTRA_SI_QUEUE_CLAIMS_FREE_TIME",
    "ASTRA_SI_ABANDON_COOLDOWN_SEC",
)

# Read once, when command_model is imported. A later flag_scope does not
# change KNOWN_VERBS. Replay applies these before it imports the vendored module.
IMPORT_TIME_FLAGS = (
    "ASTRA_TIMELINE_NOTEBOOK",
    "ASTRA_TIMELINE_ASK",
    "ASTRA_OPEN_TOOLS",
    "ASTRA_SELF_JUDGMENT",
    "ASTRA_SELF_MODEL",
)


@contextmanager
def flag_scope(flags: Mapping[str, str] | None) -> Iterator[None]:
    """Apply string overrides, then restore every touched key."""
    if not flags:
        yield
        return
    saved: dict[str, object] = {}
    try:
        for key, value in flags.items():
            if not isinstance(key, str) or not key:
                raise ValueError("flag names must be non-empty strings")
            if not isinstance(value, str):
                raise ValueError(f"flag {key} must be a string, got {type(value).__name__}")
            saved[key] = os.environ[key] if key in os.environ else _MISSING
            os.environ[key] = value
        yield
    finally:
        for key, old in saved.items():
            if old is _MISSING:
                os.environ.pop(key, None)
            else:
                os.environ[key] = str(old)


def clear_call_time_flags() -> dict[str, str | None]:
    """Pop known call-time flags. Returns the previous values for restoration."""
    saved: dict[str, str | None] = {}
    for key in CALL_TIME_FLAGS:
        saved[key] = os.environ.pop(key, None)
    return saved


def restore_flags(saved: Mapping[str, str | None]) -> None:
    for key, old in saved.items():
        if old is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = old
