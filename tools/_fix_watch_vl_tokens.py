"""Raise look_at_screen vision budget. Compile after."""
from __future__ import annotations

import py_compile
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "artificer.py"
OLD = "        _vision = self.llm.vision(prompt, b64, max_tokens=80)"
NEW = "        _vision = self.llm.vision(prompt, b64, max_tokens=512)"


def main() -> int:
    src = PATH.read_text(encoding="utf-8")
    if OLD not in src:
        if NEW in src:
            print("already patched")
            py_compile.compile(str(PATH), doraise=True)
            return 0
        raise SystemExit("vision call needle missing")
    PATH.write_text(src.replace(OLD, NEW, 1), encoding="utf-8")
    py_compile.compile(str(PATH), doraise=True)
    print("look_at_screen max_tokens=512; compile ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
