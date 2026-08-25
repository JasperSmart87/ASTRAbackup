"""Median f0 per wav, one line each: <path>TAB<hz>. Runs under the
Applio env (librosa lives there); rvc_convert --auto-pitch calls it."""
import sys

import librosa
import numpy as np

for p in sys.argv[1:]:
    try:
        y, sr = librosa.load(p, sr=22050, mono=True)
        f0, _, _ = librosa.pyin(y, fmin=80, fmax=600, sr=sr,
                                frame_length=1024)
        g = f0[~np.isnan(f0)] if f0 is not None else np.array([])
        hz = float(np.median(g)) if g.size else 0.0
    except Exception:  # noqa: BLE001
        hz = 0.0
    print(f"{p}\t{hz:.1f}")
