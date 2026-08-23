"""Tone from the waveform, not from a caption."""
from __future__ import annotations

import os
import sys
import unittest

import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import tone  # noqa: E402


class PitchFromSpeech(unittest.TestCase):
    def test_sine_near_220hz(self):
        rate = 16000
        t = np.arange(int(rate * 0.4), dtype=np.float32) / rate
        x = 0.2 * np.sin(2 * np.pi * 220.0 * t)
        hz = tone.f0_hz(x, rate)
        self.assertIsNotNone(hz)
        self.assertGreater(hz, 190)
        self.assertLess(hz, 250)

    def test_measure_labels_fast_speech(self):
        rate = 16000
        t = np.arange(int(rate * 0.5), dtype=np.float32) / rate
        x = 0.15 * np.sin(2 * np.pi * 200.0 * t)
        m = tone.measure(x, rate, text="one two three four five six")
        self.assertGreater(m["wps"], 3.0)
        self.assertIn("fast", m["label"])

    def test_learn_moves_wps(self):
        old = tone.snapshot().get("wps")
        tone.learn({"hz": 200.0, "wps": 3.5, "rms": 0.05, "label": "fast"})
        now = tone.snapshot()
        self.assertGreaterEqual(int(now["n"]), 1)
        if old:
            self.assertNotEqual(now["wps"], old)


if __name__ == "__main__":
    unittest.main()
