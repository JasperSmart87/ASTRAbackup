"""Her sounds, built: real performances rendered in her own syllables.

RVC hallucinated consonants onto voiced bursts ('tha tha tha'), so
voiced sounds are BUILT instead: the captured rhythm of a real laugh
(assets/rhythms) drives pulses of her own Piper 'Ha/heh/hee', pitch-
bent gently around her register, with a soft exhale at the end. Hmms
and sighs render directly from Piper -- their onsets are clean by
construction. Output: assets/sounds_built (audition first, never live).
"""
from __future__ import annotations

import glob
import io
import json
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
sys.path.insert(0, ROOT)
VIRGIN = r"C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin"
PIPER = os.path.join(VIRGIN, "piper", "piper.exe")
MODEL = os.path.join(VIRGIN, "en_GB-alba-medium.onnx")
RHY = os.path.join(ROOT, "assets", "rhythms")
OUT = os.path.join(ROOT, "assets", "sounds_built")
SR = 22050
PEAK = 0.65

import mouth as _mouth_mod  # noqa: E402

_M = object.__new__(_mouth_mod.AstraMouth)


def shift(x: np.ndarray, st: float) -> np.ndarray:
    if abs(st) < 0.05:
        return x
    return _M._shift_pcm(x.astype(np.float32), SR, float(st))


def render(text: str, length_scale: float = 1.0) -> np.ndarray:
    fd, tmp = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    cmd = [PIPER, "--model", MODEL, "--config", MODEL + ".json",
           "--output_file", tmp, "--length_scale", str(length_scale),
           "--sentence_silence", "0.0"]
    subprocess.run(cmd, input=text.encode("utf-8"), capture_output=True,
                   timeout=120)
    with wave.open(tmp, "rb") as fh:
        y = np.frombuffer(fh.readframes(fh.getnframes()),
                          dtype=np.int16).astype(np.float32) / 32768.0
    os.unlink(tmp)
    env = np.abs(y)
    th = float(env.max() or 1.0) * 0.06
    keep = np.where(env > th)[0]
    if keep.size:
        a = max(0, int(keep[0]) - int(SR * 0.01))
        b = min(len(y), int(keep[-1]) + int(SR * 0.02))
        y = y[a:b]
    n = max(8, int(SR * 0.008))
    y[:n] *= np.linspace(0, 1, n)
    y[-n:] *= np.linspace(1, 0, n)
    return y


def _trim_to(x: np.ndarray, secs: float) -> np.ndarray:
    n = int(secs * SR)
    if len(x) <= n:
        return x
    y = x[:n].copy()
    f = max(8, int(SR * 0.02))
    y[-f:] *= np.linspace(1, 0, f)
    return y


def assemble(rhythm: dict, bank: dict, accent: str, mid: str,
             weak: str, exhale: bool = True) -> np.ndarray:
    dur = float(rhythm["dur"]) + 0.35
    out = np.zeros(int(dur * SR), dtype=np.float32)
    for p in rhythm["pulses"]:
        amp = max(0.35, float(p["amp"]))
        kind = accent if amp > 0.8 else (mid if amp > 0.55 else weak)
        pool = bank[kind]
        x = pool[min(range(len(pool)),
                     key=lambda i: abs(len(pool[i]) / SR - p["core"]))]
        x = _trim_to(x, max(0.06, float(p["core"])))
        st = float(np.clip(p.get("st", 0.0), -4, 4))
        x = shift(x, st) * amp
        at = int(float(p["t"]) * SR)
        end = min(len(out), at + len(x))
        out[at:end] += x[: end - at]
    if exhale:
        br = _M._breath_pcm("full", SR) * 4.0  # audible exhale, not a whisper
        at = int((float(rhythm["pulses"][-1]["t"])
                  + float(rhythm["pulses"][-1]["dur"])) * SR)
        end = min(len(out), at + len(br))
        if end > at:
            out[at:end] += br[: end - at]
    # aspiration bed: a real laugh never fully closes between pulses.
    # Quiet bandpassed breath, enveloped by the pulses' own smoothed
    # energy (slightly widened), fills the hard silences that made the
    # first build read 'Ha. Ha. Ha.' instead of 'hahaha'.
    from scipy import signal as _sps
    env = np.abs(out)
    win = max(1, int(SR * 0.06))
    env = np.convolve(env, np.ones(win) / win, mode="same")
    env = np.maximum(env, np.convolve(env, np.ones(3 * win) / (3 * win),
                                      mode="same") * 1.4)
    rng = np.random.default_rng(13)
    noise = rng.standard_normal(len(out)).astype(np.float32)
    b, a = _sps.butter(2, [500 / (SR / 2), 3500 / (SR / 2)], btype="band")
    noise = _sps.lfilter(b, a, noise).astype(np.float32)
    noise /= float(np.abs(noise).max() or 1.0)
    out = out + noise * env * 0.35
    pk = float(np.abs(out).max() or 1.0)
    return out * (PEAK / pk)


def write(name: str, x: np.ndarray) -> None:
    with wave.open(os.path.join(OUT, name + ".wav"), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(SR)
        fh.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    print(f"[build] {name}: {len(x) / SR:.2f}s")


def main() -> int:
    if not (os.path.exists(PIPER) and os.path.exists(MODEL)):
        raise SystemExit("[build] piper/model missing")
    os.makedirs(OUT, exist_ok=True)
    for old in glob.glob(os.path.join(OUT, "*.wav")):
        os.unlink(old)

    # her syllable bank: two speeds per syllable
    bank = {}
    for key, text in (("Ha", "Ha!"), ("ha", "ha."), ("heh", "heh."),
                      ("hee", "hee!"), ("hih", "hih.")):
        bank[key] = [render(text, ls) for ls in (0.72, 1.0)]

    # laughs + giggles: real rhythms, her pulses
    for name, (acc, mid, weak) in {
            "laugh_1": ("Ha", "ha", "heh"),
            "laugh_5": ("ha", "ha", "heh"),
            "laugh_8": ("Ha", "ha", "heh"),
            "laugh_10": ("Ha", "ha", "heh"),
            "laugh_12": ("ha", "heh", "heh"),
            "giggle_1": ("hee", "hee", "hih"),
    }.items():
        rp = os.path.join(RHY, name + ".json")
        if not os.path.exists(rp):
            continue
        rhythm = json.load(io.open(rp, encoding="utf-8-sig"))
        write(name, assemble(rhythm, bank, acc, mid, weak))

    # hmms: straight from her mouth -- clean nasal onset by construction
    for name, text, ls, st in (
            ("hmm_1", "Hmm.", 2.0, 0.0),
            ("hmm_2", "Hmmm.", 2.6, -1.0),
            ("hmm_3", "Hmm?", 1.9, 0.0),
            ("hmm_4", "Mm-hmm.", 1.5, 0.0)):
        y = render(text, ls)
        y = shift(y, st)
        write(name, y * (PEAK / float(np.abs(y).max() or 1.0)))

    # sighs: her 'ahh' with a falling glide and a breath tail
    for name, text, ls, glide in (
            ("sigh_1", "Ahh.", 1.5, -2.5),
            ("sigh_2", "Haahh.", 1.7, -3.5)):
        y = render(text, ls)
        chunks = np.array_split(y, 4)
        parts = [shift(c, glide * (i / 3.0)) if len(c) > 2048 else c
                 for i, c in enumerate(chunks)]
        y2 = np.concatenate(parts)
        br = _M._breath_pcm("full", SR) * 3.0
        y2 = np.concatenate([y2, br])
        write(name, y2 * (PEAK / float(np.abs(y2).max() or 1.0)))

    print(f"[build] done -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
