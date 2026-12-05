"""Per-user utterance segmentation for the Discord voice receive path.

WHY this exists (and why it is not a copy of her mic path): Discord hands us one
decoded stream PER ACCOUNT (48 kHz, stereo, 20 ms frames), so "who is talking" is
already known and the only job left is "where does one utterance end and the next
begin" for each account separately. Her desktop ears (ears.py) cut one mixed
microphone with a single gate; applied to a call that would merge two people into
one row or hand Whisper half a sentence. Two people talking at once must stay TWO
rows, each tagged `overlapped`, never one merged row.

What it does, per user, over frames fed from the receiver thread:
  1. mixes stereo to mono properly ((L+R)/2, not by dropping a channel), measures
     the energy of each 20 ms block after a 120 Hz high-pass (mains hum, desk thumps
     and mouse knocks live below it and otherwise held a segment open),
  2. opens a segment when enough of the last few blocks are above the gate (a single
     keyboard click is one or two blocks and must not open one), keeping 300 ms of
     PRE-ROLL so the soft start of a word ("s", "f", a breath) is not lost,
  3. keeps it open through 0.8 s of quiet (HANGOVER) so a comma-length pause does not
     split a sentence,
  4. cuts it at 12 s (CAP) at the quietest block of the last 2 s, marks it `clipped`,
     and carries on with the rest as the next segment (a monologue must not vanish),
  5. drops anything shorter than a minimum (a cough, a click, a mouse thump),
  6. converts to 16 kHz mono int16 (what Whisper reads) with scipy resample_poly(1, 3)
     and a purpose-built FIR: the default Kaiser-5 filter of resample_poly leaves a
     9 kHz tone only -31 dB down (it folds to 7 kHz), this one is below -90 dB,
  7. flags overlap against other users' segments (open or recently closed).

The caller's speaking signal (Discord op 5 SPEAKING, via speaking()) is ADVISORY: it
lowers the gate by `hint_relief_db` and lets a segment open on the first loud block,
but it never extends a segment and never forces one open on silence. Reason: the
client's own VAD is tuned for transmission, not for us (it splits sentences at short
pauses and sometimes flags keyboard noise), and an 'off' event can be lost; a stale
'on' therefore expires after `hint_ttl_s` without voiced audio.

THREADING MODEL (decided, not accidental): feed() is called from the receiver thread,
speaking() from the asyncio thread, poll() from an optional timer thread (start()).
All state sits behind ONE lock. Finished segments are queued under the lock and
delivered to `on_segment` INLINE by whichever thread finished them, AFTER the lock is
released, one drainer at a time (a second thread leaves its segments to the drainer
and returns at once, so the receiver thread never waits on a slow callback and
segments reach the callback in the order they were finished). The callback must be
quick (Transcriber.submit is a queue put). A callback that raises is logged and
counted; it never propagates into the receiver thread (a dead receiver thread is a
silent deaf call).

TIME: `t` (and `clock`) are seconds on one monotonic base. Pass the time the frame's
audio STARTED if the receiver can derive it (first arrival of the talk spurt plus the
RTP timestamp offset); arrival time works too: jitter up to `gap_tol_s` is absorbed,
a longer hole inside a segment is filled with silence so pauses keep their length.
A burst (held ciphertext released at once) is audio-correct but compresses the
timeline; the lead over `t` is capped at `lead_cap_s`.
"""
from __future__ import annotations

import collections
import dataclasses
import logging
import math
import threading
import time
from typing import Callable, Dict, List, Optional

import numpy as np
from scipy import signal as _signal

_log = logging.getLogger("astra_voice.segment")

SAMPLE_RATE = 48000
CHANNELS = 2
BLOCK_S = 0.02
BLOCK_SAMPLES = 960                 # 20 ms at 48 kHz
BLOCK_BYTES = BLOCK_SAMPLES * CHANNELS * 2   # 3840: what discord.opus.Decoder returns
OUT_RATE = 16000

_DB_FULL_SCALE = 20.0 * math.log10(32768.0)   # 90.309: dB of an int16 full-scale sample
_SILENT_DB = -120.0

# 120 Hz 2nd-order Butterworth high-pass (energy measurement only; the audio handed on
# is NOT filtered).
_HP_B, _HP_A = _signal.butter(2, 120.0 / (SAMPLE_RATE / 2.0), btype="highpass")
_HP_ZI1 = _signal.lfilter_zi(_HP_B, _HP_A)

# Anti-alias FIR for 48 kHz -> 16 kHz. Measured (see tests/test_resample.py): tones at
# 9 kHz and above fold back at < -90 dB, passband flat within 0.1 dB to 7.5 kHz. The
# scipy default is only -31 dB at 9 kHz and -57 dB at 10 kHz.
_DECIM_FIR = _signal.firwin(241, 7900.0, window=("kaiser", 9.0), fs=SAMPLE_RATE)

_HANN = np.hanning(BLOCK_SAMPLES)
_PEAK_SPAN = np.arange(-2, 3)       # +-2 bins of 50 Hz around a block's strongest spectral peak


@dataclasses.dataclass
class Segment:
    """One utterance of one account.

    `start`/`end` are the VOICED span (first and last block above the gate), on the
    caller's time base; `pcm16k` additionally carries the pre-roll before `start` and a
    short tail after `end` (`pcm_start`/`pcm_end` say how far). The first six fields are
    the agreed interface; the rest are optional extras with defaults.
    """
    user_id: int
    start: float
    end: float
    pcm16k: np.ndarray
    overlapped: bool = False
    clipped: bool = False
    pcm_start: float = 0.0
    pcm_end: float = 0.0
    voiced_s: float = 0.0
    level_dbfs: float = _SILENT_DB   # RMS of the voiced blocks (high-passed), for logs/STT gating

    @property
    def duration(self) -> float:
        return self.end - self.start


def stereo_to_mono(pcm48k_stereo: bytes) -> np.ndarray:
    """(L+R)/2 as int16 (rounded, no clipping possible). Identical channels -> unchanged."""
    st = np.frombuffer(pcm48k_stereo, dtype="<i2")
    st = st[: len(st) - (len(st) % 2)].reshape(-1, 2)
    return ((st[:, 0].astype(np.int32) + st[:, 1] + 1) >> 1).astype(np.int16)


def resample_48k_to_16k(mono48k: np.ndarray) -> np.ndarray:
    """48 kHz mono (int16 or float) -> 16 kHz int16, rounded and clipped."""
    if len(mono48k) == 0:
        return np.zeros(0, dtype=np.int16)
    y = _signal.resample_poly(np.asarray(mono48k, dtype=np.float64), 1, 3, window=_DECIM_FIR)
    return np.clip(np.rint(y), -32768, 32767).astype(np.int16)


def block_dbfs(mono: np.ndarray) -> float:
    """RMS level of int16 samples in dBFS (no filtering). Used by tests and the rig."""
    if len(mono) == 0:
        return _SILENT_DB
    x = np.asarray(mono, dtype=np.float64)
    p = float(np.dot(x, x)) / len(x)
    return _SILENT_DB if p <= 0.0 else max(_SILENT_DB, 10.0 * math.log10(p) - _DB_FULL_SCALE)


class _Blk:
    __slots__ = ("t", "mono", "e", "v")

    def __init__(self, t: float, mono: np.ndarray, e: float, v: bool):
        self.t = t          # block start on the user's timeline
        self.mono = mono    # int16, 960 samples, mono at 48 kHz
        self.e = e          # high-passed RMS, dBFS
        self.v = v          # above the gate when judged


class _User:
    __slots__ = ("uid", "pos", "zi", "rem", "rem_t", "ring", "run", "floor", "active", "blocks",
                 "fv", "lv", "voiced_n", "hint_on", "hint_t", "last_seen", "last_fed",
                 "n_frames", "n_voiced", "n_segments", "n_short", "n_clipped", "n_gapfill", "n_tonal")

    def __init__(self, uid: int, ring_len: int):
        self.uid = uid
        self.pos: Optional[float] = None     # timeline position of the next block
        self.zi = None                       # high-pass filter state
        self.rem = b""                       # bytes of an incomplete block
        self.rem_t = 0.0
        self.ring = collections.deque(maxlen=ring_len)   # recent blocks while idle (pre-roll source)
        self.run = 0                         # consecutive voiced blocks while idle (onset detector)
        self.floor: Optional[float] = None   # slow noise-floor estimate, dBFS
        self.active = False
        self.blocks: List[_Blk] = []         # the open segment, pre-roll first
        self.fv = -1                         # index of first voiced block in `blocks`
        self.lv = -1                         # index of last voiced block in `blocks`
        self.voiced_n = 0
        self.hint_on = False
        self.hint_t = -1e18
        self.last_seen = 0.0                 # clock time of the last frame (for idle eviction)
        self.last_fed = 0.0
        self.n_frames = self.n_voiced = self.n_segments = self.n_short = self.n_clipped = self.n_gapfill = 0
        self.n_tonal = 0


class Segmenter:
    """See the module docstring. `on_segment(Segment)` receives each finished utterance."""

    def __init__(self,
                 on_segment: Callable[[Segment], None],
                 clock: Callable[[], float] = time.monotonic,
                 *,
                 hangover_s: float = 0.8,
                 preroll_s: float = 0.3,
                 tail_s: float = 0.3,
                 max_segment_s: float = 12.0,
                 min_segment_s: float = 0.25,
                 gate_on_db: float = -45.0,
                 gate_off_db: float = -50.0,
                 floor_margin_on_db: float = 10.0,
                 floor_margin_off_db: float = 6.0,
                 floor_cap_db: float = -34.0,
                 adaptive_floor: bool = True,
                 onset_blocks: int = 3,
                 hint_relief_db: float = 8.0,
                 hint_ttl_s: float = 3.0,
                 reject_tonal: bool = True,
                 tonal_conc: float = 0.85,
                 tonal_frac: float = 0.8,
                 reject_steady: bool = True,
                 steady_std_db: float = 2.5,
                 overlap_min_s: float = 0.2,
                 gap_tol_s: float = 0.12,
                 lead_cap_s: float = 0.25,
                 cut_search_s: float = 2.0,
                 user_ttl_s: float = 600.0,
                 max_users: int = 64,
                 on_refusal: Optional[Callable[[dict], None]] = None):
        self._on_segment = on_segment
        self._on_refusal = on_refusal
        self._clock = clock
        self.hangover_s = float(hangover_s)
        self.preroll_blocks = int(round(preroll_s / BLOCK_S))
        self.tail_blocks = int(round(tail_s / BLOCK_S))
        self.cap_blocks = int(round(max_segment_s / BLOCK_S))
        self.min_segment_s = float(min_segment_s)
        self.gate_on_db = float(gate_on_db)
        self.gate_off_db = float(gate_off_db)
        self.floor_margin_on_db = float(floor_margin_on_db)
        self.floor_margin_off_db = float(floor_margin_off_db)
        self.floor_cap_db = float(floor_cap_db)
        self.adaptive_floor = bool(adaptive_floor)
        self.onset_blocks = max(1, int(onset_blocks))
        self.hint_relief_db = float(hint_relief_db)
        self.hint_ttl_s = float(hint_ttl_s)
        self.reject_tonal = bool(reject_tonal)
        self.tonal_conc = float(tonal_conc)
        self.tonal_frac = float(tonal_frac)
        self.reject_steady = bool(reject_steady)
        self.steady_std_db = float(steady_std_db)
        self.overlap_min_s = float(overlap_min_s)
        self.gap_tol_s = float(gap_tol_s)
        self.lead_cap_s = float(lead_cap_s)
        self.cut_search_blocks = int(round(cut_search_s / BLOCK_S))
        self.user_ttl_s = float(user_ttl_s)
        self.max_users = max(1, int(max_users))
        self._ring_len = self.preroll_blocks + self.onset_blocks + 4

        self._lock = threading.RLock()
        self._deliver_lock = threading.Lock()
        self._users: Dict[int, _User] = {}
        self._ready = collections.deque()          # finished segments awaiting delivery
        self._recent = collections.deque()         # (uid, start, end) of delivered segments
        self._last_expire = -1e18
        self._closed = False
        self._timer: Optional[threading.Thread] = None
        self._timer_stop = threading.Event()
        self._refused_users = collections.Counter()
        self._refusal_notices = collections.OrderedDict()
        # totals that survive an evicted user (a leak counter must not vanish with its user)
        self._totals = dict(frames=0, bad_chunks=0, segments=0, short_dropped=0, clipped=0,
                            gap_fills=0, callback_errors=0, evicted=0, tonal_dropped=0,
                            user_limit_refusals=0, refusal_callback_errors=0)

    # ------------------------------------------------------------------ public

    def feed(self, user_id: int, pcm48k_stereo: bytes, t: Optional[float] = None) -> None:
        """Hand one decoded chunk (normally one 3840-byte, 20 ms frame) of one account."""
        if self._closed:
            return
        if t is None:
            t = self._clock()
        try:
            data = bytes(pcm48k_stereo) if not isinstance(pcm48k_stereo, bytes) else pcm48k_stereo
        except Exception:
            with self._lock:
                self._totals["bad_chunks"] += 1
            return
        whole = len(data) - (len(data) % 4)          # a stereo sample is 4 bytes; a torn one would
        if whole != len(data):                       # leave every later sample of the stream garbled
            with self._lock:
                self._totals["bad_chunks"] += 1
            data = data[:whole]
        if not data:
            return
        with self._lock:
            u = self._users.get(user_id)
            if u is None:
                u = self._new_user_locked(user_id, t)
            if u is not None:
                self._feed_locked(u, data, t)
                if t - self._last_expire >= 0.1:
                    self._expire_locked(t)
        if u is None:
            self._report_refusal(user_id)
            return
        self._drain()

    def speaking(self, user_id: int, on: bool) -> None:
        """Advisory speaking start/stop from the caller (Discord op 5). See module docstring."""
        if self._closed:
            return
        now = self._clock()
        with self._lock:
            u = self._users.get(user_id)
            if u is None:
                u = self._new_user_locked(user_id, now)
            if u is not None:
                u.hint_on = bool(on)
                u.hint_t = now
        if u is None:
            self._report_refusal(user_id)

    def poll(self, now: Optional[float] = None) -> int:
        """Close segments whose hangover has run out with no further frames. Returns how many
        segments were delivered. Called by the timer thread, or by hand with a fake clock."""
        if now is None:
            now = self._clock()
        with self._lock:
            before = len(self._ready)
            self._expire_locked(now)
            n = len(self._ready) - before
        self._drain()
        return n

    def flush(self, user_id: Optional[int] = None) -> None:
        """Finish the open segment of one user (or all) now: the call ended, or she left."""
        with self._lock:
            users = list(self._users.values()) if user_id is None else [self._users[user_id]] if user_id in self._users else []
            for u in users:
                if u.active:
                    self._close_locked(u)
        self._drain()

    def close(self) -> None:
        """Flush everything, stop the timer thread, ignore any later frames."""
        self._timer_stop.set()
        timer = self._timer
        if timer is not None and timer is not threading.current_thread():
            timer.join(timeout=2.0)
        self.flush()
        self._closed = True

    def start(self, interval_s: float = 0.1) -> None:
        """Start the daemon timer thread that calls poll(). Needed in production because a
        user who falls silent sends NO frames, so nothing else would close their segment
        (feed() also expires other users, but a one-person call has no other user)."""
        with self._lock:
            if self._timer is not None and self._timer.is_alive():
                return
            self._timer_stop.clear()
            self._timer = threading.Thread(target=self._timer_loop, args=(float(interval_s),),
                                           name="astra-voice-segmenter", daemon=True)
            self._timer.start()

    def stats(self) -> dict:
        """Counters (plain dict) for a status line and for tests; no audio, no text."""
        with self._lock:
            per_user = {}
            for uid, u in self._users.items():
                per_user[uid] = dict(frames=u.n_frames, voiced_blocks=u.n_voiced, segments=u.n_segments,
                                     short_dropped=u.n_short, tonal_dropped=u.n_tonal, clipped=u.n_clipped,
                                     gap_fills=u.n_gapfill,
                                     active=u.active, floor_db=u.floor, buffered_blocks=len(u.blocks) + len(u.ring))
            return dict(self._totals, users=per_user, tracked_users=len(self._users),
                        recent_spans=len(self._recent), queued=len(self._ready),
                        user_capacity=self.max_users, refused_users=dict(self._refused_users))

    # ------------------------------------------------------------------ internals

    def _timer_loop(self, interval: float) -> None:
        while not self._timer_stop.wait(interval):
            try:
                self.poll()
            except Exception:  # a dead timer thread = segments that never close
                _log.exception("segmenter timer poll failed")

    def _new_user_locked(self, uid: int, now: float) -> Optional[_User]:
        if len(self._users) >= self.max_users:
            # A call has a handful of people; this only guards a flood of fake ids from
            # growing memory without bound. Evict the longest-idle user with no open segment.
            idle = [x for x in self._users.values() if not x.active]
            if idle:
                victim = min(idle, key=lambda x: x.last_seen)
                del self._users[victim.uid]
                self._totals["evicted"] += 1
            else:
                # Preserve every active speaker's accepted audio. A capacity
                # limit must not grow when there is no idle slot to reclaim.
                self._totals['user_limit_refusals'] += 1
                key = str(uid)
                if key not in self._refused_users and len(self._refused_users) >= 64:
                    key = 'other'
                self._refused_users[key] += 1
                return None
        u = _User(uid, self._ring_len)
        u.last_seen = now
        self._users[uid] = u
        self._refusal_notices.pop(uid, None)
        return u

    def _report_refusal(self, uid: int) -> None:
        """Metadata only, outside the state lock; repeated frames do not flood the log."""
        if self._on_refusal is None:
            return
        now = self._clock()
        with self._lock:
            previous = self._refusal_notices.get(uid)
            if previous is not None and now - previous < 60.0:
                return
            if uid not in self._refusal_notices and len(self._refusal_notices) >= 64:
                self._refusal_notices.popitem(last=False)
            self._refusal_notices[uid] = now
        try:
            self._on_refusal({'user_id': str(uid), 'reason': 'user_capacity', 'capacity': self.max_users})
        except Exception:
            with self._lock:
                self._totals['refusal_callback_errors'] += 1
            _log.exception('segmenter refusal callback failed')

    def _feed_locked(self, u: _User, data: bytes, t: float) -> None:
        if u.rem:
            data = u.rem + data
            t = u.rem_t
            u.rem = b""
        nblk = len(data) // BLOCK_BYTES
        tail = len(data) - nblk * BLOCK_BYTES
        if tail:                                     # less than 20 ms left over: wait for the rest
            u.rem = data[nblk * BLOCK_BYTES:]
            u.rem_t = t + nblk * BLOCK_S
            if nblk == 0:
                return
        u.last_seen = t
        u.last_fed = t

        if u.pos is None:
            u.pos = t
        else:
            gap = t - u.pos
            if gap > self.gap_tol_s:
                self._gap_locked(u, t, gap)
        for j in range(nblk):
            st = np.frombuffer(data, dtype="<i2", count=BLOCK_SAMPLES * 2, offset=j * BLOCK_BYTES).reshape(-1, 2)
            mono = ((st[:, 0].astype(np.int32) + st[:, 1] + 1) >> 1).astype(np.int16)
            self._block_locked(u, u.pos, mono)
            u.pos += BLOCK_S
        u.n_frames += nblk
        self._totals["frames"] += nblk
        # a burst leaves the timeline ahead of the clock; keep the lead bounded
        limit = t + nblk * BLOCK_S + self.lead_cap_s
        if u.pos > limit:
            u.pos = limit

    def _gap_locked(self, u: _User, t: float, gap: float) -> None:
        """No frames for `gap` s (client stopped sending, or the network stalled)."""
        if u.active:
            quiet = u.pos - (u.blocks[u.lv].t + BLOCK_S)
            if quiet + gap >= self.hangover_s:
                self._close_locked(u)        # a long hole ends the utterance
            else:
                n = int(round(gap / BLOCK_S))
                zero = np.zeros(BLOCK_SAMPLES, dtype=np.int16)
                for _ in range(n):           # keep the pause its real length
                    u.blocks.append(_Blk(u.pos, zero, _SILENT_DB, False))
                    u.pos += BLOCK_S
                    u.n_gapfill += 1
                    self._totals["gap_fills"] += 1
                    if len(u.blocks) >= self.cap_blocks:
                        break
        else:
            u.ring.clear()                   # pre-roll must not reach back across a hole
            u.run = 0
        u.pos = t

    def _hint_active(self, u: _User, now: float) -> bool:
        if not u.hint_on:
            return False
        last = max(u.hint_t, u.blocks[u.lv].t if (u.active and u.lv >= 0) else -1e18)
        return (now - last) < self.hint_ttl_s

    def _block_locked(self, u: _User, bt: float, mono: np.ndarray) -> None:
        # --- energy after the high-pass
        if not mono.any():
            e = _SILENT_DB
            u.zi = None
        else:
            x = mono.astype(np.float64)
            if u.zi is None:
                u.zi = _HP_ZI1 * x[0]
            y, u.zi = _signal.lfilter(_HP_B, _HP_A, x, zi=u.zi)
            p = float(np.dot(y, y)) / BLOCK_SAMPLES
            e = (10.0 * math.log10(p) - _DB_FULL_SCALE) if p > 0.0 else _SILENT_DB

        # --- thresholds: absolute gate, raised by the user's own noise floor, lowered by the hint
        hint = u.hint_on and self._hint_active(u, bt)
        floor = u.floor
        # The hint relieves only the ABSOLUTE gate: a client that says "speaking" while the room
        # is at -50 dBFS must not make that room noise count as voice (measured: with the relief
        # applied after the floor, a -50 dBFS room held every segment open 260 ms past the speech).
        relief = self.hint_relief_db if hint else 0.0
        on, off = self.gate_on_db - relief, self.gate_off_db - relief
        if self.adaptive_floor and floor is not None:
            on = max(on, floor + self.floor_margin_on_db)
            off = max(off, floor + self.floor_margin_off_db)
        thr = off if u.active else on
        voiced = e >= thr
        blk = _Blk(bt, mono, e, voiced)

        if not u.active:
            # Noise floor: only blocks quieter than floor_cap_db are noise (anything louder is
            # speech or a knock and must not teach the gate that it is background: the first
            # frame of a DTX stream is speech, and a floor seeded from it would deafen the
            # gate to that user's first utterances). Falls fast, rises slowly, never learns
            # from an open segment.
            if e < self.floor_cap_db:
                if floor is None:
                    u.floor = e
                elif e < floor:
                    u.floor = floor + 0.2 * (e - floor)
                else:
                    u.floor = floor + 0.004 * (e - floor)
            u.ring.append(blk)
            if voiced:
                u.n_voiced += 1
                u.run += 1
                # A keyboard click or a mouse knock is one or two blocks (and typing puts a
                # release click 80 ms behind the press): only a RUN of voiced blocks is speech.
                # The caller's speaking hint says the client already judged this speech, so one
                # block is enough then.
                if u.run >= (1 if hint else self.onset_blocks):
                    self._open_locked(u)
            else:
                u.run = 0
            return

        u.blocks.append(blk)
        if voiced:
            u.n_voiced += 1
            u.voiced_n += 1
            u.lv = len(u.blocks) - 1
        elif bt - u.blocks[u.lv].t >= self.hangover_s - 1e-9:
            self._close_locked(u)    # this quiet block completes the hangover
            return
        if len(u.blocks) >= self.cap_blocks:
            self._cap_locked(u)

    def _open_locked(self, u: _User) -> None:
        ring = list(u.ring)
        fv_idx = len(ring) - u.run           # the run of voiced blocks that just reached the onset length
        begin = max(0, fv_idx - self.preroll_blocks)
        u.blocks = ring[begin:]
        u.fv = fv_idx - begin
        u.lv = len(u.blocks) - 1
        u.voiced_n = u.run
        u.active = True
        u.ring.clear()
        u.run = 0

    def _cap_locked(self, u: _User) -> None:
        """The segment reached the cap. If speech is still running, cut at the quietest
        point of the last `cut_search_s` and carry the rest into a new segment; if speech
        already stopped, just close it (the hangover was about to do it anyway)."""
        n = len(u.blocks)
        if (n - 1 - u.lv) * BLOCK_S >= 0.3:
            self._close_locked(u)
            return
        lo = max(u.fv + 10, n - self.cut_search_blocks)
        hi = n - 3
        if hi <= lo:
            self._close_locked(u)
            return
        best, best_e = hi, 1e9
        for i in range(lo, hi):
            e3 = (u.blocks[i - 1].e + u.blocks[i].e + u.blocks[i + 1].e) / 3.0
            if e3 < best_e:
                best, best_e = i, e3
        self._close_locked(u, cut_after=best)

    def _close_locked(self, u: _User, cut_after: Optional[int] = None) -> None:
        blocks = u.blocks
        clipped = cut_after is not None
        end_idx = cut_after if clipped else len(blocks) - 1
        carry = blocks[end_idx + 1:] if clipped else []
        seg_blocks = blocks[:end_idx + 1]
        lv = u.lv
        if clipped:
            lv = max((i for i in range(u.fv, end_idx + 1) if seg_blocks[i].v), default=u.fv)
        fv = u.fv

        if clipped:
            # the rest of the speech continues as the next segment
            u.blocks = carry
            nv = [i for i, b in enumerate(carry) if b.v]
            u.fv = nv[0] if nv else 0
            u.lv = nv[-1] if nv else 0
            u.voiced_n = len(nv)
            if not nv:
                u.active = False
                u.blocks = []
                u.fv = u.lv = -1
                u.ring.clear()
                u.run = 0
        else:
            u.active = False
            u.blocks = []
            u.fv = u.lv = -1
            u.voiced_n = 0
            u.ring.clear()
            u.run = 0

        start = seg_blocks[fv].t
        end = seg_blocks[lv].t + BLOCK_S
        voiced = [b for b in seg_blocks[fv:lv + 1] if b.v]
        if (end - start) < self.min_segment_s or not voiced:
            u.n_short += 1
            self._totals["short_dropped"] += 1
            return
        if (self.reject_tonal and self._tonal(voiced)) or (self.reject_steady and self._steady(voiced)):
            u.n_tonal += 1
            self._totals["tonal_dropped"] += 1
            return
        last_pcm = min(len(seg_blocks) - 1, lv + self.tail_blocks)
        pcm_blocks = seg_blocks[:last_pcm + 1]
        mono48 = np.concatenate([b.mono for b in pcm_blocks])
        pcm16 = resample_48k_to_16k(mono48)
        power = sum(10.0 ** (b.e / 10.0) for b in voiced) / len(voiced)
        level = 10.0 * math.log10(power) if power > 0 else _SILENT_DB
        overlapped = self._overlaps_locked(u.uid, start, end)
        seg = Segment(user_id=u.uid, start=start, end=end, pcm16k=pcm16, overlapped=overlapped,
                      clipped=clipped, pcm_start=pcm_blocks[0].t, pcm_end=pcm_blocks[-1].t + BLOCK_S,
                      voiced_s=len(voiced) * BLOCK_S, level_dbfs=level)
        self._recent.append((u.uid, start, end))
        u.n_segments += 1
        self._totals["segments"] += 1
        if clipped:
            u.n_clipped += 1
            self._totals["clipped"] += 1
        self._ready.append(seg)

    def _tonal(self, voiced: List[_Blk]) -> bool:
        """True if (nearly) every voiced block is one pure tone: a notification ping, a beep, a
        whistle, a hum. An energy gate cannot tell these from speech (a loud ping is louder than
        a quiet talker) and Whisper answers a beep with "Thank you." Per 20 ms block, the share
        of energy within +-100 Hz of the strongest spectral peak (above 150 Hz): a ping scores
        0.95+ in every block, while speech reaches it in only 13-38% of its voiced blocks
        (measured on 15 sentences in three voices), because vowels have several harmonics and
        consonants have none. Judged over the whole segment, so a single steady vowel is safe."""
        n = len(voiced)
        if n < 5:
            return False
        x = np.stack([b.mono for b in voiced]).astype(np.float64) * _HANN
        p = np.abs(np.fft.rfft(x, axis=1)) ** 2
        p[:, :3] = 0.0
        peak = p.argmax(axis=1)
        idx = np.clip(peak[:, None] + _PEAK_SPAN, 0, p.shape[1] - 1)
        conc = p[np.arange(n)[:, None], idx].sum(axis=1) / (p.sum(axis=1) + 1e-30)
        return float(np.mean(conc >= self.tonal_conc)) >= self.tonal_frac

    def _steady(self, voiced: List[_Blk]) -> bool:
        """True if the level barely moves for half a second or more: a fan, an air conditioner,
        a hiss that crept over the gate. Speech never holds one level (syllables rise and fall
        by 10-30 dB several times a second); stationary noise moves by a dB or two. Needs 0.5 s
        of voiced blocks to judge, so a one-word reply is never rejected by this."""
        if len(voiced) < 25:
            return False
        e = np.fromiter((b.e for b in voiced), dtype=np.float64, count=len(voiced))
        return float(np.std(e)) < self.steady_std_db

    def _overlaps_locked(self, uid: int, start: float, end: float) -> bool:
        m = self.overlap_min_s
        for (ouid, s, e) in self._recent:
            if ouid != uid and min(e, end) - max(s, start) >= m:
                return True
        for o in self._users.values():
            if o.uid != uid and o.active and o.fv >= 0 and o.lv >= o.fv:
                s, e = o.blocks[o.fv].t, o.blocks[o.lv].t + BLOCK_S
                if min(e, end) - max(s, start) >= m:
                    return True
        return False

    def _expire_locked(self, now: float) -> None:
        self._last_expire = now
        for u in list(self._users.values()):
            if u.active:
                if now - (u.blocks[u.lv].t + BLOCK_S) >= self.hangover_s and now - u.last_fed >= BLOCK_S:
                    self._close_locked(u)
            elif now - u.last_seen > self.user_ttl_s:
                del self._users[u.uid]
                self._totals["evicted"] += 1
        horizon = now - (self.cap_blocks * BLOCK_S + self.hangover_s + 30.0)
        while self._recent and self._recent[0][2] < horizon:
            self._recent.popleft()

    def _drain(self) -> None:
        """Deliver queued segments, one drainer at a time, never while holding the state lock."""
        while True:
            if not self._deliver_lock.acquire(blocking=False):
                return              # the thread that holds it re-checks the queue after releasing
            try:
                while True:
                    with self._lock:
                        if not self._ready:
                            break
                        seg = self._ready.popleft()
                    try:
                        self._on_segment(seg)
                    except Exception:
                        with self._lock:
                            self._totals["callback_errors"] += 1
                        _log.exception("on_segment callback failed (user %s)", seg.user_id)
            finally:
                self._deliver_lock.release()
            with self._lock:
                if not self._ready:
                    return
