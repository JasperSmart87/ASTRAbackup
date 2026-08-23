"""Anchor SAY to the frame. Humour after the fact. Compile artificer."""
from __future__ import annotations

import py_compile
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "artificer.py"
OLD = '''                "SAY: <one sentence to Jasper: only what is NEW. "
                "May end in one short question he would know.>\\n"
                "PICTURE: <one line of the whole sitting now>\\n"
                "Do not repeat the picture. Do not say screenshot or interface."
'''
NEW = '''                "SAY: <name what is on THIS frame first, then humour about "
                "THAT, not a leftover joke. One question only if it is about "
                "this frame.>\\n"
                "PICTURE: <one line of the whole sitting now>\\n"
                "Do not repeat the picture. Do not say screenshot or interface. "
                "Humour is welcome. The first clause must match the frame."
'''
OLD1 = '''                "SAY: <one sentence to Jasper about what this is now>\\n"
                "PICTURE: <one line sitting so far>\\n"
                "No preamble. Do not say okay, dude, screenshot, or interface."
'''
NEW1 = '''                "SAY: <name what is on THIS frame first, humour after if you "
                "want, about this frame.>\\n"
                "PICTURE: <one line sitting so far>\\n"
                "No preamble. Do not say okay, dude, screenshot, or interface. "
                "Humour is welcome. The first clause must match the frame."
'''


def main() -> int:
    src = PATH.read_text(encoding="utf-8")
    if "The first clause must match the frame" in src:
        print("already patched")
        py_compile.compile(str(PATH), doraise=True)
        return 0
    if OLD not in src or OLD1 not in src:
        raise SystemExit("needles missing")
    PATH.write_text(src.replace(OLD1, NEW1, 1).replace(OLD, NEW, 1), encoding="utf-8")
    py_compile.compile(str(PATH), doraise=True)
    print("anchored humour prompt; compile ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
