"""Patch dialogue_context.py so Discord can offer the file tools.

The live module is not in this checkout. This rewrites direct membership
tests against _REMOTE_TOOLS and leaves every other line alone. Run it on
the live file; it refuses a file that has no _REMOTE_TOOLS, and a file
that was already patched.
"""

from __future__ import annotations

import ast
import hashlib
import sys
from pathlib import Path

HELPER = (
    "\n\ndef _file_discord_names():\n"
    "    \"\"\"ASTRA_FILE_DISCORD_TOOLS: names her file switches already allow, else empty.\"\"\"\n"
    "    import discord_file_tools as _dft\n"
    "    return _dft.discord_names()\n"
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _insert_helper(text: str) -> str:
    lines = text.splitlines(keepends=True)
    start = None
    for index, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped.startswith("#"):
            continue
        if "_REMOTE_TOOLS" in line and "=" in line:
            start = index
            break
    if start is None:
        raise SystemExit("dialogue_context.py has no _REMOTE_TOOLS assignment")
    depth = 0
    end = start
    for index in range(start, len(lines)):
        depth += lines[index].count("(") + lines[index].count("{") + lines[index].count("[")
        depth -= lines[index].count(")") + lines[index].count("}") + lines[index].count("]")
        end = index
        if depth <= 0:
            break
    lines.insert(end + 1, HELPER)
    return "".join(lines)


def apply_text(text: str) -> str:
    if "_REMOTE_TOOLS" not in text:
        raise SystemExit("dialogue_context.py has no _REMOTE_TOOLS; refusing to patch")
    if "_file_discord_names" in text:
        raise SystemExit("dialogue_context.py already has the Discord file-tool patch")
    if "in _REMOTE_TOOLS" not in text:
        raise SystemExit("dialogue_context.py does not test membership of _REMOTE_TOOLS")
    text = text.replace("not in _REMOTE_TOOLS", "not in (_REMOTE_TOOLS | _file_discord_names())")
    text = text.replace("in _REMOTE_TOOLS", "in (_REMOTE_TOOLS | _file_discord_names())")
    text = _insert_helper(text)
    ast.parse(text)
    return text


def apply_file(path: Path) -> dict[str, str]:
    data = path.read_bytes()
    before = _sha(data)
    patched = apply_text(data.decode("utf-8"))
    blob = patched.encode("utf-8")
    path.write_bytes(blob)
    return {"preimage_sha256": before, "target_sha256": _sha(blob)}


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        raise SystemExit("usage: apply_discord_file_tools.py PATH/dialogue_context.py")
    result = apply_file(Path(argv[0]))
    print(result["preimage_sha256"])
    print(result["target_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
