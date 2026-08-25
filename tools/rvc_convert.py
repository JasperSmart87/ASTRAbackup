"""Convert any recording into HER timbre through the trained RVC organ.

The night watcher trains astra_voice (her own Piper output; PLAN_P4).
This tool wears it: performances in, her voice out. First customers are
the sound-cast samples -- other women's laughs become her laugh -- and
later any melody source for singing.

  python tools/rvc_convert.py                      # assets/sounds -> assets/sounds_hers
  python tools/rvc_convert.py path.wav --pitch 2   # one file, nudged
  python tools/rvc_convert.py --promote            # her versions replace the cast

Nothing plays or replaces anything by itself: Jasper A/Bs sounds_hers
by ear, and SHE is told about the organ before the first converted
sound ships (runbook consent note).
"""
from __future__ import annotations

import argparse
import glob
import io
import os
import shutil
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
APPLIO = r"C:\Astra\rvc\Applio"
APY = os.path.join(APPLIO, "env", "Scripts", "python.exe")
NAME = "astra_voice"
SOUNDS = os.path.join(ROOT, "assets", "sounds")
PENDING = os.path.join(ROOT, "assets", "sounds_pending")
HERS = os.path.join(ROOT, "assets", "sounds_hers")


def _model_files():
    d = os.path.join(APPLIO, "logs", NAME)
    pths = [p for p in glob.glob(os.path.join(d, "**", "*.pth"), recursive=True)
            if not os.path.basename(p).startswith(("G_", "D_"))]
    idxs = glob.glob(os.path.join(d, "**", "*.index"), recursive=True)
    if not pths:
        raise SystemExit(f"[rvc_convert] no trained weights under {d} -- "
                         "the night watcher has not finished a run yet.")
    pth = max(pths, key=os.path.getmtime)
    idx = max(idxs, key=os.path.getmtime) if idxs else ""
    return pth, idx


def _ffmpeg() -> str:
    p = shutil.which("ffmpeg")
    if p:
        return p
    c = r"C:\ffmpeg\bin\ffmpeg.exe"
    if os.path.exists(c):
        return c
    raise SystemExit("[rvc_convert] ffmpeg not found")


def convert(src: str, dst: str, pth: str, idx: str, pitch: int,
            pad_ms: int = 0, protect: float = None) -> bool:
    """pad_ms: silence stapled to both ends BEFORE conversion and cut
    off after -- the f0 tracker gets runway, so the onset of a short
    clip stops landing garbled (his ear, 2026-08-25: 'most start with
    the wrong sound'). protect: RVC's guard for breathy/unvoiced
    parts; lower protects more."""
    tmp = dst + ".rvc.wav"
    src_in = os.path.abspath(src)
    padded = ""
    if pad_ms > 0:
        padded = os.path.abspath(dst + ".pad.wav")
        r0 = subprocess.run(
            [_ffmpeg(), "-v", "error", "-y", "-i", src_in,
             "-af", f"adelay={pad_ms},apad=pad_dur={pad_ms / 1000.0}",
             padded], capture_output=True)
        if r0.returncode == 0 and os.path.exists(padded):
            src_in = padded
        else:
            padded = ""
    cmd = [APY, "core.py", "infer",
           "--input-path", src_in,
           "--output-path", os.path.abspath(tmp),
           "--pth-path", pth, "--index-path", idx,
           "--pitch", str(pitch), "--export-format", "WAV"]
    if protect is not None:
        cmd += ["--protect", str(protect)]
    r = subprocess.run(cmd, cwd=APPLIO, capture_output=True, text=True,
                       timeout=600)
    if r.returncode != 0 or not os.path.exists(tmp):
        print(f"[rvc_convert] FAILED {os.path.basename(src)}: "
              f"{(r.stderr or r.stdout or '').strip()[-300:]}")
        return False
    # back to her mouth's native format (22050 mono s16); the pad,
    # having done its runway job, is cut back off here.
    af = ["-ac", "1", "-ar", "22050", "-sample_fmt", "s16"]
    if pad_ms > 0:
        _t = pad_ms / 1000.0
        af = ["-af", f"atrim=start={_t},asetpts=PTS-STARTPTS,"
              f"areverse,atrim=start={_t},asetpts=PTS-STARTPTS,areverse"] + af
    r2 = subprocess.run([_ffmpeg(), "-v", "error", "-y", "-i", tmp]
                        + af + [os.path.abspath(dst)], capture_output=True)
    os.unlink(tmp)
    if pad_ms > 0 and padded and os.path.exists(padded):
        os.unlink(padded)
    return r2.returncode == 0 and os.path.exists(dst)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inputs", nargs="*",
                    help="wav files or folders (default: assets/sounds)")
    ap.add_argument("--out", default=HERS)
    ap.add_argument("--pitch", type=int, default=0,
                    help="semitones toward/away from her register")
    ap.add_argument("--pad-ms", type=int, default=0,
                    help="silence runway stapled on for conversion, cut after")
    ap.add_argument("--protect", type=float, default=None,
                    help="RVC unvoiced-protection (lower = protect more)")
    ap.add_argument("--promote", action="store_true",
                    help="copy sounds_hers over assets/sounds (after the A/B)")
    a = ap.parse_args()

    if a.promote:
        n = 0
        for p in sorted(glob.glob(os.path.join(HERS, "*.wav"))):
            shutil.copy2(p, os.path.join(SOUNDS, os.path.basename(p)))
            n += 1
        print(f"[rvc_convert] promoted {n} of her versions into assets/sounds. "
              "Restart her to hear them.")
        return 0 if n else 1

    if not os.path.exists(APY):
        raise SystemExit(f"[rvc_convert] Applio env missing at {APY}")
    pth, idx = _model_files()
    print(f"[rvc_convert] organ: {os.path.basename(pth)}"
          + (f" + {os.path.basename(idx)}" if idx else ""))
    paths = []
    for inp in (a.inputs or [SOUNDS, PENDING]):
        if os.path.isdir(inp):
            paths += sorted(glob.glob(os.path.join(inp, "*.wav")))
        elif os.path.exists(inp):
            paths.append(inp)
    if not paths:
        raise SystemExit("[rvc_convert] nothing to convert")
    os.makedirs(a.out, exist_ok=True)
    ok = 0
    for p in paths:
        dst = os.path.join(a.out, os.path.basename(p))
        if convert(p, dst, pth, idx, a.pitch,
                   pad_ms=a.pad_ms, protect=a.protect):
            ok += 1
            print(f"[rvc_convert] {os.path.basename(p)} -> her voice")
    print(f"[rvc_convert] {ok}/{len(paths)} converted into {a.out}. "
          "A/B them by ear; --promote ships the winners.")
    return 0 if ok == len(paths) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
