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
# Voice assets (piper.exe + the .onnx voice). Repo root by default; point
# ASTRA_VOICE_ASSETS_DIR elsewhere if they live outside the tree.
VIRGIN = os.environ.get("ASTRA_VOICE_ASSETS_DIR", "").strip() or ROOT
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


_H_CACHE = {}


def her_h_bank() -> list:
    """Distinct [h] onsets cut from different syllables of hers -- the h
    before 'a' is colored differently than before 'ee' or 'oo'. A breath
    chains DIFFERENT h's instead of looping one: looping was the stutter
    (Jasper, round five)."""
    if "bank" in _H_CACHE:
        return _H_CACHE["bank"]
    bank = []
    for text in ("ha.", "heh.", "hih.", "hee.", "hoo."):
        y = render(text, 1.4)
        n = len(y)
        fr = max(1, int(SR * 0.01))
        cut = n
        emax = float(np.abs(y).max() or 1.0)
        for i in range(1, (n - fr) // fr):
            seg = y[i * fr:(i + 1) * fr]
            zcr = float(np.mean(np.abs(np.diff(np.sign(seg))) > 0))
            eng = float(np.sqrt(np.mean(seg ** 2))) / emax
            if zcr < 0.18 and eng > 0.35:
                cut = i * fr
                break
        h = y[:max(cut, int(SR * 0.03))].astype(np.float32)
        h /= float(np.abs(h).max() or 1.0)
        spec = np.abs(np.fft.rfft(h))
        cent = float(np.sum(spec * np.arange(len(spec))) / (spec.sum() or 1))
        bank.append((cent, h))
    bank.sort(key=lambda t: t[0])   # dark -> bright
    _H_CACHE["bank"] = [h for _, h in bank]
    return _H_CACHE["bank"]


def _chain(parts: list, secs: float) -> np.ndarray:
    """RMS-matched segments, long crossfades, internal bumps flattened:
    the seams were the stutter (Jasper, round six)."""
    parts = [p / (float(np.sqrt(np.mean(p ** 2))) or 1.0) for p in parts]
    xf = max(64, int(SR * 0.045))
    out = parts[0].copy()
    for nxt in parts[1:]:
        a, b = out[-xf:], nxt[:xf]
        mix = a * np.linspace(1, 0, xf) + b * np.linspace(0, 1, xf)
        out = np.concatenate([out[:-xf], mix, nxt[xf:]])
    need = int(secs * SR)
    if len(out) < need:
        idx = np.linspace(0, len(out) - 1, need)
        out = np.interp(idx, np.arange(len(out)), out).astype(np.float32)
    out = out[:need]
    # envelope conformance: divide out the chain's own lumpy envelope
    env = np.abs(out)
    win = max(1, int(SR * 0.03))
    env = np.convolve(env, np.ones(win) / win, mode="same")
    out = out / np.maximum(env, float(env.max()) * 0.12)
    return (out / (float(np.abs(out).max()) or 1.0)).astype(np.float32)


def _breath_core(secs: float) -> np.ndarray:
    """HIS recipe, found by his ear in round six: the forward
    bright-to-dark chain with the smooth decay envelope -- breath_out
    -- IS the inhale ('pressure equalising': flow strongest at the
    start, dying as it settles), with the last 0.05 s clipped off."""
    bank = her_h_bank()
    x = _chain([h.copy() for h in reversed(bank)], secs + 0.05)
    n = len(x)
    env = np.linspace(1.0, 0.12, n) ** 1.4
    a = max(8, int(SR * 0.02))
    env[:a] *= np.linspace(0.3, 1, a)
    x = x * env
    x = x[: int(secs * SR)]                    # the clip he asked for
    f = max(8, int(SR * 0.004))                # 4 ms anti-click, inaudible
    x[-f:] *= np.linspace(1, 0, f)
    return x.astype(np.float32)


def inhale(secs: float = 0.3) -> np.ndarray:
    return _breath_core(secs)


def her_whispered_a() -> np.ndarray:
    """Breath poured through the shape of her 'a': the voiced vowel cut
    from her own 'ha' donates its formant envelope to noise. A soundless
    a -- his exhale spec, round seven."""
    if "wa" in _H_CACHE:
        return _H_CACHE["wa"]
    y = render("ha.", 1.4)
    n = len(y)
    fr = max(1, int(SR * 0.01))
    cut = n
    emax = float(np.abs(y).max() or 1.0)
    for i in range(1, (n - fr) // fr):
        seg = y[i * fr:(i + 1) * fr]
        zcr = float(np.mean(np.abs(np.diff(np.sign(seg))) > 0))
        eng = float(np.sqrt(np.mean(seg ** 2))) / emax
        if zcr < 0.18 and eng > 0.35:
            cut = i * fr
            break
    a_seg = y[cut:cut + int(SR * 0.25)]
    if len(a_seg) < 256:
        a_seg = y[-int(SR * 0.1):]
    spec = np.abs(np.fft.rfft(a_seg * np.hanning(len(a_seg))))
    win = max(3, len(spec) // 60)
    env = np.convolve(spec, np.ones(win) / win, mode="same")
    rng = np.random.default_rng(29)
    noise = rng.standard_normal(int(SR * 0.6)).astype(np.float32)
    NS = np.fft.rfft(noise)
    idx = np.linspace(0, len(env) - 1, len(NS))
    shaped = np.fft.irfft(NS * np.interp(idx, np.arange(len(env)), env),
                          n=len(noise)).astype(np.float32)
    shaped /= float(np.abs(shaped).max() or 1.0)
    _H_CACHE["wa"] = shaped
    return shaped


def exhale(secs: float = 0.45) -> np.ndarray:
    """His spec: a loud soft h, then a soundless a. Breath only, no
    pitch anywhere -- her h in front, her whispered a relaxing out."""
    bank = her_h_bank()
    h = bank[len(bank) // 2].copy()
    h /= float(np.abs(h).max() or 1.0)
    h_len = min(len(h), int(SR * 0.14))
    h = h[:h_len]
    a = her_whispered_a()[: max(0, int(secs * SR) - h_len + int(SR * 0.03))]
    xf = max(32, int(SR * 0.03))
    mix = h[-xf:] * np.linspace(1, 0, xf) + a[:xf] * np.linspace(0, 1, xf)
    x = np.concatenate([h[:-xf], mix, a[xf:]])[: int(secs * SR)]
    n = len(x)
    hn = min(h_len, n)
    env = np.concatenate([
        np.linspace(0.6, 1.0, hn),                     # the loud soft h
        np.linspace(1.0, 0.08, n - hn) ** 1.3])        # the soundless a
    x = x * env
    f = max(8, int(SR * 0.004))
    x[-f:] *= np.linspace(1, 0, f)
    return x.astype(np.float32)


def _trim_to(x: np.ndarray, secs: float) -> np.ndarray:
    n = int(secs * SR)
    if len(x) <= n:
        return x
    y = x[:n].copy()
    f = max(8, int(SR * 0.02))
    y[-f:] *= np.linspace(1, 0, f)
    return y


def assemble(rhythm: dict, bank: dict, accent: str, mid: str,
             weak: str, with_exhale: bool = True) -> np.ndarray:
    dur = float(rhythm["dur"]) + 0.35
    out = np.zeros(int(dur * SR), dtype=np.float32)
    for p in rhythm["pulses"]:
        amp = max(0.35, float(p["amp"]))
        kind = accent if amp > 0.8 else (mid if amp > 0.55 else weak)
        pool = bank[kind]
        x = pool[min(range(len(pool)),
                     key=lambda i: abs(len(pool[i]) / SR - p["core"]))]
        x = _trim_to(x, max(0.09, float(p["core"])))
        st = float(np.clip(p.get("st", 0.0), -4, 4))
        # no two pulses identical: tiny pitch/level/timing jitter kills
        # the machine-gun of a repeated sample (his ear, round four)
        rng = np.random.default_rng(hash((rhythm["src"], p["t"])) % (2**32))
        st += float(rng.uniform(-0.6, 0.6))
        amp *= float(rng.uniform(0.9, 1.05))
        x = shift(x, st) * amp
        at = int(float(p["t"]) * SR) + int(rng.uniform(-0.008, 0.008) * SR)
        at = max(0, at)
        end = min(len(out), at + len(x))
        out[at:end] += x[: end - at]
    if with_exhale:
        br = exhale(0.38) * 0.5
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
    # the bed never fully dies mid-laugh: a real laugh keeps breathing
    # even between the quiet tail chuckles (spectrogram check, round 5)
    core_end = int((float(rhythm["pulses"][-1]["t"])
                    + float(rhythm["pulses"][-1]["dur"])) * SR)
    floor = float(env.max()) * 0.16
    env[:min(core_end, len(env))] = np.maximum(
        env[:min(core_end, len(env))], floor)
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


CERT = os.path.join(ROOT, "assets", "sounds_certified")


def main() -> int:
    """NEVER touches assets/sounds_certified. Piper renders are
    non-deterministic (VITS samples noise), so a rebuild rolls new
    dice on every sound -- which destroyed Jasper's certified inhale
    on 2026-08-25. A verdict attaches to a FILE; certified files are
    frozen and only he moves them."""
    if not (os.path.exists(PIPER) and os.path.exists(MODEL)):
        raise SystemExit("[build] piper/model missing")
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(CERT, exist_ok=True)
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

    # hmms: ONE clean render, then the nasal hold is extended by
    # looping its steady middle with long crossfades -- a sustained hum
    # is periodic, so the loop is seamless where breath was a stutter.
    # 'Hmmm' typed out made piper re-articulate: M M M, not Mmmm
    # (Jasper, round six).
    def hummed(hold_s: float, st: float = 0.0, text: str = "Hmm.") -> np.ndarray:
        y = render(text, 1.2)
        n = len(y)
        # steady middle: the middle third is the hold
        a, b = n // 3, 2 * n // 3
        mid = y[a:b]
        xf = max(64, int(SR * 0.04))
        hold = mid.copy()
        while len(hold) < int(hold_s * SR):
            p1, p2 = hold[-xf:], mid[:xf]
            mix = p1 * np.linspace(1, 0, xf) + p2 * np.linspace(0, 1, xf)
            hold = np.concatenate([hold[:-xf], mix, mid[xf:]])
        out = np.concatenate([y[:a], hold[:int(hold_s * SR)], y[b:]])
        if abs(st) > 0.05:
            out = shift(out, st)
        return out

    for name, hold_s, st in (
            ("hmm_1", 0.25, 0.0),
            ("hmm_2", 0.55, -1.0),
            ("hmm_3", 0.30, 1.0),
            ("hmm_4", 0.45, -0.5)):
        y = hummed(hold_s, st)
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
        y2 = np.concatenate([y2, exhale(0.3) * 0.4])
        write(name, y2 * (PEAK / float(np.abs(y2).max() or 1.0)))

    # the breaths themselves, exposed for judgment
    write("breath_short_in", inhale(0.18) * 0.9)
    write("breath_full_in", inhale(0.34) * 0.9)
    write("breath_out", exhale(0.4) * 0.9)

    print(f"[build] done -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
