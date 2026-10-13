"""Shared helpers for builder T's tests (stt.py and tts_source.py). Not a test module.

Imported as `from astra_voice.tests import t_support` (works whether or not
tests/ has an __init__.py, because astra_voice itself is a regular package).

Everything that touches a real model is lazy and cached for the whole pytest
process: the machine has ~2 GB free, so Whisper and Piper are each loaded once.
"""
from __future__ import annotations

import dataclasses
import math
import re
import threading
import time
import types
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np
from scipy.signal import resample_poly

from astra_voice import stt as stt_mod
from astra_voice import tts_source as tts_mod

FRAME_BYTES = tts_mod.FRAME_BYTES
FRAME_S = 0.02


# ---- stand-in for builder S's Segment (same fields) --------------------------

@dataclasses.dataclass
class FakeSeg:
    user_id: int
    start: float
    end: float
    pcm16k: np.ndarray
    overlapped: bool = False
    clipped: bool = False


def make_seg(user_id: int, pcm16k: np.ndarray, start: float = 0.0, **kw) -> FakeSeg:
    return FakeSeg(user_id, start, start + len(pcm16k) / 16000.0, pcm16k, **kw)


# ---- WER ---------------------------------------------------------------------

_SPELL = {"favourite": "favorite", "colour": "color", "okay": "ok"}


def norm_words(s: str) -> List[str]:
    ws = re.findall(r"[a-z0-9]+(?:'[a-z]+)*", (s or "").lower().replace(chr(0x2019), "'"))
    return [_SPELL.get(w, w) for w in ws]


def edit_distance(r: Sequence[str], h: Sequence[str]) -> int:
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev, d[j] = d[j], cur
    return d[len(h)]


def wer(ref: str, hyp: str) -> float:
    r, h = norm_words(ref), norm_words(hyp)
    return edit_distance(r, h) / float(max(1, len(r)))


# ---- Opus and the receive-side conversion ------------------------------------

def load_opus() -> None:
    import discord.opus as opus
    if not opus.is_loaded():
        opus._load_default()
    if not opus.is_loaded():
        raise RuntimeError("libopus could not be loaded from discord.py's bin folder")


def opus_roundtrip(pcm48_stereo: bytes, bitrate_kbps: int = 64) -> bytes:
    """Real libopus encode+decode in 20 ms frames, as discord.py's send path does
    it (application voip, 64 kbps = tts_source.PLAY_KWARGS)."""
    load_opus()
    import discord.opus as opus
    enc = opus.Encoder(application="voip", bitrate=bitrate_kbps)
    dec = opus.Decoder()
    n = len(pcm48_stereo) // FRAME_BYTES * FRAME_BYTES
    out = []
    for i in range(0, n, FRAME_BYTES):
        pkt = enc.encode(pcm48_stereo[i:i + FRAME_BYTES], enc.SAMPLES_PER_FRAME)
        out.append(dec.decode(pkt, fec=False))
    return b"".join(out)


def pcm48_stereo_to_16k_mono(pcm: bytes) -> np.ndarray:
    """What the segmenter does on receive: stereo -> mono, resample_poly(1, 3)."""
    a = np.frombuffer(pcm, dtype=np.int16).reshape(-1, 2).astype(np.float32) / 32768.0
    y = resample_poly(a.mean(axis=1), 1, 3)
    return np.clip(np.rint(y * 32768.0), -32768, 32767).astype(np.int16)


_speech_cache: Dict[tuple, bytes] = {}


def speech48(text: str, gain: float = tts_mod.DEFAULT_GAIN) -> bytes:
    k = (text, gain)
    if k not in _speech_cache:
        _speech_cache[k] = tts_mod.synthesize_to_pcm48k(text, gain=gain)
    return _speech_cache[k]


def call_clip(text: str, peak: float = 0.3, lead_s: float = 0.5, tail_s: float = 1.0,
              noise_dbfs: float = -58.0, seed: int = 0, bitrate_kbps: int = 64) -> np.ndarray:
    """Her Piper voice standing in for a caller, as the receive side would hand it
    over: speech scaled to `peak`, a noise floor, lead/tail silence (segmenter
    pre-roll and hangover), a real Opus round trip, then 16 kHz mono int16."""
    rng = np.random.default_rng(seed)
    st = np.frombuffer(speech48(text), dtype=np.int16).reshape(-1, 2).astype(np.float32) / 32768.0
    mono = st.mean(axis=1)
    mono = mono / (float(np.max(np.abs(mono))) or 1.0) * peak
    mono = np.concatenate([np.zeros(int(48000 * lead_s), np.float32), mono,
                           np.zeros(int(48000 * tail_s), np.float32)])
    mono = mono + rng.normal(0, 10 ** (noise_dbfs / 20.0), mono.shape).astype(np.float32)
    mono = np.clip(mono, -1.0, 1.0)
    s16 = np.rint(mono * 32767.0).astype(np.int16)
    pcm = np.stack([s16, s16], axis=1).tobytes()
    pcm += bytes(-len(pcm) % FRAME_BYTES)
    return pcm48_stereo_to_16k_mono(opus_roundtrip(pcm, bitrate_kbps))


# ---- the synthetic call: ten sentences, four with her name -------------------

CALL_SENTENCES = [
    ("Astra, can you tell me what the weather is like outside?", True),
    ("I was just telling Morgan about the garden we built last summer.", False),
    ("Do you remember what we talked about yesterday evening?", False),
    ("Hey Astra, what do you think about the new album?", True),
    ("That is a good point, I had not thought about it that way.", False),
    ("Jasper, did you see the football match last night?", False),
    ("What is the best part of your day, Astra, and why does it matter?", True),
    ("Right, the plan is to meet at the station at half past seven.", False),
    ("Honestly I think we should order food and watch a film tonight.", False),
    ("Thank you Astra, that was really helpful.", True),
]

# A larger name-bearing set (name first, middle, last) for a recall figure with a
# usable sample size: four phrases cannot distinguish 90% from 75%.
NAME_SENTENCES = [
    "Astra, what can you see right now?",
    "Astra, did that background job finish?",
    "Hello Astra, how are you feeling today?",
    "Astra, tell me about the garden.",
    "Good morning Astra, did you sleep well?",
    "Astra, could you say that again a bit more slowly?",
    "Hey Astra, do you remember my sister's name?",
    "Astra, stop for a moment please.",
    "I wanted to ask you something, Astra.",
    "What did you think of the film, Astra?",
    "Can you hear me, Astra?",
    "That was lovely, thanks Astra.",
    "Do you want to join us, Astra, or keep reading?",
    "Morgan says hello Astra, he just came in.",
    "Okay Astra, what are we doing next?",
    "Astra, look at the picture on the left.",
    "Right, over to you Astra.",
    "Astra, is it raining where you are?",
    "Tell me a joke, Astra.",
    "So Astra, what was the best thing you read today?",
    "Astra, who was talking just now?",
    "Hi Astra, it is Jasper again.",
    "Astra, please remind me about the meeting.",
    "Goodnight Astra, see you tomorrow.",
]


# "Hey Astra" is how people call her. These were held out when the prompt form was
# chosen (the choice was made on the sets above, then checked on these): without a
# prompt Whisper hears "He asked her" / "Hey, Astor" and gets her name right 0/54 times.
HEY_SENTENCES = [
    "Hey Astra, how was your day?", "Hey Astra, can you hear us?", "Hey Astra, what are you reading?",
    "Hey Astra, tell Morgan about the garden.", "Hey Astra, do you know what time it is?",
    "Hey Astra, we were just talking about you.", "Hey Astra, are you still there?",
    "Hey Astra, what do you think of this song?", "Hey Astra, say hello to everyone.",
    "Hey Astra, did you finish the painting?", "Hey Astra, is it okay if we change the subject?",
    "Hey Astra, what was that noise?",
    "Hello Astra, how are things?", "Hi Astra, are you busy?", "Hello Astra, it is nice to see you.",
    "Hi Astra, could you help us decide?", "Hello Astra, what are we having for dinner?", "Hi Astra, come and join us.",
]


# ---- non-speech clips --------------------------------------------------------

def _pink(rng, n, dbfs):
    w = rng.normal(0, 1, n)
    f = np.fft.rfft(w)
    f /= np.sqrt(np.maximum(np.arange(len(f)), 1))
    x = np.fft.irfft(f, n)
    return (x / np.std(x) * 10 ** (dbfs / 20.0)).astype(np.float32)


def non_speech_clips(seconds: float = 6.0, seed: int = 11) -> Dict[str, np.ndarray]:
    """Eight clips with no speech in them, 16 kHz float32. The same families a call
    will contain: dead air, room/mic noise, hum, keyboards, music, breathing, and a
    Discord-style notification chime."""
    sr = 16000
    n = int(sr * seconds)
    rng = np.random.default_rng(seed)
    t = np.arange(n) / sr

    def clicks(db):
        x = np.zeros(n, np.float32)
        for p in rng.integers(0, n - 800, size=int(seconds * 6)):
            x[p:p + 800] += (np.exp(-np.arange(800) / 90.0) * rng.normal(0, 1, 800)).astype(np.float32)
        return x / (np.std(x) + 1e-9) * 10 ** (db / 20.0)

    chord = sum(np.sin(2 * np.pi * f * t + 3 * np.sin(2 * np.pi * 5 * t) * 0.02) for f in (220, 277.2, 329.6, 440))
    hum = np.sin(2 * np.pi * 50 * t) + 0.5 * np.sin(2 * np.pi * 150 * t) + 0.2 * rng.normal(0, 1, n)
    chime = np.zeros(n, np.float32)
    for start, f in ((0.8, 880.0), (1.1, 1175.0), (3.8, 880.0), (4.1, 1175.0)):
        i0 = int(start * sr)
        k = np.arange(int(0.45 * sr))
        chime[i0:i0 + len(k)] += (np.sin(2 * np.pi * f * k / sr) * np.exp(-k / (0.12 * sr))).astype(np.float32)
    return {
        "digital silence": np.zeros(n, np.float32),
        "white noise -40 dBFS": rng.normal(0, 10 ** (-40 / 20), n).astype(np.float32),
        "pink noise -35 dBFS": _pink(rng, n, -35),
        "50 Hz hum -35 dBFS": (hum / np.std(hum) * 10 ** (-35 / 20.0)).astype(np.float32),
        "keyboard clicks -30 dBFS": clicks(-30),
        "chord (music-like) -25 dBFS": (chord / np.std(chord) * 10 ** (-25 / 20.0)).astype(np.float32),
        "breath-like bursts -30 dBFS": (_pink(rng, n, -30) * (np.sin(2 * np.pi * 0.25 * t) > 0.3)).astype(np.float32),
        "notification chime -20 dBFS": (chime / (np.max(np.abs(chime)) + 1e-9) * 10 ** (-20 / 20.0)).astype(np.float32),
    }


def noise_bursts(seed: int = 99) -> Dict[str, np.ndarray]:
    """18 short non-speech bursts (0.3, 0.6 and 1.5 s of white, pink, clicks, breath,
    a tone, at -45 and -30 dBFS), 0.3 s of silence before and 0.5 s after: what a VAD
    false positive would hand to Whisper. 16 kHz float32."""
    sr = 16000
    rng = np.random.default_rng(seed)
    out = {}
    for kind in ("white", "pink", "click", "breath", "tone"):
        for secs in (0.3, 0.6, 1.5):
            for db in (-45, -30):
                n = int(sr * secs)
                t = np.arange(n) / sr
                if kind == "white":
                    x = rng.normal(0, 10 ** (db / 20), n)
                elif kind == "pink":
                    x = _pink(rng, n, db)
                elif kind == "click":
                    x = np.zeros(n)
                    for p in rng.integers(0, max(1, n - 400), size=max(1, int(secs * 8))):
                        k = min(400, n - p)
                        x[p:p + k] += np.exp(-np.arange(k) / 60.0) * rng.normal(0, 1, k)
                    x = x / (np.std(x) + 1e-9) * 10 ** (db / 20)
                elif kind == "breath":
                    x = _pink(rng, n, db) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.8 * t))
                else:
                    x = np.sin(2 * np.pi * 440 * t) * 10 ** (db / 20)
                pad0, pad1 = np.zeros(int(0.3 * sr)), np.zeros(int(0.5 * sr))
                out["%s %.1fs %d dBFS" % (kind, secs, db)] = np.concatenate([pad0, x, pad1]).astype(np.float32)
    return out


def to_i16(x: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(np.asarray(x, np.float32) * 32767.0), -32768, 32767).astype(np.int16)


# ---- shared real models ------------------------------------------------------

_SHARED = {}


def shared_whisper():
    if "whisper" not in _SHARED:
        _SHARED["whisper"] = stt_mod.Transcriber("base", None)._load_model()
    return _SHARED["whisper"]


def make_transcriber(on_transcript, names_fn=lambda: [], **kw):
    kw.setdefault("model", shared_whisper())
    return stt_mod.Transcriber("base", on_transcript, names_fn, **kw)


def transcribe_all(clips: Sequence[np.ndarray], names_fn=lambda: [], timeout: float = 120.0):
    """Run clips through a real Transcriber one at a time; returns a list of
    Transcript-or-None, in order, plus the Transcriber's stats."""
    out: List[Optional[object]] = []
    got: List[object] = []
    tr = make_transcriber(got.append, names_fn)
    tr.start()
    try:
        for i, pcm in enumerate(clips):
            before = len(got)
            tr.submit(make_seg(100 + i, pcm, start=float(i)))
            if not tr.wait_idle(timeout):
                raise TimeoutError("stt did not finish clip %d" % i)
            out.append(got[-1] if len(got) > before else None)
        stats = tr.stats()
    finally:
        tr.stop()
    return out, stats


# ---- fakes for the unit tests ------------------------------------------------

def fseg(text, start=0.0, end=2.0, avg_logprob=-0.2, no_speech_prob=0.01, compression_ratio=1.3):
    return types.SimpleNamespace(text=text, start=start, end=end, avg_logprob=avg_logprob,
                                 no_speech_prob=no_speech_prob, compression_ratio=compression_ratio)


class FakeWhisper:
    """Stands in for WhisperModel. `script` is a list of segment lists (one per call),
    or a callable (audio, kwargs) -> segment list. Optional `hold` Event blocks the
    decode until set, so a test can fill the queue behind a busy worker."""

    def __init__(self, script=None, hold: Optional[threading.Event] = None,
                 duration_after_vad: float = 2.0, raise_on: Sequence[int] = ()):
        self.script = script
        self.calls: List[dict] = []
        self.hold = hold
        self.entered = threading.Event()
        self.duration_after_vad = duration_after_vad
        self.raise_on = set(raise_on)
        self._lock = threading.Lock()

    def transcribe(self, audio, **kw):
        with self._lock:
            idx = len(self.calls)
            self.calls.append(dict(kw, n_samples=int(len(audio)), first=float(audio[0]) if len(audio) else 0.0))
        self.entered.set()
        if self.hold is not None:
            self.hold.wait(30)
        if idx in self.raise_on:
            raise RuntimeError("decode exploded")
        if callable(self.script):
            segs = self.script(audio, kw)
        elif self.script is None:
            segs = [fseg("hello there everyone")]
        else:
            segs = self.script[min(idx, len(self.script) - 1)]
        info = types.SimpleNamespace(duration_after_vad=self.duration_after_vad, language="en",
                                     language_probability=1.0)
        return iter(segs), info


def tone_seg(user_id: int, tag: float = 0.1, seconds: float = 1.0, start: float = 0.0) -> FakeSeg:
    """A segment whose first sample identifies it (so a test can see which one was decoded)."""
    n = int(16000 * seconds)
    pcm = np.full(n, 1000, dtype=np.int16)
    pcm[0] = int(tag * 32767)
    return make_seg(user_id, pcm, start=start)


class FakeClock:
    def __init__(self, t: float = 1000.0):
        self.t = t
        self._lock = threading.Lock()

    def __call__(self) -> float:
        with self._lock:
            return self.t

    def advance(self, dt: float) -> None:
        with self._lock:
            self.t += dt


# ---- the 20 ms player, as discord.py runs it ---------------------------------

class PlayerLoop(threading.Thread):
    """Replica of discord.player.AudioPlayer._do_run (discord.py 2.7.1, MIT, Copyright (c) 2015-present
    Rapptz: the pacing loop is theirs, copied here so a test can time it): read() a
    frame, send it (libopus encode, the transport AEAD encrypt with PyNaCl and a
    UDP sendto to a local socket: the work send_audio_packet does; the DAVE
    encrypt is not here, it needs a live MLS group), then sleep to an absolute
    20 ms schedule: next_time = start + DELAY * loops; delay = max(0, DELAY +
    (next_time - now)). Records when each read() was CALLED and how long it took."""

    def __init__(self, source, *, encode: bool = True, clock=time.perf_counter, sleep=time.sleep,
                 max_frames: Optional[int] = None):
        super().__init__(daemon=True, name="test-audio-player")
        self.source = source
        self.clock = clock
        self.sleep = sleep
        self.encode = encode
        self.max_frames = max_frames
        self.end = threading.Event()
        self.called_at: List[float] = []
        self.read_s: List[float] = []
        self.sizes: List[int] = []
        self.finished_by_source = False
        self.error: Optional[BaseException] = None

    def run(self):
        sock = rx = box = None
        try:
            enc = None
            if self.encode:
                load_opus()
                import discord.opus as opus
                enc = opus.Encoder(application="voip", bitrate=64)
                import os
                import socket
                import struct
                import nacl.secret
                box = nacl.secret.Aead(os.urandom(32))
                rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)       # a listener nobody reads
                rx.bind(("127.0.0.1", 0))
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                addr = rx.getsockname()
            DELAY = 0.02
            loops = 0
            start = self.clock()
            while not self.end.is_set():
                t0 = self.clock()
                data = self.source.read()
                t1 = self.clock()
                self.called_at.append(t0)
                self.read_s.append(t1 - t0)
                if not data:
                    self.finished_by_source = True
                    break
                self.sizes.append(len(data))
                if enc is not None and len(data) == FRAME_BYTES:
                    pkt = enc.encode(data, enc.SAMPLES_PER_FRAME)
                    header = struct.pack(">BBHII", 0x80, 120, loops & 0xFFFF, loops * 960, 1234)
                    nonce = struct.pack(">I", loops) + bytes(20)
                    sock.sendto(header + box.encrypt(pkt, header, nonce).ciphertext + nonce[:4], addr)
                loops += 1
                if self.max_frames is not None and loops >= self.max_frames:
                    break
                next_time = start + DELAY * loops
                delay = max(0, DELAY + (next_time - self.clock()))
                self.sleep(delay)
        except BaseException as e:      # surfaced to the test, not swallowed
            self.error = e
        finally:
            for x in (sock, rx):
                if x is not None:
                    x.close()


def percentile(values: Sequence[float], q: float) -> float:
    a = np.sort(np.asarray(values, dtype=np.float64))
    if a.size == 0:
        return float("nan")
    return float(a[min(a.size - 1, int(math.ceil(q / 100.0 * a.size)) - 1)])


def jitter_stats(called_at: Sequence[float], period: float = FRAME_S, skip: int = 2) -> dict:
    """Timing error of read() calls against the ideal 20 ms grid.

    discord.py's first interval is two periods long (its schedule runs one frame
    ahead from the second read on), so the first reads are skipped and the grid is
    anchored at the median offset. 'jitter' is the absolute deviation from that
    grid in ms, which is what a listener's jitter buffer sees; interval error is
    the deviation of consecutive calls from 20 ms."""
    t = np.asarray(called_at, dtype=np.float64)
    k = np.arange(len(t))
    dev = (t - period * k)[skip:]
    dev = (dev - np.median(dev)) * 1000.0
    a = np.abs(dev)
    iv = np.abs(np.diff(t)[skip:] - period) * 1000.0
    return {
        "n": int(len(a)),
        "p50_ms": percentile(a, 50), "p99_ms": percentile(a, 99), "max_ms": float(a.max()),
        "over_5ms": float(np.mean(a > 5.0)), "over_20ms": int(np.sum(a > 20.0)),
        "interval_p99_ms": percentile(iv, 99), "interval_max_ms": float(iv.max()),
    }


def rss_mb() -> float:
    import psutil
    return psutil.Process().memory_info().rss / 1e6


def peak_rss_mb() -> float:
    import psutil
    mi = psutil.Process().memory_info()
    return getattr(mi, "peak_wset", mi.rss) / 1e6
