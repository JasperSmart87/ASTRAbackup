"""Put a character budget in the watch vision prompt."""
from __future__ import annotations

import py_compile
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "artificer.py"
OLD = '''        prompt = (
            "Look at this screenshot. Reply with TWO short sentences only. "
            "Name what is on the screen (video, game, or page) and what is "
            "happening in the picture. No preamble. Do not say okay, oh my "
            "god, or dude."
        )
'''
NEW = '''        prompt = (
            "Look at this screenshot. Reply with TWO short sentences. "
            "HARD LIMIT: 220 characters. Stop at a sentence end before that. "
            "Name what is on the screen (video, game, or page) and what is "
            "happening in the picture. No preamble. Do not say okay, oh my "
            "god, or dude."
        )
'''


def main() -> int:
    src = PATH.read_text(encoding="utf-8")
    if "HARD LIMIT: 220 characters" in src:
        print("already patched")
        py_compile.compile(str(PATH), doraise=True)
        return 0
    if OLD not in src:
        raise SystemExit("watch prompt needle missing")
    PATH.write_text(src.replace(OLD, NEW, 1), encoding="utf-8")
    py_compile.compile(str(PATH), doraise=True)
    print("watch prompt has 220 char budget; compile ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
