"""Co-watch SAY/PICTURE prompt. HARD LIMIT 220 named in digits."""
from __future__ import annotations

import py_compile
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "artificer.py"

OLD = '''    def look_at_screen(self, mode: str = "WATCH", view=None,
                       prior=None, picture="") -> str:
'''
NEW = '''    def look_at_screen(self, mode: str = "WATCH", view=None,
                       prior=None, picture="", talk="") -> str:
'''

OLD2 = '''        if not prior:
            prompt = (
                "This is the FIRST look of one sitting. Two short sentences. "
                "HARD LIMIT: 220 characters. Name what this is (video, game, "
                "page) and what is happening now. No preamble. Do not say "
                "okay, oh my god, dude, or screenshot."
            )
        else:
            prev = " | ".join(prior[-4:])
            prompt = (
                "This is ONE sitting, not a new video. "
                "Picture so far: " + (pic or prev)[:300] + " "
                "I already said: " + prev[:500] + " "
                "Look at the NEW frame. If nothing important changed, reply "
                "exactly: SAME "
                "Else TWO short sentences, HARD LIMIT 220 characters: "
                "(1) only what is NEW or CHANGED — do not repeat the picture; "
                "(2) one-line picture of the whole sitting now. "
                "No preamble. Do not say screenshot, interface, okay, or dude."
            )
'''
NEW2 = '''        talk = str(talk or "").strip()
        cap = (
            "HARD LIMIT: 220 characters for SAY. "
            "Stop at a sentence end before 220. Do not go past 220. "
        )
        if not prior:
            prompt = (
                cap
                + "Jasper is watching WITH me. FIRST look of one sitting. "
                "Reply exactly in this shape:\\n"
                "SAY: <one sentence to Jasper about what this is now>\\n"
                "PICTURE: <one line sitting so far>\\n"
                "No preamble. Do not say okay, dude, screenshot, or interface."
            )
        else:
            prev = " | ".join(prior[-4:])
            prompt = (
                cap
                + "Jasper is watching WITH me. This is ONE sitting. "
                "Picture so far: " + (pic or prev)[:300] + " "
                + (("Recent talk: " + talk[:400] + " ") if talk else "")
                + "I already said: " + prev[:400] + " "
                "Look at the NEW frame. If nothing important changed, reply "
                "exactly: SAME "
                "Else reply exactly in this shape:\\n"
                "SAY: <one sentence to Jasper: only what is NEW. "
                "May end in one short question he would know.>\\n"
                "PICTURE: <one line of the whole sitting now>\\n"
                "Do not repeat the picture. Do not say screenshot or interface."
            )
'''


def main() -> int:
    src = PATH.read_text(encoding="utf-8")
    if "HARD LIMIT: 220 characters for SAY" in src and "talk=" in src:
        print("already patched")
        py_compile.compile(str(PATH), doraise=True)
        return 0
    if OLD not in src or OLD2 not in src:
        raise SystemExit("needles missing")
    src = src.replace(OLD, NEW, 1).replace(OLD2, NEW2, 1)
    PATH.write_text(src, encoding="utf-8")
    py_compile.compile(str(PATH), doraise=True)
    print("SAY/PICTURE prompt; compile ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
