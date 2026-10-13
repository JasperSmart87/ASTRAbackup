"""Small exact signals for unit tests of timing logic (no corpus, no Opus, no randomness you cannot seed).

WHY separate from the corpus: a test that says "a segment opens 3 blocks after the burst
starts and closes 0.8 s after it ends" needs a signal whose edges fall exactly on 20 ms
block boundaries and whose level is known to the dB. Real speech cannot give that.
Steady white noise is NOT speech-like to the segmenter's non-speech checks (a level that
never moves is judged to be a fan), so tests of timing construct their Segmenter with
reject_steady=False; tests of the checks themselves use speechlike() or real speech.
"""
from __future__ import annotations

from typing import List

import numpy as np

SR = 48000
BLOCK = 960
BLOCK_BYTES = BLOCK * 4


def noise(duration_s: float, dbfs: float, seed: int = 0) -> np.ndarray:
    """White noise, float64 mono, RMS = dbfs (relative to int16 full scale of 1.0)."""
    n = int(round(duration_s * SR))
    x = np.random.default_rng(seed).standard_normal(n)
    return x * (10.0 ** (dbfs / 20.0) / (np.sqrt(np.mean(x ** 2)) + 1e-30)) if n else x


def silence(duration_s: float) -> np.ndarray:
    return np.zeros(int(round(duration_s * SR)))


def speechlike(duration_s: float, dbfs: float, seed: int = 0, syllable_hz: float = 3.5) -> np.ndarray:
    """Noise whose level rises and falls like syllables (about 20 dB deep, 3.5 times a second):
    passes the 'steady level' check and is not tonal. Average RMS = dbfs."""
    n = int(round(duration_s * SR))
    t = np.arange(n) / SR
    env = np.abs(np.sin(np.pi * syllable_hz * t)) ** 1.5 + 0.05
    x = np.random.default_rng(seed).standard_normal(n) * env
    return x * (10.0 ** (dbfs / 20.0) / (np.sqrt(np.mean(x ** 2)) + 1e-30)) if n else x


def to_frames(x: np.ndarray) -> List[bytes]:
    """Float mono at 48 kHz -> list of 3840-byte stereo (identical channels) s16le frames.
    The tail is zero-padded to a whole frame."""
    pcm = np.clip(np.rint(np.asarray(x) * 32768.0), -32768, 32767).astype(np.int16)
    pad = (-len(pcm)) % BLOCK
    if pad:
        pcm = np.concatenate([pcm, np.zeros(pad, dtype=np.int16)])
    st = np.repeat(pcm, 2).tobytes()
    return [st[i:i + BLOCK_BYTES] for i in range(0, len(st), BLOCK_BYTES)]


def stereo_bytes(left: np.ndarray, right: np.ndarray) -> bytes:
    """Interleave two int16 channels."""
    out = np.empty(len(left) * 2, dtype=np.int16)
    out[0::2] = left
    out[1::2] = right
    return out.tobytes()
