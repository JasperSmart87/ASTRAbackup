"""Performance capture, not voice transfer: the rhythm IS the laugh.

RVC hallucinated consonants onto every voiced burst (his ear,
2026-08-25: 'tha tha tha', 'sha sha sha' -- speech-trained content
encoders snap laugh pulses to phonemes). So voiced sounds go the other
way: capture each real recording's PERFORMANCE -- pulse onsets,
durations, accents, relative pitch contour -- and let the renderer
rebuild it from her own Piper syllables.

Runs under the Applio env (librosa). Writes assets/rhythms/<name>.json.
"""
import glob
import json
import os
import sys

import librosa
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "rhythms")
SOURCES = ["assets/sounds", "assets/sounds_pending"]
PREFIXES = ("laugh", "giggle", "hmm", "sigh")


def analyze(path: str):
    y, sr = librosa.load(path, sr=22050, mono=True)
    dur = len(y) / sr
    on_f = librosa.onset.onset_detect(y=y, sr=sr, backtrack=True,
                                      units="samples", hop_length=128)
    # pulse boundaries: onset -> next onset (or end)
    bounds = list(on_f) + [len(y)]
    f0all, _, _ = librosa.pyin(y, fmin=80, fmax=600, sr=sr,
                               frame_length=1024, hop_length=128)
    pulses = []
    for i in range(len(bounds) - 1):
        a, b = int(bounds[i]), int(bounds[i + 1])
        if b - a < int(sr * 0.04):
            continue
        seg = y[a:b]
        rms = float(np.sqrt(np.mean(seg ** 2)))
        fa, fb = a // 128, max(a // 128 + 1, b // 128)
        fseg = f0all[fa:fb] if f0all is not None else np.array([])
        good = fseg[~np.isnan(fseg)] if fseg.size else np.array([])
        f0 = float(np.median(good)) if good.size else 0.0
        # voiced core length: trim trailing near-silence off the pulse
        env = np.abs(seg)
        th = float(env.max()) * 0.12
        keep = np.where(env > th)[0]
        core = (float(keep[-1]) / sr) if keep.size else (b - a) / sr
        pulses.append({
            "t": round(a / sr, 4),
            "dur": round((b - a) / sr, 4),
            "core": round(min(core, (b - a) / sr), 4),
            "rms": round(rms, 4),
            "f0": round(f0, 1),
        })
    if not pulses:
        return None
    voiced = [p["f0"] for p in pulses if p["f0"] > 0]
    base = float(np.median(voiced)) if voiced else 0.0
    peak = max(p["rms"] for p in pulses) or 1.0
    for p in pulses:
        p["amp"] = round(p["rms"] / peak, 3)
        p["st"] = (round(12 * np.log2(p["f0"] / base), 2)
                   if (p["f0"] > 0 and base > 0) else 0.0)
    return {"src": os.path.basename(path), "dur": round(dur, 3),
            "base_f0": round(base, 1), "pulses": pulses}


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    n = 0
    for d in SOURCES:
        for p in sorted(glob.glob(os.path.join(ROOT, d, "*.wav"))):
            name = os.path.basename(p)[:-4]
            if not name.startswith(PREFIXES):
                continue
            r = analyze(p)
            if not r:
                continue
            with open(os.path.join(OUT, name + ".json"), "w",
                      encoding="utf-8") as fh:
                json.dump(r, fh, indent=1)
            print(f"[rhythms] {name}: {len(r['pulses'])} pulses, "
                  f"base {r['base_f0']} Hz, {r['dur']}s")
            n += 1
    print(f"[rhythms] {n} performances captured -> {OUT}")
    return 0 if n else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
