import json
import os
import sys
import re
import subprocess
import threading
import time

try:
    import pyaudio
    HAS_PYAUDIO = True
except ImportError:
    HAS_PYAUDIO = False
    pyaudio = None


class AstraMouth:
    # E (2026-09-02): her mouth can be stopped mid-word. _stop is set by
    # stop(); _play_wav checks it between chunks and returns what it
    # actually played. last_speech is the record of the last utterance:
    # finished, or cancelled and why. Set up lazily so an AstraMouth built
    # before this existed still works.
    _MISSING_WARNED = False

    def __init__(self, piper_path="./piper.exe"):
        self.base_path = os.path.dirname(os.path.abspath(__file__))
        # External voice-asset dir (piper.exe + the .onnx voice) for when they
        # live outside the repo. Defaults to the repo root, so an in-repo
        # piper\ or a copied-in .onnx is found with no env set at all.
        # (Was a hardcoded C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin,
        #  dead since the tree moved to C:\Astra\ASTRA-main.)
        virgin = os.environ.get("ASTRA_VOICE_ASSETS_DIR", "").strip() or self.base_path
        # pip install piper-tts puts piper.exe in the running
        # interpreter's Scripts dir. Derived from sys.executable rather
        # than hardcoding ".venv", so it survives the venv being renamed
        # or rebuilt, and finds nothing at all outside a venv.
        _scripts = os.path.dirname(os.path.abspath(sys.executable))
        possible_paths = [
            os.path.abspath(piper_path),
            os.path.join(_scripts, "piper.exe"),
            os.path.join(_scripts, "piper"),
            os.path.join(self.base_path, "piper", "piper.exe"),
            os.path.join(self.base_path, "piper.exe"),
            os.path.join(virgin, "piper", "piper.exe"),
            os.path.join(virgin, "piper.exe"),
        ]
        self.piper_bin = None
        for path in possible_paths:
            if os.path.exists(path):
                self.piper_bin = path
                break
        if not self.piper_bin:
            self.piper_bin = os.path.abspath(piper_path)

        model_candidates = [
            os.path.join(self.base_path, "en_GB-alba-medium.onnx"),
            os.path.join(virgin, "en_GB-alba-medium.onnx"),
        ]
        self.model = next(
            (m for m in model_candidates if os.path.exists(m)),
            model_candidates[0],
        )
        self.config = self.model + ".json"
        self.output_file = os.path.join(self.base_path, "astra_voice.wav")
        self._lock = threading.Lock()
        self._rate = 22050
        try:
            with open(self.config, encoding="utf-8") as fh:
                cfg = json.load(fh)
            self._rate = int(cfg.get("audio", {}).get("sample_rate") or 22050)
        except Exception:
            # No voice config beside the .onnx (or a truncated one): keep the
            # 22050 Hz rate en_GB-alba-medium was trained at, so playback is the
            # right speed instead of chipmunked.
            pass
        self._check_assets()

    def _check_assets(self):
        missing = []
        if not os.path.exists(self.model):
            missing.append("model")
        if not self.piper_bin or not os.path.exists(self.piper_bin):
            missing.append("piper")
        if missing and not AstraMouth._MISSING_WARNED:
            print(f"[MOUTH] Voice offline (missing: {', '.join(missing)}).")
            AstraMouth._MISSING_WARNED = True

    def warmup(self):
        """Load the installed CPU voice in the background without making sound."""
        def prepare():
            try:
                import piper_runtime
                command = self._base_cmd()
                if piper_runtime.supports(command):
                    piper_runtime.warm(command)
            except Exception as error:
                print(f'[MOUTH] voice warmup skipped: {error}', flush=True)
        threading.Thread(target=prepare, name='piper-warmup', daemon=True).start()

    # ---- the sound organ (Jasper, 2026-08-24 22:47) --------------------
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
        # she reached for *ahem* on her own (live 2026-08-25 13:38)
        # and got silence -- her own rendered throat-clear now
        "ahem":   ("Ahem.", [(0, 0, 0.9)]),
    }
    _SOUND_TAG = re.compile(r"\[\[\s*SOUND\s*:\s*([a-z]{2,12})\s*\]\]", re.I)
    # ah- joins the run (Ah-ha-ha-HA left a dangling Ah-), and a
    # trailing oh/ho/ah run is mirth coming down, not three flat
    # Ohs (live 13:38: 'Oh, oh, oh,' read like a lift announcement).
    _LAUGH_RUN = re.compile(
        r"[\"']?\b(?:(?:ha|he|ho|ah)[- ]?){2,}h?[ae]?[!.]*[\"']?"
        r"(?:\s*(?:oh|ho|ah)[,!]?){0,4}", re.I)

    def _sound_dir(self):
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
        names = []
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
                    names.append(os.path.basename(p))
        except Exception as _sa:  # noqa: BLE001
            print(f"[MOUTH] sound assets {name} failed: {_sa}", flush=True)
        if out:
            cache[name] = out
            cache[name + "/files"] = names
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
        import random
        idx = 0 if len(got) == 1 else random.randrange(len(got))
        files = (getattr(self, "_sound_cache", {}) or {}).get(
            name + "/files") or []
        # a wrong-sounding variant must be nameable to be banished
        print(f"[SOUND] {name} -> "
              + (files[idx] if idx < len(files) else "(built recipe)"),
              flush=True)
        return got[idx]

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
                (re.compile(r"\*[^*]*(?:chuckl|giggl)[^*]*\*", re.I), "giggle"),
                (re.compile(r"\*[^*]*laugh[^*]*\*", re.I), "laugh"),
                (re.compile(r"\*[^*]*sigh[^*]*\*", re.I), "sigh"),
                (re.compile(r"\*[^*]*gasp[^*]*\*", re.I), "gasp"),
                # she TAUGHT Jasper "(laughs)" while explaining the
                # module (live 2026-08-25 11:35) -- so it works now.
                # Exact-word parentheticals only; prose parens survive.
                (re.compile(r"\(\s*(?:chuckles?|giggles?)\s*\)", re.I),
                 "giggle"),
                (re.compile(r"\(\s*laughs?\s*\)", re.I), "laugh"),
                (re.compile(r"\(\s*sighs?\s*\)", re.I), "sigh"),
                (re.compile(r"\(\s*gasps?\s*\)", re.I), "gasp"),
                (re.compile(r"\(\s*hmm+\s*\)", re.I), "hmm"),
                (re.compile(r"\*[^*]*ahem[^*]*\*", re.I), "ahem"),
                (re.compile(r"\(\s*ahem\s*\)", re.I), "ahem"),
                (re.compile(r"\*[^*]*clears? (?:her |my )?throat[^*]*\*",
                            re.I), "ahem")):
            if pat.search(t):
                cues.append(name)
                t = pat.sub(" ", t)
        if self._LAUGH_RUN.search(t):
            cues.append("laugh")
            t = self._LAUGH_RUN.sub(" ", t)
        return cues[:3], re.sub(r"\s{2,}", " ", t).strip()

    # She has a mouth (Jasper, 2026-08-24): a stage direction that names
    # a SOUND becomes that sound -- Piper performs it. Directions naming
    # what only a face or body can do stay silent here; they are not
    # speech. Channel tags are never speech either.
    _VOCAL = [
        (re.compile(r"\*[^*]*(?:chuckl|giggl)[^*]*\*", re.I), " Heh heh. "),
        (re.compile(r"\*[^*]*laugh[^*]*\*", re.I), " Haha! "),
        (re.compile(r"\*[^*]*sigh[^*]*\*", re.I), " Ahh. "),
        (re.compile(r"\*[^*]*gasp[^*]*\*", re.I), " Oh! "),
        (re.compile(r"\*[^*]*(?:cough|ahem)[^*]*\*", re.I), " Ahem. "),
        (re.compile(r"\*[^*]*sneeze[^*]*\*", re.I), " Achoo! "),
        (re.compile(r"\*[^*]*(?:humm|hmm)[^*]*\*", re.I), " Hmm. "),
        (re.compile(r"\*[^*]*groan[^*]*\*", re.I), " Ugh. "),
        (re.compile(r"\*[^*]*yawn[^*]*\*", re.I), " Mmmh. "),
        (re.compile(r"\*[^*]*(?:sob|cry|cries|weep)[^*]*\*", re.I), " Oh... "),
    ]

    # P4: her CHOSEN tone. The same words her hearing uses (tone.py
    # labels), minus pitch: Piper has no pitch control, so high/low stay
    # heard-only words -- her ears can name what this larynx cannot bend.
    # A future voice-conversion organ adds pitch; nothing here pretends to.
    _TONE_WORDS = {
        "slow":   {"length": 1.18},
        "fast":   {"length": 0.86},
        "quick":  {"length": 0.86},
        "soft":   {"noise_scale": 0.45, "noise_w": 0.55},
        "strong": {"noise_scale": 0.85},
        "steady": {"noise_w": 0.40},
        "warm":   {"length": 1.08, "noise_scale": 0.55},
        # real pitch now, gently: +/-2 semitones by DSP after piper.
        "high":   {"pitch": 2.0},
        "low":    {"pitch": -2.0},
    }
    _TONE_TAG = re.compile(r"\[\[\s*TONE\s*:\s*([^\]]{1,40})\]\]", re.I)

    # her natural direction language -> the nine tone words. Anchored:
    # a direction harvests only when it names the instrument (tone,
    # voice, pitch...) or is a bare delivery adverb (*softly*) -- so
    # narration like *a soft wind blows* stays untouched.
    _TONE_DIR = re.compile(r"\*([^*]{1,60})\*|\(([^()]{1,60})\)")
    _TONE_ANCHORS = ("tone", "voice", "pitch", "whisper", "volume",
                     "register", "speak", "sound", "murmur")
    _TONE_MAP = (
        ("soften", "soft"), ("soft", "soft"), ("gentl", "soft"),
        ("sooth", "soft"), ("quiet", "soft"), ("hush", "soft"),
        ("whisper", "soft"), ("tender", "soft"),
        ("lower", "low"), ("deep", "low"), ("low", "low"),
        ("higher", "high"), ("high", "high"), ("rais", "high"),
        ("bright", "high"),
        ("slow", "slow"), ("measur", "slow"), ("deliberat", "slow"),
        ("quicken", "fast"), ("fast", "fast"), ("rapid", "fast"),
        ("hurried", "fast"),
        ("warm", "warm"),
        ("strong", "strong"), ("firm", "strong"),
        ("steady", "steady"), ("steadi", "steady"), ("calm", "steady"),
        ("compos", "steady"),
        # variant vocabulary (his question, 2026-08-25): concept-words
        # she plausibly reaches for. The anchor/bare-adverb gate keeps
        # narration safe -- *drops the cup* has no anchor and stays.
        ("murmur", "soft"), ("mutter", "soft"), ("breath", "soft"),
        ("drop", "low"), ("sink", "low"), ("husk", "low"),
        ("mellow", "warm"),
        ("loud", "strong"), ("boom", "strong"), ("bold", "strong"),
        ("brisk", "fast"), ("hurr", "fast"), ("excit", "fast"),
    )

    def _harvest_tone_directions(self, text):
        """Tone words from her OWN stage directions -- *softens tone*,
        *lowers her voice*, bare *softly*. Read-only: the directions
        stay in the text for the chat and the other doors."""
        out = []
        for m in self._TONE_DIR.finditer(str(text or "")):
            body = (m.group(1) or m.group(2) or "").lower().strip()
            if not body:
                continue
            words = re.findall(r"[a-z]+", body)
            anchored = any(a in body for a in self._TONE_ANCHORS)
            bare_adverb = len(words) <= 2
            if not (anchored or bare_adverb):
                continue
            for w in words:
                for pref, vocab in self._TONE_MAP:
                    if w.startswith(pref):
                        out.append(vocab)
                        break
        return list(dict.fromkeys(out))

    def _parse_tone(self, text):
        """Collect [[TONE: ...]] words. _clean_text strips the tags."""
        words = []
        for m in self._TONE_TAG.finditer(str(text or "")):
            words += [w for w in m.group(1).lower().split()
                      if w in self._TONE_WORDS]
        return words

    def _tone_args(self, words, base_args):
        """Fold chosen tone into piper args. Baseline length survives as a
        factor; chosen words multiply it. Clamped so no word can caricature."""
        if os.environ.get("ASTRA_MOUTH_TONE", "1") == "0" or not words:
            return base_args
        length = 1.0
        for a in range(len(base_args) - 1):
            if base_args[a] == "--length_scale":
                try:
                    length = float(base_args[a + 1])
                except ValueError:
                    # base_args is built by _length_scale_args, which always formats the
                    # scale with f"{x:.3f}"; a non-numeric one could only come from a
                    # hand-built arg list, and tone still folds onto the 1.0 baseline.
                    pass
        noise_scale = noise_w = None
        pitch = 0.0
        for w in words:
            spec = self._TONE_WORDS.get(w) or {}
            length *= spec.get("length", 1.0)
            pitch += spec.get("pitch", 0.0)
            if "noise_scale" in spec:
                noise_scale = spec["noise_scale"]
            if "noise_w" in spec:
                noise_w = spec["noise_w"]
        out = []
        length = max(0.70, min(1.40, length))
        if abs(length - 1.0) > 0.01:
            out += ["--length_scale", f"{length:.3f}"]
        if noise_scale is not None:
            out += ["--noise_scale", f"{max(0.2, min(1.0, noise_scale)):.2f}"]
        if noise_w is not None:
            out += ["--noise_w", f"{max(0.2, min(1.0, noise_w)):.2f}"]
        self._pitch_now = max(-3.0, min(3.0, pitch))
        return out

    # She breathes between streamed clauses (Jasper, 2026-08-24):
    # short inhale after a comma-ended clause, full inhale after a stop.
    # Synthesized once in scipy -- band-passed noise under a soft
    # envelope, quiet beneath her speech. ASTRA_MOUTH_BREATH=0 kills it.
    _JOIN_GAP_S = 4.0

    def _her_h_bank(self, sr: int):
        """Distinct [h] onsets from different syllables of hers. A
        breath CHAINS different h's; looping one was a stutter
        (Jasper, 2026-08-25 round five). None on any failure."""
        cached = getattr(self, "_h_bank", None)
        if cached is not None:
            return cached if isinstance(cached, list) else None
        import tempfile
        import wave as _wv

        import numpy as np
        bank = []
        try:
            for text in ("ha.", "heh.", "hee."):
                fd, tmp = tempfile.mkstemp(suffix=".wav")
                os.close(fd)
                self._speak_file_to(text, tmp)
                with _wv.open(tmp, "rb") as fh:
                    y = (np.frombuffer(fh.readframes(fh.getnframes()),
                                       dtype=np.int16).astype(np.float32)
                         / 32768.0)
                os.unlink(tmp)
                fr = max(1, int(sr * 0.01))
                cut = len(y)
                emax = float(np.abs(y).max() or 1.0)
                for k in range(1, (len(y) - fr) // fr):
                    seg = y[k * fr:(k + 1) * fr]
                    zcr = float(np.mean(np.abs(np.diff(np.sign(seg))) > 0))
                    eng = float(np.sqrt(np.mean(seg ** 2))) / emax
                    if zcr < 0.18 and eng > 0.35:
                        cut = k * fr
                        break
                h = y[:max(cut, int(sr * 0.03))]
                pk = float(np.abs(h).max() or 1.0)
                if pk > 0.001:
                    bank.append(h / pk)
            if not bank:
                raise RuntimeError("no h extracted")
            spec_cent = []
            for h in bank:
                sp = np.abs(np.fft.rfft(h))
                spec_cent.append(float(np.sum(sp * np.arange(len(sp)))
                                       / (sp.sum() or 1)))
            self._h_bank = [h for _, h in sorted(
                zip(spec_cent, bank), key=lambda t: t[0])]
        except Exception as _he:  # noqa: BLE001
            print(f"[MOUTH] her-h unavailable: {_he}", flush=True)
            self._h_bank = False
            return None
        return self._h_bank

    def _breath_pcm(self, kind: str, sr: int):
        """An inhale has spectral MOTION -- brightness rises as air
        speeds up. Two bands crossfaded low->high; flat noise sounded
        like static (Jasper, 22:47)."""
        import numpy as np
        from scipy import signal as sps
        dur = 0.35 if kind == "full" else 0.18
        # A certified breath is a FROZEN FILE Jasper approved -- never a
        # fresh synthesis. Piper rolls new dice every render; a rebuild
        # destroyed his certified take once (2026-08-25). His ear pins
        # the exact bytes; synthesis below is only the fallback.
        try:
            import wave as _wvc
            _cert = os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "assets",
                "sounds_certified",
                "breath_full_in.wav" if kind == "full"
                else "breath_short_in.wav")
            _ck = getattr(self, "_cert_breath", {})
            if kind not in _ck and os.path.exists(_cert):
                with _wvc.open(_cert, "rb") as fh:
                    _y = (np.frombuffer(fh.readframes(fh.getnframes()),
                                        dtype=np.int16).astype(np.float32)
                          / 32768.0)
                _pk = float(np.abs(_y).max() or 1.0)
                _ck[kind] = (_y / _pk * 0.08).astype(np.float32)
                self._cert_breath = _ck
            if kind in _ck:
                return _ck[kind]
        except Exception as _ce:  # noqa: BLE001
            print(f"[MOUTH] certified breath unreadable: {_ce}", flush=True)
        bank = self._her_h_bank(sr)
        if bank:
            # HIS recipe (round six, his ear): forward h's bright->dark,
            # RMS-matched, long crossfades, bumps flattened, one smooth
            # decay -- pressure equalising -- and the last 0.05s clipped.
            need = int(sr * dur)
            xf = max(64, int(sr * 0.045))
            parts = [h / (float(np.sqrt(np.mean(h ** 2))) or 1.0)
                     for h in reversed(bank)]     # bright -> dark
            x = parts[0].copy()
            for nxt in parts[1:]:
                a, b = x[-xf:], nxt[:xf]
                mix = a * np.linspace(1, 0, xf) + b * np.linspace(0, 1, xf)
                x = np.concatenate([x[:-xf], mix, nxt[xf:]])
            tgt = need + int(sr * 0.05)
            if len(x) < tgt:   # stretch by interpolation, never loop
                idx = np.linspace(0, len(x) - 1, tgt)
                x = np.interp(idx, np.arange(len(x)), x).astype(np.float32)
            x = x[:tgt]
            env = np.abs(x)
            win = max(1, int(sr * 0.03))
            env = np.convolve(env, np.ones(win) / win, mode="same")
            x = x / np.maximum(env, float(env.max()) * 0.12)
            n2 = len(x)
            env2 = np.linspace(1.0, 0.12, n2) ** 1.4
            a2 = max(8, int(sr * 0.02))
            env2[:a2] *= np.linspace(0.3, 1, a2)
            x = (x * env2)[:need]
            f = max(8, int(sr * 0.004))
            x[-f:] *= np.linspace(1, 0, f)
            peak = float(np.max(np.abs(x)) or 1.0)
            return (x / peak * 0.08).astype(np.float32)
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

    def _append_breath(self, path, kind):
        import wave

        import numpy as np
        with wave.open(path, "rb") as fh:
            nch, sw, sr, nfr = (fh.getnchannels(), fh.getsampwidth(),
                                fh.getframerate(), fh.getnframes())
            raw = fh.readframes(nfr)
        if nch != 1 or sw != 2 or nfr == 0:
            return
        breath = (self._breath_pcm(kind, sr) * 32767.0).astype(np.int16)
        with wave.open(path, "wb") as fh:
            fh.setnchannels(1)
            fh.setsampwidth(2)
            fh.setframerate(sr)
            fh.writeframes(raw + breath.tobytes())

    # Body and face directions: silent, never spoken (sound directions are _VOCAL and
    # _extract_sound_cues; delivery directions are the tone vocabulary below).
    _STAGE_WORDS = re.compile(
        r"\b(?:smil(?:e|es|ing)|grin(?:s|ning)?|nod(?:s|ding)?|wink(?:s|ing)?|paus(?:e|es|ing)|"
        r"lean(?:s|ing)|tilt(?:s|ing)|shrug(?:s|ging)?|blink(?:s|ing)|frown(?:s|ing)|wav(?:es|ing)|"
        r"beam(?:s|ing)|hug(?:s|ging)|glanc(?:e|es|ing)|gestur(?:e|es|ing)|bow(?:s|ing)|stretch(?:es|ing)|"
        r"smirk(?:s|ing)?|exhal(?:e|es|ing)|inhal(?:e|es|ing)|breath(?:es|ing)|sniff(?:s|ing)|"
        r"whistl(?:e|es|ing)|hum(?:s|ming)|clap(?:s|ping)|blush(?:es|ing)|squint(?:s|ing)|tap(?:s|ping)|"
        r"ponder(?:s|ing)|thinks|looks|turns|sits|stands|steps|reaches|raises|rolls|shakes|scratch(?:es|ing)|"
        r"softly|quietly|gently|warmly|slowly|thoughtfully|playfully|teasingly)\b", re.I)

    def _is_direction(self, inner):
        """True for a *span* that is a stage, sound or delivery direction, using the same
        vocabularies the mouth already acts on: _VOCAL sounds, _extract_sound_cues sounds,
        the tone directions (anchored, or a bare adverb that maps to a tone word), and
        body directions (_STAGE_WORDS)."""
        span = "*" + inner + "*"
        if any(p.search(span) for p, _ in self._VOCAL):
            return True
        if re.search(r"chuckl|giggl|laugh|sigh|gasp|ahem|clears? (?:her |my )?throat", inner, re.I):
            return True
        low = inner.lower()
        words = re.findall(r"[a-z]+", low)
        if any(a in low for a in self._TONE_ANCHORS):
            return True
        if len(words) <= 2 and any(w.startswith(pref) for w in words for pref, _ in self._TONE_MAP):
            return True
        return bool(self._STAGE_WORDS.search(inner))

    def _emphasis_or_drop(self, match):
        """ASTRA_SPEAK_EMPHASIS (default on): *exactly* is emphasis, so the word is spoken;
        a direction (*sighs softly*, *smiles*) or a long span is removed, as before."""
        inner = match.group(1).strip()
        if not inner or len(inner.split()) > 4 or not re.search(r"[A-Za-z0-9]", inner):
            return ""
        if self._is_direction(inner):
            return ""
        return inner

    def _clean_text(self, text):
        text = re.sub(r"\[\[.*?\]\]", "", text)
        for _pat, _sound in self._VOCAL:
            text = _pat.sub(_sound, text)
        if os.environ.get("ASTRA_FORMAT_MARKS", "0") == "1":
            # format_marks_pkg (Jasper, 29 Oct): nothing between *...* is said -- the whole span goes, a short
            # *word* included; an unmatched * from a cut clause is handled safely. The sound directions just
            # above (*laughs* -> a laugh) are performed sounds, not words read out, and stay as they were.
            try:
                import format_marks as _fm_m  # noqa: PLC0415
                text = _fm_m.unspoken(text)
            except Exception:  # noqa: BLE001
                text = re.sub(r"\*+[^*]*?\*+", " ", text)   # format_marks.py absent: still never read a span
        if os.environ.get("ASTRA_SPEAK_EMPHASIS", "1") != "0":
            text = re.sub(r"\*(.*?)\*", self._emphasis_or_drop, text)
        else:
            text = re.sub(r"\*.*?\*", "", text)
        # The line above needs a PAIR. speech_early cuts clauses on . ! ? and
        # , so an emphasis span is routinely split across the cut and an ODD
        # asterisk reaches piper, which says the word "asterisk" out loud
        # (live 2026-09-02 21:36). Only the markers piper actually voices --
        # measured with this voice: * # ~ are audible, backtick, pipe,
        # underscore, --- and "- " are silent, so touching those would
        # change her speech for no gain.
        text = re.sub(r"[*#~]+", " ", text)
        return re.sub(r"\s{2,}", " ", text).strip()

    def _length_scale_args(self):
        try:
            import interoception as _io  # noqa: PLC0415
            _b = _io.read()
            _rate = (_b.get("voiceRate")
                     if isinstance(_b.get("voiceRate"), (int, float)) else None)
            if _rate is None:
                _worn = _b.get("worn")
                if isinstance(_worn, (int, float)) and _worn > 0.35:
                    _rate = 1.0 - 0.10 * ((_worn - 0.35) / 0.65)
            if _rate:
                _ls = max(0.85, min(1.25, 1.0 / max(0.5, float(_rate))))
                if abs(_ls - 1.0) > 0.01:
                    return ["--length_scale", f"{_ls:.3f}"]
        except Exception:  # noqa: BLE001
            # interoception is an optional organ and its body file may be absent
            # or half-written on a cold start; with no tiredness reading she
            # speaks at the voice's own pace instead of slowing for weariness.
            pass
        try:
            import tone as _tone  # noqa: PLC0415
            _tls = _tone.piper_length_scale()
            if _tls:
                return ["--length_scale", f"{_tls:.3f}"]
        except Exception:
            # tone.py is optional too, and piper_length_scale reads state that may
            # not exist yet; returning the empty arg list below leaves piper at its
            # default rate, which is the correct uncoloured voice.
            pass
        # Feeling-voice map is last and only when nothing stronger already chose a rate.
        # Her body, heard-tone, and her own stage directions win over this.
        try:
            import emotions_express as _ee  # noqa: PLC0415
            if _ee.voice_on():
                lab = _ee.current_label()
                if lab:
                    ls, _pitch = _ee.voice_params(lab)
                    if abs(ls - 1.0) > 0.01:
                        return ["--length_scale", f"{ls:.3f}"]
        except Exception:
            pass
        return []

    @staticmethod
    def _speech_allowed():
        try:
            import commissioning
            return commissioning.allowed('proactive_speech')
        except ImportError:
            return True
        except Exception:
            return False

    def speak(self, text, *, attempted_skill=None):
        # This is the shared canonical physical speech path for streaming
        # clauses, chat and spontaneous sounds. Text delivery still proceeds.
        if not self._speech_allowed():
            return 0.0
        tone_words = self._parse_tone(text)
        try:
            tone_words += self._harvest_tone_directions(text)
        except Exception as _hte:  # noqa: BLE001
            print(f"[MOUTH] tone harvest skipped: {_hte}", flush=True)
        sound_cues, text = ((self._extract_sound_cues(text))
                            if os.environ.get("ASTRA_MOUTH_SOUNDS", "1")
                            != "0" else ([], text))
        clean_text = self._clean_text(text)
        try:
            import speech_ledger as _sl_m  # noqa: PLC0415
            if clean_text:
                _sl_m.ledger().synthesis(clean_text)
        except Exception:  # noqa: BLE001
            pass
        if not clean_text and not sound_cues:
            return 0.0
        with self._lock:
            if not self._speech_allowed():
                return 0.0
            _d_snd = 0.0
            self.last_cues = []
            for _cue in sound_cues:
                _d = float(self._play_sound(_cue) or 0.0)
                _d_snd += _d
                if _d > 0:
                    # she should KNOW she laughed: report the cue that
                    # actually made air to whoever holds her context.
                    self.last_cues.append(_cue)
                    _hook = getattr(self, "on_sound", None)
                    if _hook is not None:
                        try:
                            _hook(_cue, clean_text)
                        except Exception as _he:  # noqa: BLE001
                            print(f"[MOUTH] on_sound failed: {_he}",
                                  flush=True)
            if not clean_text:
                return _d_snd
            # a tone rides the flow: *softens tone* shapes what FOLLOWS,
            # so it persists across streamed clauses until the
            # utterance ends (the join gap). New words replace it.
            _flow = ((time.time() - float(getattr(self, "_last_end_t", 0.0)))
                     < self._JOIN_GAP_S)
            _tw = list(dict.fromkeys(tone_words))
            if _tw:
                self._tone_carry = _tw
            elif not _flow:
                self._tone_carry = []
            _use = _tw or (list(getattr(self, "_tone_carry", []) or [])
                           if _flow else [])
            if _use and not _tw:
                print(f"[MOUTH] tone carried: {' '.join(_use)}", flush=True)
            self._tone_now = _use
            try:
                # cue time is air time -- the ears-mute needs the sum
                if attempted_skill is not None:
                    return _d_snd + float(self._speak_locked(
                        clean_text, attempted_skill=attempted_skill) or 0.0)
                return _d_snd + float(self._speak_locked(clean_text) or 0.0)
            finally:
                self._tone_now = []

    def _speak_locked(self, clean_text, *, attempted_skill=None):
        if not self.piper_bin or not os.path.exists(self.piper_bin):
            return 0.0
        if not os.path.exists(self.model):
            return 0.0
        t0 = time.time()
        # The breath IS the pause (Jasper, 2026-08-25): when this clause
        # closely follows one that ended on a comma or stop, the intake
        # plays WHILE piper renders these words -- the render latency
        # hides inside the breath instead of following it as dead air.
        _owed = ""
        try:
            if (os.environ.get("ASTRA_MOUTH_BREATH", "1") != "0"
                    and (t0 - float(getattr(self, "_last_end_t", 0.0))
                         < self._JOIN_GAP_S)):
                _owed = str(getattr(self, "_last_end_kind", "") or "")
        except Exception:  # noqa: BLE001
            _owed = ""
        if _owed:
            import threading as _th
            _t = _th.Thread(target=self._speak_file, args=(clean_text,),
                            daemon=True)
            _t.start()
            try:
                self._play_breath_file(_owed)
            except Exception as _bre:  # noqa: BLE001
                print(f"[MOUTH] breath skipped: {_bre}", flush=True)
            _t.join()
        else:
            self._speak_file(clean_text)
        _st = float(getattr(self, "_pitch_now", 0.0) or 0.0)
        if abs(_st) >= 0.5:
            try:
                self._pitch_shift_wav(self.output_file, _st)
            except Exception as _pe:  # noqa: BLE001
                print(f"[MOUTH] pitch bend skipped: {_pe}", flush=True)
            self._pitch_now = 0.0
        prior_id = (getattr(self, "last_speech", {}) or {}).get("delivery_id")
        dur = self._play_wav(self.output_file)
        receipt = dict(getattr(self, "last_speech", {}) or {})
        # Breath/sound playback and a stale prior speech receipt do not prove
        # that these words were heard. Only this fresh completed text WAV does.
        if (receipt.get("delivery_id") and receipt.get("delivery_id") != prior_id
                and receipt.get("finished") is True and not receipt.get("cancelled")
                and float(receipt.get("seconds") or 0) > 0):
            receipt.update(text=clean_text, attempted_skill=attempted_skill)
            callback = getattr(self, "on_playback", None)
            if callable(callback):
                try:
                    callback(clean_text, receipt)
                except Exception as error:
                    print(f"[MOUTH] completion observer unavailable ({type(error).__name__})", flush=True)
        print(f"[MOUTH]: wav "
              f"{round((time.time() - t0) * 1000, 1)} ms "
              f"{'played' if dur else 'written'}")
        # remember how this clause ended: the NEXT one breathes by it
        self._last_end_t = time.time()
        _tail = clean_text.rstrip()[-1:] if clean_text.rstrip() else ""
        self._last_end_kind = ("full" if _tail in ".!?" else
                               ("short" if _tail == "," else ""))
        return float(dur or 0.0)

    def speak_to_file(self, text):
        clean_text = self._clean_text(text)
        if not clean_text:
            return
        with self._lock:
            self._speak_file(clean_text)


    def _speak_file_to(self, text, path):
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

    def _base_cmd(self):
        cmd = [self.piper_bin, "--model", self.model]
        _base = self._length_scale_args()
        _chosen = getattr(self, "_tone_now", [])
        cmd.extend(self._tone_args(_chosen, _base) if _chosen else _base)
        if not _chosen:
            try:
                import emotions_express as _ee  # noqa: PLC0415
                if _ee.voice_on():
                    lab = _ee.current_label()
                    if lab:
                        _ls, _pitch = _ee.voice_params(lab)
                        if abs(_pitch) >= 0.5:
                            self._pitch_now = max(-2.0, min(2.0, float(_pitch)))
            except Exception:
                pass
        if os.path.exists(self.config):
            cmd.extend(["--config", self.config])
        return cmd

    def _stop_event(self):
        ev = getattr(self, "_stop", None)
        if ev is None:
            import threading as _th  # noqa: PLC0415
            ev = self._stop = _th.Event()
        return ev

    def stop(self, reason: str = "someone spoke") -> bool:
        """Stop the wav that is playing, if one is. Returns whether there
        was anything to stop."""
        ev = self._stop_event()
        playing = bool(getattr(self, "_playing", False))
        ev.set()
        if playing:
            self._stop_reason = str(reason or "")[:80]
            print(f"[MOUTH] cancelled: {self._stop_reason}", flush=True)
        return playing

    @__import__('response_timing').measured('speech.audio_playback')
    def _play_wav(self, path):
        import uuid
        self.last_speech = {"delivery_id": "local-" + uuid.uuid4().hex,
                            "delivery_status": "not_played", "finished": False,
                            "cancelled": False, "seconds": 0.0, "of": 0.0}
        if not self._speech_allowed():
            return 0.0
        try:
            import token_account as _ta_w  # noqa: PLC0415
            _ta_w.mark("first_wav")
        except Exception:
            # token_account only stamps a latency marker for the dashboard.
            # Losing that statistic must never stop her from playing the wav.
            pass
        """Same bytes the dashboard Play button uses. Rate comes from the header."""
        if not HAS_PYAUDIO or not path or not os.path.exists(path):
            return False
        import wave
        pa = None
        stream = None
        wf = None
        try:
            wf = wave.open(path, "rb")
            rate = wf.getframerate() or 1
            n = wf.getnframes()
            dur = float(n) / float(rate)
            pa = pyaudio.PyAudio()
            if not self._speech_allowed():
                return 0.0
            stream = pa.open(
                format=pa.get_format_from_width(wf.getsampwidth()),
                channels=wf.getnchannels(),
                rate=rate,
                output=True,
                frames_per_buffer=2048,
            )
            data = wf.readframes(2048)
            if not data:
                return 0.0
            ev = self._stop_event()
            ev.clear()
            self._stop_reason = ""
            self._playing = True
            __import__('response_timing').record('speech.playback_started')
            try:
                __import__('speech_ledger').ledger().playback_started()
            except Exception:  # noqa: BLE001
                pass
            played = 0
            cancelled = False
            while data:
                if ev.is_set() or not self._speech_allowed():
                    if not ev.is_set():
                        self._stop_reason = 'speech permission revoked'
                    cancelled = True
                    break
                stream.write(data)
                played += len(data) // max(1, wf.getsampwidth() * wf.getnchannels())
                data = wf.readframes(2048)
            self._playing = False
            secs = round(played / float(rate), 3) if cancelled else dur
            try:
                __import__('speech_ledger').ledger().playback_ended(finished=not cancelled, seconds=secs,
                                                                     reason=(self._stop_reason if cancelled else ""))
            except Exception:  # noqa: BLE001
                pass
            self.last_speech = {**self.last_speech,
                                "delivery_status": "finished" if not cancelled else "cancelled",
                                "finished": not cancelled, "cancelled": cancelled,
                                "reason": (self._stop_reason if cancelled else ""),
                                "seconds": secs, "of": round(dur, 3)}
            return secs
        except Exception:
            return 0.0
        finally:
            self._playing = False
            if stream is not None:
                for cleanup in (stream.stop_stream, stream.close):
                    try:
                        cleanup()
                    except Exception:
                        pass
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    # terminate() can fail when the host API already tore down under us.
                    # Every _play_wav opens its own PyAudio(), so a refused teardown
                    # costs one leaked handle, not the next line she speaks.
                    pass
            if wf is not None:
                try:
                    wf.close()
                except Exception:
                    # The wav was opened read-only; a failing close means the file is
                    # already gone or unreadable, which the caller has learned anyway
                    # from the 0.0 duration returned above.
                    pass

    def _speak_raw(self, clean_text):
        """Play s16le as Piper emits it. First phoneme is not a finished wav."""
        if not HAS_PYAUDIO or not self._speech_allowed():
            return False
        t0 = time.time()
        cmd = self._base_cmd() + ["--output-raw", "--output_file", "-"]
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            return False
        pa = None
        stream = None
        heard = False
        try:
            pa = pyaudio.PyAudio()
            if not self._speech_allowed():
                proc.kill()
                return False
            stream = pa.open(
                format=pyaudio.paInt16,
                channels=1,
                rate=self._rate,
                output=True,
                frames_per_buffer=1024,
            )

            def _feed():
                try:
                    proc.stdin.write(clean_text.encode("utf-8"))
                    proc.stdin.close()
                except Exception:
                    # Piper exited before swallowing the whole line, so its stdin is a
                    # broken pipe. This is a daemon feeder thread: raising would only
                    # print a stray traceback, and the reader loop below already ends
                    # on piper's stdout EOF.
                    pass

            feeder = threading.Thread(target=_feed, daemon=True)
            feeder.start()
            while True:
                chunk = proc.stdout.read(2048)
                if not chunk:
                    break
                if not self._speech_allowed():
                    proc.kill()
                    break
                stream.write(chunk)
                if not heard:
                    print(f"[MOUTH]: raw first chunk "
                          f"{round((time.time() - t0) * 1000, 1)} ms")
                heard = True
            feeder.join(timeout=2)
            proc.wait(timeout=5)
            return heard
        except Exception:
            try:
                proc.kill()
            except Exception:
                # Piper may have exited already -- often that is why we landed in
                # this handler -- and kill() then raises. Either way the process is
                # gone and we fall through to return False so speak() renders to file.
                pass
            return False
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    # Raw streaming is torn down after the chunk loop broke, possibly
                    # because the device died mid-utterance; a failing stop/close must
                    # not mask the heard/False result the caller needs.
                    pass
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    # This PyAudio instance is local to _speak_raw; if
                    # terminate() errors it is dropped with the frame
                    # anyway, and speak() still gets its rendered-file
                    # fallback.
                    pass

    def _play_breath_file(self, kind):
        """Play her certified intake as its own wav, blocking for its
        real duration -- it stands in for the render gap. Written once
        per session from _breath_pcm (certified file first)."""
        import wave as _wv

        import numpy as np
        cache = getattr(self, "_breath_files", None)
        if cache is None:
            cache = self._breath_files = {}
        path = cache.get(kind)
        if not path:
            pcm = self._breath_pcm(kind, self._rate)
            if pcm is None or not len(pcm):
                return 0.0
            path = os.path.join(self.base_path, f"astra_breath_{kind}.wav")
            with _wv.open(path, "wb") as fh:
                fh.setnchannels(1)
                fh.setsampwidth(2)
                fh.setframerate(self._rate)
                fh.writeframes((np.clip(pcm, -1, 1) * 32767.0)
                               .astype(np.int16).tobytes())
            cache[kind] = path
        return self._play_wav(path)

    @__import__('response_timing').measured('speech.synthesis')
    def _speak_file(self, clean_text) -> bool:
        """Render clean_text to self.output_file. Returns True if a wav landed.

        The stale-audio bug this guards against: piper writes to output_file, and
        the caller immediately does `_play_wav(self.output_file)` (mouth.py:655).
        If the render failed and the PREVIOUS utterance's wav was still sitting
        there, she replayed the previous sentence, printed "[MOUTH]: wav ...
        played" as though it were fresh, and returned that stale duration -- which
        also drives the ears-mute window, so she deafened herself for the wrong
        length of time. She said words she had not been asked to say.

        So the old file is removed FIRST. A failed render then leaves nothing to
        play, `_play_wav` returns False for a missing path (mouth.py:790), and
        the turn is silent. Silence is the honest failure here; the wrong
        sentence is not.
        """
        try:
            if os.path.exists(self.output_file):
                os.remove(self.output_file)
        except OSError as _re:
            # Locked by the player from the previous utterance. Rendering over it
            # may still succeed; if it does not, the guard below catches it.
            print(f"[MOUTH] could not clear stale wav: {_re}", flush=True)
        try:
            cmd = self._base_cmd()
            try:
                import piper_runtime
                if piper_runtime.supports(cmd):
                    return piper_runtime.render(cmd, clean_text, self.output_file)
            except Exception as error:
                print(f'[MOUTH] resident voice unavailable; trying Piper CLI: {error}', flush=True)
            cmd += ["--output_file", self.output_file]
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            proc.communicate(input=clean_text.encode("utf-8"), timeout=60)
            if proc.returncode:
                if os.path.exists(self.output_file):
                    os.remove(self.output_file)
                return False
        except Exception as _pe:  # noqa: BLE001 - the mouth never raises at a caller
            print(f"[MOUTH] render FAILED, staying silent: "
                  f"{type(_pe).__name__}: {_pe}", flush=True)
            return False
        if not os.path.exists(self.output_file):
            print("[MOUTH] render produced no wav, staying silent.", flush=True)
            return False
        return True
