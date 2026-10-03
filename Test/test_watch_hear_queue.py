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
        from unittest.mock import patch
        wh._q = queue.Queue(maxsize=2)
        with patch('watch_memory.session_id', return_value='watch-session') as sid, \
                patch('watch_memory.note_audio_gap') as gap:
            for _ in range(4):
                wh._enqueue(_seg(1.0), 16000)
        self.assertEqual(wh._q.qsize(), 2)
        self.assertAlmostEqual(wh._dropped_s[0], 2.0, places=2)
        self.assertEqual(gap.call_count, 2)
        self.assertTrue(all(call.args[1] > call.args[0] for call in gap.call_args_list))

    def test_untranscribed_segment_leaves_audio_gap_evidence(self):
        from unittest.mock import patch
        import numpy as np
        fake_sense = SimpleNamespace(available=lambda: False, decode=lambda *args, **kwargs: None)
        fake_ears = SimpleNamespace(guess_non_speech=lambda *args, **kwargs: None)
        with patch.dict(sys.modules, {'sense_voice': fake_sense, 'ears': fake_ears}), \
                patch.object(wh, '_to_16k', side_effect=lambda pcm, rate: (pcm, rate)), \
                patch.object(wh, '_whisper_tiny', return_value=''), \
                patch('watch_memory.note_audio_gap') as gap:
            self._old_flush([np.zeros(48000, dtype=np.float32)], 16000, None,
                            session_id='watch-session', captured_at=20.0)
        gap.assert_called_once()
        self.assertAlmostEqual(gap.call_args.args[0], 17.0, places=2)
        self.assertAlmostEqual(gap.call_args.args[1], 20.0, places=2)
        self.assertIn('No reliable transcript', gap.call_args.args[2])

    def test_weak_dialogue_is_kept_as_uncertain_evidence(self):
        from unittest.mock import Mock, patch
        import numpy as np
        heard = Mock(return_value=True)
        fake_wm = SimpleNamespace(
            is_own_line=lambda *args, **kwargs: False,
            is_weak_heard=lambda text: True,
            note_heard=heard,
            note_audio_gap=Mock(),
            session_id=lambda: 'watch-session',
            snapshot=lambda: {},
        )
        fake_sense = SimpleNamespace(available=lambda: False, decode=lambda *args, **kwargs: None)
        fake_voices = SimpleNamespace(embed=lambda pcm: None, identify=lambda emb: ('', 0.0))
        fake_tone = SimpleNamespace(measure=lambda *args, **kwargs: {}, learn=lambda *args, **kwargs: None)
        fake_ears = SimpleNamespace(transcribe_pcm=lambda *args, **kwargs: 'No.')
        with patch.dict(sys.modules, {
            'watch_memory': fake_wm,
            'sense_voice': fake_sense,
            'voices': fake_voices,
            'tone': fake_tone,
        }), patch.object(wh, '_to_16k', side_effect=lambda pcm, rate: (pcm, rate)):
            self._old_flush([np.ones(16000, dtype=np.float32)], 16000, fake_ears,
                            session_id='watch-session', captured_at=20.0)
        heard.assert_called_once()
        self.assertEqual(heard.call_args.args[0], 'No.')
        self.assertEqual(heard.call_args.args[1]['audio_quality'], 'weak_asr')
        fake_wm.note_audio_gap.assert_not_called()


if __name__ == "__main__":
    unittest.main()
