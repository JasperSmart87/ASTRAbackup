"""Her mouth bends pitch for real, gently, and the words stay hers (P4)."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
import wave

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import numpy as np  # noqa: E402

import mouth as M  # noqa: E402


class MouthTone(unittest.TestCase):
    def setUp(self):
        self.m = object.__new__(M.AstraMouth)
        os.environ.pop("ASTRA_MOUTH_TONE", None)

    def test_parse_and_strip(self):
        self.assertEqual(self.m._parse_tone("[[TONE: soft slow]] Hi."),
                         ["soft", "slow"])
        self.assertEqual(self.m._clean_text("[[TONE: soft]] It stays."),
                         "It stays.")

    def test_pitch_words_fold_and_clamp(self):
        self.m._tone_args(["high"], [])
        self.assertEqual(self.m._pitch_now, 2.0)
        self.m._tone_args(["low", "low"], [])
        self.assertEqual(self.m._pitch_now, -3.0)  # clamped

    def test_kill_switch(self):
        os.environ["ASTRA_MOUTH_TONE"] = "0"
        try:
            out = self.m._tone_args(["slow"], ["--length_scale", "1.05"])
            self.assertEqual(out, ["--length_scale", "1.05"])
        finally:
            os.environ.pop("ASTRA_MOUTH_TONE", None)

    def test_shift_moves_pitch_and_keeps_time(self):
        sr, dur, f0 = 22050, 0.4, 440.0
        t = np.arange(int(sr * dur)) / sr
        x = (0.6 * np.sin(2 * np.pi * f0 * t)).astype(np.float32)
        path = os.path.join(tempfile.mkdtemp(), "t.wav")
        with wave.open(path, "wb") as fh:
            fh.setnchannels(1)
            fh.setsampwidth(2)
            fh.setframerate(sr)
            fh.writeframes((x * 32767).astype(np.int16).tobytes())
        M.AstraMouth._pitch_shift_wav(path, +2.0)
        with wave.open(path, "rb") as fh:
            n = fh.getnframes()
            y = np.frombuffer(fh.readframes(n), dtype=np.int16).astype(np.float32)
        self.assertLess(abs(n / sr - dur), 0.06)
        spec = np.abs(np.fft.rfft(y * np.hanning(len(y))))
        peak = np.argmax(spec) * sr / len(y)
        self.assertLess(abs(peak - f0 * 2 ** (2 / 12)), 12.0)


if __name__ == "__main__":
    unittest.main()
