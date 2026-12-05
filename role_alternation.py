"""Role alternation for the chat template (ASTRA_ROLE_ALTERNATE, 2026-10-08).

Pure helper used by llm.LLMClient.query_tools right before the LM Studio
tools call. Kept in its own module so the call site can import it locally,
like token_account and persona_context_capture, and stays usable when a test
runs query_tools on its own.
"""
from __future__ import annotations

import logging
import os

_log = logging.getLogger(__name__)


def alternate_roles(messages):
    """ASTRA_ROLE_ALTERNATE (2026-10-08, default on; 0 sends the list untouched).
    LM Studio's chat template for the served model raises "After the optional
    system message, conversation roles must alternate user and assistant roles
    except for tool calls and results", and the whole turn fails (bc5c13d1 at
    11:24 on 8 Oct; the overnight "engine 500" 400s). The autonomous loop can
    hand it two user turns in a row: memory_agent appends a decision nudge as a
    user message, then odysseus_evidence._groups appends the current request
    again as a second user message because the last user message is no longer
    the request. This merges consecutive user messages (and consecutive plain
    assistant messages) into one and turns a system message after the first
    position into user text. An assistant turn with no text and no tool calls
    (the template rejects None, '' and []) is sent as a single space, which
    says nothing, and a user turn that follows tool results while the last
    counted turn is already a user turn joins that user turn (2026-10-08
    follow-up). Apart from folding a plain assistant turn into the tool-call
    turn right after it, every change is to a shape the template rejects.
    Assistant messages with tool_calls are never
    merged into anything or moved, and tool results are never touched, so
    every call and result pair stays intact. Nothing is invented: no message
    is added and no text is dropped. Returns (messages, number_of_changes)."""
    if os.environ.get("ASTRA_ROLE_ALTERNATE", "1") == "0":
        return messages, 0

    def _text(content):
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(str(c.get("text", "")) if isinstance(c, dict) else str(c) for c in content)
        return "" if content is None else str(content)

    def _parts(content):
        if isinstance(content, list):
            return list(content)
        return [{"type": "text", "text": _text(content)}]

    def _join(first, second):
        if isinstance(first, list) or isinstance(second, list):
            return _parts(first) + _parts(second)
        first, second = _text(first), _text(second)
        if not second.strip():
            return first
        if not first.strip():
            return second
        return first + "\n\n" + second

    def _last_counted(rows):
        # the template's alternation check counts user turns and assistant turns without tool calls only
        for at in range(len(rows) - 1, -1, -1):
            row = rows[at]
            if isinstance(row, dict) and (row.get("role") == "user" or
                                          (row.get("role") == "assistant" and not row.get("tool_calls"))):
                return at
        return None

    out, changes = [], 0
    for index, message in enumerate(messages or []):
        if not isinstance(message, dict):
            out.append(message)
            continue
        role = message.get("role")
        if role == "system" and index > 0:
            message = {"role": "user", "content": _text(message.get("content"))}
            role = "user"
            changes += 1
        if role == "assistant" and not message.get("tool_calls"):
            content = message.get("content")
            if content is None or content == "" or (isinstance(content, list) and not content):
                message = {**message, "content": " "}
                changes += 1
        previous = out[-1] if out and isinstance(out[-1], dict) else None
        if (previous is not None and role in ("user", "assistant")
                and previous.get("role") == role and not previous.get("tool_calls")):
            # the later message keeps its own keys (tool_calls included); only
            # the earlier plain text is carried in front of its content
            out[-1] = {**message, "content": _join(previous.get("content"), message.get("content"))}
            changes += 1
            continue
        counted = _last_counted(out)
        if (role == "user" and previous is not None and previous.get("role") == "tool"
                and counted is not None and out[counted].get("role") == "user"):
            # 2026-10-08 follow-up: a user turn straight after tool results, with no assistant text since the last
            # user turn, is a second user turn in a row to the template. odysseus_evidence._groups puts the current
            # request there whenever the latest user turn is a note, so the round after a note and a tool call
            # failed too. Its text joins that earlier user turn; the tool calls and results stay where they are.
            out[counted] = {**out[counted], "content": _join(out[counted].get("content"), message.get("content"))}
            changes += 1
            continue
        out.append(message)
    out, extra = _enforce_alternation(out, _join, _text)
    return out, changes + extra


def _enforce_alternation(rows, join, text):
    """ASTRA_ROLE_ALT_ENFORCE (2026-10-12, default on; 0 skips this pass).
    Final check that mirrors the Ministral 3 template exactly: after the
    optional first system message, user turns and assistant turns without tool
    calls must alternate, starting with a user turn. The pass above never
    caught a counted assistant turn with no counted user turn before it, which
    is how a solo activity turn opens (system, assistant tool call, tool result,
    assistant text, ...): the template rejected it at 19:08:50 on 12 Oct.
    Such an opening assistant turn becomes a user turn whose text is labelled
    as her own earlier words; any later counted turn with the same role as the
    last counted turn joins that turn. Tool calls and tool results are never
    touched or moved. No text is dropped, and every change is logged."""
    if os.environ.get("ASTRA_ROLE_ALT_ENFORCE", "1") == "0":
        return rows, 0
    start = 1 if rows and isinstance(rows[0], dict) and rows[0].get("role") == "system" else 0
    out, changes, last = list(rows[:start]), 0, None
    for message in rows[start:]:
        counted = isinstance(message, dict) and (
            message.get("role") == "user" or (message.get("role") == "assistant" and not message.get("tool_calls")))
        if not counted:
            out.append(message)
            continue
        is_user = message.get("role") == "user"
        expect_user = last is None or out[last].get("role") == "assistant"
        if is_user == expect_user:
            out.append(message)
            last = len(out) - 1
            continue
        changes += 1
        if last is None:
            body = message.get("content")
            label = "[My own earlier words:]"
            content = [{"type": "text", "text": label}] + list(body) if isinstance(body, list) else label + " " + text(body)
            out.append({"role": "user", "content": content})
            last = len(out) - 1
            _log.warning("[LLM] role alternation: opening assistant turn (%d chars) sent as a labelled user turn",
                         len(text(body)))
            continue
        out[last] = {**out[last], "content": join(out[last].get("content"), message.get("content"))}
        _log.warning("[LLM] role alternation: %s turn (%d chars) merged into the previous %s turn across tool results",
                     message.get("role"), len(text(message.get("content"))), out[last].get("role"))
    return out, changes
