"""SenseVoice tag parse. No FunASR download required."""
from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import numpy as np  # noqa: E402

from sense_voice import parse_raw  # noqa: E402
from watch_hear import RATE, _to_16k  # noqa: E402


class SenseTags(unittest.TestCase):
    def test_happy_speech(self):
        p = parse_raw("<|en|><|HAPPY|><|Speech|><|withitn|>hello there")
        self.assertEqual(p["text"], "hello there")
        self.assertEqual(p["emotion"], "happy")
        self.assertEqual(p["event"], "")

    def test_laughter_event(self):
        p = parse_raw("<|en|><|NEUTRAL|><|Laughter|>")
        self.assertEqual(p["event"], "laughter")

    def test_loopback_is_resampled_to_16k(self):
        x = np.zeros(48000, dtype=np.float32)
        y, r = _to_16k(x, 48000)
        self.assertEqual(r, RATE)
        self.assertEqual(int(y.size), RATE)

    def test_watch_hear_uses_tiny_or_sense(self):
        with open(os.path.join(_ROOT, "watch_hear.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("tiny.en", src)
        self.assertIn("sense_voice", src)
        self.assertIn("guess_non_speech", src)
        self.assertIn("vad_filter=True", src)
        self.assertIn("_EARS_MUTE_UNTIL", src)
        self.assertIn("[WATCH HEAR] rms=", src)
        self.assertNotIn("_ears_deaf", src)
        whisper_at = src.find("text = _whisper_tiny")
        base_at = src.find("transcribe_pcm")
        noise_at = src.find("guess_non_speech")
        self.assertGreater(whisper_at, 0)
        self.assertGreater(base_at, 0)
        self.assertGreater(whisper_at, base_at)
        self.assertGreater(noise_at, whisper_at)
        self.assertIn("_to_16k", src)
        self.assertIn("skip own voice", src)
        self.assertIn("skip weak STT", src)
        self.assertIn("mute_hold", src)
        self.assertIn("set_heard_hook", src)
        self.assertIn("_heard_hook", src)


if __name__ == "__main__":
    unittest.main()
