"""HOTFIX: faces-first SEE (use face_recognition-master) without CUDA thrash.

Log 2026-08-03: every SEE unloads 7B architect, loads VL, frees VL, then
architect reload fails with poisoned CUDA → neural link offline 40 cycles.
face_recognition (CPU dlib) already knows Jasper/Chrissy — use it without
evicting the architect when she is resident.
"""
from __future__ import annotations

import py_compile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def patch_look_at_room() -> None:
    p = ROOT / "artificer.py"
    t = p.read_text(encoding="utf-8")
    start = t.find("    def look_at_room(self")
    if start < 0:
        raise SystemExit("look_at_room not found")
    end = t.find("\n    def capture_video", start)
    if end < 0:
        raise SystemExit("capture_video after look_at_room not found")
    new = '''    def look_at_room(self, mode: str = "LOOK") -> str:
        with self.lock:
            base64_img = self.eyes.snap_photo()
        if not base64_img:
            return "ERROR: Could not access the optical sensor. I am currently blind."
        log.info(f"Routing optics to Visual Cortex (mode: {mode})…")
        # face_recognition-master (CPU dlib) — WHO is present / looking at her.
        # Works without torch / without unloading the architect.
        _face_line = ""
        try:
            import astra_faces as _af
            _face_line = _af.describe_b64(base64_img)
        except Exception as _fe:  # noqa: BLE001
            log.debug(f"face reading skipped: {_fe}")
        if _face_line:
            log.info(f"[FACES] {_face_line}")

        # HOTFIX 2026-08-03: skip local VL when 7B architect is resident on GPU.
        # Unload→VL→reload poisons CUDA on ~8GB (log: neural link offline 40x).
        # Env overrides:
        #   ASTRA_SEE_FACES_ONLY=1  always faces-only
        #   ASTRA_SEE_FORCE_VL=1    always run VL (old behaviour)
        import os as _os
        force_vl = _os.environ.get("ASTRA_SEE_FORCE_VL", "0") == "1"
        faces_only = _os.environ.get("ASTRA_SEE_FACES_ONLY", "0") == "1"
        architect_resident = False
        if not force_vl:
            try:
                import local_architect as _la
                _inst = getattr(_la.LocalArchitect, "_instance", None)
                architect_resident = bool(
                    _inst is not None and getattr(_inst, "_model", None) is not None
                )
            except Exception:
                architect_resident = False
        if faces_only or (architect_resident and not force_vl):
            if _face_line:
                return (
                    f"{_face_line} Ambient: faces-only SEE "
                    f"(VL skipped — keep neural link on GPU)."
                )
            # No face: still avoid VL thrash when architect is hot.
            if architect_resident and not force_vl:
                return (
                    "No known face in view. Ambient: faces-only SEE "
                    "(VL skipped — keep neural link on GPU)."
                )

        prompt = ("Describe the specific object centered in this image in high detail."
                  if mode == "LOOK" else
                  "Describe the ambient environment and mood of this room.")
        _vision = self.llm.vision(prompt, base64_img)
        if _face_line:
            return f"{_face_line} {_vision}"
        return _vision
'''
    t = t[:start] + new + t[end:]
    p.write_text(t, encoding="utf-8")
    print("OK artificer look_at_room")


def patch_architect_poison_backoff() -> None:
    """Longer backoff after CUDA poison so we do not spin-load forever."""
    p = ROOT / "local_architect.py"
    t = p.read_text(encoding="utf-8")
    old = '''                    self._retry_after = _t.time() + float(
                        os.environ.get("ASTRA_ARCHITECT_RETRY_S", "20")
                    )'''
    new = '''                    # HOTFIX 2026-08-03: poisoned CUDA needs process recycle;
                    # do not hammer reload every 20s (log: offline 40 cycles).
                    self._retry_after = _t.time() + float(
                        os.environ.get("ASTRA_ARCHITECT_RETRY_S", "120")
                    )'''
    if old not in t:
        print("WARN architect backoff block missing (skip)")
    else:
        p.write_text(t.replace(old, new, 1), encoding="utf-8")
        print("OK architect poison backoff 120s")


def main() -> None:
    import os
    os.chdir(ROOT)
    patch_look_at_room()
    patch_architect_poison_backoff()
    py_compile.compile(str(ROOT / "artificer.py"), doraise=True)
    py_compile.compile(str(ROOT / "local_architect.py"), doraise=True)
    print("ALL OK")


if __name__ == "__main__":
    main()
