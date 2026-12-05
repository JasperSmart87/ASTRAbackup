"""Eight non-speech clips for the synthetic call: what a segmenter must NOT turn into utterances.

WHY these eight: the done-test of Stage 0 says "no text from the 8 non-speech clips".
They are the sounds that really reach a voice call or tempt a gate: a muted-but-open
mic (digital silence), a quiet room, a fan, mains hum, typing, a notification sound
bleeding in, desk thumps, and breathing. All are generated (seeded, deterministic, no
files) at 48 kHz mono float64 in [-1, 1] and carry their level in the name of the spec
so a test can say what it is checking.

Levels are RMS dBFS of the whole clip unless the spec says peak. They were chosen as
plausible mic-side levels after Discord's own noise suppression, NOT to make the gate
look good: `fan_noise` and `notification_chime` are deliberately hard.
"""
from __future__ import annotations

import dataclasses
from typing import Callable, Dict, List

import numpy as np
from scipy import signal

SR = 48000


@dataclasses.dataclass(frozen=True)
class ClipSpec:
    name: str
    duration_s: float
    level_dbfs: float          # RMS of the clip (peak for the impulsive ones, see `peak`)
    peak: bool                 # True: level_dbfs is the peak, not the RMS
    note: str                  # what it stands for, one line


def _rms_scale(x: np.ndarray, target_dbfs: float) -> np.ndarray:
    r = float(np.sqrt(np.mean(x ** 2)))
    return x if r == 0.0 else x * (10.0 ** (target_dbfs / 20.0) / r)


def _peak_scale(x: np.ndarray, target_dbfs: float) -> np.ndarray:
    p = float(np.max(np.abs(x)))
    return x if p == 0.0 else x * (10.0 ** (target_dbfs / 20.0) / p)


def digital_silence(rng: np.random.Generator) -> np.ndarray:
    return np.zeros(int(6.0 * SR))


def room_hiss_quiet(rng: np.random.Generator) -> np.ndarray:
    return _rms_scale(rng.standard_normal(int(8.0 * SR)), -58.0)


def fan_noise(rng: np.random.Generator) -> np.ndarray:
    # Brown-ish rumble plus a little hiss: a PC fan or air conditioning, steady and loud.
    n = int(8.0 * SR)
    w = rng.standard_normal(n)
    b, a = signal.butter(1, 700.0 / (SR / 2.0))
    x = signal.lfilter(b, a, w) + 0.15 * w
    return _rms_scale(x, -40.0)


def mains_hum(rng: np.random.Generator) -> np.ndarray:
    t = np.arange(int(8.0 * SR)) / SR
    x = np.sin(2 * np.pi * 50 * t) + 0.5 * np.sin(2 * np.pi * 100 * t) + 0.25 * np.sin(2 * np.pi * 150 * t)
    return _rms_scale(x, -32.0)


def keyboard_clicks(rng: np.random.Generator) -> np.ndarray:
    # Typing at 5-7 keys/s: each key is a 'down' click and a softer 'up' click ~80 ms later.
    n = int(8.0 * SR)
    x = np.zeros(n)
    b, a = signal.butter(2, [1200.0 / (SR / 2.0), 6000.0 / (SR / 2.0)], btype="band")
    t = 0.2
    while t < 7.6:
        for dt, g in ((0.0, 1.0), (0.08, 0.35)):
            i = int((t + dt) * SR)
            m = int(0.012 * SR)
            burst = rng.standard_normal(m) * np.exp(-np.arange(m) / (0.0025 * SR))
            burst = signal.lfilter(b, a, burst)
            burst *= g / (np.max(np.abs(burst)) + 1e-12)
            x[i:i + m] += burst[: n - i]
        t += float(rng.uniform(0.13, 0.30))
    return _peak_scale(x, -16.0)


def notification_chime(rng: np.random.Generator) -> np.ndarray:
    # A three-note join/ping sound (about 0.7 s) of the kind that bleeds in from a speaker or a
    # soundboard. Loud, tonal, longer than a click: an energy gate alone cannot reject it.
    notes = (880.0, 1174.7, 1568.0)
    out = np.zeros(int(2.0 * SR))
    for k, f in enumerate(notes):
        m = int(0.22 * SR)
        tt = np.arange(m) / SR
        env = np.minimum(tt / 0.005, 1.0) * np.exp(-tt / 0.10)
        i = int((0.1 + 0.2 * k) * SR)
        out[i:i + m] += np.sin(2 * np.pi * f * tt) * env
    return _peak_scale(out, -20.0)


def mouse_thumps(rng: np.random.Generator) -> np.ndarray:
    # A hand knocking the desk or the mic stand: low-frequency, 40 ms, every ~1.2 s.
    n = int(8.0 * SR)
    x = np.zeros(n)
    m = int(0.06 * SR)
    tt = np.arange(m) / SR
    for k in range(6):
        i = int((0.5 + k * float(rng.uniform(1.0, 1.5))) * SR)
        if i + m < n:
            x[i:i + m] += np.sin(2 * np.pi * 70 * tt) * np.exp(-tt / 0.02)
    return _peak_scale(x, -20.0)


def breathing(rng: np.random.Generator) -> np.ndarray:
    # Slow breaths into the mic: band-limited noise under a 0.7 s swell every 3 s, soft.
    n = int(9.0 * SR)
    b, a = signal.butter(2, [300.0 / (SR / 2.0), 3000.0 / (SR / 2.0)], btype="band")
    w = signal.lfilter(b, a, rng.standard_normal(n))
    env = np.zeros(n)
    tt = np.arange(int(0.7 * SR)) / SR
    swell = np.sin(np.pi * tt / 0.7) ** 2
    for k in range(3):
        i = int((0.5 + 3.0 * k) * SR)
        env[i:i + len(swell)] = swell
    x = w * env + 0.05 * w
    return _peak_scale(x, -48.0)


SPECS: List[ClipSpec] = [
    ClipSpec("digital_silence", 6.0, -120.0, False, "mic open, nothing sent"),
    ClipSpec("room_hiss_quiet", 8.0, -58.0, False, "white noise, quiet room"),
    ClipSpec("fan_noise", 8.0, -40.0, False, "steady fan or air conditioning, loud floor"),
    ClipSpec("mains_hum", 8.0, -32.0, False, "50 Hz hum with harmonics"),
    ClipSpec("keyboard_clicks", 8.0, -16.0, True, "typing, 5-7 keys per second"),
    ClipSpec("notification_chime", 2.0, -20.0, True, "three-note ping, about 0.7 s"),
    ClipSpec("mouse_thumps", 8.0, -20.0, True, "desk knocks, low frequency"),
    ClipSpec("breathing", 9.0, -48.0, True, "soft breaths close to the mic"),
]

_GEN: Dict[str, Callable[[np.random.Generator], np.ndarray]] = {
    "digital_silence": digital_silence,
    "room_hiss_quiet": room_hiss_quiet,
    "fan_noise": fan_noise,
    "mains_hum": mains_hum,
    "keyboard_clicks": keyboard_clicks,
    "notification_chime": notification_chime,
    "mouse_thumps": mouse_thumps,
    "breathing": breathing,
}

CLIP_NAMES = tuple(s.name for s in SPECS)


def make_clip(name: str, seed: int = 0) -> np.ndarray:
    """One clip as float64 mono at 48 kHz. Same (name, seed) gives the same samples."""
    # str hash() is salted per process, so derive the stream from the characters instead
    rng = np.random.default_rng(sum(ord(c) * (i + 1) for i, c in enumerate(name)) * 7919 + int(seed))
    return _GEN[name](rng)


def to_int16(x: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(np.asarray(x) * 32768.0), -32768, 32767).astype(np.int16)
