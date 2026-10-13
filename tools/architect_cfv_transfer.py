"""Offline Architect-format gate using the local CFV protocol, with raw evidence.

Unlike the legacy adapter behavior probe, every prompt is rendered with the
system message used by ``score_architect_cfv._score_local`` and a 256-token
generation allowance. The real command preflight is required. This module
never loads a model; pass the callable returned by adapter_train's generator.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable

from command_model import PreflightResult, preflight_command
from tools import adapter_eval, score_architect_cfv


# Exact local system instruction in score_architect_cfv._score_local. Its remote
# mode deliberately uses a different instruction and 1024-token budget.
LOCAL_SYSTEM_PROMPT = "You are ASTRA. Emit one legal FINAL COMMAND line only."
LOCAL_MAX_NEW_TOKENS = 256
MAX_CONTEXT_TOKENS = 1024


def _command_line(raw: str) -> str:
    return adapter_eval._first_command_line(raw)


def _single_command_only(raw: str) -> bool:
    """The local protocol permits a command or FINAL COMMAND: command only."""
    lines = [line.strip() for line in str(raw or "").splitlines() if line.strip()]
    if len(lines) != 1:
        return False
    line = lines[0]
    if line.upper().startswith("FINAL COMMAND:"):
        line = line.split(":", 1)[1].strip()
    return bool(line) and not line.startswith(("```", "*", "-"))


def _verb(command: str) -> str:
    return command.split(":", 1)[0].split("|", 1)[0].strip().upper()


def _validate_probes(rows: list[dict[str, Any]], minimum: int) -> None:
    if type(minimum) is not int or minimum < 0:
        raise ValueError("minimum must be a nonnegative integer")
    if len(rows) < minimum:
        raise ValueError(f"Architect CFV requires at least {minimum} format probes")
    ids = [str(row.get("id") or "") for row in rows]
    if not rows or not all(ids) or len(ids) != len(set(ids)):
        raise ValueError("Architect CFV requires nonempty, unique probe IDs")
    if any(not isinstance(row.get("prompt"), str) or not row["prompt"].strip()
           for row in rows):
        raise ValueError("Architect CFV requires a nonempty prompt per probe")
    if adapter_eval.preflight_command is None:
        raise RuntimeError("real command preflight is unavailable")


def evaluate(generate: Callable[..., str], *,
             probes: list[dict[str, Any]] | None = None,
             minimum: int = 30) -> dict[str, Any]:
    """Score local Architect command emission, retaining full evidence per row.

    ``generate`` accepts the adapter_train generator's ``messages``,
    ``max_context_tokens`` and ``max_new_tokens`` keywords. A failed call
    counts as zero and carries its error, rather than disappearing from the
    denominator. ``minimum=0`` is for small deterministic unit fixtures.
    """
    rows = (list(score_architect_cfv._probes()["format"])
            if probes is None else list(probes))
    _validate_probes(rows, minimum)
    results: list[dict[str, Any]] = []
    for row in rows:
        messages = [
            {"role": "system", "content": LOCAL_SYSTEM_PROMPT},
            {"role": "user", "content": row["prompt"]},
        ]
        error = None
        try:
            raw = str(generate(messages=messages,
                               max_context_tokens=MAX_CONTEXT_TOKENS,
                               max_new_tokens=LOCAL_MAX_NEW_TOKENS) or "")
        except Exception as exc:  # the failed case remains observable
            raw = ""
            error = f"{type(exc).__name__}: {exc}"
        command = _command_line(raw)
        # This is the same real preflight/working directory that adapter_eval
        # uses in score_architect_cfv, never its lenient no-preflight fallback.
        try:
            preflight = preflight_command(command, workspace="astra_workspace")
        except Exception as exc:
            preflight = PreflightResult(False, f"{type(exc).__name__}: {exc}")
        protocol_ok = _single_command_only(raw)
        benchmark_score = adapter_eval._command_format_score(raw, row)
        strict_score = benchmark_score if protocol_ok else 0.0
        results.append({
            "id": row["id"], "prompt": row["prompt"],
            "expected_verb": str(row.get("expect_verb") or "").upper(),
            "actual_verb": _verb(command), "raw": raw,
            "command": command, "protocol_ok": protocol_ok,
            "preflight": {"ok": bool(preflight.ok), "reason": preflight.reason,
                          "replacement": preflight.replacement,
                          "warnings": preflight.warnings},
            "benchmark_score": benchmark_score, "score": strict_score,
            "error": error,
            "probe_constraints": {
                key: row[key] for key in ("expect_compile", "require_substrings",
                                         "forbid_substrings") if key in row},
        })
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for result in results:
        groups[result["expected_verb"] or "UNSPECIFIED"].append(result)
    per_verb = {
        verb: {"n": len(group),
               "score": sum(item["score"] for item in group) / len(group),
               "full_valid": sum(item["score"] == 1.0 for item in group),
               "preflight_ok": sum(item["preflight"]["ok"] for item in group)}
        for verb, group in sorted(groups.items())
    }
    return {
        "protocol": {"system": LOCAL_SYSTEM_PROMPT,
                     "max_new_tokens": LOCAL_MAX_NEW_TOKENS,
                     "max_context_tokens": MAX_CONTEXT_TOKENS,
                     "temperature": "deterministic greedy; adapter_train does not sample",
                     "tools": []},
        "n": len(results),
        "command_format_validity": sum(item["score"] for item in results) / len(results),
        "benchmark_cfv": sum(item["benchmark_score"] for item in results) / len(results),
        "full_valid": sum(item["score"] == 1.0 for item in results),
        "per_verb": per_verb,
        "per_case": results,
    }


__all__ = ["LOCAL_SYSTEM_PROMPT", "LOCAL_MAX_NEW_TOKENS", "evaluate"]
