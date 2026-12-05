"""Orchestrate Astra's final-command recovery without reimplementing the parsers.

``dream.py`` does this in two places that the adaptation gates sit between:

* lines 10198-10333 recover a command from the raw answer, or decide that
  this cycle has no command and must return
* lines 10622-10649 attach own-code for a name-only EXPERIMENT and preflight

The leaf functions stay the originals (injected, or imported inside the same
``try`` blocks Dream uses). ``actor_select`` is Dream's ``_actor_select_command``
bound to the live instance. That method reads the critic, a project history
that is not the cycle ``history`` argument, the artificer workspace (which is
not the cycle workspace), and ``random.gauss``. It also calls
``exp_true_facts.note_candidates`` when ``ASTRA_EXP_TRUE_FACTS`` is exactly
``"1"``. Those effects stay inside the method. Dropping them to make this
function pure would change which command runs.

Early exits that would ``save_project`` or ``append_journal`` are returned as
``EarlyExit`` intents. This function does not perform them, does not execute
the command, and does not write a log file of its own. Pass Dream's logger
(or any object with info/warning/warn/debug) and it receives the same lines
the inline path logs.

``flags``, when given, is applied through ``flag_scope`` so the leaves, which
read ``os.environ`` themselves, observe the same values. The previous
environment is restored before return. ``flags=None`` leaves the process
environment untouched; that is what the live cycle passes.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from astra_recovery.flags import flag_scope

_FALLBACK_COMMAND_RE = re.compile(
    r"(?:FINAL COMMAND|MOVE|COMMAND)(?:\s*\*\*)?\s*:\s*(.+)",
    re.IGNORECASE,
)


@dataclass
class EarlyExit:
    """A cycle return the caller still has to perform. Nothing here is saved."""

    kind: str  # "tool_refusal" or "parse_failure"
    action_log: str
    history_entry: str
    return_text: str
    journal_text: str | None = None


@dataclass
class Recovery:
    """Command that would be handed onward, plus the intents Dream must apply."""

    command: str | None
    thought: str
    preflight: Any = None
    early: EarlyExit | None = None
    notes: list[tuple[str, str]] = field(default_factory=list)
    stages: dict[str, str | None] = field(default_factory=dict)
    # True when actor_select ran. Critic substitution happens only inside that
    # method, and only when a critic is actually attached to the instance.
    actor_called: bool = False


class _Tee:
    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.records: list[tuple[str, str]] = []

    def _emit(self, level: str, message: Any) -> None:
        text = str(message)
        self.records.append((level, text))
        if self.inner is None:
            return
        fn = getattr(self.inner, level, None)
        if fn is None and level == "warn":
            fn = getattr(self.inner, "warning", None)
        if fn is not None:
            fn(text)

    def info(self, message: Any) -> None:
        self._emit("info", message)

    def warning(self, message: Any) -> None:
        self._emit("warning", message)

    def warn(self, message: Any) -> None:
        self._emit("warn", message)

    def debug(self, message: Any) -> None:
        self._emit("debug", message)


def _call(fn: Callable[..., Any] | None, import_fn: Callable[[], Callable[..., Any]]) -> Callable[..., Any]:
    if fn is not None:
        return fn
    return import_fn()


def _after(after_thought: Callable[[str], str] | None, thought: str) -> str:
    if after_thought is None:
        # Dream's _after_thought returns "" only when cut_note is on and the
        # thought already ends in a cut marker. With that switch off, and when
        # the caller does not inject the live function, the suffix is "...".
        return "..."
    return after_thought(thought)


def _return_text(thought: str, action_log: str, after_thought: Callable[[str], str] | None) -> str:
    return f"Architect: {thought}{_after(after_thought, thought)} Action: {action_log}"


def recover_final_command(
    raw_response: str,
    *,
    workspace: str,
    history: Any = (),
    tool_calls: Any = None,
    flags: Mapping[str, str] | None = None,
    log: Any = None,
    actor_select: Callable[[str, str], str] | None = None,
    project_step: Any = None,
    project_title: Any = None,
    after_thought: Callable[[str], str] | None = None,
    parse_thought_frame: Callable[[str], Any] | None = None,
    pick_last_legal_command: Callable[[str], str] | None = None,
    lift_bare_verb_command: Callable[[str], str | None] | None = None,
    json_command: Callable[[str, str], str] | None = None,
    json_experiment: Callable[[str], str | None] | None = None,
    reconstruct: Callable[[Any], tuple[str, list[str]]] | None = None,
    refused_tool_history: Callable[[Any, list[str]], tuple[str, str]] | None = None,
    _scoped: bool = True,
) -> Recovery:
    """Recover the command Dream has in hand before the adaptation gates.

    ``workspace`` is accepted because a later preflight needs it and so a
    caller can thread one context through. This step does not read it: actor
    feasibility reads ``self.brain.artificer.workspace`` inside ``actor_select``.
    ``history`` is likewise the cycle history used later by preflight, not the
    project history the actor loads from ``brain.state``.
    """
    del workspace, history, project_title  # cycle context; not read in this phase
    if _scoped:
        with flag_scope(flags):
            return _recover(
                raw_response,
                tool_calls=tool_calls,
                log=log,
                actor_select=actor_select,
                project_step=project_step,
                after_thought=after_thought,
                parse_thought_frame=parse_thought_frame,
                pick_last_legal_command=pick_last_legal_command,
                lift_bare_verb_command=lift_bare_verb_command,
                json_command=json_command,
                json_experiment=json_experiment,
                reconstruct=reconstruct,
                refused_tool_history=refused_tool_history,
            )
    return _recover(
        raw_response,
        tool_calls=tool_calls,
        log=log,
        actor_select=actor_select,
        project_step=project_step,
        after_thought=after_thought,
        parse_thought_frame=parse_thought_frame,
        pick_last_legal_command=pick_last_legal_command,
        lift_bare_verb_command=lift_bare_verb_command,
        json_command=json_command,
        json_experiment=json_experiment,
        reconstruct=reconstruct,
        refused_tool_history=refused_tool_history,
    )


def _recover(
    raw_response: str,
    *,
    tool_calls: Any,
    log: Any,
    actor_select: Callable[[str, str], str] | None,
    project_step: Any,
    after_thought: Callable[[str], str] | None,
    parse_thought_frame: Callable[[str], Any] | None,
    pick_last_legal_command: Callable[[str], str] | None,
    lift_bare_verb_command: Callable[[str], str | None] | None,
    json_command: Callable[[str, str], str] | None,
    json_experiment: Callable[[str], str | None] | None,
    reconstruct: Callable[[Any], tuple[str, list[str]]] | None,
    refused_tool_history: Callable[[Any, list[str]], tuple[str, str]] | None,
) -> Recovery:
    tee = log if isinstance(log, _Tee) else _Tee(log)
    stages: dict[str, str | None] = {}
    text = raw_response if raw_response is not None else ""

    parse = _call(parse_thought_frame, _import_parse)
    thought_frame = parse(text)
    command = thought_frame.command
    stages["after_parse"] = command or None
    tool_refusals: list[str] = []
    if tool_calls:
        try:
            recon = _call(reconstruct, _import_reconstruct)
            tool_command, tool_refusals = recon(tool_calls)
            if tool_command:
                # Prose FINAL COMMAND, if any, yields to the call.
                command = tool_command
                tee.info("[TOOLS] " + tool_command[:160])
            elif tool_refusals:
                tee.warning("[TOOLS] refused: " + "; ".join(tool_refusals)[:400])
        except Exception as exc:  # noqa: BLE001 — dream.py logs and keeps the prose command
            tee.warning(f"[TOOLS] reconstruction failed: {exc}")
            tool_refusals = []
    stages["after_tools"] = command or None

    summary = thought_frame.summary(room=3) if hasattr(thought_frame, "summary") else ""
    thought = summary or "Analyzing environment..."

    if os.environ.get("ASTRA_EMPTY_MONOLOGUE_HONEST", "1") == "1" and not str(text or "").strip():
        if command:
            tee.info(
                "[EMPTY_MONOLOGUE] no prose this cycle; the command came "
                f"from my own tool call ({'native tools' if tool_calls else 'parsed reply'}), "
                f"not a substitution: {str(command)[:140]}"
            )
        else:
            tee.info(
                "[EMPTY_MONOLOGUE] empty reply and no tool call: recorded "
                "as no choice this cycle (parse-error path); the next "
                "cycle asks again."
            )

    if not command:
        try:
            pick = _call(pick_last_legal_command, _import_pick)
            picked = pick(text)
            if picked:
                command = picked.strip()
        except Exception:
            command_match = None
            for command_match in _FALLBACK_COMMAND_RE.finditer(text or ""):
                pass
            if command_match:
                command = command_match.group(1).splitlines()[0].strip()
    stages["after_pick"] = command or None

    if not command and os.environ.get("ASTRA_JSON_CMD_SHAPES", "1") == "1":
        try:
            read_json = _call(json_command, _import_json_command)
            shaped = read_json("", text or "")
            if shaped:
                tee.info(f"[DREAM] FINAL COMMAND written as JSON; read as: {shaped[:120]}")
                command = shaped
        except Exception as exc:  # noqa: BLE001
            tee.warning(f"[DREAM] JSON command reading failed: {type(exc).__name__}: {exc}")
    stages["after_json_shapes"] = command or None

    if not command:
        lift = _call(lift_bare_verb_command, _import_lift)
        lifted = lift(text)
        if lifted:
            command = lifted.strip()
            tee.info(f"LIFTED bare command from prose: {command[:120]}")
    stages["after_lift"] = command or None

    if not command or str(command).lstrip().startswith(("```", "{")):
        try:
            read_json = _call(json_command, _import_json_command)
            shaped = read_json(command or "", text or "")
            if shaped:
                tee.info(f"[DREAM] FINAL COMMAND written as JSON; read as: {shaped[:120]}")
                command = shaped
        except Exception as exc:  # noqa: BLE001
            tee.warning(f"[DREAM] JSON command reading failed: {type(exc).__name__}: {exc}")
    stages["after_json_command"] = command or None

    actor_called = False
    if command:
        command = str(command).strip()
        try:
            as_experiment = _call(json_experiment, _import_json_experiment)
            converted = as_experiment(command)
            if converted:
                tee.info(f"[DREAM] FINAL COMMAND written as JSON; read as: {converted[:120]}")
                command = converted
        except Exception as exc:  # noqa: BLE001
            tee.warning(f"[DREAM] JSON command reading unavailable: {type(exc).__name__}: {exc}")
        stages["after_json_experiment"] = command
        if actor_select is None:
            raise RuntimeError(
                "actor_select is required. Pass the instance's _actor_select_command. "
                "Skipping it would drop critic selection and exp_true_facts.note_candidates."
            )
        command = actor_select(text, command)
        actor_called = True
        stages["after_actor"] = command
        return Recovery(
            command=command,
            thought=thought,
            notes=list(tee.records),
            stages=stages,
            actor_called=True,
        )

    if tool_refusals:
        refuse = _call(refused_tool_history, _import_refused)
        history_entry, action_log = refuse(project_step, tool_refusals)
        tee.warn("[DREAM] " + action_log[:300])
        early = EarlyExit(
            kind="tool_refusal",
            action_log=action_log,
            history_entry=history_entry,
            return_text=_return_text(thought, action_log, after_thought),
        )
        return Recovery(
            command=None,
            thought=thought,
            early=early,
            notes=list(tee.records),
            stages=stages,
            actor_called=actor_called,
        )

    tee.warn("Astra failed to output a COMMAND tag.")
    journal = f"System Error - Failed to parse command. Raw LLM Output:\n{text}"
    action_log = (
        "ERROR: I failed to output a valid 'COMMAND: [Action]' string. "
        "Read my cognitive_journal.txt, correct my formatting, and try again."
    )
    history_entry = f"Step {project_step} [PARSE ERROR]: -> {action_log}"
    early = EarlyExit(
        kind="parse_failure",
        action_log=action_log,
        history_entry=history_entry,
        return_text=_return_text(thought, action_log, after_thought),
        journal_text=journal,
    )
    return Recovery(
        command=None,
        thought=thought,
        early=early,
        notes=list(tee.records),
        stages=stages,
        actor_called=False,
    )


def preflight_recovered_command(
    command: str,
    *,
    raw_response: str,
    workspace: str,
    history: Any = (),
    flags: Mapping[str, str] | None = None,
    log: Any = None,
    own_code_command: Callable[[str, str], tuple[str, str]] | None = None,
    preflight_command: Callable[..., Any] | None = None,
    _scoped: bool = True,
) -> tuple[str, Any]:
    """Name-only own-code repair, then preflight, including a replacement re-check.

    ``workspace`` and ``history`` are the cycle values Dream passes to
    ``preflight_command`` (``workspace_path`` and the cycle history), not the
    actor's project history or artificer workspace.
    """
    if _scoped:
        with flag_scope(flags):
            return _preflight(
                command,
                raw_response=raw_response,
                workspace=workspace,
                history=history,
                log=log,
                own_code_command=own_code_command,
                preflight_command=preflight_command,
            )
    return _preflight(
        command,
        raw_response=raw_response,
        workspace=workspace,
        history=history,
        log=log,
        own_code_command=own_code_command,
        preflight_command=preflight_command,
    )


def _preflight(
    command: str,
    *,
    raw_response: str,
    workspace: str,
    history: Any,
    log: Any,
    own_code_command: Callable[[str, str], tuple[str, str]] | None,
    preflight_command: Callable[..., Any] | None,
) -> tuple[str, Any]:
    tee = log if isinstance(log, _Tee) else _Tee(log)
    if os.environ.get("ASTRA_EXP_NAME_ONLY_OWN_CODE") == "1":
        try:
            own = _call(own_code_command, _import_own_code)
            repaired, note = own(command, raw_response)
            if repaired:
                tee.info(note)
                command = repaired
        except Exception as exc:  # noqa: BLE001
            tee.warning(f"[EXP_NAME_ONLY] skipped: {type(exc).__name__}: {exc}")
    preflight = _call(preflight_command, _import_preflight)
    result = preflight(command, workspace=workspace, history=history)
    if result.replacement:
        tee.info(
            "PREFLIGHT NORMALIZED: "
            f"was: {command[:140]}{'...' if len(command) > 140 else ''} | "
            f"now: {result.replacement[:140]}{'...' if len(result.replacement) > 140 else ''}"
        )
        command = result.replacement
        result = preflight(command, workspace=workspace, history=history)
    if result.warnings:
        tee.warn("PREFLIGHT WARNING: " + " | ".join(result.warnings))
    return command, result


def resolve_final_command(
    raw_response: str,
    *,
    workspace: str,
    history: Any = (),
    tool_calls: Any = None,
    flags: Mapping[str, str] | None = None,
    log: Any = None,
    actor_select: Callable[[str, str], str] | None = None,
    project_step: Any = None,
    project_title: Any = None,
    after_thought: Callable[[str], str] | None = None,
    parse_thought_frame: Callable[[str], Any] | None = None,
    pick_last_legal_command: Callable[[str], str] | None = None,
    lift_bare_verb_command: Callable[[str], str | None] | None = None,
    json_command: Callable[[str, str], str] | None = None,
    json_experiment: Callable[[str], str | None] | None = None,
    reconstruct: Callable[[Any], tuple[str, list[str]]] | None = None,
    refused_tool_history: Callable[[Any, list[str]], tuple[str, str]] | None = None,
    own_code_command: Callable[[str, str], tuple[str, str]] | None = None,
    preflight_command: Callable[..., Any] | None = None,
) -> Recovery:
    """Both recovery steps, with no adaptation gates and no execution.

    Replay uses this. The live cycle should not: its gates sit between
    ``recover_final_command`` and ``preflight_recovered_command`` and can
    refuse the command or replace the raw answer before preflight.
    """
    tee = _Tee(log)
    with flag_scope(flags):
        recovered = recover_final_command(
            raw_response,
            workspace=workspace,
            history=history,
            tool_calls=tool_calls,
            flags=None,
            log=tee,
            actor_select=actor_select,
            project_step=project_step,
            project_title=project_title,
            after_thought=after_thought,
            parse_thought_frame=parse_thought_frame,
            pick_last_legal_command=pick_last_legal_command,
            lift_bare_verb_command=lift_bare_verb_command,
            json_command=json_command,
            json_experiment=json_experiment,
            reconstruct=reconstruct,
            refused_tool_history=refused_tool_history,
            _scoped=False,
        )
        if recovered.early is not None or recovered.command is None:
            recovered.notes = list(tee.records)
            return recovered
        command, result = preflight_recovered_command(
            recovered.command,
            raw_response=raw_response if raw_response is not None else "",
            workspace=workspace,
            history=history,
            flags=None,
            log=tee,
            own_code_command=own_code_command,
            preflight_command=preflight_command,
            _scoped=False,
        )
    recovered.command = command
    recovered.preflight = result
    recovered.notes = list(tee.records)
    recovered.stages["after_name_only_and_preflight"] = command
    return recovered


def _import_parse() -> Callable[[str], Any]:
    from thought_frame import parse_thought_frame
    return parse_thought_frame


def _import_pick() -> Callable[[str], str]:
    from thought_frame import _pick_last_legal_command
    return _pick_last_legal_command


def _import_lift() -> Callable[[str], str | None]:
    from command_model import lift_bare_verb_command
    return lift_bare_verb_command


def _import_json_command() -> Callable[[str, str], str]:
    import forge_facts
    return forge_facts.json_command


def _import_json_experiment() -> Callable[[str], str | None]:
    from command_model import json_experiment
    return json_experiment


def _import_reconstruct() -> Callable[[Any], tuple[str, list[str]]]:
    import command_tools
    return command_tools.reconstruct


def _import_refused() -> Callable[[Any, list[str]], tuple[str, str]]:
    import command_tools
    return command_tools.refused_tool_history


def _import_own_code() -> Callable[[str, str], tuple[str, str]]:
    import exp_name_only
    return exp_name_only.own_code_command


def _import_preflight() -> Callable[..., Any]:
    from command_model import preflight_command
    return preflight_command
