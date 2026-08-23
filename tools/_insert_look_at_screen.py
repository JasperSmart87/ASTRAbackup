"""Surgical insert of look_at_screen into artificer.py. Compile after."""
from __future__ import annotations

import py_compile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "artificer.py"

METHOD = '''
    def look_at_screen(self, mode: str = "WATCH") -> str:
        """Describe the window she is watching. Follow is cheaper than this."""
        try:
            import screen_eyes as _se  # noqa: PLC0415
        except Exception as _e:  # noqa: BLE001
            return "ERROR: I have no screen eyes (%s)." % _e
        eyes = getattr(self, "screen_eyes", None)
        if eyes is None:
            eyes = _se.ScreenEyes()
            self.screen_eyes = eyes
        _bar = float(getattr(getattr(CONFIG, "project", None),
                             "watch_follow_still", 4.0) or 4.0)
        with self.lock:
            _view = eyes.snap_view(still_mean_bar=_bar, encode=True)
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
        _vision = self.llm.vision(prompt, b64, max_tokens=80)
        return _vision

'''

NEEDLE = '    def capture_video(self, filename="user_expression.mp4", duration=5) -> str:'


def main() -> int:
    src = PATH.read_text(encoding="utf-8")
    if "def look_at_screen" in src:
        print("look_at_screen already present")
        py_compile.compile(str(PATH), doraise=True)
        return 0
    if NEEDLE not in src:
        raise SystemExit("capture_video needle missing")
    PATH.write_text(src.replace(NEEDLE, METHOD + NEEDLE, 1), encoding="utf-8")
    py_compile.compile(str(PATH), doraise=True)
    check = PATH.read_text(encoding="utf-8")
    if "def capture_video" not in check or "def look_at_screen" not in check:
        raise SystemExit("insert failed integrity")
    print("inserted look_at_screen; compile ok; chars", len(check))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
