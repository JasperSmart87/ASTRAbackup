"""ASTRA_VOICE_STABLE_PREFIX (Wren for Jasper, 3 Dec 2026; default 1; 0 = every prompt exactly as built).

Her voice-turn system prompts kept the per-turn data (my_records, the voice call lines, the held reply, THE CALL,
the gut readings, the round budget, the reply Evidence) in the middle, so two turns' prompts parted after about
11.6k characters and llama-server's prompt cache could only reuse that much. On a voice turn this moves those
per-turn lines, unchanged and in their own order, to the end of the system prompt: the fixed text comes first and
stays the same from turn to turn, the changing text comes last. No line is added, cut or reworded.
"""
from __future__ import annotations

import os

# Lines that change from one voice turn (or round) to the next. A line is moved whole, with its continuation
# lines (those that start with two spaces, e.g. the "  Gut:" readings under GUT SENSE).
VOLATILE = (
    "my_records (data, not a preamble):",
    "Voice call evidence:",
    "Held from her last reply",
    "THE CALL:",
    "GUT SENSE",
    "[TOOL_BUDGET]",
    "[PENDING_STEPS]",
    "Evidence: ",
    "CHECKED FROM THE CALL RECORD",
    "NAMES: ",
    "ALREADY SAID:",
    "MY RECORDS WITH THEM:",
    "MY OWN MEMORY ALREADY MENTIONS",
    "How you keep people (your records now)",
)


def on() -> bool:
    return os.environ.get("ASTRA_VOICE_STABLE_PREFIX", "1").strip().lower() not in ("0", "off", "no", "false")


def _voice_turn() -> bool:
    try:
        import voice_lean  # noqa: PLC0415
        v = voice_lean.current()
        return bool(v and v.get("lean"))
    except Exception:  # noqa: BLE001
        return False


def reorder(system: str) -> str:
    """The same lines with the volatile ones moved to the end. Pure; '' and non-str come back unchanged."""
    if not isinstance(system, str) or not system:
        return system
    lines = system.split("\n")
    keep, moved = [], []
    carrying = False
    for line in lines:
        if line.startswith(VOLATILE):
            moved.append(line)
            carrying = True
            continue
        if carrying and line.startswith("  ") and line.strip():
            moved.append(line)
            continue
        carrying = False
        keep.append(line)
    if not moved:
        return system
    while keep and keep[-1] == "":
        keep.pop()
    return "\n".join(keep + moved)


def stable(system):
    """reorder() on a voice turn with the switch on; otherwise `system` itself."""
    if not on() or not _voice_turn():
        return system
    return reorder(system)
