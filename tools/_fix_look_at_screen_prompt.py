"""Watch prompt: two sentences, 768 tok, optional pre-grabbed frame."""
from __future__ import annotations

import py_compile
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "artificer.py"

OLD = '''    def look_at_screen(self, mode: str = "WATCH") -> str:
        """Describe the window she is watching. Follow is cheaper than this."""
        try:
            import screen_eyes as _se  # noqa: PLC0415
        except Exception as _e:  # noqa: BLE001
            return "ERROR: I have no screen eyes (%s)." % _e
        eyes = _se.shared()
        self.screen_eyes = eyes
        with self.lock:
            _view = eyes.snap_view(still_mean_bar=-1.0, encode=True)
        if not _view.get("ok"):
            return "ERROR: I cannot see that window."
        if not _view.get("changed"):
            return "The screen has not changed."
        b64 = _view.get("b64")
        if not b64:
            return "ERROR: I cannot see that window."
        follow = _view.get("follow") or {}
        where = str(follow.get("where") or "centre")
        title = str(getattr(eyes, "title", "") or "the screen")
        prompt = (
            "This is a screen I am watching with Jasper (" + title + "). "
            "Motion is toward " + where + ". "
            "Two short sentences: what is on it now. Ordinary words. "
            "If it is a game or a video, name it if you can."
        )
        _vision = self.llm.vision(prompt, b64, max_tokens=512)
        return _vision
'''

NEW = '''    def look_at_screen(self, mode: str = "WATCH", view=None) -> str:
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
            "Look at this screenshot. Reply with TWO short sentences only. "
            "Name what is on the screen (video, game, or page) and what is "
            "happening in the picture. No preamble. Do not say okay, oh my "
            "god, or dude."
        )
        _vision = self.llm.vision(prompt, b64, max_tokens=768)
        return _vision
'''


def main() -> int:
    src = PATH.read_text(encoding="utf-8")
    if "max_tokens=768" in src and "view=None" in src and "Do not say okay" in src:
        print("already patched")
        py_compile.compile(str(PATH), doraise=True)
        return 0
    if OLD not in src:
        # 512 may already be 512 from last patch; try that needle
        old512 = OLD.replace("max_tokens=512", "max_tokens=512")
        if "max_tokens=512" in src:
            pass
        raise SystemExit("look_at_screen block not found")
    PATH.write_text(src.replace(OLD, NEW, 1), encoding="utf-8")
    py_compile.compile(str(PATH), doraise=True)
    print("look_at_screen prompt+768; compile ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
