"""Build the staged dream.py integration against the exact uploaded bytes.

The supported operation is a syntax check of a copy. This script never
rewrites its input path. ``--write-copy`` writes a new file and refuses
when that path is the input path. Nothing here restarts Astra or edits the
repository root.

Rollback of a copy that was later installed by hand: set
ASTRA_RESOLVE_FINAL_COMMAND to a value other than 1 (unset is the default)
and set ASTRA_CAPTURE_RAW_ANSWERS to a value other than 1. The next cycle
runs the original inline recovery. Removing the patched lines restores the
preimage bytes; the preimage sha256 is checked before any copy is produced.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import py_compile
import sys
import tempfile
from pathlib import Path

PREIMAGE_SHA256 = "117664a5752cf33b0aeecfd9eae917b5df259f88a3d74c16ee944d32eaf5a471"

# 1-based inclusive line numbers in the authoritative dream.py.
_CAPTURE_AFTER = 10193
_BLOCK1 = (10198, 10333)
_BLOCK2 = (10622, 10649)

_PROSE_FALLBACK = """\
                _astra_sent_prompt = _fit_architect_prompt(step_prompt, None)
                _astra_sent_tools = None
                _astra_sent_kind = "prose"
                raw_response = self.brain.query_lm(
                    _astra_sent_prompt,
                    system=_arch_system, temp=_arch_temp,
                    max_tokens=8192)"""

_PROSE_ELSE = """\
            _astra_sent_prompt = _fit_architect_prompt(step_prompt, None)
            _astra_sent_tools = None
            _astra_sent_kind = "prose"
            raw_response = self.brain.query_lm(
                _astra_sent_prompt,
                system=_arch_system, temp=_arch_temp, max_tokens=8192)"""

_NEW_BLOCK_1 = """\
        if os.environ.get("ASTRA_CAPTURE_RAW_ANSWERS", "").strip() == "1":
            try:
                from astra_recovery.capture import capture_raw_answer as _astra_cap
                _astra_cap(
                    raw_response=raw_response,
                    prompt=_astra_sent_prompt if _astra_sent_prompt is not None else "",
                    unfitted_prompt=step_prompt,
                    system=_arch_system,
                    temperature=_arch_temp,
                    max_tokens=8192,
                    tool_calls=_native_calls,
                    tools=_astra_sent_tools,
                    request_kind=_astra_sent_kind,
                )
            except Exception as _astra_cap_e:  # noqa: BLE001
                log.warning(
                    "[RAW_ANSWER_CAPTURE] not written: "
                    f"{type(_astra_cap_e).__name__}: {_astra_cap_e}"
                )
        # ASTRA_RESOLVE_FINAL_COMMAND (staged; unset or not "1" = the inline
        # recovery below, byte for byte). 1 = the shared resolver. Import
        # failure keeps the inline path. Rollback: set the switch to 0.
        _astra_shared_resolver = False
        if os.environ.get("ASTRA_RESOLVE_FINAL_COMMAND", "0").strip() == "1":
            try:
                from astra_recovery.resolve import (
                    preflight_recovered_command as _astra_pfc,
                    recover_final_command as _astra_rfc,
                )
                _astra_shared_resolver = True
            except Exception as _astra_rfc_imp:  # noqa: BLE001
                log.warning(
                    "[RESOLVE] shared resolver unavailable, inline recovery stays: "
                    f"{type(_astra_rfc_imp).__name__}: {_astra_rfc_imp}"
                )
        if _astra_shared_resolver:
            _rr = _astra_rfc(
                raw_response,
                workspace=workspace_path,
                history=history,
                tool_calls=_native_calls,
                log=log,
                actor_select=self._actor_select_command,
                project_step=project["step"],
                project_title=project["title"],
                after_thought=_after_thought,
            )
            thought = _rr.thought
            command = _rr.command
            if _rr.early is not None:
                if _rr.early.kind == "tool_refusal":
                    self.brain.state.save_project(
                        project["title"], project["step"],
                        history + [_rr.early.history_entry])
                    return _rr.early.return_text
                if _rr.early.kind == "parse_failure":
                    self.brain.artificer.append_journal(_rr.early.journal_text)
                    self.brain.state.save_project(
                        project["title"], project["step"],
                        history + [_rr.early.history_entry])
                    return _rr.early.return_text
                raise RuntimeError(
                    "unknown recovery early kind: " + repr(_rr.early.kind)
                )
        else:
""".splitlines()

_NEW_BLOCK_2 = """\
        if _astra_shared_resolver:
            command, preflight = _astra_pfc(
                command,
                raw_response=raw_response,
                workspace=workspace_path,
                history=history,
                log=log,
            )
        else:
""".splitlines()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _lines(data: bytes) -> list[str]:
    if data.startswith(b"\xef\xbb\xbf"):
        raise SystemExit("dream.py has a UTF-8 BOM; the authoritative file does not")
    if b"\r\n" in data or b"\r" in data:
        raise SystemExit("dream.py is not LF-only; refusing to rewrite newlines")
    text = data.decode("utf-8")
    if not text.endswith("\n"):
        raise SystemExit("dream.py does not end in a newline")
    return text.splitlines()


def _indent(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        out.append(line if line.strip() == "" else "    " + line)
    return out


def _instrument_queries(lines: list[str]) -> list[str]:
    """Name the fitted prompt and tool schemas that each architect call sends.

    ``_fit_architect_prompt`` still runs once per call, with the same arguments.
    The locals exist so capture, when enabled, records that request rather than
    the pre-fit ``step_prompt``.
    """
    block = "\n".join(lines[10123:10192])
    prose_first_old = """\
                _pf_raw = self.brain.query_lm(
                    _fit_architect_prompt(step_prompt, None),
                    system=_arch_system, temp=_arch_temp, max_tokens=8192) or \"\""""
    prose_first_new = """\
                _astra_sent_prompt = _fit_architect_prompt(step_prompt, None)
                _astra_sent_tools = None
                _astra_sent_kind = "prose"
                _pf_raw = self.brain.query_lm(
                    _astra_sent_prompt,
                    system=_arch_system, temp=_arch_temp, max_tokens=8192) or \"\""""
    tools_old = """\
                _content, _calls = self.brain.query_lm_tools(
                    _fit_architect_prompt(step_prompt + _tool_note, _schemas),
                    system=_arch_system,
                    tools=_schemas,
                    temp=_arch_temp, max_tokens=8192)"""
    tools_new = """\
                _astra_sent_prompt = _fit_architect_prompt(step_prompt + _tool_note, _schemas)
                _astra_sent_tools = _schemas
                _astra_sent_kind = "tools"
                _content, _calls = self.brain.query_lm_tools(
                    _astra_sent_prompt,
                    system=_arch_system,
                    tools=_astra_sent_tools,
                    temp=_arch_temp, max_tokens=8192)"""
    prose_fallback_old = """\
                raw_response = self.brain.query_lm(
                    _fit_architect_prompt(step_prompt, None),
                    system=_arch_system, temp=_arch_temp,
                    max_tokens=8192)"""
    prose_else_old = """\
            raw_response = self.brain.query_lm(
                _fit_architect_prompt(step_prompt, None),
                system=_arch_system, temp=_arch_temp, max_tokens=8192)"""
    if (
        prose_first_old not in block
        or tools_old not in block
        or prose_fallback_old not in block
        or prose_else_old not in block
    ):
        raise SystemExit("architect query anchors moved; refusing to rewrite them")
    block = block.replace(prose_first_old, prose_first_new, 1)
    block = block.replace(tools_old, tools_new, 1)
    block = block.replace(prose_fallback_old, _PROSE_FALLBACK, 1)
    block = block.replace(prose_else_old, _PROSE_ELSE, 1)
    block = block.replace(
        "        _prose_first = False\n",
        "        _astra_sent_prompt = None\n"
        "        _astra_sent_tools = None\n"
        "        _astra_sent_kind = \"\"\n"
        "        _prose_first = False\n",
        1,
    )
    return lines[:10123] + block.splitlines() + lines[10192:]


def patched_lines(original: bytes) -> list[str]:
    digest = _sha256(original)
    if digest != PREIMAGE_SHA256:
        raise SystemExit(
            "preimage sha256 mismatch: "
            f"got {digest}, authoritative dream.py is {PREIMAGE_SHA256}. "
            "Refusing to build an integration against different bytes."
        )
    lines = _lines(original)
    anchors = {
        10193: 'log.info("[ARCHITECT\'S INNER MONOLOGUE]\\n" + raw_response.strip())',
        10198: "thought_frame = parse_thought_frame(raw_response)",
        10333: 'return f"Architect: {thought}{_after_thought(thought)} Action: {action_log}"',
        10622: 'if os.environ.get("ASTRA_EXP_NAME_ONLY_OWN_CODE") == "1":',
        10649: 'log.warn("PREFLIGHT WARNING: " + " | ".join(preflight.warnings))',
        10650: "_preflight_aborted, verified_command, verify_log = self._advance_project_preflight_gate(",
    }
    for number, snippet in anchors.items():
        if snippet not in lines[number - 1]:
            raise SystemExit(f"anchor lost at line {number}: {lines[number - 1]!r}")
    block1 = lines[_BLOCK1[0] - 1:_BLOCK1[1]]
    block2 = lines[_BLOCK2[0] - 1:_BLOCK2[1]]
    instrumented = _instrument_queries(lines)
    log_hits = [
        index for index, line in enumerate(instrumented)
        if anchors[10193] in line
    ]
    if len(log_hits) != 1:
        raise SystemExit("architect monologue log line was not found once after query rewrite")
    rebuilt = (
        instrumented[:log_hits[0] + 1]
        + _NEW_BLOCK_1
        + _indent(block1)
        + lines[_BLOCK1[1]:_BLOCK2[0] - 1]
        + _NEW_BLOCK_2
        + _indent(block2)
        + lines[_BLOCK2[1]:]
    )
    return rebuilt


def patched_bytes(original: bytes) -> bytes:
    text = "\n".join(patched_lines(original)) + "\n"
    data = text.encode("utf-8")
    if b"\r\n" in data or data.startswith(b"\xef\xbb\xbf"):
        raise SystemExit("patched bytes changed encoding or newlines")
    compile(text, "dream.py", "exec")
    return data


def unified_diff(original: bytes) -> str:
    old = _lines(original)
    new = patched_lines(original)
    diff = difflib.unified_diff(
        old,
        new,
        fromfile="a/dream.py",
        tofile="b/dream.py",
        lineterm="",
    )
    return "\n".join(diff) + "\n"


def syntax_check(original: bytes) -> None:
    data = patched_bytes(original)
    with tempfile.TemporaryDirectory(prefix="astra-resolve-check-") as tmp:
        path = Path(tmp) / "dream.py"
        path.write_bytes(data)
        py_compile.compile(str(path), doraise=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Syntax-check the staged dream.py integration.")
    parser.add_argument("--dream", required=True, type=Path, help="Exact authoritative dream.py. Not modified.")
    parser.add_argument(
        "--write-copy",
        type=Path,
        default=None,
        help="Write the patched copy here. Refuses to overwrite --dream.",
    )
    parser.add_argument(
        "--write-diff",
        type=Path,
        default=None,
        help="Write a unified diff. Applying it by hand skips the hash guard; use this script.",
    )
    args = parser.parse_args(argv)
    source = args.dream.resolve()
    original = source.read_bytes()
    if args.write_copy is not None:
        dest = args.write_copy.resolve()
        if dest == source:
            raise SystemExit("refusing to overwrite the input dream.py")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(patched_bytes(original))
    else:
        syntax_check(original)
    if args.write_diff is not None:
        args.write_diff.parent.mkdir(parents=True, exist_ok=True)
        args.write_diff.write_text(unified_diff(original), encoding="utf-8", newline="\n")
    print(f"preimage {PREIMAGE_SHA256} syntax-check ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
