"""The capture loop never goes deaf: STT runs in a worker (2026-08-23)."""
from __future__ import annotations

import os
import queue
import sys
import threading
import unittest
from types import SimpleNamespace

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import watch_hear as wh  # noqa: E402


def _seg(seconds: float, rate: int = 16000):
    """A fake pcm part list totalling `seconds` of audio."""
    return [SimpleNamespace(size=int(seconds * rate))]


class HearQueue(unittest.TestCase):
    def test_playback_mutes_capture_before_post_speech_timer(self):
        from unittest.mock import patch
        fake_app = SimpleNamespace(mouth=SimpleNamespace(_playing=True), _EARS_MUTE_UNTIL=[0.0])
        with patch.dict(sys.modules, {'app': fake_app}):
            self.assertTrue(wh._her_mouth_playing())
            fake_app.mouth._playing = False
            self.assertFalse(wh._her_mouth_playing())

    def setUp(self):
        self._old_flush = wh._flush
        self._old_q = wh._q
        self.calls = []
        wh._flush = lambda parts, rate, ears, **kwargs: self.calls.append(
            (sum(p.size for p in parts), rate))
        wh._stop.clear()
        wh._dropped_s[0] = 0.0

    def tearDown(self):
        wh._stop.set()
        wh._flush = self._old_flush
        wh._q = self._old_q

    def test_worker_preserves_order(self):
        wh._q = queue.Queue(maxsize=8)
        for s in (0.5, 1.0, 1.5):
            wh._enqueue(_seg(s), 16000)
        t = threading.Thread(target=wh._stt_worker, args=(None,), daemon=True)
        t.start()
        wh._q.put(None)
        t.join(timeout=3.0)
        self.assertEqual([c[0] for c in self.calls], [8000, 16000, 24000])

    def test_backpressure_drops_oldest_and_says_so(self):
        wh._q = queue.Queue(maxsize=2)
        for _ in range(4):
            wh._enqueue(_seg(1.0), 16000)
        self.assertEqual(wh._q.qsize(), 2)
        self.assertAlmostEqual(wh._dropped_s[0], 2.0, places=2)


if __name__ == "__main__":
    unittest.main()
