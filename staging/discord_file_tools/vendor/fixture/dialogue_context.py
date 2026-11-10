"""Stand-in for tests. The live dialogue_context.py is not in this checkout.

Discord is limited to _REMOTE_TOOLS. filter_schema and require_tool both use
that set. The Windows applier rewrites those membership tests on the live file.
"""

from __future__ import annotations

import os

_REMOTE_TOOLS = frozenset({
    "search",
    "search_actions",
    "read_memory",
    "read_exchange",
    "web_search",
    "read_url",
    "discord",
    "discord_voice",
    "discord_voice_leave",
    "calculate",
    "read_body",
})


def is_discord() -> bool:
    return os.environ.get("ASTRA_DIALOGUE_DISCORD", "0").strip() == "1"


def _name(tool) -> str:
    if isinstance(tool, dict):
        function = tool.get("function") or {}
        return str(function.get("name") or tool.get("name") or "")
    return ""


def filter_schema(schema):
    if not is_discord():
        return list(schema or [])
    return [tool for tool in (schema or []) if _name(tool) in _REMOTE_TOOLS]


def require_tool(name: str) -> None:
    if is_discord() and name not in _REMOTE_TOOLS:
        raise ValueError(f"{name} is not available on Discord.")
