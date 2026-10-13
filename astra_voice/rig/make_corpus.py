"""Regenerate the rig's speech corpus with the Piper voice Astra already uses.

Run (voice venv, cwd = tree root):
    python -m astra_voice.rig.make_corpus [--model PATH] [--out DIR]

Needs the model file (default: C:\\Astra\\ASTRA-main\\en_GB-alba-medium.onnx, or the
ASTRA_VOICE_PIPER_VOICE environment variable, or the older ASTRA_PIPER_MODEL). Reads nothing else of hers and contacts no
network. The tests do NOT run this; they read the WAVs it wrote.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import wave

import numpy as np

from . import corpus as _corpus

DEFAULT_MODEL = (os.environ.get("ASTRA_VOICE_PIPER_VOICE") or os.environ.get("ASTRA_PIPER_MODEL")
                 or r"C:\Astra\ASTRA-main\en_GB-alba-medium.onnx")
TARGET_ACTIVE_RMS_DBFS = -23.0
TRIM_DBFS = -50.0
PAD_S = 0.01


def _normalise_and_trim(x: np.ndarray, sr: int) -> np.ndarray:
    xf = x.astype(np.float64)
    peak = np.abs(xf).max()
    active = xf[np.abs(xf) > 0.02 * peak]
    rms = np.sqrt(np.mean(active ** 2))
    xf = xf * (10.0 ** (TARGET_ACTIVE_RMS_DBFS / 20.0) * 32768.0 / rms)
    xf = np.clip(xf, -32768, 32767)
    # trim by 10 ms RMS windows below TRIM_DBFS
    w = int(0.01 * sr)
    n = len(xf) // w
    env = np.sqrt(np.mean(xf[: n * w].reshape(n, w) ** 2, axis=1)) / 32768.0
    loud = np.nonzero(env > 10.0 ** (TRIM_DBFS / 20.0))[0]
    a = max(0, loud[0] * w - int(PAD_S * sr))
    b = min(len(xf), (loud[-1] + 1) * w + int(PAD_S * sr))
    return np.rint(xf[a:b]).astype(np.int16)


def build(model_path: str, out_dir: str) -> dict:
    from piper import PiperVoice  # voice venv only
    voice = PiperVoice.load(model_path)
    if voice.config.sample_rate != _corpus.SR:
        raise SystemExit("model sample rate %d, corpus expects %d" % (voice.config.sample_rate, _corpus.SR))
    os.makedirs(out_dir, exist_ok=True)
    items = []
    for sid, text, to, role in _corpus.SENTENCES:
        chunks = [c.audio_int16_array for c in voice.synthesize(text)]
        x = _normalise_and_trim(np.concatenate(chunks), _corpus.SR)
        path = os.path.join(out_dir, sid + ".wav")
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(_corpus.SR)
            w.writeframes(x.tobytes())
        items.append(dict(id=sid, text=text, to=to, role=role, duration_s=round(len(x) / _corpus.SR, 3),
                          sha1=hashlib.sha1(x.tobytes()).hexdigest()))
    meta = dict(
        about="Synthetic speech for the astra_voice test rig. Mono 22050 Hz int16, trimmed below -50 dBFS, "
              "active RMS -23 dBFS. Regenerate with python -m astra_voice.rig.make_corpus.",
        voice="en_GB-alba-medium (Piper, the voice Astra speaks with)",
        model_file=os.path.basename(model_path),
        model_size_bytes=os.path.getsize(model_path),
        synthesis="piper-tts default SynthesisConfig",
        items=items)
    with open(os.path.join(out_dir, "corpus.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, indent=1, ensure_ascii=True)
        f.write("\n")
    return meta


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--out", default=_corpus.CORPUS_DIR)
    args = ap.parse_args(argv)
    meta = build(args.model, args.out)
    total = sum(i["duration_s"] for i in meta["items"])
    print("wrote %d utterances, %.1f s of speech, to %s" % (len(meta["items"]), total, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
