"""Shared fixtures for the staged recovery tests.

The original path is the verbatim dream.py slice executed against the
vendored modules. Nothing here imports the checkout's dream.py, log.py,
or dream_exec.py.
"""

from __future__ import annotations

import builtins
import os
import random
import shutil
import socket
import subprocess
import sys
import types
from pathlib import Path
from typing import Any, Callable

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from astra_recovery.exact import load_exact  # noqa: E402
from astra_recovery.resolve import resolve_final_command  # noqa: E402
from astra_recovery.switches import CALL_TIME_NAMES, applied_names, install_test_isolation  # noqa: E402

install_test_isolation()


class MemoryLog:
    def __init__(self) -> None:
        self.records: list[tuple[str, str]] = []

    def info(self, message: Any) -> None:
        self.records.append(("info", str(message)))

    def warning(self, message: Any) -> None:
        self.records.append(("warning", str(message)))

    def warn(self, message: Any) -> None:
        self.records.append(("warn", str(message)))

    def debug(self, message: Any) -> None:
        self.records.append(("debug", str(message)))


class _State:
    def __init__(self, history: list[Any], raises: bool) -> None:
        self._history = history
        self._raises = raises
        self.saved: list[Any] = []

    def load_project(self) -> dict[str, Any]:
        if self._raises:
            raise OSError("project unreadable")
        return {"history": list(self._history)}

    def save_project(self, title: str, step: Any, history: list[Any]) -> None:
        self.saved.append((title, step, history))


class _Artificer:
    def __init__(self, workspace: str) -> None:
        self.workspace = workspace
        self.journal: list[str] = []

    def append_journal(self, text: str) -> None:
        self.journal.append(text)


class HarnessSelf:
    def __init__(
        self,
        *,
        workspace: str,
        project_history: list[Any] | None = None,
        critic: Any = None,
        load_raises: bool = False,
        denied: set[str] | None = None,
        whitelist: list[str] | None = None,
    ) -> None:
        self.brain = types.SimpleNamespace(
            state=_State(list(project_history or []), load_raises),
            artificer=_Artificer(workspace),
            omega=types.SimpleNamespace(critic=critic) if critic is not None else None,
        )
        self._denied = set(denied or ())
        self._whitelist = list(whitelist or [])

    def _si_is_denied(self, target: str) -> bool:
        return target in self._denied

    def _si_effective_whitelist(self) -> list[str]:
        return list(self._whitelist)


class Pred:
    def __init__(self, expected: float, verb: str, confidence: float = 0.99) -> None:
        self.expected = expected
        self.verb = verb
        self.confidence = confidence


class Critic:
    def __init__(self, scores: dict[str, float], context: str = "ctx") -> None:
        self.last_context_key = context
        self.scores = scores
        self.calls: list[tuple[Any, str]] = []

    def predict(self, ctx: Any, verb: str, quiet: bool = True) -> Pred:
        self.calls.append((ctx, verb))
        return Pred(self.scores.get(verb, 0.0), verb, 0.99)


class RaisingCritic(Critic):
    def predict(self, ctx: Any, verb: str, quiet: bool = True) -> Pred:
        raise RuntimeError("critic unavailable")


def _normalize(outcome: Any) -> dict[str, Any]:
    if isinstance(outcome, tuple) and outcome and outcome[0] == "error":
        return {"kind": "error", "error_type": outcome[1], "error": outcome[2]}
    if isinstance(outcome, str):
        return {
            "kind": "early",
            "return_text": outcome,
            "command": None,
            "preflight": None,
        }
    if isinstance(outcome, tuple) and outcome[0] == "ok":
        _tag, command, thought, preflight = outcome
        return {
            "kind": "command",
            "command": command,
            "thought": thought,
            "preflight": _preflight_view(preflight),
            "return_text": None,
        }
    raise AssertionError(f"unrecognized original outcome {outcome!r}")


def _preflight_view(preflight: Any) -> dict[str, Any] | None:
    if preflight is None:
        return None
    return {
        "ok": bool(preflight.ok),
        "reason": preflight.reason,
        "replacement": preflight.replacement,
        "warnings": preflight.warnings,
    }


def _recovery_view(recovery: Any) -> dict[str, Any]:
    if recovery.early is not None:
        return {
            "kind": "early",
            "return_text": recovery.early.return_text,
            "history_entry": recovery.early.history_entry,
            "journal_text": recovery.early.journal_text,
            "early_kind": recovery.early.kind,
            "command": None,
            "preflight": None,
            "thought": recovery.thought,
        }
    return {
        "kind": "command",
        "command": recovery.command,
        "thought": recovery.thought,
        "preflight": _preflight_view(recovery.preflight),
        "return_text": None,
    }


def _case_snapshot(case: dict[str, Any]) -> dict[str, str | None]:
    switches: dict[str, str | None] = {name: None for name in CALL_TIME_NAMES}
    baseline = case.get("baseline") or {}
    for key, value in baseline.items():
        if key in switches:
            switches[key] = value
    for key, value in (case.get("flags") or {}).items():
        if key not in switches:
            raise AssertionError(f"{key} is not a call-time recovery switch")
        switches[key] = value
    # Import-time names are not part of a per-case overlay. Fill them so the
    # snapshot validator accepts the mapping, then the applied() call only
    # needs the call-time keys. Use a partial apply instead of a full snapshot.
    return switches


def run_both(case: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list, list]:
    """Run the verbatim slice and the resolver under an explicit call-time baseline.

    The baseline defaults to every call-time recovery switch unset, then the
    case flags overlay it. Inherited process values for those switches are
    not visible inside the call.
    """
    mods = load_exact()
    workspace = case["workspace"]
    flags = case.get("flags") or {}
    call_switches = _case_snapshot(case)
    seed = case.get("seed", 0)
    project_history = list(case.get("project_history") or [])
    cycle_history = list(case.get("history") or [])
    project = {"step": case.get("step", 4), "title": case.get("title", "lab")}

    def invoke(which: str) -> tuple[Any, list, dict[str, Any]]:
        log = MemoryLog()
        mods["actor_ns"]["log"] = log
        critic = case.get("critic")
        if callable(critic):
            critic = critic()
        self_obj = HarnessSelf(
            workspace=case.get("actor_workspace", workspace),
            project_history=project_history,
            critic=critic,
            load_raises=bool(case.get("load_raises")),
            denied=case.get("denied"),
            whitelist=case.get("whitelist"),
        )
        actor = types.MethodType(mods["actor_ns"]["_actor_select_command"], self_obj)
        self_obj._actor_select_command = actor  # type: ignore[method-assign]
        random.seed(seed)
        with applied_names(call_switches):
            if which == "original":
                try:
                    value = mods["run_original"](
                        case["raw"],
                        case.get("tool_calls"),
                        self_obj,
                        project,
                        cycle_history,
                        workspace,
                        log,
                        lambda _thought: "...",
                    )
                except Exception as exc:  # noqa: BLE001
                    value = ("error", type(exc).__name__, str(exc))
            else:
                try:
                    value = resolve_final_command(
                        case["raw"],
                        workspace=workspace,
                        history=cycle_history,
                        tool_calls=case.get("tool_calls"),
                        flags=flags,
                        log=log,
                        actor_select=actor,
                        project_step=project["step"],
                        project_title=project["title"],
                        after_thought=lambda _thought: "...",
                        parse_thought_frame=mods["thought_frame"].parse_thought_frame,
                        pick_last_legal_command=lambda raw: mods["thought_frame"]._pick_last_legal_command(raw),
                        lift_bare_verb_command=lambda raw: mods["command_model"].lift_bare_verb_command(raw),
                        json_command=lambda command, raw: mods["forge_facts"].json_command(command, raw),
                        json_experiment=lambda text: mods["command_model"].json_experiment(text),
                        reconstruct=lambda calls: mods["command_tools"].reconstruct(calls),
                        refused_tool_history=lambda step, reasons: mods["command_tools"].refused_tool_history(step, reasons),
                        own_code_command=lambda command, raw: mods["exp_name_only"].own_code_command(command, raw),
                        preflight_command=mods["runner_ns"]["preflight_command"],
                    )
                except Exception as exc:  # noqa: BLE001
                    value = ("error", type(exc).__name__, str(exc))
        effects = {
            "saved": list(self_obj.brain.state.saved),
            "journal": list(self_obj.brain.artificer.journal),
            "candidates": list(mods["exp_true_facts"]._CAND.get("names") or []),
        }
        return value, list(log.records), effects

    mods["silent_notes"].clear()
    mods["exp_true_facts"]._CAND["names"] = []
    original, original_log, original_effects = invoke("original")
    original_notes = list(mods["silent_notes"])
    mods["silent_notes"].clear()
    mods["exp_true_facts"]._CAND["names"] = []
    recovered, recovered_log, recovered_effects = invoke("resolver")
    recovered_notes = list(mods["silent_notes"])
    left = _normalize(original)
    right = _recovery_view(recovered) if not isinstance(recovered, tuple) else _normalize(recovered)
    left["log"] = original_log
    right["log"] = recovered_log
    left["silent"] = original_notes
    right["silent"] = recovered_notes
    left["saved"] = original_effects["saved"]
    left["journal"] = original_effects["journal"]
    left["candidates"] = original_effects["candidates"]
    right["saved"] = recovered_effects["saved"]
    right["journal"] = recovered_effects["journal"]
    right["candidates"] = recovered_effects["candidates"]
    return left, right, original_log, recovered_log


def compare(left: dict[str, Any], right: dict[str, Any]) -> None:
    for key in ("kind", "command", "preflight", "return_text", "log", "silent", "candidates"):
        if left.get(key) != right.get(key):
            raise AssertionError(f"{key} differs\n original={left.get(key)!r}\n resolver={right.get(key)!r}")
    if left["kind"] == "error" and (left.get("error_type"), left.get("error")) != (
        right.get("error_type"),
        right.get("error"),
    ):
        raise AssertionError(f"errors differ: {left} vs {right}")
    # The slice writes project state itself. The resolver returns that write
    # as an intent and must not touch the stub.
    if left["kind"] == "early":
        if right["saved"] or right["journal"]:
            raise AssertionError(f"resolver mutated the harness: {right['saved']!r} {right['journal']!r}")
        if not left["saved"]:
            raise AssertionError("original early path did not save a history entry")
        entry = left["saved"][-1][2][-1]
        if entry != right.get("history_entry"):
            raise AssertionError(f"history entry differs\n original={entry!r}\n resolver={right.get('history_entry')!r}")
        if right.get("early_kind") == "parse_failure" and left["journal"] != [right.get("journal_text")]:
            raise AssertionError(f"journal differs\n original={left['journal']!r}\n resolver={right.get('journal_text')!r}")
        if right.get("early_kind") == "tool_refusal" and left["journal"]:
            raise AssertionError(f"tool refusal appended a journal: {left['journal']!r}")
    elif left["kind"] == "command" and (left["saved"] or left["journal"] or right["saved"] or right["journal"]):
        raise AssertionError("a recovered command saved project state or a journal")


class WriteGuard:
    """Fail writes and network connects outside an explicit allowlist."""

    def __init__(
        self,
        allow_write: list[str] | None = None,
        allow_connect: set[tuple[str, int]] | None = None,
    ) -> None:
        self.allow_write = [str(Path(path).resolve()) for path in (allow_write or [])]
        self.allow_connect = allow_connect or set()
        self.writes: list[str] = []
        self.connects: list[Any] = []
        self._saved: list[tuple[Any, str, Any]] = []

    def __enter__(self) -> "WriteGuard":
        self._patch(builtins, "open", self._open)
        self._patch(os, "makedirs", self._makedirs)
        self._patch(os, "remove", self._remove)
        self._patch(os, "unlink", self._remove)
        self._patch(os, "replace", self._replace)
        self._patch(os, "rename", self._replace)
        self._patch(socket.socket, "connect", self._connect_factory())
        self._patch(socket, "create_connection", self._create_connection)
        self._patch(subprocess, "Popen", self._refuse_process)
        self._patch(subprocess, "run", self._refuse_process)
        self._patch(os, "system", self._refuse_process)
        return self

    def __exit__(self, *exc: Any) -> None:
        for obj, name, old in reversed(self._saved):
            setattr(obj, name, old)

    def _patch(self, obj: Any, name: str, fn: Callable[..., Any]) -> None:
        self._saved.append((obj, name, getattr(obj, name)))
        setattr(obj, name, fn)

    def _allowed(self, path: Any) -> bool:
        try:
            resolved = str(Path(path).resolve())
        except (OSError, TypeError, ValueError):
            return False
        return any(resolved == root or resolved.startswith(root + os.sep) for root in self.allow_write)

    def _open(self, file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        text = mode if isinstance(mode, str) else ""
        if any(flag in text for flag in ("w", "a", "x", "+")) and not self._allowed(file):
            raise AssertionError(f"unexpected write open {file!r} mode {mode!r}")
        if any(flag in text for flag in ("w", "a", "x", "+")):
            self.writes.append(str(file))
        return self._saved_open(file, mode, *args, **kwargs)

    def _saved_open(self, file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        for obj, name, old in self._saved:
            if obj is builtins and name == "open":
                return old(file, mode, *args, **kwargs)
        raise AssertionError("open was not saved")

    def _makedirs(self, path: Any, *args: Any, **kwargs: Any) -> Any:
        if not self._allowed(path):
            raise AssertionError(f"unexpected makedirs {path!r}")
        self.writes.append(str(path))
        for obj, name, old in self._saved:
            if obj is os and name == "makedirs":
                return old(path, *args, **kwargs)
        raise AssertionError("makedirs was not saved")

    def _remove(self, path: Any, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"unexpected remove {path!r}")

    def _replace(self, src: Any, dst: Any, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"unexpected replace {src!r} -> {dst!r}")

    def _connect_factory(self) -> Callable[..., Any]:
        def _connect(sock: Any, address: Any) -> Any:
            self.connects.append(address)
            host = ""
            port = -1
            if isinstance(address, tuple) and address:
                host = str(address[0])
                if len(address) > 1 and isinstance(address[1], int):
                    port = address[1]
            if (host, port) not in self.allow_connect:
                raise AssertionError(f"unexpected connect {address!r}")
            for obj, name, old in self._saved:
                if obj is socket.socket and name == "connect":
                    return old(sock, address)
            raise AssertionError("connect was not saved")
        return _connect

    def _create_connection(self, address: Any, *args: Any, **kwargs: Any) -> Any:
        self.connects.append(address)
        raise AssertionError(f"unexpected create_connection {address!r}")

    def _refuse_process(self, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError(f"unexpected process launch {args!r}")


def scratch_dir(name: str) -> Path:
    root = Path(os.environ.get("ASTRA_RECOVERY_SCRATCH", "/tmp/astra-recovery-scratch"))
    path = root / name
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    return path
