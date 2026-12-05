"""astra_voice.tts_source - her voice as a discord.py AudioSource.

discord.py's AudioPlayer calls source.read() from its own thread every 20 ms
and expects EXACTLY one frame: 3840 bytes of 48 kHz stereo signed 16-bit PCM
(20 ms), or b"" when the audio is over. Everything here follows from that:

  * read() never blocks and never raises. The player thread is the clock of the
    whole voice stream; a read() that waits for Piper makes every later frame
    late, and an exception ends the stream with no sound. Synthesis therefore
    runs in a worker thread that fills a frame queue ahead of the player.
  * While Piper has not produced the next frame yet (the first sentence takes
    ~0.35 s), read() returns a frame of silence rather than b"": b"" would end
    playback for good. Underruns are counted (PiperSource.underruns) and a
    stalled worker ends the source after `stall_s` instead of hanging forever.
  * The voice is the one she already speaks with (en_GB-alba-medium, read in
    place from her repo; never copied, never modified), run on CPU with her
    resident-Piper session settings (2 intra-op threads, no spin-waiting).
    PiperVoice.load() would use onnxruntime's defaults (every core, spinning),
    which is the wrong thing to run beside LM Studio and a 20 ms player thread;
    its jitter effect was not measured, the settings are simply the ones she
    already lives with.
  * Piper makes 22.05 kHz mono. Discord wants 48 kHz stereo, and 48000/22050 =
    320/147 exactly, so scipy resample_poly(320, 147) gives a clean polyphase
    conversion with no drift (np.interp, which ears.py uses for input, aliases).
  * stop() takes effect on the very next read(): the call is barge-in (a person
    started talking over her) and she must not finish the sentence.
  * Her replies are capped for a call (cap_reply): the 3B's normal answer would
    speak for ~29 s, which is a monologue on a voice channel.

Send-side settings for Stage 3 are in PLAY_KWARGS (voip, 64 kbps).
"""
from __future__ import annotations

import collections
import logging
import math
import os
import threading
import time
from typing import Callable, Iterable, Iterator, List, Optional, Tuple

import numpy as np
from scipy.signal import resample_poly

import discord

log = logging.getLogger("astra_voice.tts")

FRAME_BYTES = 3840                 # 20 ms * 48000 * 2 ch * 2 bytes
SAMPLES_PER_FRAME = 960
FRAME_S = 0.02
OUT_RATE = 48000
# Passed to VoiceClient.play(...) by whoever plays this source (Stage 3): voip
# tunes Opus for speech, 64 kbps is plenty for one mono-ish voice and halves the
# send bandwidth of discord.py's 128 kbps / "audio" default.
PLAY_KWARGS = {"application": "voip", "bitrate": 64}

VOICE_NAME = "en_GB-alba-medium.onnx"
# Output level. Piper normalises every sentence to full scale, and the polyphase
# resampler overshoots a little past that: unscaled, loud syllables would clip
# in the int16 conversion, and a full-scale voice is louder than a person.
DEFAULT_GAIN = 0.8

_SILENCE_FRAME = bytes(FRAME_BYTES)


# --------------------------------------------------------------------------
# Finding and loading the voice (read in place, never downloaded)
# --------------------------------------------------------------------------

def find_piper_voice(voice_path: Optional[str] = None) -> str:
    """Path of the .onnx voice she uses. Raises FileNotFoundError, never downloads.

    An explicit `voice_path` is used alone: asking for a voice that is not there
    must fail, not quietly speak in another one. Otherwise the order is
    $ASTRA_VOICE_PIPER_VOICE (the name `python -m astra_voice --check` and the
    spike read too; $ASTRA_VOICE_PIPER_MODEL is the older spelling of the same
    thing), $ASTRA_VOICE_ASSETS_DIR (the same variable mouth.py honours), the
    repo root next to this package, then C:/Astra/ASTRA-main where she lives
    today.  Four spellings of one setting let `--check` say yes about one file
    while the player used another (review of 2026-10-05).
    """
    if voice_path:
        cands = [str(voice_path)]
    else:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cands = []
        for var in ("ASTRA_VOICE_PIPER_VOICE", "ASTRA_VOICE_PIPER_MODEL"):
            v = os.environ.get(var, "").strip()
            if v:
                cands.append(v)
        d = os.environ.get("ASTRA_VOICE_ASSETS_DIR", "").strip()
        if d:
            cands.append(os.path.join(d, VOICE_NAME))
        cands.append(os.path.join(here, VOICE_NAME))
        cands.append(os.path.join("C:" + os.sep, "Astra", "ASTRA-main", VOICE_NAME))
    for c in cands:
        if os.path.isfile(c) and os.path.isfile(c + ".json"):
            return c
    raise FileNotFoundError("Piper voice not found (need the .onnx and its .onnx.json); tried: "
                            + "; ".join(cands))


_voice_lock = threading.Lock()
_voice = None
_voice_key = None


def get_voice(voice_path: Optional[str] = None):
    """The shared PiperVoice (loaded once per process, per file version)."""
    global _voice, _voice_key
    path = find_piper_voice(voice_path)
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
    with _voice_lock:
        if _voice is None or key != _voice_key:
            import json
            import onnxruntime as ort
            from piper import PiperVoice
            from piper.config import PiperConfig
            opts = ort.SessionOptions()
            # Same session settings as her resident Piper (piper_runtime.py).
            opts.intra_op_num_threads = 2
            opts.inter_op_num_threads = 1
            opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
            opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
            with open(path + ".json", encoding="utf-8") as fh:
                cfg = PiperConfig.from_dict(json.load(fh))
            t0 = time.perf_counter()
            _voice = PiperVoice(session=ort.InferenceSession(path, sess_options=opts,
                                                             providers=["CPUExecutionProvider"]),
                                config=cfg)
            _voice_key = key
            log.info("piper voice loaded from %s in %.2fs", path, time.perf_counter() - t0)
        return _voice


def warm(voice_path: Optional[str] = None) -> None:
    """Load the voice and run espeak once, so the first reply has no cold start."""
    v = get_voice(voice_path)
    v.phonemize("a")


# --------------------------------------------------------------------------
# Text for speech and the reply cap
# --------------------------------------------------------------------------

from discord_voice_text import (clean_for_speech, split_sentences, estimate_seconds,
                                cap_reply, SECONDS_PER_WORD, SECONDS_PER_STOP)


# --------------------------------------------------------------------------
# Audio conversion and synthesis
# --------------------------------------------------------------------------

def to_pcm48k_stereo(mono: np.ndarray, sample_rate: int, gain: float = DEFAULT_GAIN) -> bytes:
    """float32 mono at `sample_rate` -> 48 kHz stereo s16le bytes (no framing)."""
    x = np.asarray(mono, dtype=np.float32).reshape(-1)
    if x.size == 0:
        return b""
    g = math.gcd(OUT_RATE, int(sample_rate))
    y = resample_poly(x, OUT_RATE // g, int(sample_rate) // g) if sample_rate != OUT_RATE else x
    y = np.clip(np.asarray(y, dtype=np.float32) * float(gain), -1.0, 1.0)
    pcm = np.rint(y * 32767.0).astype(np.int16)
    st = np.empty((pcm.size, 2), dtype=np.int16)
    st[:, 0] = pcm
    st[:, 1] = pcm
    return st.tobytes()


def piper_chunks(text: str, voice_path: Optional[str] = None) -> Iterator[Tuple[int, np.ndarray]]:
    """Yield (sample_rate, float32 mono) one chunk per sentence, as Piper makes them."""
    from piper import SynthesisConfig
    voice = get_voice(voice_path)
    # Voice defaults, as her mouth.py uses them when no tone is set.
    for chunk in voice.synthesize(text, syn_config=SynthesisConfig()):
        yield int(chunk.sample_rate), chunk.audio_float_array


def _pad_to_frames(data: bytes) -> bytes:
    rem = len(data) % FRAME_BYTES
    return data + bytes(FRAME_BYTES - rem) if rem else data


def synthesize_to_pcm48k(text: str, voice_path: Optional[str] = None,
                         gain: float = DEFAULT_GAIN) -> bytes:
    """Whole utterance as 48 kHz stereo s16le bytes, zero-padded to whole frames.

    Synchronous; for tests and for building call audio. Raises if the voice is
    missing. Returns b"" for text with nothing to say."""
    t = clean_for_speech(text)
    if not t:
        return b""
    parts = [to_pcm48k_stereo(a, sr, gain) for sr, a in piper_chunks(t, voice_path)]
    return _pad_to_frames(b"".join(parts))


# --------------------------------------------------------------------------
# The AudioSource
# --------------------------------------------------------------------------

class PiperSource(discord.AudioSource):
    """Speak `text` in her voice into a discord.py voice connection.

    PiperSource(text, voice_path=None) starts synthesising at once in a worker
    thread; hand it to VoiceClient.play(source, **PLAY_KWARGS). Optionally call
    wait_ready() first so the player does not send leading silence.

    `chunks` (tests): a callable text -> iterable of (sample_rate, float mono
    array) that replaces Piper. `clock` (tests): replaces time.monotonic for the
    stall timeout.
    """

    def __init__(self, text: str, voice_path: Optional[str] = None, *,
                 gain: float = DEFAULT_GAIN, stall_s: float = 20.0,
                 clock: Callable[[], float] = time.monotonic,
                 chunks: Optional[Callable[[str], Iterable[Tuple[int, np.ndarray]]]] = None,
                 autostart: bool = True):
        # Set everything cleanup() touches first: discord.AudioSource.__del__
        # calls cleanup(), also when __init__ raised half way.
        self._frames: collections.deque = collections.deque()
        self._stopped = threading.Event()
        self._done = threading.Event()
        self._first = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.error: Optional[str] = None
        self.underruns = 0
        self.frames_read = 0
        self.frames_made = 0
        self.synth_seconds = 0.0
        self.first_audio_s: Optional[float] = None
        self._text = text
        self._gain = float(gain)
        self._stall_s = float(stall_s)
        self._clock = clock
        self._t_progress = clock()
        self._t_created = time.perf_counter()
        if chunks is None:
            find_piper_voice(voice_path)          # fail here, loudly, not inside the worker
            chunks = lambda t: piper_chunks(t, voice_path)      # noqa: E731
        self._chunks = chunks
        if autostart:
            self.start()

    # ---- AudioSource ------------------------------------------------------

    def read(self) -> bytes:
        """One 3840-byte frame; silence while the next one is not ready; b"" at the end.

        Never blocks, never raises (see the module docstring)."""
        try:
            if self._stopped.is_set():
                return b""
            try:
                frame = self._frames.popleft()
            except IndexError:
                frame = None
            if frame is not None:
                self.frames_read += 1
                return frame
            if self._done.is_set():
                # The worker may have queued its last frames between our popleft
                # and this check: look once more before declaring the end.
                try:
                    frame = self._frames.popleft()
                except IndexError:
                    return b""
                self.frames_read += 1
                return frame
            if self._clock() - self._t_progress > self._stall_s:
                self.error = self.error or "stalled: no audio for %.0fs" % self._stall_s
                log.error("PiperSource gave up: %s", self.error)
                self._stopped.set()
                return b""
            self.underruns += 1
            return _SILENCE_FRAME
        except Exception:
            self.error = self.error or "read failed"
            log.exception("PiperSource.read failed")
            return b""

    def is_opus(self) -> bool:
        return False

    def cleanup(self) -> None:
        self.stop()

    # ---- control ----------------------------------------------------------

    def stop(self) -> None:
        """Barge-in: the next read() returns b"". Safe to call from any thread, repeatedly."""
        ev = getattr(self, "_stopped", None)
        if ev is not None:
            ev.set()
        first = getattr(self, "_first", None)
        if first is not None:
            first.set()
        fr = getattr(self, "_frames", None)
        if fr is not None:
            fr.clear()

    def start(self) -> None:
        if self._thread is not None:
            return
        t = threading.Thread(target=self._work, name="astra-piper", daemon=True)
        self._thread = t
        t.start()

    def wait_ready(self, timeout: Optional[float] = None) -> bool:
        """Block until a first frame is queued (True) or synthesis ended/failed (False)."""
        self._first.wait(timeout)
        return bool(self._frames) or self.frames_read > 0

    def join(self, timeout: Optional[float] = None) -> bool:
        """Wait for the synth worker to finish (tests, shutdown). True if it has."""
        t = self._thread
        if t is not None:
            t.join(timeout)
            return not t.is_alive()
        return True

    @property
    def finished(self) -> bool:
        return self._done.is_set() and not self._frames

    @property
    def seconds_made(self) -> float:
        return self.frames_made * FRAME_S

    # ---- worker -----------------------------------------------------------

    def _push(self, data: bytes) -> bytes:
        n = len(data) // FRAME_BYTES * FRAME_BYTES
        for i in range(0, n, FRAME_BYTES):
            if self._stopped.is_set():
                return b""
            self._frames.append(data[i:i + FRAME_BYTES])
            self.frames_made += 1
        if n:
            self._t_progress = self._clock()
            if not self._first.is_set():
                self.first_audio_s = time.perf_counter() - self._t_created
                self._first.set()
        return data[n:]

    def _work(self) -> None:
        try:
            text = clean_for_speech(self._text)
            if not text:
                return
            left = b""
            t_synth = time.perf_counter()
            for sr, chunk in self._chunks(text):
                if self._stopped.is_set():
                    return
                self.synth_seconds += time.perf_counter() - t_synth
                left = self._push(left + to_pcm48k_stereo(chunk, sr, self._gain))
                t_synth = time.perf_counter()
            if left and not self._stopped.is_set():
                self._push(_pad_to_frames(left))    # zero-pad the last frame
        except Exception as e:
            # Voice file gone, onnxruntime error, bad chunk: the frames already
            # queued still play, then the source ends; the reason is on .error.
            self.error = "%s: %s" % (type(e).__name__, str(e)[:200])
            log.exception("PiperSource synthesis failed")
        finally:
            self._done.set()
            self._first.set()


def self_check() -> dict:
    """Facts for `python -m astra_voice --check`; synthesises nothing, makes no network call.

    {"ok": bool, "voice": path|None, "onnxruntime": v|None, "piper": bool, "libopus": bool,
     "problems": [str]}"""
    out = {"ok": True, "voice": None, "onnxruntime": None, "piper": False, "libopus": False, "problems": []}
    try:
        out["voice"] = find_piper_voice()
    except FileNotFoundError as e:
        out["problems"].append(str(e))
    try:
        import onnxruntime
        out["onnxruntime"] = onnxruntime.__version__
        import piper                                        # noqa: F401
        out["piper"] = True
    except Exception as e:
        out["problems"].append("piper/onnxruntime import failed: %s" % e)
    try:
        import discord.opus as opus
        out["libopus"] = bool(opus.is_loaded() or opus._load_default())
        if not out["libopus"]:
            out["problems"].append("libopus did not load from discord.py's bin folder")
    except Exception as e:
        out["problems"].append("discord.opus failed: %s" % e)
    out["ok"] = not out["problems"]
    return out
