"""Optional raw-answer capture. Disabled unless ASTRA_CAPTURE_RAW_ANSWERS is exactly \"1\".

A hash of the prompt is not enough to replay a cycle. When the switch is on
and ASTRA_RAW_ANSWER_PATH names a file, one JSON object is appended with the
full prompt, system text, raw answer, tool calls, temperatures and the
call-time flags. No path is chosen by default: an enabled switch with an
empty path raises and writes nothing.
"""

from __future__ import annotations

import hashlib
import json
import os
from typing import Any

from astra_recovery.flags import CALL_TIME_FLAGS, IMPORT_TIME_FLAGS


def capture_enabled() -> bool:
    return os.environ.get("ASTRA_CAPTURE_RAW_ANSWERS", "").strip() == "1"


def _sha256(text: str | None) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _tools(tool_calls: Any) -> Any:
    if tool_calls is None:
        return None
    out = []
    for call in tool_calls:
        if isinstance(call, dict):
            out.append(call)
            continue
        function = getattr(call, "function", None)
        name = getattr(function, "name", None) if function is not None else None
        arguments = getattr(function, "arguments", None) if function is not None else None
        if name is None and isinstance(function, dict):
            name = function.get("name")
            arguments = function.get("arguments")
        out.append({"name": name, "arguments": arguments, "repr": repr(call)})
    return out


def _flag_snapshot() -> dict[str, str | None]:
    keys = CALL_TIME_FLAGS + IMPORT_TIME_FLAGS
    return {key: os.environ.get(key) for key in keys}


def capture_raw_answer(
    *,
    raw_response: str,
    prompt: str,
    system: str,
    temperature: Any,
    max_tokens: Any,
    tool_calls: Any = None,
    tools: Any = None,
    request_kind: str = "",
    unfitted_prompt: str | None = None,
    path: str | None = None,
) -> str | None:
    """Append one replayable record, or return None when the switch is off.

    ``prompt`` is the user text actually handed to the model after fitting.
    ``unfitted_prompt`` is the step prompt before that fit, kept so a trim
    is visible. ``tools`` is the schema list sent with a native tool call.
    Replay resends ``prompt``, ``system``, and ``tools``. A hash is not enough.
    """
    if not capture_enabled():
        return None
    target = (path if path is not None else os.environ.get("ASTRA_RAW_ANSWER_PATH", "")).strip()
    if not target:
        raise RuntimeError(
            "ASTRA_CAPTURE_RAW_ANSWERS is 1 but ASTRA_RAW_ANSWER_PATH is empty; "
            "refusing to choose a default file"
        )
    kind = request_kind or ("tools" if tools else "prose")
    record = {
        "raw_response": raw_response,
        "prompt": prompt,
        "unfitted_prompt": unfitted_prompt,
        "system": system,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "tools": tools,
        "request_kind": kind,
        "tool_calls": _tools(tool_calls),
        "flags": _flag_snapshot(),
        "prompt_sha256": _sha256(prompt),
        "system_sha256": _sha256(system),
        "raw_sha256": _sha256(raw_response),
        "replayable": isinstance(prompt, str) and bool(prompt),
        "note": (
            "prompt is the fitted user text that was sent; unfitted_prompt is the "
            "step prompt before fitting; tools is the schema list sent with a "
            "native tool call. Hashes alone are not replayable."
        ),
    }
    parent = os.path.dirname(os.path.abspath(target))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(target, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    return target
