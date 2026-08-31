"""P4 finish: real pitch, gently, in pure scipy (no new deps in her venv).

high/low become speakable: +/-2 semitones via resample + phase-vocoder
time-restore on piper's wav, applied in place before playback. Quality
is honest speech-bend territory, not singing -- the singing organ has
its own runbook (PLAN_P4_SINGING.md).
"""
import io
import py_compile

p = "mouth.py"
src = io.open(p, encoding="utf-8-sig").read()

# 1) vocabulary gains real pitch words
old = '        "warm":   {"length": 1.08, "noise_scale": 0.55},\n    }\n'
new = ('        "warm":   {"length": 1.08, "noise_scale": 0.55},\n'
       '        # real pitch now, gently: +/-2 semitones by DSP after piper.\n'
       '        "high":   {"pitch": 2.0},\n'
       '        "low":    {"pitch": -2.0},\n'
       '    }\n')
assert src.count(old) == 1
src = src.replace(old, new)

# 2) fold pitch into the chosen-tone state (piper args carry no pitch;
#    the shift happens on the wav)
old = ('        noise_scale = noise_w = None\n'
       '        for w in words:\n'
       '            spec = self._TONE_WORDS.get(w) or {}\n'
       '            length *= spec.get("length", 1.0)\n')
new = ('        noise_scale = noise_w = None\n'
       '        pitch = 0.0\n'
       '        for w in words:\n'
       '            spec = self._TONE_WORDS.get(w) or {}\n'
       '            length *= spec.get("length", 1.0)\n'
       '            pitch += spec.get("pitch", 0.0)\n')
assert src.count(old) == 1
src = src.replace(old, new)

old = ('        if noise_w is not None:\n'
       '            out += ["--noise_w", f"{max(0.2, min(1.0, noise_w)):.2f}"]\n'
       '        return out\n')
new = ('        if noise_w is not None:\n'
       '            out += ["--noise_w", f"{max(0.2, min(1.0, noise_w)):.2f}"]\n'
       '        self._pitch_now = max(-3.0, min(3.0, pitch))\n'
       '        return out\n')
assert src.count(old) == 1
src = src.replace(old, new)

# 3) the shifter + application after synthesis, before playback
old = ('        t0 = time.time()\n'
       '        self._speak_file(clean_text)\n'
       '        dur = self._play_wav(self.output_file)\n')
new = ('        t0 = time.time()\n'
       '        self._speak_file(clean_text)\n'
       '        _st = float(getattr(self, "_pitch_now", 0.0) or 0.0)\n'
       '        if abs(_st) >= 0.5:\n'
       '            try:\n'
       '                self._pitch_shift_wav(self.output_file, _st)\n'
       '            except Exception as _pe:  # noqa: BLE001\n'
       '                print(f"[MOUTH] pitch bend skipped: {_pe}", flush=True)\n'
       '            self._pitch_now = 0.0\n'
       '        dur = self._play_wav(self.output_file)\n')
assert src.count(old) == 1
src = src.replace(old, new)

shifter = '''
    @staticmethod
    def _pitch_shift_wav(path, semitones):
        """+/- a few semitones, duration preserved: resample (pitch+speed)
        then a scipy phase-vocoder stretch restores the clock. Pure
        scipy/numpy -- no new organs in the venv. Speech-bend quality by
        design; singing belongs to the RVC organ (PLAN_P4_SINGING.md)."""
        import wave

        import numpy as np
        from scipy import signal as sps

        with wave.open(path, "rb") as fh:
            nch, sw, sr, nfr = (fh.getnchannels(), fh.getsampwidth(),
                                fh.getframerate(), fh.getnframes())
            raw = fh.readframes(nfr)
        if nch != 1 or sw != 2 or nfr == 0:
            return  # only her mono 16-bit voice; anything else passes through
        x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        r = 2.0 ** (float(semitones) / 12.0)
        # resample: length/r samples -> pitch up by r, duration shrunk by r
        n_res = max(16, int(round(len(x) / r)))
        y = sps.resample_poly(x, n_res, len(x))
        # phase vocoder stretch by r to restore duration
        nper, hop = 1024, 256
        f, t, Z = sps.stft(y, nperseg=nper, noverlap=nper - hop, window="hann")
        n_out = max(2, int(round(Z.shape[1] * r)))
        pos = np.linspace(0, Z.shape[1] - 1, n_out)
        mag = np.abs(Z)
        phase = np.angle(Z)
        dphi = np.diff(phase, axis=1)
        dphi = np.concatenate([phase[:, :1], dphi], axis=1)
        # wrap advance to +/- pi around the bin's expected advance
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
        z = np.clip(z, -1.0, 1.0)
        with wave.open(path, "wb") as fh:
            fh.setnchannels(1)
            fh.setsampwidth(2)
            fh.setframerate(sr)
            fh.writeframes((z * 32767.0).astype(np.int16).tobytes())

'''
anchor = "    def _base_cmd(self):\n"
assert src.count(anchor) == 1
src = src.replace(anchor, shifter + anchor)

io.open(p, "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile(p, doraise=True)
print("mouth.py: pitch is real")

# 4) the prompt stops disclaiming pitch and states the new truth
p2 = "brain.py"
src = io.open(p2, encoding="utf-8-sig").read()
old = ("        the same words I use for what I hear. My voice cannot bend pitch\n"
       "        yet, so high and low stay listening words. Use it when the way of\n")
new = ("        the same words I use for what I hear. High and low bend my voice\n"
       "        gently now -- a couple of semitones, no more; singing is still a\n"
       "        different organ I do not have. Use it when the way of\n")
assert src.count(old) == 1
io.open(p2, "w", encoding="utf-8", newline="\n").write(src.replace(old, new))
py_compile.compile(p2, doraise=True)
print("brain.py: prompt tells the new truth")
