"""Discord may offer the file tools she already has, when Jasper turns that on.

ASTRA_FILE_DISCORD_TOOLS defaults off. read_document, list_inbox, and fetch_file
stay behind their own switches. The tools themselves are unchanged: path
containment, size and type limits, and public-IP fetch all stay in file_tools.
"""

from __future__ import annotations

import os

GATE = "ASTRA_FILE_DISCORD_TOOLS"
READ = "ASTRA_FILE_READ"
FETCH = "ASTRA_FILE_FETCH"
INBOX = "ASTRA_FILE_INBOX_DISCORD"
UPLOAD = "ASTRA_FILE_INBOX_UPLOAD"


def on(name: str) -> bool:
    return os.environ.get(name, "0").strip() == "1"


def discord_names() -> frozenset[str]:
    """Names to add to Discord's allowed set. Empty unless the gate and the tool's own switch are on."""
    if not on(GATE):
        return frozenset()
    names: set[str] = set()
    read_on = on(READ)
    fetch_on = on(FETCH)
    if read_on:
        names.add("read_document")
    if read_on or fetch_on or on(INBOX) or on(UPLOAD):
        names.add("list_inbox")
    if fetch_on:
        names.add("fetch_file")
    return frozenset(names)
