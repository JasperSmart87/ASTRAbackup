"""Watch VL continues the sitting. Compile artificer.py after."""
from __future__ import annotations

import py_compile
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "artificer.py"

OLD = '''    def look_at_screen(self, mode: str = "WATCH", view=None) -> str:
        """Describe the window she is watching. Follow is cheaper than this."""
        try:
            import screen_eyes as _se  # noqa: PLC0415
        except Exception as _e:  # noqa: BLE001
            return "ERROR: I have no screen eyes (%s)." % _e
        eyes = _se.shared()
        self.screen_eyes = eyes
        _view = view if isinstance(view, dict) else None
        if _view is None:
            with self.lock:
                _view = eyes.snap_view(still_mean_bar=-1.0, encode=True)
        if not _view.get("ok"):
            return "ERROR: I cannot see that window."
        b64 = _view.get("b64")
        if not b64:
            return "ERROR: I cannot see that window."
        prompt = (
            "Look at this screenshot. Reply with TWO short sentences. "
            "HARD LIMIT: 220 characters. Stop at a sentence end before that. "
            "Name what is on the screen (video, game, or page) and what is "
            "happening in the picture. No preamble. Do not say okay, oh my "
            "god, or dude."
        )
        _vision = self.llm.vision(prompt, b64, max_tokens=768)
        return _vision
'''

NEW = '''    def look_at_screen(self, mode: str = "WATCH", view=None,
                       prior=None, picture="") -> str:
        """Describe the window she is watching. Follow is cheaper than this."""
        try:
            import screen_eyes as _se  # noqa: PLC0415
        except Exception as _e:  # noqa: BLE001
            return "ERROR: I have no screen eyes (%s)." % _e
        eyes = _se.shared()
        self.screen_eyes = eyes
        _view = view if isinstance(view, dict) else None
        if _view is None:
            with self.lock:
                _view = eyes.snap_view(still_mean_bar=-1.0, encode=True)
        if not _view.get("ok"):
            return "ERROR: I cannot see that window."
        b64 = _view.get("b64")
        if not b64:
            return "ERROR: I cannot see that window."
        prior = [str(p).strip() for p in (prior or []) if str(p).strip()]
        pic = str(picture or "").strip()
        if not prior:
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
        _vision = self.llm.vision(prompt, b64, max_tokens=768)
        return _vision
'''


def main() -> int:
    src = PATH.read_text(encoding="utf-8")
    if "If nothing important changed, reply" in src:
        print("already patched")
        py_compile.compile(str(PATH), doraise=True)
        return 0
    if OLD not in src:
        raise SystemExit("look_at_screen block not found")
    PATH.write_text(src.replace(OLD, NEW, 1), encoding="utf-8")
    py_compile.compile(str(PATH), doraise=True)
    print("watch narrative prompt; compile ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
