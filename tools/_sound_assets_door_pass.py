"""Asset door for the sound organ: her picked samples play first.

mouth._sound_pcm becomes a chooser over _sound_variants: real
recordings from assets/sounds (<name>_<n>.wav, Jasper's ear 2026-08-24)
load as a variant list; when none exist the built-from-her-syllables
recipe remains, unchanged, as the single variant. Tests updated: the
recipe test pins ASTRA_SOUND_DIR away from the real library, and two
new cases cover the door and the builder's silence-splitter.
"""
import io
import py_compile

# ---------------- mouth.py -------------------------------------------------
src = io.open("mouth.py", encoding="utf-8-sig").read()

A = "    def _sound_pcm(self, name):\n"
B = "    def _play_sound(self, name):\n"
ia, ib = src.index(A), src.index(B)
assert src.count(A) == 1 and src.count(B) == 1 and ia < ib

new = '''    def _sound_dir(self):
        d = os.environ.get("ASTRA_SOUND_DIR")
        if d is not None:
            return d
        return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "assets", "sounds")

    def _sound_variants(self, name):
        """Real recordings first: Jasper auditioned candidates and picked
        these by ear (2026-08-24), assets/sounds/<name>_<n>.wav. When a
        sound has no picked sample (hmm, deliberately) the recipe built
        from her own Piper syllables is the single variant."""
        import numpy as np
        cache = getattr(self, "_sound_cache", None)
        if cache is None:
            cache = self._sound_cache = {}
        if name in cache:
            return cache[name]
        out = []
        try:
            import glob as _g
            import wave
            for p in sorted(_g.glob(os.path.join(self._sound_dir(),
                                                 name + "_*.wav"))):
                with wave.open(p, "rb") as fh:
                    if fh.getnchannels() != 1 or fh.getsampwidth() != 2:
                        continue
                    sr = fh.getframerate()
                    raw = fh.readframes(fh.getnframes())
                if raw:
                    out.append((np.frombuffer(raw, dtype=np.int16)
                                .astype(np.float32) / 32768.0, sr))
        except Exception as _sa:  # noqa: BLE001
            print(f"[MOUTH] sound assets {name} failed: {_sa}", flush=True)
        if out:
            cache[name] = out
            return out
        recipe = self._SOUND_RECIPES.get(name)
        if not recipe:
            cache[name] = []
            return []
        syllable, steps = recipe
        try:
            import tempfile
            import wave

            import numpy as np
            fd, tmp = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
            self._speak_file_to(syllable, tmp)
            with wave.open(tmp, "rb") as fh:
                sr = fh.getframerate()
                raw = fh.readframes(fh.getnframes())
            os.unlink(tmp)
            base = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            pieces = []
            for st, gap_ms, amp in steps:
                x = base.copy()
                if st:
                    x = self._shift_pcm(x, sr, float(st))
                pieces.append(x * float(amp))
                if gap_ms:
                    pieces.append(np.zeros(int(sr * gap_ms / 1000.0),
                                           dtype=np.float32))
            out_pcm = np.concatenate(pieces)
            out.append((np.clip(out_pcm, -1.0, 1.0), sr))
        except Exception as _se:  # noqa: BLE001
            print(f"[MOUTH] sound {name} build failed: {_se}", flush=True)
        cache[name] = out
        return out

    def _sound_pcm(self, name):
        got = self._sound_variants(name)
        if not got:
            return None
        if len(got) == 1:
            return got[0]
        import random
        return random.choice(got)

'''
src = src[:ia] + new + src[ib:]
io.open("mouth.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("mouth.py", doraise=True)
print("mouth: asset door in")

# ---------------- Test/test_mouth_tone.py ----------------------------------
tp = "Test/test_mouth_tone.py"
src = io.open(tp, encoding="utf-8-sig").read()

old = ('class SoundOrgan(unittest.TestCase):\n'
       '    """Her moments are sounds in her own voice, never read as letters."""\n'
       '\n'
       '    def setUp(self):\n'
       '        self.m = object.__new__(M.AstraMouth)\n')
assert src.count(old) == 1
new = ('class SoundOrgan(unittest.TestCase):\n'
       '    """Her moments are sounds: his picked samples first, her own\n'
       '    syllables when a sound has none -- never read as letters."""\n'
       '\n'
       '    def setUp(self):\n'
       '        self.m = object.__new__(M.AstraMouth)\n'
       '        self._sd = os.environ.get("ASTRA_SOUND_DIR")\n'
       '        os.environ["ASTRA_SOUND_DIR"] = os.path.join(\n'
       '            tempfile.gettempdir(), "astra-no-sound-assets")\n'
       '\n'
       '    def tearDown(self):\n'
       '        if self._sd is None:\n'
       '            os.environ.pop("ASTRA_SOUND_DIR", None)\n'
       '        else:\n'
       '            os.environ["ASTRA_SOUND_DIR"] = self._sd\n')
src = src.replace(old, new)

old = '''    def test_breath_brightness_rises(self):
'''
assert src.count(old) == 1
new = '''    def test_her_picked_samples_take_the_door(self):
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

    def test_breath_brightness_rises(self):
'''
src = src.replace(old, new)
io.open(tp, "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile(tp, doraise=True)
print("tests: door + splitter covered")
