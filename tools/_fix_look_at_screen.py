"""Point look_at_screen at the shared ScreenEyes. Compile after."""
from __future__ import annotations

import py_compile
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "artificer.py"

OLD = '''        eyes = getattr(self, "screen_eyes", None)
        if eyes is None:
            eyes = _se.ScreenEyes()
            self.screen_eyes = eyes
        _bar = float(getattr(getattr(CONFIG, "project", None),
                             "watch_follow_still", 4.0) or 4.0)
        with self.lock:
            _view = eyes.snap_view(still_mean_bar=_bar, encode=True)
'''

NEW = '''        eyes = _se.shared()
        self.screen_eyes = eyes
        with self.lock:
            _view = eyes.snap_view(still_mean_bar=-1.0, encode=True)
'''


def main() -> int:
    src = PATH.read_text(encoding="utf-8")
    if "_se.shared()" in src and "still_mean_bar=-1.0" in src:
        print("already patched")
        py_compile.compile(str(PATH), doraise=True)
        return 0
    if OLD not in src:
        raise SystemExit("look_at_screen block not found")
    PATH.write_text(src.replace(OLD, NEW, 1), encoding="utf-8")
    py_compile.compile(str(PATH), doraise=True)
    print("patched look_at_screen; compile ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
