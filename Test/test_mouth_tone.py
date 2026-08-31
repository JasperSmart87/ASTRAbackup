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


class SoundOrgan(unittest.TestCase):
    """Her moments are sounds: his picked samples first, her own
    syllables when a sound has none -- never read as letters."""

    def setUp(self):
        self.m = object.__new__(M.AstraMouth)
        self._sd = os.environ.get("ASTRA_SOUND_DIR")
        os.environ["ASTRA_SOUND_DIR"] = os.path.join(
            tempfile.gettempdir(), "astra-no-sound-assets")

    def tearDown(self):
        if self._sd is None:
            os.environ.pop("ASTRA_SOUND_DIR", None)
        else:
            os.environ["ASTRA_SOUND_DIR"] = self._sd

    def test_cues_from_all_three_doors(self):
        cues, t = self.m._extract_sound_cues("[[SOUND: laugh]] Good one.")
        self.assertEqual((cues, t), (["laugh"], "Good one."))
        cues, t = self.m._extract_sound_cues("*giggles* Oh, that tickles.")
        self.assertEqual(cues, ["giggle"])
        self.assertNotIn("giggles", t)
        cues, t = self.m._extract_sound_cues('"HA-ha-HA! Oh dear," she said.')
        self.assertIn("laugh", cues)
        self.assertNotIn("HA", t)
        # the convention SHE invented while explaining the module
        cues, t = self.m._extract_sound_cues("(laughs) Too good.")
        self.assertEqual(cues, ["laugh"])
        self.assertNotIn("laughs", t)
        cues, t = self.m._extract_sound_cues("Wait (hmm) let me think.")
        self.assertEqual(cues, ["hmm"])
        # prose parentheses survive untouched
        cues, t = self.m._extract_sound_cues(
            "(this is just an aside) with words.")
        self.assertEqual(cues, [])
        self.assertIn("aside", t)

    def test_plain_text_untouched(self):
        cues, t = self.m._extract_sound_cues("No sounds here, just words.")
        self.assertEqual((cues, t), ([], "No sounds here, just words."))

    def test_laugh_recipe_shapes_the_syllable(self):
        import types
        import wave

        import numpy as np
        sr = 22050
        base = (0.5 * np.sin(2 * np.pi * 300
                             * np.arange(int(sr * 0.12)) / sr)).astype(np.float32)

        def fake_render(self, text, path):
            with wave.open(path, "wb") as fh:
                fh.setnchannels(1)
                fh.setsampwidth(2)
                fh.setframerate(sr)
                fh.writeframes((base * 32767).astype(np.int16).tobytes())
        self.m._sound_cache = {}
        self.m._speak_file_to = types.MethodType(fake_render, self.m)
        self.m.output_file = "unused.wav"
        pcm, got_sr = self.m._sound_pcm("laugh")
        self.assertEqual(got_sr, sr)
        self.assertGreater(len(pcm), len(base) * 4)
        seg = len(pcm) // 5
        self.assertGreater(float(np.abs(pcm[:seg]).max()),
                           float(np.abs(pcm[-seg:]).max()))

    def test_her_picked_samples_take_the_door(self):
        d = tempfile.mkdtemp()
        sr = 22050
        lens = {}
        for i, f0 in ((1, 300.0), (2, 500.0)):
            y = (0.4 * np.sin(2 * np.pi * f0
                              * np.arange(int(sr * (0.2 + 0.1 * i))) / sr)
                 ).astype(np.float32)
            lens[i] = y.size
            with wave.open(os.path.join(d, f"laugh_{i}.wav"), "wb") as fh:
                fh.setnchannels(1)
                fh.setsampwidth(2)
                fh.setframerate(sr)
                fh.writeframes((y * 32767).astype(np.int16).tobytes())
        os.environ["ASTRA_SOUND_DIR"] = d
        self.m._sound_cache = {}
        vs = self.m._sound_variants("laugh")   # no piper needed: no render stub
        self.assertEqual(len(vs), 2)
        pcm, got_sr = self.m._sound_pcm("laugh")
        self.assertEqual(got_sr, sr)
        self.assertIn(len(pcm), set(lens.values()))

    def test_builder_splits_on_silence(self):
        from tools import sound_assets as sa
        sr = 22050
        burst = 0.5 * np.sin(2 * np.pi * 400 * np.arange(int(sr * 0.5)) / sr)
        gap = np.zeros(int(sr * 0.5))
        x = np.concatenate([gap, burst, gap, burst, gap]).astype(np.float32)
        segs = sa.split_segments(x, sr)
        self.assertEqual(len(segs), 2)
        for s in segs:
            self.assertGreaterEqual(s.size / sr, 0.4)

    def test_her_directions_are_tone(self):
        cases = [
            ("*softens tone* You are kind.", ["soft"]),
            ("*lowers her voice* Between us.", ["low"]),
            ("*softly* I know.", ["soft"]),
            ("(gently) Fine.", ["soft"]),
            ("*a soft wind blows through the trees* Night.", []),
            ("*speaks in a warm, steady voice* Here.", ["warm", "steady"]),
            ("*murmurs* Between us.", ["soft"]),
            ("*her voice drops* Listen.", ["low"]),
            ("*drops the cup on the floor* Oops.", []),
            ("*loudly* Over here!", ["strong"]),
        ]
        for text, want in cases:
            self.assertEqual(self.m._harvest_tone_directions(text), want,
                             text)

    def test_tone_rides_the_flow(self):
        import types
        seen = []
        m = self.m
        m._lock = __import__("threading").Lock()
        m._sound_cache = {}
        m._speak_locked = types.MethodType(
            lambda s, t: seen.append(list(getattr(s, "_tone_now", []))) or 1.0,
            m)
        m._last_end_t = __import__("time").time()   # inside the flow
        m.speak("*softens tone* First clause,")
        m._last_end_t = __import__("time").time()
        m.speak("and the second follows.")
        m._last_end_t = 0.0                          # utterance long over
        m.speak("A brand new thought.")
        self.assertEqual(seen[0], ["soft"])   # the direction's own clause
        self.assertEqual(seen[1], ["soft"])   # carried across the flow
        self.assertEqual(seen[2], [])         # fresh utterance, clean slate

    def test_breath_masks_the_render_gap(self):
        import time as _t
        import types
        sr = 22050
        events = []
        m = self.m
        m._rate = sr
        m.base_path = tempfile.mkdtemp()
        m.piper_bin = __file__          # existence checks only
        m.model = __file__
        m.output_file = os.path.join(m.base_path, "clause.wav")
        m._pitch_now = 0.0

        def fake_render(self, text):
            _t.sleep(0.05)
            events.append("render")

        def fake_play(self, path):
            events.append("play:" + os.path.basename(path))
            return 0.1

        def fake_breath(self, kind, s_r):
            return np.ones(int(s_r * 0.2), dtype=np.float32) * 0.05
        m._speak_file = types.MethodType(fake_render, m)
        m._play_wav = types.MethodType(fake_play, m)
        m._breath_pcm = types.MethodType(fake_breath, m)

        # a fresh utterance owes no breath
        m._last_end_t = 0.0
        m._last_end_kind = ""
        m._speak_locked("First thought,")
        self.assertEqual(events, ["render", "play:clause.wav"])
        self.assertEqual(m._last_end_kind, "short")
        events.clear()
        # at the join, the breath rides OVER the render, never after it
        m._speak_locked("second thought.")
        self.assertIn("play:astra_breath_short.wav", events)
        self.assertLess(events.index("play:astra_breath_short.wav"),
                        events.index("play:clause.wav"))
        self.assertEqual(m._last_end_kind, "full")

    def test_breath_is_her_reversed_h(self):
        import types
        import wave as _wv
        sr = 22050
        # a fake 'ha': 60ms noisy h then 200ms voiced tone
        rng = np.random.default_rng(3)
        hpart = rng.standard_normal(int(sr * 0.06)).astype(np.float32) * 0.3
        vpart = (0.8 * np.sin(2 * np.pi * 200
                              * np.arange(int(sr * 0.2)) / sr)
                 ).astype(np.float32)
        ha = np.concatenate([hpart, vpart])

        def fake_render(self, text, path):
            with _wv.open(path, "wb") as fh:
                fh.setnchannels(1)
                fh.setsampwidth(2)
                fh.setframerate(sr)
                fh.writeframes((ha * 32767).astype(np.int16).tobytes())
        self.m._speak_file_to = types.MethodType(fake_render, self.m)
        self.m._h_bank = None
        b = self.m._breath_pcm("full", sr)
        self.assertAlmostEqual(len(b) / sr, 0.35, places=2)
        self.assertAlmostEqual(float(np.abs(b).max()), 0.08, places=2)
        # pressure equalising (his round-six spec): flow strongest at
        # the start, dying off -- early loudness beats late loudness
        q = len(b) // 4
        self.assertGreater(float(np.sqrt(np.mean(b[:q] ** 2))),
                           float(np.sqrt(np.mean(b[3 * q:] ** 2))))
        # and it is unvoiced turbulence: a leaked 200 Hz tone would be a
        # sharp spike towering over its neighbourhood; broadband breath
        # (even darkened by the stretch) is not
        spec = np.abs(np.fft.rfft(b))
        f200 = int(200 * len(b) / sr)
        hood = spec[max(0, f200 - 30):f200 + 30]
        self.assertLess(float(spec[f200 - 2:f200 + 3].max()),
                        float(np.median(hood)) * 12.0)
