"""Load the authoritative uploaded modules without importing the live tree.

``load_exact`` reads ``vendor/exact_src`` by file path and registers those
modules under their real import names so the original ``import`` statements
inside dream's recovery lines bind to them. It blocks imports of ``log``,
``dream_exec``, ``continuity`` (the full module), and the other live-tree
modules that open files or pull a stale checkout.

Do not call this inside the Astra process. The live patch imports the
modules already loaded with Dream.
"""

from __future__ import annotations

import ast
import importlib.abc
import importlib.machinery
import importlib.util
import os
import random
import re
import sys
import types
from pathlib import Path
from typing import Any

from astra_recovery.flags import IMPORT_TIME_FLAGS

_ROOT = Path(__file__).resolve().parents[1]
VENDOR = _ROOT / "vendor" / "exact_src"

# Importing these from the checkout (or from log.py) is not the authoritative
# recovery path. A missing module raises ImportError, which is what dream's
# own try/except already does when an optional import fails.
_BLOCKED = frozenset({
    "log",
    "log_bridge",
    "dream",
    "dream_exec",
    "dream_prompts",
    "dream_roadmap",
    "dream_loop_fixes",
    "novelty_reward",
    "config",
    "silent_log",
    "outcome",
    "state",
    "cut_both",
    "brain",
    "app",
    "utils",
    "goal_stack",
    "exp_habits",
    "continuity",  # replaced by an extracted slice before actor selection runs
})

_LOADED: dict[str, Any] | None = None
_FINDER: "_Blocker | None" = None


class _Blocker(importlib.abc.MetaPathFinder):
    def find_spec(
        self,
        fullname: str,
        path: Any,
        target: Any = None,
    ) -> importlib.machinery.ModuleSpec | None:
        root = fullname.split(".", 1)[0]
        if root in _BLOCKED and root not in sys.modules:
            raise ImportError(f"blocked import of {fullname}; exact loader does not use the live tree")
        return None


def _install_blocker() -> None:
    global _FINDER
    if _FINDER is not None:
        return
    _FINDER = _Blocker()
    sys.meta_path.insert(0, _FINDER)


def _load_file(name: str, filename: str) -> types.ModuleType:
    path = VENDOR / filename
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _extract_functions(filename: str, names: set[str], extra_ns: dict[str, Any]) -> dict[str, Any]:
    path = VENDOR / filename
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    lines = text.splitlines()
    chunks = ["from __future__ import annotations", "import json, os, re"]
    found = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            start, end = node.lineno - 1, node.end_lineno
            chunks.append("\n".join(lines[start:end]))
            found.add(node.name)
    missing = names - found
    if missing:
        raise RuntimeError(f"{filename} is missing {sorted(missing)}")
    ns = dict(extra_ns)
    exec(compile("\n\n".join(chunks) + "\n", str(path), "exec"), ns)
    return ns


def _dedent_block(lines: list[str], width: int, label: str) -> str:
    out = []
    prefix = " " * width
    for line in lines:
        if line.startswith(prefix):
            out.append(line[width:])
        elif line.strip() == "":
            out.append("")
        else:
            raise RuntimeError(f"{label} line is not indented {width} spaces: {line!r}")
    return "\n".join(out) + "\n"


def _indent(src: str, spaces: int) -> str:
    pad = " " * spaces
    return "".join((pad + line if line else line) + "\n" for line in src.splitlines())


def dream_lines() -> list[str]:
    data = (VENDOR / "dream.py").read_bytes()
    if data.startswith(b"\xef\xbb\xbf") or b"\r\n" in data:
        raise RuntimeError("dream.py encoding or newlines differ from the authoritative capture")
    return data.decode("utf-8").splitlines()


def recovery_blocks() -> tuple[str, str]:
    """Verbatim dream.py recovery blocks, dedented from method indent."""
    lines = dream_lines()
    anchors = {
        10198: "thought_frame = parse_thought_frame(raw_response)",
        10333: 'return f"Architect: {thought}{_after_thought(thought)} Action: {action_log}"',
        10622: 'if os.environ.get("ASTRA_EXP_NAME_ONLY_OWN_CODE") == "1":',
        10649: 'log.warn("PREFLIGHT WARNING: " + " | ".join(preflight.warnings))',
    }
    for number, expect in anchors.items():
        if lines[number - 1] != "        " + expect and not lines[number - 1].endswith(expect):
            # The return and the warn lines are indented further than 8.
            if expect not in lines[number - 1]:
                raise RuntimeError(f"dream.py line {number} is not the expected anchor: {lines[number - 1]!r}")
    block1 = _dedent_block(lines[10197:10333], 8, "recovery")
    block2 = _dedent_block(lines[10621:10649], 8, "preflight")
    return block1, block2


def actor_source() -> str:
    lines = dream_lines()
    if "def _actor_select_command" not in lines[2613]:
        raise RuntimeError("actor method is not at dream.py:2614")
    if "return command" not in lines[2949]:
        raise RuntimeError("actor method does not end at dream.py:2950")
    return _dedent_block(lines[2613:2950], 4, "actor")


def load_exact() -> dict[str, Any]:
    """Import vendored modules once. Reads files. Does not write."""
    global _LOADED
    if _LOADED is not None:
        return _LOADED
    sys.dont_write_bytecode = True
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    import_time_flags = {key: os.environ.get(key) for key in IMPORT_TIME_FLAGS}
    _install_blocker()

    receipts = _load_file("experiment_receipts", "experiment_receipts.py")
    command_model = _load_file("command_model", "command_model.py")
    command_tools = _load_file("command_tools", "command_tools.py")
    thought_frame = _load_file("thought_frame", "thought_frame.py")
    forge_facts = _load_file("forge_facts", "forge_facts.py")
    exp_name_only = _load_file("exp_name_only", "exp_name_only.py")
    her_way = _load_file("her_way", "her_way.py")
    choice_runs = _load_file("choice_runs", "choice_runs.py")
    exp_true_facts = _load_file("exp_true_facts", "exp_true_facts.py")

    notes: list[tuple[str, Any]] = []

    def silent_note(*args: Any, **kwargs: Any) -> None:
        notes.append((args, kwargs))

    continuity_ns = _extract_functions(
        "continuity.py",
        {
            "_project_root",
            "_si_queue_yields_to_her_time",
            "_si_from_queue",
            "_si_desc_is_vague",
            "si_obligation_is_grounded",
        },
        {"_astra_silent_note": silent_note},
    )
    continuity = types.ModuleType("continuity")
    for name in (
        "_project_root",
        "_si_queue_yields_to_her_time",
        "_si_from_queue",
        "_si_desc_is_vague",
        "si_obligation_is_grounded",
    ):
        setattr(continuity, name, continuity_ns[name])
    sys.modules["continuity"] = continuity

    cut_note = types.ModuleType("cut_note")
    cut_note.on = lambda: False  # type: ignore[attr-defined]
    sys.modules["cut_note"] = cut_note

    actor_ns: dict[str, Any] = {
        "__name__": "dream_actor_exact",
        "os": os,
        "re": re,
        "random": random,
        "log": None,
        "preflight_command": command_model.preflight_command,
        "lift_bare_verb_command": command_model.lift_bare_verb_command,
        "_astra_silent_note": silent_note,
    }
    exec(compile(actor_source(), "dream.py:_actor_select_command", "exec"), actor_ns)

    runner_ns: dict[str, Any] = {
        "__name__": "dream_recover_exact",
        "os": os,
        "re": re,
        "parse_thought_frame": thought_frame.parse_thought_frame,
        "lift_bare_verb_command": command_model.lift_bare_verb_command,
        "preflight_command": command_model.preflight_command,
    }
    block1, block2 = recovery_blocks()
    runner_src = (
        "def run_original(raw_response, _native_calls, self, project, history, "
        "workspace_path, log, _after_thought):\n"
        + _indent(block1, 4)
        + _indent(block2, 4)
        + "    return ('ok', command, thought, preflight)\n"
    )
    exec(compile(runner_src, "dream.py:recover_slice", "exec"), runner_ns)

    _LOADED = {
        "experiment_receipts": receipts,
        "command_model": command_model,
        "command_tools": command_tools,
        "thought_frame": thought_frame,
        "forge_facts": forge_facts,
        "exp_name_only": exp_name_only,
        "her_way": her_way,
        "choice_runs": choice_runs,
        "exp_true_facts": exp_true_facts,
        "continuity": continuity,
        "actor_ns": actor_ns,
        "runner_ns": runner_ns,
        "run_original": runner_ns["run_original"],
        "silent_notes": notes,
        "block1": block1,
        "block2": block2,
        "import_time_flags": import_time_flags,
    }
    return _LOADED


def loaded_import_flags() -> dict[str, str | None] | None:
    """Flags visible when command_model was imported, or None if it has not been."""
    if _LOADED is None:
        return None
    flags = _LOADED.get("import_time_flags")
    return dict(flags) if isinstance(flags, dict) else None
