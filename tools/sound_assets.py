"""Build her picked vocal samples into assets/sounds (Jasper's ear, 2026-08-24).

He auditioned Pixabay candidates and picked eleven recordings; three
(the hmms and two gasps) he approved ONLY in her voice, so they stage
in the pending lane for the RVC organ. This turns the raw
MP3s in assets/sounds_raw into clean variant WAVs the mouth's sound
organ loads first, recipes remaining the fallback:

  decode (ffmpeg) -> 22050 Hz mono -> split on internal silences ->
  trim edges -> cap length -> fade edges -> normalize peak -> write
  assets/sounds/<sound>_<n>.wav + README.md provenance.

Rerunnable: wipes and rebuilds assets/sounds/*.wav each time.
"""
from __future__ import annotations

import glob
import io
import os
import shutil
import subprocess
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
RAW = os.path.join(ROOT, "assets", "sounds_raw")
OUT = os.path.join(ROOT, "assets", "sounds")
PENDING = os.path.join(ROOT, "assets", "sounds_pending")
SR = 22050
PEAK = 0.65          # near her speech level, clear of clipping
SIL_FRAME_S = 0.02   # rms frame
SIL_GAP_S = 0.30     # a silence this long separates variants
MIN_SEG_S = 0.22
MAX_SEG_S = 2.60     # a laugh mid-conversation should not run 9 s
PAD_S = 0.06
MAX_VARIANTS = 10    # per raw file

# The her-voice gate is LIFTED (Jasper, 2026-08-25 morning): after the
# RVC and built rounds, "the rest just use the originals, they frankly
# sound better." Originals ship for everything; his two locked
# her-voice picks live in assets/sounds_certified/cast and overlay the
# build below. Nothing stages in pending any more.
RVC_ONLY = set()

# raw file -> (sound name, pixabay page, credit)
SOURCES = {
    "hmm_various.mp3": (
        "hmm",
        "https://pixabay.com/sound-effects/people-hmms-various-1-7175/",
        "freesound_community"),
    "gasp_surprised_set.mp3": (
        "gasp",
        "https://pixabay.com/sound-effects/people-surprised-gasps-104925/",
        "freesound_community"),
    "gasp_high_pitched.mp3": (
        "gasp",
        "https://pixabay.com/sound-effects/people-high-pitched-gasp-95671/",
        "freesound_community"),
    "laugh_adult_woman_4.mp3": (
        "laugh",
        "https://pixabay.com/sound-effects/film-special-effects-laughing-adult-woman-4-204979/",
        "floraphonic"),
    "laugh_chuckle_9ver.mp3": (
        "laugh",
        "https://pixabay.com/sound-effects/people-woman-chuckle-9-ver-275697/",
        "FreeEverythingxx"),
    "laugh_sweet_young.mp3": (
        "laugh",
        "https://pixabay.com/sound-effects/people-sweet-young-woman-laugh-507760/",
        "u_i2qs5hn9ii"),
    "giggle_girl_chuckle.mp3": (
        "giggle",
        "https://pixabay.com/sound-effects/people-girl-chucklewav-14669/",
        "freesound_community"),
    "sigh_female.mp3": (
        "sigh",
        "https://pixabay.com/sound-effects/people-female-sigh-450446/",
        "Dragon-Studio"),
    "sigh_woman.mp3": (
        "sigh",
        "https://pixabay.com/sound-effects/people-woman-sigh-101931/",
        "freesound_community"),
    "sigh_heavy.mp3": (
        "sigh",
        "https://pixabay.com/sound-effects/people-heavy-sigh-85988/",
        "freesound_community"),
    "gasp_shock_female.mp3": (
        "gasp",
        "https://pixabay.com/sound-effects/people-shock-gasp-female-383751/",
        "UNIVERSFIELD"),
}


def _ffmpeg() -> str:
    p = shutil.which("ffmpeg")
    if p:
        return p
    for c in (r"C:\ffmpeg\bin\ffmpeg.exe", "/c/ffmpeg/bin/ffmpeg"):
        if os.path.exists(c):
            return c
    raise SystemExit("[sound_assets] ffmpeg not found")


def _decode(path: str) -> np.ndarray:
    """mp3 -> float32 mono at SR via ffmpeg stdout pipe."""
    cmd = [_ffmpeg(), "-v", "error", "-i", path, "-ac", "1",
           "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def split_segments(x: np.ndarray, sr: int = SR):
    """Cut a take into voiced segments on internal silences.

    Pure function so the test suite can feed it synthetic bursts.
    """
    if x.size == 0:
        return []
    frame = max(1, int(sr * SIL_FRAME_S))
    nfr = x.size // frame
    if nfr == 0:
        return []
    rms = np.sqrt(np.mean(
        x[:nfr * frame].reshape(nfr, frame) ** 2, axis=1))
    thresh = max(0.005, float(rms.max()) * 0.08)
    voiced = rms > thresh
    gap_frames = max(1, int(SIL_GAP_S / SIL_FRAME_S))
    segs, start, quiet = [], None, 0
    for i, v in enumerate(voiced):
        if v:
            if start is None:
                start = i
            quiet = 0
        elif start is not None:
            quiet += 1
            if quiet >= gap_frames:
                segs.append((start, i - quiet + 1))
                start, quiet = None, 0
    if start is not None:
        segs.append((start, int(voiced.size)))
    pad = int(sr * PAD_S)
    out = []
    for a, b in segs:
        s = max(0, a * frame - pad)
        e = min(x.size, b * frame + pad)
        seg = x[s:e]
        if seg.size / sr < MIN_SEG_S:
            continue
        if seg.size / sr > MAX_SEG_S:
            seg = seg[:int(sr * MAX_SEG_S)]
        out.append(seg.copy())
    return out


def _finish(seg: np.ndarray, sr: int = SR) -> np.ndarray:
    """Fade the edges, normalize the peak."""
    seg = seg.astype(np.float32)
    fi, fo = int(sr * 0.008), int(sr * 0.03)
    if seg.size > fi + fo:
        seg[:fi] *= np.linspace(0.0, 1.0, fi, dtype=np.float32)
        seg[-fo:] *= np.linspace(1.0, 0.0, fo, dtype=np.float32)
    peak = float(np.abs(seg).max() or 1.0)
    return seg * (PEAK / peak)


def _write_wav(path: str, x: np.ndarray, sr: int = SR) -> None:
    import wave
    with wave.open(path, "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(sr)
        fh.writeframes((np.clip(x, -1, 1) * 32767.0).astype(np.int16).tobytes())


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(PENDING, exist_ok=True)
    for d in (OUT, PENDING):
        for old in glob.glob(os.path.join(d, "*.wav")):
            os.unlink(old)
    counts: dict[str, int] = {}
    lines = [
        "# Her sound library",
        "",
        "Real recordings, picked by Jasper's ear (2026-08-24) from Pixabay",
        "candidates. Files are decoded to 22050 Hz mono,",
        "split into variants on internal silences, faded, and",
        f"peak-normalized to {PEAK}. The mouth's sound organ loads",
        "`<sound>_<n>.wav` first and falls back to built recipes.",
        "",
        "License: Pixabay Content License (free use, modification allowed,",
        "no attribution required -- credited anyway). Rebuild with",
        "`python tools/sound_assets.py` from assets/sounds_raw.",
        "",
        "Sources marked PENDING stage in assets/sounds_pending (the mouth",
        "never reads it) and join the cast only via tools/rvc_convert.py",
        "+ the A/B. NOTE: rebuilding after an RVC promotion overwrites",
        "her-voice files with the original voices -- rerun rvc_convert",
        "and --promote after any rebuild.",
        "",
    ]
    for fname, (sound, url, credit) in SOURCES.items():
        src = os.path.join(RAW, fname)
        if not os.path.exists(src):
            print(f"[sound_assets] MISSING {fname}")
            continue
        x = _decode(src)
        segs = split_segments(x)[:MAX_VARIANTS]
        if not segs:
            print(f"[sound_assets] {fname}: no voiced segments")
            continue
        dest = PENDING if fname in RVC_ONLY else OUT
        kept = []
        for seg in segs:
            counts[sound] = counts.get(sound, 0) + 1
            name = f"{sound}_{counts[sound]}.wav"
            _write_wav(os.path.join(dest, name), _finish(seg))
            kept.append((name, seg.size / SR))
        lane = " [PENDING: arrives only as her voice]" if fname in RVC_ONLY else ""
        lines.append(f"- **{fname}** ({credit}){lane} -> " + ", ".join(
            f"{n} ({d:.2f}s)" for n, d in kept))
        lines.append(f"  <{url}>")
        print(f"[sound_assets] {fname}: {len(kept)} variant(s) "
              + ", ".join(f"{d:.2f}s" for _, d in kept))
    # banished variants stay banished across rebuilds: one filename per
    # line in assets/sounds_certified/EXCLUDE.txt (his ear names them
    # from the [SOUND] log line).
    _exc = os.path.join(ROOT, "assets", "sounds_certified", "EXCLUDE.txt")
    if os.path.exists(_exc):
        for ln in io.open(_exc, encoding="utf-8-sig").read().splitlines():
            ln = ln.strip()
            tgt = os.path.join(OUT, ln)
            if ln and os.path.exists(tgt):
                os.unlink(tgt)
                lines.append(f"- {ln} -- BANISHED (EXCLUDE.txt)")
                print(f"[sound_assets] banished: {ln}")
    # his locked choices overlay whatever was just built: certified
    # files are frozen ground and always win (2026-08-25).
    cert_cast = os.path.join(ROOT, "assets", "sounds_certified", "cast")
    if os.path.isdir(cert_cast):
        for cf in sorted(glob.glob(os.path.join(cert_cast, "*.wav"))):
            shutil.copy2(cf, os.path.join(OUT, os.path.basename(cf)))
            lines.append(f"- **{os.path.basename(cf)}** -- CERTIFIED "
                         "(his locked her-voice pick; overlays the build)")
            print(f"[sound_assets] certified overlay: {os.path.basename(cf)}")
    io.open(os.path.join(OUT, "README.md"), "w", encoding="utf-8",
            newline="\n").write("\n".join(lines) + "\n")
    print(f"[sound_assets] library: " + ", ".join(
        f"{k} x{v}" for k, v in sorted(counts.items())))
    return 0 if counts else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
