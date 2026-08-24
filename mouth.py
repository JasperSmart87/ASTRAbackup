import json
import os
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
    _MISSING_WARNED = False

    def __init__(self, piper_path="./piper.exe"):
        self.base_path = os.path.dirname(os.path.abspath(__file__))
        virgin = r"C:\Astra\ASTRA_virgin_start_FINAL\astra_virgin"
        possible_paths = [
            os.path.abspath(piper_path),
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

    def _clean_text(self, text):
        text = re.sub(r"\[\[.*?\]\]", "", text)
        for _pat, _sound in self._VOCAL:
            text = _pat.sub(_sound, text)
        text = re.sub(r"\*.*?\*", "", text)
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
            pass
        try:
            import tone as _tone  # noqa: PLC0415
            _tls = _tone.piper_length_scale()
            if _tls:
                return ["--length_scale", f"{_tls:.3f}"]
        except Exception:
            pass
        return []

    def speak(self, text):
        clean_text = self._clean_text(text)
        if not clean_text:
            return 0.0
        with self._lock:
            return self._speak_locked(clean_text)

    def _speak_locked(self, clean_text):
        if not self.piper_bin or not os.path.exists(self.piper_bin):
            return 0.0
        if not os.path.exists(self.model):
            return 0.0
        t0 = time.time()
        self._speak_file(clean_text)
        dur = self._play_wav(self.output_file)
        print(f"[MOUTH]: wav "
              f"{round((time.time() - t0) * 1000, 1)} ms "
              f"{'played' if dur else 'written'}")
        return float(dur or 0.0)

    def speak_to_file(self, text):
        clean_text = self._clean_text(text)
        if not clean_text:
            return
        with self._lock:
            self._speak_file(clean_text)

    def _base_cmd(self):
        cmd = [self.piper_bin, "--model", self.model]
        cmd.extend(self._length_scale_args())
        if os.path.exists(self.config):
            cmd.extend(["--config", self.config])
        return cmd

    def _play_wav(self, path):
        try:
            import token_account as _ta_w  # noqa: PLC0415
            _ta_w.mark("first_wav")
        except Exception:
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
            while data:
                stream.write(data)
                data = wf.readframes(2048)
            return dur
        except Exception:
            return 0.0
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    pass
            if wf is not None:
                try:
                    wf.close()
                except Exception:
                    pass

    def _speak_raw(self, clean_text):
        """Play s16le as Piper emits it. First phoneme is not a finished wav."""
        if not HAS_PYAUDIO:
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
                    pass

            feeder = threading.Thread(target=_feed, daemon=True)
            feeder.start()
            while True:
                chunk = proc.stdout.read(2048)
                if not chunk:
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
                pass
            return False
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    pass

    def _speak_file(self, clean_text):
        try:
            cmd = self._base_cmd() + ["--output_file", self.output_file]
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            proc.communicate(input=clean_text.encode("utf-8"), timeout=60)
        except Exception:
            pass
