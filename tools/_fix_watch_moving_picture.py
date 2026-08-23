"""Surgical prompt patch: narrate the moving picture, not chrome."""
from __future__ import annotations

import os
import py_compile
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "artificer.py")

OLD1 = (
    '                + "Jasper is watching WITH me. FIRST look of one sitting. "\n'
    '                "Reply exactly in this shape:\\n"\n'
)
NEW1 = (
    '                + "Jasper is watching WITH me. FIRST look of one sitting. "\n'
    '                "Look at the moving picture (faces, action, on-screen words "\n'
    '                "in the video). Ignore tabs, the search bar, and the URL. "\n'
    '                "Reply exactly in this shape:\\n"\n'
)

OLD2 = (
    '                "Look at the NEW frame. If nothing important changed, reply "\n'
)
NEW2 = (
    '                "Look at the NEW frame, the moving picture not the search bar. "\n'
    '                "If nothing important changed, reply "\n'
)


def main() -> int:
    with open(PATH, encoding="utf-8") as fh:
        src = fh.read()
    n = len(src)
    if OLD1 not in src:
        print("OLD1 missing", file=sys.stderr)
        return 2
    if OLD2 not in src:
        print("OLD2 missing", file=sys.stderr)
        return 3
    src = src.replace(OLD1, NEW1, 1)
    src = src.replace(OLD2, NEW2, 1)
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(src)
    os.replace(tmp, PATH)
    py_compile.compile(PATH, doraise=True)
    with open(PATH, encoding="utf-8") as fh:
        check = fh.read()
    if "moving picture" not in check or "search bar" not in check:
        print("prompt strings missing after write", file=sys.stderr)
        return 4
    print("patched look_at_screen; compile ok; chars", n, "->", len(check))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
