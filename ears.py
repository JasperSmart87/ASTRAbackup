import os
import threading
import time
import wave
import struct
import re

try:
    import pyaudio
    HAS_PYAUDIO = True
except ImportError:
    HAS_PYAUDIO = False

try:
    from faster_whisper import WhisperModel
    HAS_WHISPER = True
except ImportError:
    HAS_WHISPER = False
    WhisperModel = None

try:
    import numpy as np
    HAS_NP = True
except ImportError:
    HAS_NP = False
    np = None


_EARS_VERBOSE = os.environ.get("ASTRA_EARS_VERBOSE", "") not in ("", "0", "false", "False")


def guess_non_speech(pcm, rate: int = 16000):
    """Cheap label when Whisper has no words. Heuristic, not a VL model."""
    if not HAS_NP or pcm is None:
        return None
    x = np.asarray(pcm, dtype=np.float32)
    if x.size < int(rate * 0.18):
        return None
    rms = float(np.sqrt(np.mean(x * x)))
    if rms < 0.012:
        return None
    zcr = float(np.mean(np.abs(np.diff(np.sign(x)))) / 2.0)
    hop = max(1, rate // 40)
    n = (len(x) // hop) * hop
    if n < hop * 8:
        return "a noise"
    env = np.abs(x[:n]).reshape(-1, hop).mean(axis=1)
    spec = np.abs(np.fft.rfft(env - env.mean()))
    freqs = np.fft.rfftfreq(env.size, d=hop / float(rate))
    band = float(spec[(freqs >= 2.0) & (freqs <= 8.0)].sum())
    tot = float(spec.sum()) + 1e-9
    if band / tot > 0.22 and zcr > 0.07:
        return "laughter"
    wlen = min(len(x), rate * 2)
    wspec = np.abs(np.fft.rfft(x[:wlen]))
    wf = np.fft.rfftfreq(wlen, 1.0 / rate)
    peak = float(wf[int(np.argmax(wspec[1:]) + 1)]) if wspec.size > 2 else 0.0
    if 350.0 < peak < 2800.0 and zcr < 0.13:
        return "an animal"
    return "a noise"


def draft_covers(n_draft: int, n_full: int, frac: float = 0.85) -> bool:
    """True when a rolling transcript already saw almost the whole utterance."""
    if n_draft <= 0 or n_full <= 0:
        return False
    return n_draft >= int(n_full * frac)


_CONTINUATION_WORDS = {
    "and", "or", "but", "because", "although", "while", "if", "when",
    "where", "why", "how", "what", "which", "who", "whose", "that",
    "to", "of", "for", "with", "from", "about", "as", "than", "into",
    "onto", "the", "a", "an", "is", "are", "was", "were", "can",
    "could", "would", "should", "will", "might", "must",
}


def likely_incomplete_utterance(text: str) -> bool:
    """Recognize a likely thinking pause without treating every short turn as a draft.

    Whisper usually supplies punctuation for a completed question. A fragment
    ending in a conjunction, preposition, article, auxiliary, or open question
    word is much more likely to continue after a thinking pause. The caller
    gives one short continuation window; it does not keep a draft indefinitely.
    """
    value = " ".join(str(text or "").split()).strip()
    if not value or re.search(r"[.!?…][\"']?$", value):
        return False
    words = re.findall(r"[A-Za-z][A-Za-z']*", value.casefold())
    if len(words) < 4:
        return False
    return words[-1] in _CONTINUATION_WORDS


class AstraEars:
    def __init__(self, model_size="base", device="cpu", compute_type="int8", *, lazy=False):
        # Keep the real organ and its normal interface while avoiding model and
        # PortAudio initialization until an existing sensing switch enables it.
        self.model = None
        self.audio = None
        self._model_options = (model_size, device, compute_type)
        self._initialization_lock = threading.Lock()
        self._stream = None
        self.last_stt_ms = None
        self.last_sound = None
        self.channels = 1
        self.rate = 16000
        self.chunk = 1024
        self.silence_threshold = 200
        self.silence_duration = 1.15
        self.preroll_s = 0.85
        self.max_listen_time = 12
        self._stt_lock = threading.Lock()
        self._draft = {"text": None, "n": 0, "busy": False}
        if not lazy:
            self._ensure_ready()

    @staticmethod
    def _microphone_allowed():
        try:
            import commissioning
            return commissioning.allowed('sensing_microphone')
        except ImportError:
            return True
        except Exception:
            return False

    def _ensure_ready(self):
        if getattr(self, 'model', None) is not None:
            return True
        if not HAS_WHISPER:
            print("[EARS]: ⚠️  faster_whisper not installed. Audio input disabled.")
            return False
        if not HAS_PYAUDIO:
            print("[EARS]: ⚠️  pyaudio not installed. Audio input disabled.")
            return False
        with self._initialization_lock:
            if self.model is not None:
                return True
            model_size, device, compute_type = self._model_options
            print(f"[EARS]: Initializing Whisper ({model_size}) on {device}...")
            model = WhisperModel(model_size, device=device, compute_type=compute_type)
            audio = pyaudio.PyAudio()
            self.format = pyaudio.paInt16
            self.audio = audio
            self.model = model
        return True

    def _open_stream(self):
        if not self._microphone_allowed():
            self._close_stream()
            raise PermissionError('Microphone sensing is disabled.')
        if not self._ensure_ready():
            raise RuntimeError('Audio input is unavailable.')
        if not self._microphone_allowed():
            self._close_stream()
            raise PermissionError('Microphone sensing is disabled.')
        if self._stream is not None:
            return self._stream
        try:
            info = self.audio.get_default_input_device_info()
            print("[EARS]: input device "
                  f"{info.get('name')!r} (index {info.get('index')})")
        except Exception:
            # Only the diagnostic naming which mic PortAudio chose; a host with no
            # default input device cannot answer that. The audio.open() below is
            # the call that must really succeed, and it is left free to raise.
            pass
        self._stream = self.audio.open(
            format=self.format, channels=self.channels,
            rate=self.rate, input=True,
            frames_per_buffer=self.chunk)
        return self._stream

    def _close_stream(self):
        stream = self._stream
        self._stream = None
        if stream is None:
            return
        for cleanup in (stream.stop_stream, stream.close):
            try:
                cleanup()
            except Exception:
                # Always attempt close even if a disconnected device rejects
                # stop. The next enabled listen opens a fresh real stream.
                pass

    def listen(self, should_stop=None, idle_timeout=None):
        if not self._microphone_allowed():
            self._close_stream()
            return None
        if not self._ensure_ready():
            return None
        if _EARS_VERBOSE:
            print("\n[LISTENING - speak now]...")

        try:
            stream = self._open_stream()
        except Exception as e:
            print(f"\n[EARS ERROR]: {e}")
            self._close_stream()
            return None

        frames = []
        silent_chunks = 0
        max_silent_chunks = int(self.rate / self.chunk * self.silence_duration)
        preroll_chunks = int(self.rate / self.chunk * self.preroll_s)
        idle_chunks = 0
        listen_limit = self.max_listen_time if idle_timeout is None else max(0.4, float(idle_timeout))
        max_idle_chunks = int(self.rate / self.chunk * listen_limit)
        active_speech = False
        speech_chunks = 0
        min_draft = int(self.rate / self.chunk * 0.80)
        refresh = int(self.rate / self.chunk * 0.65)
        self._draft = {"text": None, "n": 0, "busy": False}
        self.last_sound = None
        stopped = False

        try:
            while True:
                if not self._microphone_allowed():
                    stopped = True
                    frames = []
                    break
                if should_stop and should_stop():
                    stopped = True
                    break
                data = stream.read(self.chunk, exception_on_overflow=False)
                if not self._microphone_allowed():
                    stopped = True
                    frames = []
                    break
                frames.append(data)
                rms = self._get_rms(data)
                meter = "-" * int(rms / 100)
                if rms > self.silence_threshold:
                    print(f"|{meter.ljust(50)}| {int(rms)} [SPEECH]", end="\r")
                    active_speech = True
                    silent_chunks = 0
                    speech_chunks += 1
                    if speech_chunks >= min_draft:
                        self._kick_draft(frames, refresh)
                else:
                    if _EARS_VERBOSE:
                        print(f"|{meter.ljust(50)}| {int(rms)} [QUIET] ", end="\r")
                    if active_speech:
                        silent_chunks += 1
                    else:
                        idle_chunks += 1
                        if len(frames) > preroll_chunks:
                            del frames[:-preroll_chunks]
                if active_speech and silent_chunks > max_silent_chunks:
                    print("\n[EARS]: Cutoff reached. Processing...")
                    break
                if not active_speech and idle_chunks > max_idle_chunks:
                    if _EARS_VERBOSE:
                        print("\n[EARS]: No speech detected (Timeout).")
                    break
        except Exception as e:
            print(f"\n[EARS ERROR]: {e}")
            self._close_stream()
            return None

        if stopped:
            print("\n[EARS]: mic closed.")
            self._close_stream()
            if active_speech and frames:
                return self._finish(frames)
            return None
        if active_speech:
            return self._finish(frames)
        return None

    def _kick_draft(self, frames, refresh_chunks):
        with self._stt_lock:
            if self._draft["busy"]:
                return
            n = len(frames)
            if n - self._draft["n"] < refresh_chunks:
                return
            self._draft["busy"] = True
            snap = list(frames)
        threading.Thread(target=self._draft_work, args=(snap,), daemon=True).start()

    def _draft_work(self, snap):
        t0 = time.time()
        try:
            text, info = self._decode(snap, final=False)
        except Exception:
            text, info = None, None
        with self._stt_lock:
            self._draft["busy"] = False
            if text:
                self._draft["text"] = text
                self._draft["n"] = len(snap)
        if text and _EARS_VERBOSE:
            print(f"[EARS]: draft {round((time.time() - t0) * 1000, 1)} ms "
                  f"n={len(snap)} {text[:60]!r}")

    def _finish(self, frames):
        t0 = time.time()
        deadline = t0 + 0.70
        while time.time() < deadline:
            with self._stt_lock:
                busy = self._draft["busy"]
                n = self._draft["n"]
                text = self._draft["text"]
            if not busy:
                break
            time.sleep(0.02)
        with self._stt_lock:
            text = self._draft["text"]
            n = self._draft["n"]
            busy = self._draft["busy"]
        if busy:
            while True:
                with self._stt_lock:
                    if not self._draft["busy"]:
                        text = self._draft["text"]
                        n = self._draft["n"]
                        break
                time.sleep(0.02)
        remain_s = max(0, len(frames) - n) * self.chunk / float(self.rate)
        if text and draft_covers(n, len(frames)) and remain_s < 0.22:
            self.last_stt_ms = round((time.time() - t0) * 1000.0, 1)
            print(f"[EARS]: stt {self.last_stt_ms} ms (speech-end to text, draft) "
                  f"{text[:80]!r}")
            try:
                self._write_wav(frames, "temp_ears.wav")
            except Exception:
                # temp_ears.wav is the copy app.py hands to resolve_speaker(); the
                # draft transcript is already accepted and returned on the next line,
                # so a failed write costs a 'who spoke' guess, never the words.
                pass
            return text
        text, info = self._decode(frames, final=True)
        self.last_stt_ms = round((time.time() - t0) * 1000.0, 1)
        print(f"[EARS]: stt {self.last_stt_ms} ms (speech-end to text) "
              f"{(text or '')[:80]!r}")
        if info is not None and (info.language != "en" or info.language_probability < 0.6):
            print(f"[EARS]: Junk noise filtered (Prob: {info.language_probability})")
            text = None
        try:
            self._write_wav(frames, "temp_ears.wav")
        except Exception:
            # Dumping the finished utterance for speaker recognition. If the write
            # fails, resolve_speaker() finds no wav and attribution falls back to
            # 'assumed' -- the transcript below is returned unchanged.
            pass
        if text:
            return text
        pcm = self._frames_to_pcm(frames)
        self.last_sound = guess_non_speech(pcm, self.rate)
        if self.last_sound:
            print(f"[EARS]: sound {self.last_sound!r}")
        return None

    def _get_rms(self, data):
        count = len(data) / 2
        format = "%dh" % count
        shorts = struct.unpack(format, data)
        sum_squares = sum(s**2 for s in shorts)
        return (sum_squares / count) ** 0.5

    def _frames_to_pcm(self, frames):
        raw = b"".join(frames)
        if not HAS_NP:
            return None
        return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

    def _write_wav(self, frames, path):
        wf = wave.open(path, "wb")
        wf.setnchannels(self.channels)
        wf.setsampwidth(self.audio.get_sample_size(self.format))
        wf.setframerate(self.rate)
        wf.writeframes(b"".join(frames))
        wf.close()

    def transcribe_pcm(self, pcm, rate: int = 16000):
        """STT a float32 buffer. Used for Watch loopback, not the mic."""
        if pcm is None or not HAS_NP:
            return None
        if not self._ensure_ready():
            return None
        x = np.asarray(pcm, dtype=np.float32).reshape(-1)
        if x.size < int(self.rate * 0.25):
            return None
        if abs(int(rate) - self.rate) > 1 and x.size > 8:
            n = max(16, int(round(x.size * self.rate / float(rate))))
            x = np.interp(
                np.linspace(0, 1, n),
                np.linspace(0, 1, x.size),
                x,
            ).astype(np.float32)
        hold = self._stt_lock.acquire()
        try:
            segs, _info = self.model.transcribe(
                x, language="en", beam_size=1,
                condition_on_previous_text=False,
                vad_filter=True,
            )
            text = " ".join(s.text for s in segs).strip()
            return text or None
        except Exception as e:
            print("[EARS]: watch-hear stt failed: " + str(e)[:120])
            return None
        finally:
            if hold:
                self._stt_lock.release()

    def _decode(self, frames, final=True):
        """One Whisper pass. Drafts skip VAD. Serialised on _stt_lock."""
        pcm = self._frames_to_pcm(frames)
        src = pcm
        if src is None:
            tmp = "temp_ears.wav"
            self._write_wav(frames, tmp)
            src = tmp

        def _run(vad):
            kw = dict(language="en", beam_size=1, condition_on_previous_text=False)
            if vad:
                kw["vad_filter"] = True
            return self.model.transcribe(src, **kw)

        hold = self._stt_lock.acquire()
        try:
            try:
                segments, info = _run(bool(final))
            except TypeError:
                segments, info = _run(False)
            text = " ".join([segment.text for segment in segments]).strip()
            if final and (not text) and pcm is not None:
                try:
                    segments, info = _run(False)
                    text = " ".join([segment.text for segment in segments]).strip()
                except Exception:
                    # This is already the retry with VAD off, run because the first pass
                    # came back wordless. If Whisper errors on the second run too, keep
                    # the empty text from the first: the caller then treats the clip as
                    # silence instead of the listen loop dying on a bad buffer.
                    pass
            return text, info
        finally:
            if hold:
                self._stt_lock.release()
