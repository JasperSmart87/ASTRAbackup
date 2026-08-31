"""Her moments become sounds (Jasper, 2026-08-24 22:47: "each *moment*
is a lost opportunity -- give her something she can use to play a sound").

- Breath gets spectral motion (rising brightness = a real inhale shape).
- A sound organ in the mouth: laugh / giggle / sigh / gasp / hmm built
  from HER OWN Piper syllables, DSP-shaped (pitch pattern, shrinking
  gaps, decay). Her laugh is her voice laughing, never a sample of
  someone else.
- Cues from three doors: [[SOUND: name]] (hers, taught in the prompt),
  the *moment* directions (upgraded from spoken interjections), and
  spelled laughter runs ("HA-ha-HA", "oh ho ho") which are performed
  instead of read.
- sentence_watch's "Here are the missing words:" leak joins the
  breath-meta strip.
"""
import io
import py_compile

# ---------------- calling.py: the sentence_watch leak -----------------------
src = io.open("calling.py", encoding="utf-8-sig").read()
old = "    t = re.sub(r\"(?i)here'?s my revised response:?\\s*\", \"\", t)\n"
assert src.count(old) == 1
new = (old +
       "    t = re.sub(r\"(?i)here are the missing words:?\\s*\", \"\", t)\n")
src = src.replace(old, new)
io.open("calling.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("calling.py", doraise=True)
print("calling: missing-words leak stripped")

# ---------------- mouth.py: breath shape + the sound organ ------------------
src = io.open("mouth.py", encoding="utf-8-sig").read()

# 1) breath with spectral motion: crossfade low band -> high band
old = '''    @staticmethod
    def _breath_pcm(kind: str, sr: int):
        import numpy as np
        from scipy import signal as sps
        dur = 0.35 if kind == "full" else 0.18
        n = max(64, int(sr * dur))
        rng = np.random.default_rng(7 if kind == "full" else 11)
        x = rng.standard_normal(n).astype(np.float32)
        lo, hi = 300.0 / (sr / 2), min(0.95, 2000.0 / (sr / 2))
        b, a = sps.butter(2, [lo, hi], btype="band")
        x = sps.lfilter(b, a, x).astype(np.float32)
        rise = int(n * 0.45)
        env = np.concatenate([
            np.hanning(rise * 2)[:rise],
            np.hanning((n - rise) * 2)[n - rise:]]).astype(np.float32)
        x = x * env
        peak = float(np.max(np.abs(x)) or 1.0)
        return (x / peak * 0.07).astype(np.float32)
'''
assert src.count(old) == 1
new = '''    @staticmethod
    def _breath_pcm(kind: str, sr: int):
        """An inhale has spectral MOTION -- brightness rises as air
        speeds up. Two bands crossfaded low->high; flat noise sounded
        like static (Jasper, 22:47)."""
        import numpy as np
        from scipy import signal as sps
        dur = 0.35 if kind == "full" else 0.18
        n = max(64, int(sr * dur))
        rng = np.random.default_rng(7 if kind == "full" else 11)
        x = rng.standard_normal(n).astype(np.float32)

        def band(lo_hz, hi_hz):
            lo = max(0.01, lo_hz / (sr / 2))
            hi = min(0.95, hi_hz / (sr / 2))
            b, a = sps.butter(2, [lo, hi], btype="band")
            return sps.lfilter(b, a, x).astype(np.float32)
        low = band(250.0, 900.0)
        high = band(900.0, 3200.0)
        t = np.linspace(0.0, 1.0, n, dtype=np.float32)
        mix = low * (1.0 - t) + high * t
        rise = int(n * 0.55)
        env = np.concatenate([
            np.hanning(rise * 2)[:rise],
            np.hanning((n - rise) * 2)[n - rise:]]).astype(np.float32)
        mix = mix * env * (0.8 + 0.2 * np.sin(t * 23.0))
        peak = float(np.max(np.abs(mix)) or 1.0)
        return (mix / peak * 0.08).astype(np.float32)
'''
src = src.replace(old, new)

# 2) the sound organ -- inserted before _clean_text's vocal table
old = "    # She has a mouth (Jasper, 2026-08-24): a stage direction that names\n"
assert src.count(old) == 1
organ = '''    # ---- the sound organ (Jasper, 2026-08-24 22:47) --------------------
    # Sounds are built from HER OWN Piper syllables, DSP-shaped: her
    # laugh is her voice laughing, never a sample of someone else.
    # Built lazily on first use, cached for the session.
    _SOUND_RECIPES = {
        # (syllable, [(semitones, gap_ms, amp), ...])
        "laugh":  ("Ha!",  [(3, 70, 1.0), (2, 90, 0.95), (1, 110, 0.85),
                            (0, 150, 0.7), (-2, 0, 0.55)]),
        "giggle": ("Hee!", [(5, 55, 0.8), (6, 55, 0.75), (4, 60, 0.7),
                            (5, 0, 0.6)]),
        "sigh":   ("Ahh",  [(-2, 0, 0.8)]),
        "gasp":   ("Ah!",  [(4, 0, 0.9)]),
        "hmm":    ("Hmm",  [(-2, 0, 0.8)]),
    }
    _SOUND_TAG = re.compile(r"\\[\\[\\s*SOUND\\s*:\\s*([a-z]{2,12})\\s*\\]\\]", re.I)
    _LAUGH_RUN = re.compile(
        r"[\\\"']?\\b(?:(?:ha|he|ho)[- ]?){2,}h?[ae]?[!.]*[\\\"']?", re.I)

    def _sound_pcm(self, name):
        import numpy as np
        cache = getattr(self, "_sound_cache", None)
        if cache is None:
            cache = self._sound_cache = {}
        if name in cache:
            return cache[name]
        recipe = self._SOUND_RECIPES.get(name)
        if not recipe:
            return None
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
            out = np.concatenate(pieces)
            out = np.clip(out, -1.0, 1.0)
            cache[name] = (out, sr)
            return cache[name]
        except Exception as _se:  # noqa: BLE001
            print(f"[MOUTH] sound {name} build failed: {_se}", flush=True)
            cache[name] = None
            return None

    def _play_sound(self, name):
        got = self._sound_pcm(name)
        if not got:
            return 0.0
        import wave

        import numpy as np
        pcm, sr = got
        with wave.open(self.output_file, "wb") as fh:
            fh.setnchannels(1)
            fh.setsampwidth(2)
            fh.setframerate(sr)
            fh.writeframes((pcm * 32767.0).astype(np.int16).tobytes())
        return self._play_wav(self.output_file)

    def _extract_sound_cues(self, text):
        """[[SOUND: x]], *moment* directions, and spelled laughter runs
        all become sound cues; the text they occupied is removed."""
        cues = []
        t = str(text or "")
        for m in self._SOUND_TAG.finditer(t):
            name = m.group(1).lower()
            if name in self._SOUND_RECIPES:
                cues.append(name)
        t = self._SOUND_TAG.sub(" ", t)
        for pat, name in (
                (re.compile(r"\\*[^*]*(?:chuckl|giggl)[^*]*\\*", re.I), "giggle"),
                (re.compile(r"\\*[^*]*laugh[^*]*\\*", re.I), "laugh"),
                (re.compile(r"\\*[^*]*sigh[^*]*\\*", re.I), "sigh"),
                (re.compile(r"\\*[^*]*gasp[^*]*\\*", re.I), "gasp")):
            if pat.search(t):
                cues.append(name)
                t = pat.sub(" ", t)
        if self._LAUGH_RUN.search(t):
            cues.append("laugh")
            t = self._LAUGH_RUN.sub(" ", t)
        return cues[:3], re.sub(r"\\s{2,}", " ", t).strip()

'''
src = src.replace(old, organ + old)

# 3) speak() plays cues around the words
old = ('    def speak(self, text):\n'
       '        tone_words = self._parse_tone(text)\n'
       '        clean_text = self._clean_text(text)\n')
assert src.count(old) == 1
new = ('    def speak(self, text):\n'
       '        tone_words = self._parse_tone(text)\n'
       '        sound_cues, text = ((self._extract_sound_cues(text))\n'
       '                            if os.environ.get("ASTRA_MOUTH_SOUNDS", "1")\n'
       '                            != "0" else ([], text))\n'
       '        clean_text = self._clean_text(text)\n')
src = src.replace(old, new)
old = ('        if not clean_text:\n'
       '            return 0.0\n'
       '        with self._lock:\n'
       '            self._tone_now = tone_words\n')
assert src.count(old) == 1
new = ('        if not clean_text and not sound_cues:\n'
       '            return 0.0\n'
       '        with self._lock:\n'
       '            _d_snd = 0.0\n'
       '            for _cue in sound_cues:\n'
       '                _d_snd += float(self._play_sound(_cue) or 0.0)\n'
       '            if not clean_text:\n'
       '                return _d_snd\n'
       '            self._tone_now = tone_words\n')
src = src.replace(old, new)

# 4) helpers: render-to-path + pcm-level pitch shift extracted from the
#    wav shifter (the wav path keeps working through the same core)
old = "    @staticmethod\n    def _pitch_shift_wav(path, semitones):\n"
assert src.count(old) == 1
helpers = '''    def _speak_file_to(self, text, path):
        """Render one syllable to a specific path via the normal piper
        pipeline (used by the sound organ)."""
        keep = self.output_file
        try:
            self.output_file = path
            self._speak_file(text)
        finally:
            self.output_file = keep

    @staticmethod
    def _shift_pcm(x, sr, semitones):
        import numpy as np
        from scipy import signal as sps
        r = 2.0 ** (float(semitones) / 12.0)
        n_res = max(16, int(round(len(x) / r)))
        y = sps.resample_poly(x, n_res, len(x))
        nper, hop = 1024, 256
        f, t, Z = sps.stft(y, nperseg=nper, noverlap=nper - hop, window="hann")
        n_out = max(2, int(round(Z.shape[1] * r)))
        pos = np.linspace(0, Z.shape[1] - 1, n_out)
        mag = np.abs(Z)
        phase = np.angle(Z)
        dphi = np.diff(phase, axis=1)
        dphi = np.concatenate([phase[:, :1], dphi], axis=1)
        expect = (2.0 * np.pi * hop / nper) * np.arange(Z.shape[0])[:, None]
        dev = dphi - expect
        dev = (dev + np.pi) % (2.0 * np.pi) - np.pi
        adv = expect + dev
        out_mag = np.empty((Z.shape[0], n_out), dtype=np.float32)
        out_phase = np.empty_like(out_mag)
        acc = phase[:, 0].copy()
        for i, p_ in enumerate(pos):
            j = int(p_)
            frac = p_ - j
            j2 = min(j + 1, Z.shape[1] - 1)
            out_mag[:, i] = (1.0 - frac) * mag[:, j] + frac * mag[:, j2]
            out_phase[:, i] = acc
            acc = acc + (1.0 - frac) * adv[:, j] + frac * adv[:, j2]
        _, z = sps.istft(out_mag * np.exp(1j * out_phase), window="hann",
                         nperseg=nper, noverlap=nper - hop)
        return np.clip(z, -1.0, 1.0).astype(np.float32)

    @staticmethod
    def _pitch_shift_wav(path, semitones):
'''
src = src.replace(old, helpers)
io.open("mouth.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("mouth.py", doraise=True)
print("mouth: the sound organ is in")

# ---------------- brain.py: teach [[SOUND:]] beside [[TONE:]] ---------------
src = io.open("brain.py", encoding="utf-8-sig").read()
old = "        [[TONE: <slow | fast | soft | strong | steady | warm>]]\n"
assert src.count(old) == 1
new = ("        [[SOUND: <laugh | giggle | sigh | gasp | hmm>]]\n"
       "        A real sound in my own voice, not the word for one. When I\n"
       "        would laugh, I LAUGH -- the tag plays it; writing ha-ha only\n"
       "        makes the reader read letters. Use it where the moment is.\n\n"
       "        [[TONE: <slow | fast | soft | strong | steady | warm>]]\n")
src = src.replace(old, new)
io.open("brain.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("brain.py", doraise=True)
print("brain: she is taught to actually laugh")
