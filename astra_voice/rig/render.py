"""Turn a Scenario into what a voice server would send: Opus packets with network damage.

WHY real Opus: the numbers that matter (WER, segment boundaries, false segments on quiet
noise) all change once audio has been through a 64 kbps Opus encode and decode (Opus
reshapes low-level noise and smears onsets), and her mic path never sees that. This uses
the libopus that discord.py itself loads (discord.opus), the same library and the same
frame format (20 ms, 48 kHz, stereo, 3840 bytes decoded) as a real call.

What a Discord client does that the rig copies (each one is a past or likely failure):
  * a client with voice detection transmits ONLY while it hears speech, then five
    3-byte silence frames (F8 FF FE) and nothing at all (so the receiver sees holes, and
    RTP sequence numbers stay consecutive across them while the timestamp jumps);
  * packets cross the network with 10-40 ms of jitter, so a packet can arrive after the
    one behind it; some are lost; some never arrive in order at all;
  * during a DAVE transition a few frames travel unencrypted (`plaintext`), and a few
    cannot be decrypted at all (`bad`: random bytes of plausible size);
  * the SSRC-to-account mapping can arrive after the audio (`unmapped_first_s`);
  * another bot can be in the channel; and her OWN voice can come back through a
    person's speakers into their microphone (echo).

Rendering is deterministic for a given (scenario, impairments).
"""
from __future__ import annotations

import dataclasses
import functools
import math
from typing import Dict, Iterator, List, Tuple

import numpy as np
from scipy import signal

from . import clips as _clips
from . import corpus as _corpus
from .scenario import Scenario, VOICE_RATES

SR = 48000
FRAME = 960                 # samples per 20 ms frame
FRAME_S = 0.02
SILENCE_PAYLOAD = bytes([0xF8, 0xFF, 0xFE])   # what Discord clients send for "nothing"
SILENCE_FRAMES_AFTER_SPURT = 5


@dataclasses.dataclass
class Impairments:
    seed: int = 1
    base_delay_ms: float = 40.0                 # one-way delay every packet gets
    jitter_ms: Tuple[float, float] = (0.0, 0.0)  # extra uniform delay per packet (10-40 reorders neighbours)
    loss: float = 0.0                           # probability a packet is lost (or starts a burst)
    loss_burst: float = 1.0                     # mean burst length in packets (1 = independent losses)
    reorder: float = 0.0                        # probability a packet is held back an extra 25-100 ms
    plaintext: float = 0.0                      # fraction sent unencrypted (DAVE passthrough)
    bad: float = 0.0                            # fraction undecryptable (random bytes)
    unmapped_first_s: float = 0.0               # SSRC->account mapping arrives this long after a user's first packet


CLEAN = Impairments()
# The mixture a hostile hour of a real call could contain; used by the "survives" tests.
HARSH = Impairments(base_delay_ms=60.0, jitter_ms=(10.0, 40.0), loss=0.03, loss_burst=2.0, reorder=0.03,
                    plaintext=0.05, bad=0.01, unmapped_first_s=1.0)


@dataclasses.dataclass
class Packet:
    user_id: int            # ground truth: who really sent it (the receiver must derive it from the SSRC)
    ssrc: int
    seq: int                # RTP sequence number, 16 bit, wraps
    rtp_ts: int             # RTP timestamp, 48 kHz units, 32 bit
    payload: bytes          # Opus (or raw PCM if the call was rendered with codec=False)
    kind: str               # 'ok' | 'plaintext' | 'bad' | 'silence'
    send_t: float           # call time the frame's audio started at the sender
    arrival_t: float        # call time it reaches the receiver


@dataclasses.dataclass
class RenderedCall:
    scenario: Scenario
    impairments: Impairments
    codec: bool
    packets: List[Packet]                    # in arrival order
    ssrc_of: Dict[int, int]
    user_of: Dict[int, int]
    map_ready: Dict[int, float]              # ssrc -> call time the mapping is known (0.0 = from the start)
    speaking: List[Tuple[float, int, bool]]  # (call time, user, on) as the receiver is told, time order
    duration_s: float
    sent: Dict[int, int]                     # packets sent per user (before loss)

    @property
    def truth(self):
        return self.scenario.truth

    @property
    def base_delay_s(self) -> float:
        return self.impairments.base_delay_ms / 1000.0

    @property
    def bot_ids(self):
        return tuple(p.user_id for p in self.scenario.participants.values() if p.bot)

    def offset_s(self, time_mode: str = "arrival") -> float:
        """What to add to a Truth time to compare it with a frame time of that mode (score(offset_s=...)).
        'arrival': a frame is handed on when it has fully arrived (start + 20 ms + delay);
        'capture': sender start time plus the nominal delay (what an RTP-timestamp receiver can say)."""
        return self.base_delay_s + (FRAME_S if time_mode == "arrival" else 0.0)

    def frames(self, **policy) -> Iterator[Tuple[int, bytes, float]]:
        """(user_id, 3840-byte PCM frame, time) in time order after a modelled receive path.
        Keyword arguments are the ReceiverModel policy (plaintext, bad, time_mode, ...)."""
        from .receiver import ReceiverModel
        for f in ReceiverModel(**policy).run(self):
            yield f.user_id, f.pcm, f.t

    def frames_ex(self, **policy):
        from .receiver import ReceiverModel
        return ReceiverModel(**policy).run(self)


@functools.lru_cache(maxsize=64)
def _speech48(sid: str, voice: str) -> np.ndarray:
    """A corpus sentence as float64 at 48 kHz, played at the voice's rate. Cached; never mutate."""
    u = _corpus.load_corpus()[sid]
    rate = VOICE_RATES[voice]
    g = math.gcd(SR, rate)
    y = signal.resample_poly(u.pcm.astype(np.float64) / 32768.0, SR // g, rate // g)
    y.setflags(write=False)
    return y


def _echo48(sid: str, gain_db: float, noise_db: float, rt60_s: float, rng: np.random.Generator) -> np.ndarray:
    """Her line as it comes back through someone's speakers and microphone."""
    x = _speech48(sid, "a").copy()
    b, a = signal.butter(2, 3500.0 / (SR / 2.0))            # small speakers: no top end
    x = signal.lfilter(b, a, x)
    n_ir = int(rt60_s * SR)
    tt = np.arange(n_ir) / SR
    ir = rng.standard_normal(n_ir) * np.exp(-tt / (rt60_s / 6.9)) * 0.25
    ir[0] = 1.0
    y = signal.fftconvolve(x, ir)[: len(x) + n_ir // 2]
    act = y[np.abs(y) > 0.02 * np.abs(y).max()]
    rms = float(np.sqrt(np.mean(act ** 2)))
    y = y * (10.0 ** ((-23.0 + gain_db) / 20.0) / rms)
    y = y + rng.standard_normal(len(y)) * 10.0 ** (noise_db / 20.0)
    return y


def _place(track: np.ndarray, x: np.ndarray, t0: float) -> None:
    i = int(round(t0 * SR))
    if i < 0:
        x = x[-i:]
        i = 0
    n = min(len(x), len(track) - i)
    if n > 0:
        track[i:i + n] += x[:n]


def _runs(mask: np.ndarray, merge_gap: int) -> List[Tuple[int, int]]:
    """[(lo, hi)) runs of True, joining runs separated by fewer than merge_gap False frames."""
    idx = np.nonzero(mask)[0]
    if len(idx) == 0:
        return []
    out = []
    lo = prev = int(idx[0])
    for i in idx[1:]:
        i = int(i)
        if i - prev - 1 >= merge_gap:
            out.append((lo, prev + 1))
            lo = i
        prev = i
    out.append((lo, prev + 1))
    return out


def render(sc: Scenario, imp: Impairments = CLEAN, *, codec: bool = True, bitrate_kbps: int = 64,
           vad_lead_s: float = 0.02, vad_hold_s: float = 0.25) -> RenderedCall:
    rng = np.random.default_rng(int(imp.seed) * 1000003 + sc.seed)
    duration = sc.total_duration()
    nframes = int(math.ceil(duration / FRAME_S))
    encoders = {}
    if codec:
        import discord.opus as opus

    packets: List[Packet] = []
    ssrc_of: Dict[int, int] = {}
    user_of: Dict[int, int] = {}
    speaking: List[Tuple[float, int, bool]] = []
    sent: Dict[int, int] = {}
    base = imp.base_delay_ms / 1000.0

    for p in sc.participants.values():
        track = np.zeros(nframes * FRAME)
        if p.noise_floor_db > -110.0:
            track += rng.standard_normal(len(track)) * 10.0 ** (p.noise_floor_db / 20.0)
        mine = [it for it in sc.items if it.user_id == p.user_id]
        for it in mine:
            if it.kind == "speech":
                x = _speech48(it.ref, p.voice) * 10.0 ** ((p.gain_db + it.gain_db) / 20.0)
            elif it.kind == "clip":
                # clips carry absolute mic-side levels (see clips.py); only the item's own gain applies
                x = _clips.make_clip(it.ref, seed=sc.seed) * 10.0 ** (it.gain_db / 20.0)
            else:  # echo
                x = _echo48(it.ref, it.gain_db, it.noise_db, it.rt60_s, rng)
            _place(track, x, it.t0)
        pcm = np.clip(np.rint(track * 32768.0), -32768, 32767).astype(np.int16)

        send = np.zeros(nframes, dtype=bool)
        if p.vad == "continuous":
            send[:] = True
            runs = [(0, nframes)]
        else:
            for it in mine:
                lo = max(0, int(math.floor((it.t0 - vad_lead_s) / FRAME_S)))
                hi = min(nframes, int(math.ceil((it.t1 + vad_hold_s) / FRAME_S)))
                send[lo:hi] = True
            runs = _runs(send, merge_gap=10)

        ssrc = 0x5A000000 + (p.user_id & 0xFFFFFF)
        ssrc_of[p.user_id] = ssrc
        user_of[ssrc] = p.user_id
        seq0 = 65500 + (p.user_id % 7)              # close to the 16-bit wrap on purpose
        ts0 = int(rng.integers(0, 2 ** 31))
        enc = None
        if codec:
            enc = opus.Encoder(application="voip", bitrate=bitrate_kbps, fec=True, expected_packet_loss=0.05,
                               signal_type="voice")
        n_sent = 0
        pk: List[Packet] = []

        def emit(fi: int, payload: bytes, kind: str) -> None:
            nonlocal n_sent
            pk.append(Packet(p.user_id, ssrc, (seq0 + n_sent) & 0xFFFF, (ts0 + fi * FRAME) & 0xFFFFFFFF,
                             payload, kind, fi * FRAME_S, 0.0))
            n_sent += 1

        for (lo, hi) in runs:
            if p.vad == "dtx":
                speaking.append((lo * FRAME_S + base, p.user_id, True))
            for fi in range(lo, hi):
                mono = pcm[fi * FRAME:(fi + 1) * FRAME]
                if codec:
                    payload = enc.encode(np.repeat(mono, 2).tobytes(), FRAME)
                else:
                    payload = np.repeat(mono, 2).tobytes()
                emit(fi, payload, "ok")
            if p.vad == "dtx":
                for k in range(SILENCE_FRAMES_AFTER_SPURT):
                    emit(hi + k, SILENCE_PAYLOAD if codec else bytes(FRAME * 4), "silence")
                speaking.append(((hi + SILENCE_FRAMES_AFTER_SPURT) * FRAME_S + base, p.user_id, False))
        sent[p.user_id] = n_sent

        # damage: kind first (so a lost packet keeps its truth), then the network
        n = len(pk)
        if n:
            r_pt = rng.random(n)
            r_bad = rng.random(n)
            for i, q in enumerate(pk):
                if q.kind == "ok":
                    if r_bad[i] < imp.bad:
                        q.kind = "bad"
                        q.payload = bytes(rng.integers(0, 256, size=int(rng.integers(40, 160)), dtype=np.uint8))
                    elif r_pt[i] < imp.plaintext:
                        q.kind = "plaintext"
            lo_j, hi_j = imp.jitter_ms
            jit = rng.uniform(lo_j, hi_j, size=n) / 1000.0 if hi_j > 0 else np.zeros(n)
            re = rng.random(n) < imp.reorder
            extra = np.where(re, rng.uniform(0.025, 0.100, size=n), 0.0)
            lost = np.zeros(n, dtype=bool)
            if imp.loss > 0:
                i = 0
                starts = rng.random(n) < imp.loss
                while i < n:
                    if starts[i]:
                        blen = int(rng.geometric(1.0 / max(imp.loss_burst, 1.0)))   # mean = loss_burst
                        lost[i:i + blen] = True
                        i += blen
                    else:
                        i += 1
            for i, q in enumerate(pk):
                if lost[i]:
                    continue
                q.arrival_t = q.send_t + FRAME_S + base + float(jit[i]) + float(extra[i])
                packets.append(q)

    packets.sort(key=lambda q: (q.arrival_t, q.user_id, q.seq))
    map_ready: Dict[int, float] = {}
    first: Dict[int, float] = {}
    for q in packets:
        first.setdefault(q.ssrc, q.arrival_t)
    for ssrc in user_of:
        map_ready[ssrc] = (first[ssrc] + imp.unmapped_first_s) if (imp.unmapped_first_s > 0 and ssrc in first) else 0.0
    speaking.sort()
    return RenderedCall(sc, imp, codec, packets, ssrc_of, user_of, map_ready, speaking, duration, sent)
