"""Replay one saved architect prompt against an explicit loopback server.

The record must carry the full prompt and the full system text (or a hash
that selects that text from a local system-prompts file). A hash with no
text is refused. URLs inside the record are ignored. The only network call
is a POST to the URL given by the caller, and only when that URL's host is
``127.0.0.1``, ``localhost``, or ``::1``, with no userinfo, query, or
redirect.

This does not start a model server, does not dispatch the recovered command,
and does not execute generated code. The workspace is hashed before and
after; a change is reported and the process exits non-zero.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import types
from contextlib import nullcontext
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from astra_recovery.exact import load_exact, loaded_import_flags
from astra_recovery.switches import (
    SwitchSnapshot,
    applied,
    load_snapshot,
    mismatches,
    overlay,
)

from astra_recovery.flags import IMPORT_TIME_FLAGS
from astra_recovery.resolve import resolve_final_command

_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


class ReplayError(RuntimeError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        raise ReplayError(f"refusing redirect from the loopback server to {newurl}")


def assert_loopback(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ReplayError(f"replay server must be http or https, got {parts.scheme!r}")
    if parts.username or parts.password:
        raise ReplayError("replay server URL must not carry userinfo")
    if parts.query or parts.fragment:
        raise ReplayError("replay server URL must not carry a query or fragment")
    host = (parts.hostname or "").lower()
    if host not in _LOOPBACK:
        raise ReplayError(
            f"replay talks only to an explicit loopback server, not {parts.hostname!r}"
        )


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _record_from_path(path: Path, line: int | None) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8")
    if line is not None:
        rows = [row for row in raw.splitlines() if row.strip()]
        if line < 1 or line > len(rows):
            raise ReplayError(f"{path} has no JSONL record at line {line}")
        raw = rows[line - 1]
        data = json.loads(raw)
    elif raw.lstrip().startswith("["):
        data = json.loads(raw)
        if not isinstance(data, list) or len(data) != 1:
            raise ReplayError("pass --line for a multi-record file")
        if not isinstance(data[0], dict):
            raise ReplayError("prompt record must be a JSON object")
        return data[0]
    else:
        stripped = raw.strip()
        if "\n" in stripped:
            rows = [row for row in stripped.splitlines() if row.strip()]
            if len(rows) != 1:
                raise ReplayError("prompt file has multiple records; pass --line")
            stripped = rows[0]
        data = json.loads(stripped)
    if not isinstance(data, dict):
        raise ReplayError("prompt record must be a JSON object")
    return data


def _first(record: dict[str, Any], keys: tuple[str, ...]) -> Any:
    found = [(key, record[key]) for key in keys if key in record and record[key] not in (None, "")]
    if not found:
        return None
    values = {repr(value) for _key, value in found}
    if len(values) != 1:
        names = ", ".join(key for key, _value in found)
        raise ReplayError(f"prompt record fields disagree: {names}")
    return found[0][1]


def load_system(record: dict[str, Any], system_file: Path | None) -> str:
    inline = _first(record, ("system", "system_text", "system_prompt"))
    want = _first(record, ("system_sha256", "system_hash", "system_prompt_sha256"))
    if isinstance(inline, str):
        digest = _sha256(inline)
        if isinstance(want, str) and want.lower() != digest:
            raise ReplayError("inline system text does not match system_sha256")
        return inline
    if not isinstance(want, str) or not want:
        raise ReplayError("record has no system text and no system_sha256; a hash alone is not replayable")
    if system_file is None:
        raise ReplayError("system_sha256 is set but no --system-prompts file was given")
    want = want.lower()
    for row in system_file.read_text(encoding="utf-8").splitlines():
        if not row.strip():
            continue
        item = json.loads(row)
        text = item.get("text", item.get("system", item.get("system_prompt")))
        digest = str(item.get("sha256", item.get("hash", ""))).lower()
        if isinstance(text, str) and (digest == want or _sha256(text) == want):
            return text
    raise ReplayError(f"system hash {want} was not found in {system_file}")


def prompt_text(record: dict[str, Any]) -> str:
    text = _first(record, ("prompt", "text", "user", "content"))
    if not isinstance(text, str) or not text:
        raise ReplayError(
            "record has no full prompt text. A prompt hash or a saved final_command is not replayable."
        )
    digest = _first(record, ("prompt_sha256", "prompt_hash"))
    if isinstance(digest, str) and digest.lower() != _sha256(text):
        raise ReplayError("prompt text does not match prompt_sha256")
    return text


def _number(record: dict[str, Any], keys: tuple[str, ...], label: str) -> float | int:
    value = _first(record, keys)
    if value is None:
        raise ReplayError(f"record is missing logged {label}; refusing to invent one")
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ReplayError(f"logged {label} is not a number")
    try:
        number = float(value)
    except ValueError as exc:
        raise ReplayError(f"logged {label} is not a number") from exc
    if label == "max_tokens":
        if int(number) != number or int(number) < 1:
            raise ReplayError("logged max_tokens must be a positive integer")
        return int(number)
    return number


def post_completion(
    url: str,
    *,
    prompt: str,
    system: str,
    temperature: float,
    max_tokens: int,
    api: str,
    timeout: float,
    tools: Any = None,
) -> dict[str, Any]:
    assert_loopback(url)
    if tools and api != "chat":
        raise ReplayError("a native tool request can only be resent with --api chat")
    if api == "chat":
        body: dict[str, Any] = {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            body["tools"] = tools
    elif api == "completion":
        body = {
            "prompt": f"{system}\n\n{prompt}",
            "temperature": temperature,
            "n_predict": max_tokens,
        }
    else:
        raise ReplayError(f"unknown api {api!r}")
    payload = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(2_000_000)
            if response.read(1):
                raise ReplayError("server response exceeds 2000000 bytes")
    except ReplayError:
        raise
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", "replace")
        raise ReplayError(f"loopback server returned {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise ReplayError(f"loopback server request failed: {exc.reason}") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ReplayError(f"loopback server did not return JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ReplayError("loopback server JSON was not an object")
    return data


def completion_text(data: dict[str, Any], api: str) -> tuple[str, Any]:
    if api == "chat":
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ReplayError("chat response has no choices[0].message") from exc
        content = message.get("content") or ""
        return str(content), message.get("tool_calls")
    content = data.get("content", data.get("response"))
    if not isinstance(content, str):
        raise ReplayError("completion response has no string content")
    return content, None


def _hash_tree(root: Path) -> dict[str, str]:
    if not root.exists():
        raise ReplayError(f"workspace snapshot does not exist: {root}")
    digest: dict[str, str] = {}
    if root.is_file():
        digest[root.name] = hashlib.sha256(root.read_bytes()).hexdigest()
        return digest
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        if rel_dir != ".":
            digest["dir:" + rel_dir] = "dir"
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink():
                raise ReplayError(f"refusing to follow symlink in the workspace snapshot: {path}")
            rel = path.relative_to(root).as_posix()
            digest[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return digest


def _flags_from_record(record: dict[str, Any], flag_file: Path | None, pairs: list[str]) -> dict[str, str]:
    flags: dict[str, str] = {}
    embedded = record.get("flags")
    if isinstance(embedded, dict):
        for key, value in embedded.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise ReplayError("record flags must be a string-to-string object")
            flags[key] = value
    if flag_file is not None:
        loaded = json.loads(flag_file.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ReplayError("--flags file must be a JSON object")
        for key, value in loaded.items():
            flags[str(key)] = str(value)
    for pair in pairs:
        if "=" not in pair:
            raise ReplayError(f"--flag must be KEY=VALUE, got {pair!r}")
        key, value = pair.split("=", 1)
        flags[key] = value
    return flags


def _prepare_import_flags(flags: dict[str, str | None] | None) -> None:
    flags = flags or {}
    for key in IMPORT_TIME_FLAGS:
        value = flags[key] if key in flags else None
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def _intended_import_flags(flags: dict[str, str | None] | None) -> dict[str, str | None]:
    flags = flags or {}
    return {key: flags[key] if key in flags and flags[key] is not None else None for key in IMPORT_TIME_FLAGS}


def ensure_vendored(flags: dict[str, str] | None = None) -> dict[str, Any]:
    """Load the vendored modules under ``flags``' import-time keys.

    ``KNOWN_VERBS`` is fixed at import. If this process already imported
    ``command_model`` under different values, this raises instead of resolving
    with the wrong verb set.
    """
    intended = _intended_import_flags(flags)
    current = loaded_import_flags()
    if current is not None:
        if current != intended:
            raise ReplayError(
                "command_model is already imported under import-time flags "
                f"{current}; {intended} would not change KNOWN_VERBS. "
                "Run replay in a fresh interpreter."
            )
        return load_exact()
    saved = {key: os.environ.get(key) for key in IMPORT_TIME_FLAGS}
    try:
        _prepare_import_flags(flags or {})
        return load_exact()
    finally:
        for key, old in saved.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


def _require_switches(switches: SwitchSnapshot | Path | str | None) -> SwitchSnapshot:
    if switches is None:
        raise ReplayError(
            "replay requires an explicit switch snapshot. "
            "The process environment is not a historical record."
        )
    if isinstance(switches, SwitchSnapshot):
        return switches
    try:
        return load_snapshot(switches)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ReplayError(f"switch snapshot: {exc}") from exc


def replay_record(
    record: dict[str, Any],
    *,
    server: str,
    workspace: Path,
    switches: SwitchSnapshot | Path | str | None = None,
    system_file: Path | None = None,
    flags: dict[str, str] | None = None,
    replace_inherited: bool = False,
    api: str = "chat",
    timeout: float = 30.0,
    deps: dict[str, Any] | None = None,
    response: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """POST unless ``response`` is already provided (tests pass a canned body only with a loopback URL check).

    ``deps`` is the object returned by ``astra_recovery.exact.load_exact``.
    When it is omitted, this function loads the vendored modules itself.
    """
    assert_loopback(server)
    # server/url/endpoint/llama_server/base_url inside the record are never read.
    if flags and "ASTRA_LOG_FILE" in flags:
        raise ReplayError("refusing to retarget ASTRA_LOG_FILE from replay flags")
    base_snapshot = _require_switches(switches)
    try:
        effective = overlay(base_snapshot, flags)
    except ValueError as exc:
        raise ReplayError(str(exc)) from exc
    inherited_diff = mismatches(base_snapshot)
    if inherited_diff and not replace_inherited:
        raise ReplayError(
            "inherited recovery switches do not match the snapshot. "
            "The shell is not applied as history. Differences:\n" + "\n".join(inherited_diff)
        )
    prompt = prompt_text(record)
    system = load_system(record, system_file)
    temperature = float(_number(record, ("temperature", "temp"), "temperature"))
    max_tokens = int(_number(record, ("max_tokens", "n_predict", "max_tokens_to_sample"), "max_tokens"))
    before = _hash_tree(workspace)
    history = record.get("history") if isinstance(record.get("history"), list) else ()
    tools = record.get("tools")
    if tools is not None and not isinstance(tools, list):
        raise ReplayError("record tools must be a list of schema objects")
    if inherited_diff:
        # Explicit opt-in. Import-time caches still refuse inside ensure_vendored.
        _apply = applied(effective)
    else:
        _apply = nullcontext()
    with _apply:
        loaded = ensure_vendored(base_snapshot.import_time())
        if deps is None:
            deps = loaded
        return _resolve_replay(
            record,
            server=server,
            workspace=workspace,
            system=system,
            prompt=prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            api=api,
            timeout=timeout,
            tools=tools,
            history=history,
            before=before,
            response=response,
            deps=deps,
            effective=effective,
            file_sha256=base_snapshot.sha256(),
            inherited_diff=inherited_diff,
            replaced_inherited=bool(inherited_diff and replace_inherited),
            overlay_flags=dict(flags or {}),
        )


def _resolve_replay(
    record: dict[str, Any],
    *,
    server: str,
    workspace: Path,
    system: str,
    prompt: str,
    temperature: float,
    max_tokens: int,
    api: str,
    timeout: float,
    tools: Any,
    history: Any,
    before: dict[str, str],
    response: dict[str, Any] | None,
    deps: dict[str, Any],
    effective: SwitchSnapshot,
    file_sha256: str,
    inherited_diff: list[str],
    replaced_inherited: bool,
    overlay_flags: dict[str, str],
) -> dict[str, Any]:
    if response is None:
        response = post_completion(
            server,
            prompt=prompt,
            system=system,
            temperature=temperature,
            max_tokens=max_tokens,
            api=api,
            timeout=timeout,
            tools=tools,
        )
    else:
        # A canned response is still not allowed to name some other host.
        assert_loopback(server)
    raw, tool_calls = completion_text(response, api)
    actor_log = _ListLog()
    resolved = None
    resolve_error = None
    try:
        resolved = resolve_final_command(
            raw,
            workspace=str(workspace),
            history=history,
            tool_calls=tool_calls,
            flags=overlay_flags or None,
            log=None,
            actor_select=_replay_actor(deps, str(workspace), actor_log),
            project_step=record.get("step"),
            project_title=record.get("title"),
            after_thought=lambda _thought: "...",
            parse_thought_frame=deps["thought_frame"].parse_thought_frame,
            pick_last_legal_command=deps["thought_frame"]._pick_last_legal_command,
            lift_bare_verb_command=deps["command_model"].lift_bare_verb_command,
            json_command=deps["forge_facts"].json_command,
            json_experiment=deps["command_model"].json_experiment,
            reconstruct=deps["command_tools"].reconstruct,
            refused_tool_history=deps["command_tools"].refused_tool_history,
            own_code_command=deps["exp_name_only"].own_code_command,
            preflight_command=deps["command_model"].preflight_command,
        )
    except Exception as exc:  # noqa: BLE001 — reported, never dispatched
        resolve_error = f"{type(exc).__name__}: {exc}"
    after = _hash_tree(workspace)
    mutated = before != after
    preflight = None if resolved is None else resolved.preflight
    return {
        "dispatched": False,
        "executed": False,
        "historical_parity": False,
        "historical_parity_note": "saved logs have final commands only; raw answers were not kept",
        "server": server,
        "api": api,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "prompt_sha256": _sha256(prompt),
        "system_sha256": _sha256(system),
        "raw_response": raw,
        "command": None if resolved is None else resolved.command,
        "resolve_error": resolve_error,
        "early": None if resolved is None or resolved.early is None else {
            "kind": resolved.early.kind,
            "action_log": resolved.early.action_log,
            "history_entry": resolved.early.history_entry,
            "return_text": resolved.early.return_text,
            "journal_text": resolved.early.journal_text,
        },
        "preflight": None if preflight is None else {
            "ok": bool(preflight.ok),
            "reason": preflight.reason,
            "replacement": preflight.replacement,
            "warnings": preflight.warnings,
        },
        "notes": [] if resolved is None else [
            {"level": level, "message": message} for level, message in resolved.notes
        ],
        "actor_called": False if resolved is None else resolved.actor_called,
        "actor_log": [{"level": level, "message": message} for level, message in actor_log.records],
        "actor_critic": "absent",
        "actor_project_history": "empty stub; the cycle history argument is not the actor's project history",
        "critic_substitution": False,
        "gates_between_recover_and_preflight": "not run",
        "workspace_mutated": mutated,
        "switches": {
            "version": effective.version,
            "name": effective.name,
            "file_sha256": file_sha256,
            "effective_sha256": effective.sha256(),
            "switches": effective.switches,
            "enabled": {
                name: row["enabled"] for name, row in effective.effective().items()
            },
            "overlay": overlay_flags,
            "inherited_mismatches": inherited_diff,
            "replaced_inherited": replaced_inherited,
        },
    }


def _replay_actor(deps: dict[str, Any], workspace: str, actor_log: "_ListLog") -> Any:
    """Original actor method, no critic, vendored note_candidates, no live imports."""

    class _State:
        def load_project(self) -> dict[str, Any]:
            return {"history": []}

    class _Artificer:
        def __init__(self, root: str) -> None:
            self.workspace = root

    class _Brain:
        def __init__(self) -> None:
            self.state = _State()
            self.artificer = _Artificer(workspace)
            self.omega = None

    class _Self:
        def __init__(self) -> None:
            self.brain = _Brain()

        def _si_is_denied(self, _target: str) -> bool:
            return False

        def _si_effective_whitelist(self) -> list[str]:
            return []

    deps["actor_ns"]["log"] = actor_log
    return types.MethodType(deps["actor_ns"]["_actor_select_command"], _Self())


class _ListLog:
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay one architect prompt against a loopback server.")
    parser.add_argument("--prompt-record", required=True, type=Path)
    parser.add_argument("--line", type=int, default=None)
    parser.add_argument("--system-prompts", type=Path, default=None)
    parser.add_argument("--server", required=True, help="Exact loopback endpoint URL. Destinations inside the record are ignored.")
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--scratch", required=True, type=Path, help="Directory for ASTRA_LOG_FILE. Not the live log.")
    parser.add_argument("--switches", required=True, type=Path, help="Versioned recovery-switch snapshot. The shell is not used as history.")
    parser.add_argument("--flags", type=Path, default=None)
    parser.add_argument("--flag", action="append", default=[], help="Call-time overlay recorded in the result. Import-time keys are refused.")
    parser.add_argument("--replace-inherited-switches", action="store_true", help="Apply the snapshot over differing allowlisted process values. Recorded. Import-time caches still refuse.")
    parser.add_argument("--api", choices=("chat", "completion"), default="chat")
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args(argv)

    out = args.out.resolve()
    workspace = args.workspace.resolve()
    scratch = args.scratch.resolve()
    if out == workspace or workspace in out.parents:
        raise SystemExit("refusing to write the replay result inside the workspace snapshot")
    if scratch == workspace or workspace in scratch.parents:
        raise SystemExit("refusing to create scratch inside the workspace snapshot")
    scratch.mkdir(parents=True, exist_ok=True)
    # If anything below imports log.py, it must not append to logs/astra.log.
    os.environ["ASTRA_LOG_FILE"] = str(scratch / "replay-astra.log")
    try:
        assert_loopback(args.server)
        record = _record_from_path(args.prompt_record, args.line)
        flags = _flags_from_record(record, args.flags, args.flag)
        result = replay_record(
            record,
            server=args.server,
            workspace=workspace,
            switches=args.switches,
            system_file=args.system_prompts,
            flags=flags,
            replace_inherited=args.replace_inherited_switches,
            api=args.api,
            timeout=args.timeout,
        )
    except (ReplayError, OSError, json.JSONDecodeError) as exc:
        print(f"replay failed: {exc}", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if result["workspace_mutated"]:
        print("replay failed: workspace snapshot changed", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
