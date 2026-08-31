"""Insert CLS sleep replay at the start of every dream cycle."""
from __future__ import annotations

import py_compile
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "dream.py"

METHOD = '''
    def _cls_sleep_replay(self) -> None:
        """Sleep pattern: fade, do not forget; replay repeats into skill/fact."""
        try:
            v = getattr(self.brain, "vessel", None)
            if v is not None and hasattr(v, "consolidate"):
                msg = v.consolidate()
                log.info("[DREAM] CLS consolidate: " + str(msg)[:220])
        except Exception as _e:  # noqa: BLE001
            log.debug("[DREAM] CLS consolidate skipped: " + str(_e))
        try:
            import skills as _sk  # noqa: PLC0415
            _sk.fade()
            extra = _sk.replay(getattr(self.brain, "vessel", None))
            log.info("[DREAM] CLS skills: " + str(extra)[:220])
        except Exception as _e:  # noqa: BLE001
            log.debug("[DREAM] CLS skills skipped: " + str(_e))

'''

NEEDLE = "    def run_cycle(self) -> None:"
CALL_OLD = """        self.thermal_rest_phase()
        self.is_dreaming = True

        # ── Offline degraded mode"""
CALL_NEW = """        self.thermal_rest_phase()
        self.is_dreaming = True
        self._cls_sleep_replay()

        # ── Offline degraded mode"""


def main() -> int:
    src = PATH.read_text(encoding="utf-8")
    if "def _cls_sleep_replay" in src and "self._cls_sleep_replay()" in src:
        print("already patched")
        py_compile.compile(str(PATH), doraise=True)
        return 0
    if NEEDLE not in src or CALL_OLD not in src:
        raise SystemExit("needles missing")
    src = src.replace(NEEDLE, METHOD + NEEDLE, 1)
    src = src.replace(CALL_OLD, CALL_NEW, 1)
    PATH.write_text(src, encoding="utf-8")
    py_compile.compile(str(PATH), doraise=True)
    if "def run_cycle" not in PATH.read_text(encoding="utf-8"):
        raise SystemExit("integrity fail")
    print("CLS sleep replay in dream cycle; compile ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
