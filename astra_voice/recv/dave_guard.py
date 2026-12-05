# -*- coding: utf-8 -*-
"""The hardened DAVE layer of the receive path (Stage 0).

Why this file exists (the incidents behind every rule below):

* Since 2026-03-01 Discord voice is end-to-end encrypted (DAVE).  Transport decryption
  (nacl) still succeeds, so nothing reports a failure, but the Opus payload inside is
  still MLS ciphertext and libopus either raises "corrupted stream" or "decodes" it into
  noise (voice-recv issues #43, #53, #60, #61).  The stock router thread dies on the first
  OpusError and the bot is silently deaf for the rest of the session (cursedshrine write-up
  of 2026-09-03; voice-recv issue #51).  We decrypt with discord.py 2.7.1's own DaveSession
  (`VoiceConnectionState.dave_session`) before the frame can reach the decoder.
* The upstream PRs that do this (#54, #56, #58, #62) all work, but each leaves a hole:
  none checks the RTP version or payload type (video / screen-share RTP reached the Opus
  decoder, PR #54 comment of 2026-03-11), none strips RTP padding, #58 decodes ciphertext
  when the SSRC is not mapped yet, #54 swallows every decrypt error, #62 drops frames
  without ever telling anybody.  This module does the checks once, in one place, with
  counters, so a live failure is visible instead of silent.

What a frame goes through (see DaveGuard.admit):

  1. RTP version 2 only and Opus payload type 120 only (anything else is video, RTX or junk).
  2. RTP padding is stripped (the P bit; RFC 3550 5.1: the last octet counts the padding).
  3. The 3-byte Opus silence frame F8 FF FE is SILENCE, not a failure: DAVE never encrypts
     it (davey: decryptor.rs "Skip decrypting for silence frames"), so decrypt() on it must
     not be counted and, for a user with no ratchet, would raise NoDecryptorForUser.
  3b. A repeated RTP sequence number is dropped before decrypt.  davey (like libdave) refuses a
     nonce it has already processed, so a duplicate would be counted as a decrypt failure and
     replaced by a silence frame of the SAME sequence number (an extra 20 ms of silence).
  4. The sender is the SSRC -> user id map from voice-ws op 5/12.  The DAVE ratchet is
     per sender, so a frame can only be decrypted for a MAPPED user.  A frame of an unmapped
     SSRC is held as CIPHERTEXT for at most `hold_seconds` (never decoded: ciphertext
     through libopus is the "corrupted stream" bug) and released when the mapping arrives.
  5. Frames without the DAVE trailer (FA FA) are plaintext Opus: cursedshrine saw 51..100
     of them in the first 50 ms of speech with davey's passthrough off, and both PR #54 and
     PR #58 decode them.  Policy `plaintext="accept"` (default) decodes them and counts
     them as `plain`; `"davey"` lets davey decide (it fails them unless passthrough is on).
  6. Everything else goes to session.decrypt(user_id, audio, payload).  A failure counts by
     reason and the frame is replaced by an Opus silence frame (flagged `substituted`) so
     the sequence timeline stays whole and the decoder never sees ciphertext.

Ordering: davey only accepts a nonce that is newer than the newest it has processed for that
sender or one it saw skipped (replay protection, window 1000).  So decrypting in the order the
frames are admitted matters: `_flow` serialises admit() (socket thread) and on_mapping() (event
loop thread) so the frames held for an SSRC are decrypted before any newer frame of it.  Known
limit of decrypting before the jitter buffer: a frame OLDER than the first frame davey ever saw
for that sender in the current epoch is refused (reordering at the very start of a stream).

Nothing in here may raise into the socket-reader or router thread: every public entry point
catches, counts `internal_errors` and returns "drop this frame".

Watchdog (`tick`, called about once a second by a thread or by the owner): flags
`needs_rejoin` (with a reason) on a decrypt-failure storm, a transport CryptoError storm
(voice-recv issue #59: a stale secret key gives a permanent storm), a receiver that died, a
speaking event that was never followed by audio, and a UDP path that stopped echoing its
keepalives.  The guard never reconnects by itself: a rejoin is the owner's call (and the
owner rate-limits it, see VOICE_PLAN section 3.5).

Every private API this file touches is listed in `for_voice_client` below and in NOTICE.
"""
from __future__ import annotations

import collections
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

try:  # davey is only needed for the MediaType constant; fakes work without it
    import davey as _davey

    MEDIA_AUDIO: Any = _davey.MediaType.audio
except Exception:  # pragma: no cover - the voice venv always has davey
    _davey = None
    MEDIA_AUDIO = 0

log = logging.getLogger(__name__)

__all__ = [
    "DaveGuard",
    "GuardConfig",
    "OPUS_SILENCE",
    "OPUS_PAYLOAD_TYPE",
    "DAVE_MARKER",
    "strip_rtp_padding",
    "classify_decrypt_error",
]

OPUS_SILENCE = b"\xf8\xff\xfe"
# Discord's READY payload and every packet capture in voice-recv issue #60 use PT 120 for
# Opus; video is H264/VP8 and retransmissions use other PTs.
OPUS_PAYLOAD_TYPE = 120
# libdave/davey: an encrypted frame ends with the two magic bytes 0xFA 0xFA.
DAVE_MARKER = b"\xfa\xfa"


def strip_rtp_padding(data: bytes) -> Optional[bytes]:
    """RFC 3550 5.1: with the P bit set the LAST octet is the padding count (itself included).

    Returns None for an impossible count (0 or longer than the payload).  Upstream
    discord-ext-voice-recv assumes padding never happens ("discord doesn't seem to use that
    bit"); discord.js found Discord's packets are not padding-stripped, so we do it.
    """
    if not data:
        return None
    n = data[-1]
    if n == 0 or n > len(data):
        return None
    return data[:-n]


def classify_decrypt_error(exc: BaseException) -> str:
    """davey raises plain ValueError("Failed to decrypt: <Rust error>"), so the reason is in the text."""
    text = str(exc)
    for needle, name in (
        ("NoDecryptorForUser", "no_decryptor"),
        ("UnencryptedWhenPassthroughDisabled", "unencrypted"),
        ("NoValidCryptorFound", "no_valid_cryptor"),
        ("NotReady", "not_ready"),
    ):
        if needle in text:
            return name
    return "other:" + type(exc).__name__


@dataclass
class GuardConfig:
    hold_seconds: float = 1.0  # plan: hold ciphertext for an unmapped SSRC for at most 1 s
    hold_max_frames: int = 80  # 1.6 s of 20 ms frames, under the decoder's 96-packet jitter buffer
    plaintext: str = "accept"  # "accept" | "davey" (see module doc, rule 5)
    # decrypt-failure storm: this share of the last storm_window_s seconds, with enough frames
    storm_window_s: float = 5.0
    storm_min_attempts: int = 40
    storm_ratio: float = 0.5
    user_storm_min_attempts: int = 30
    # the plan's done test: "no 10 s window above 20% failures after warm-up"
    window_s: float = 10.0
    window_min_attempts: int = 25
    window_bad_ratio: float = 0.20
    warmup_s: float = 2.0
    # transport-layer CryptoError storm
    transport_storm_min: int = 40
    transport_storm_window_s: float = 10.0
    # a voice-ws "speaking" op with no audio frame for this long means the UDP path is dead
    silent_stop_s: float = 3.0
    # one speaking op that never gets audio can be a muted push-to-talk; the same thing twice within
    # this many seconds is a dead receive path (voice-recv issue #51: it stops silently)
    silent_stop_count: int = 2
    silent_stop_window_s: float = 60.0
    # Speech frames keep arriving from users we want, yet none is ever handed to the decoder: a DAVE session
    # that never becomes ready (MLS handshake stuck, welcome/commit rejected), an SSRC that is never mapped, a
    # payload filtered as non_audio / bad_padding.  None of those is a decrypt FAILURE, so the storm rules
    # above (which count decrypt attempts) cannot see them, and the silent-stop rule needs frames to be ABSENT.
    # Review of 2026-10-05 (real davey group-of-one session that never became ready, 60 s of frames, 3000
    # dropped as not_ready): needs_rejoin stayed False and the Stage 1 bot would have sat in the call deaf.
    no_delivery_window_s: float = 8.0
    no_delivery_min_frames: int = 150  # 3 s of speech: a short push-to-talk burst is not a dead path
    # keepalive echoes: only enforced after the first echo has been seen at all
    udp_silent_s: float = 20.0
    # a gap of this length between two voiced frames of one SSRC starts a new utterance
    burst_gap_s: float = 1.0
    event_log_max: int = 60


class _User:
    """Per-user counters.  ok/silence/fail/unmapped are the four the plan asks for."""

    __slots__ = (
        "ok", "silence", "fail", "unmapped", "plain", "not_ready", "substituted", "ignored",
        "decode_ok", "decode_fail", "plc", "first_ok_t", "last_ok_t", "fail_reasons", "plain_sizes",
    )

    def __init__(self) -> None:
        self.ok = 0  # decrypted by davey
        self.silence = 0  # F8 FF FE
        self.fail = 0  # davey refused (reason in fail_reasons), frame replaced by silence
        self.unmapped = 0  # frames that waited for the SSRC mapping and were released
        self.plain = 0  # no DAVE trailer, accepted as plaintext Opus
        self.not_ready = 0  # DAVE session not ready: dropped, never decoded
        self.substituted = 0
        self.ignored = 0  # allow_user said no (bot, not allowed)
        self.decode_ok = 0
        self.decode_fail = 0
        self.plc = 0
        self.first_ok_t: Optional[float] = None
        self.last_ok_t: Optional[float] = None
        self.fail_reasons: Dict[str, int] = {}
        # What ARE the frames without a DAVE trailer?  cursedshrine saw 51..100 of them in the first
        # 50 ms of speech; their sizes and first bytes tell the next iteration (live data only).
        self.plain_sizes: Dict[str, int] = {}

    def as_dict(self, t0: float) -> Dict[str, Any]:
        return {
            "ok": self.ok, "silence": self.silence, "fail": self.fail, "unmapped": self.unmapped,
            "plain": self.plain, "not_ready": self.not_ready, "substituted": self.substituted,
            "ignored": self.ignored, "decode_ok": self.decode_ok, "decode_fail": self.decode_fail,
            "plc": self.plc,
            "first_ok_s": None if self.first_ok_t is None else round(self.first_ok_t - t0, 3),
            "fail_reasons": dict(self.fail_reasons),
            "plain_sizes": dict(sorted(self.plain_sizes.items(), key=lambda kv: -kv[1])[:10]),
        }


class _Burst:
    """One utterance of one SSRC, to measure speech-onset loss (done test: at most 0.5 s)."""

    __slots__ = ("start", "last", "first_ok")

    def __init__(self, t: float) -> None:
        self.start = t
        self.last = t
        self.first_ok: Optional[float] = None


class DaveGuard:
    """See the module doc.  Duck-typed on the packet: ssrc, sequence, version, payload, padding,
    decrypted_data (bytes after the transport layer) and a writable `substituted`.

    state_provider() -> (dave_session or None, dave_protocol_version int)
        read FRESH for every frame: discord.py replaces/reinitialises the session at every
        MLS epoch change (PR #62 comment), so a cached reference goes stale.
    id_for_ssrc(ssrc) -> user id or None
    own_user_id: int or a callable returning one (her own frames are never decoded as a person)
    allow_user(user_id) -> bool, consulted BEFORE any decrypt (bots, later the consent gate)
    deliver(packet): used only when a held frame is released from another thread (on_mapping)
    liveness() -> None when the receiver is healthy, else a short reason string
    """

    def __init__(
        self,
        *,
        state_provider: Callable[[], Tuple[Any, int]],
        id_for_ssrc: Callable[[int], Optional[int]],
        own_user_id: Any = None,
        allow_user: Optional[Callable[[int], bool]] = None,
        deliver: Optional[Callable[[Any], None]] = None,
        liveness: Optional[Callable[[], Optional[str]]] = None,
        config: Optional[GuardConfig] = None,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
    ) -> None:
        self.cfg = config or GuardConfig()
        if self.cfg.plaintext not in ("accept", "davey"):
            raise ValueError("plaintext must be 'accept' or 'davey'")
        self._state = state_provider
        self._id_for_ssrc = id_for_ssrc
        self._own = own_user_id
        self._allow = allow_user
        self._deliver = deliver
        self._liveness = liveness
        self._clock = clock
        self._wall = wall

        self._lock = threading.RLock()  # counters and queues, held briefly
        self._flow = threading.RLock()  # decrypt ordering: admit() and on_mapping() never interleave
        self._seen: Dict[int, Tuple[Deque[int], set]] = {}  # ssrc -> recent RTP sequence numbers
        self._users: Dict[int, _User] = {}
        self._held: Dict[int, Deque[Tuple[float, Any, bytes]]] = {}
        self._expired: Dict[int, int] = collections.defaultdict(int)  # ssrc -> frames dropped unmapped
        self._t0 = clock()
        self._wall0 = wall()
        self._first_frame_t: Optional[float] = None
        self._first_ok_t: Optional[float] = None
        self._last_frame_t: Optional[float] = None
        self._last_frame_by_ssrc: Dict[int, float] = {}
        self._speak_pending: Dict[int, Tuple[float, int]] = {}  # user -> (t, ssrc)
        self._silent_stops: Deque[float] = collections.deque(maxlen=16)
        self._bursts: Dict[int, _Burst] = {}
        self._onsets: Deque[Dict[str, Any]] = collections.deque(maxlen=200)

        # sliding windows for the watchdog: (t, user, is_fail)
        self._attempts: Deque[Tuple[float, int, bool]] = collections.deque(maxlen=50000)
        self._transport: Deque[Tuple[float, bool]] = collections.deque(maxlen=50000)
        # speech frames (not silence) of users we want, mapped or still waiting for their mapping, and the
        # ones that really reached the decoder: the no_delivery rule compares the two
        self._speech_in: Deque[float] = collections.deque(maxlen=20000)
        self._speech_out: Deque[float] = collections.deque(maxlen=20000)

        self.totals: Dict[str, int] = collections.defaultdict(int)
        self.transport: Dict[str, int] = collections.defaultdict(int)
        self.post_warmup = {"ok": 0, "fail": 0, "plain": 0, "not_ready": 0, "decode_fail": 0}
        self.window = {"evaluated": 0, "over": 0, "max_ratio": 0.0}
        self.keepalive = {"sent": 0, "echo": 0, "last_echo": None, "last_sent": None}

        self.expect_audio = True  # the owner clears it while deafened: no audio is then expected
        self.needs_rejoin = False
        self.rejoin_reason: Optional[str] = None
        self.rejoin_at_s: Optional[float] = None
        self._events: Deque[Dict[str, Any]] = collections.deque(maxlen=self.cfg.event_log_max)
        self._last_log: Dict[str, float] = {}
        self._last_flag: Dict[str, float] = {}
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    # ------------------------------------------------------------------ construction

    @classmethod
    def for_voice_client(cls, vc: Any, **kw: Any) -> "DaveGuard":
        """Bind to a live discord.py 2.7.1 VoiceRecvClient.

        PRIVATE discord.py APIs used here (each can break on a discord.py update; the spike
        reports their presence with `check_private_apis`):
          vc._connection                      VoiceConnectionState
          vc._connection.dave_session         davey.DaveSession or None, replaced on reinit
          vc._connection.dave_protocol_version  0 = no E2EE on this call
          vc._get_id_from_ssrc(ssrc)          our own VoiceRecvClient method (voice_client.py)
          vc.user.id                          public
        """

        def state() -> Tuple[Any, int]:
            conn = vc._connection
            return getattr(conn, "dave_session", None), int(getattr(conn, "dave_protocol_version", 0) or 0)

        return cls(
            state_provider=state,
            id_for_ssrc=vc._get_id_from_ssrc,
            own_user_id=lambda: vc.user.id,
            **kw,
        )

    def bind(self, *, deliver: Optional[Callable[[Any], None]] = None,
             liveness: Optional[Callable[[], Optional[str]]] = None) -> None:
        if deliver is not None:
            self._deliver = deliver
        if liveness is not None:
            self._liveness = liveness

    # ------------------------------------------------------------------ small helpers

    def _user(self, uid: int) -> _User:
        u = self._users.get(uid)
        if u is None:
            u = self._users[uid] = _User()
        return u

    def _own_id(self) -> Optional[int]:
        own = self._own
        try:
            return int(own() if callable(own) else own) if own is not None else None
        except Exception:
            return None

    def _rate_log(self, key: str, level: int, msg: str, *args: Any, every: float = 5.0) -> None:
        now = self._clock()
        if now - self._last_log.get(key, -1e9) >= every:
            self._last_log[key] = now
            log.log(level, msg, *args)

    def _event(self, what: str, **kw: Any) -> Dict[str, Any]:
        ev = {"t_s": round(self._clock() - self._t0, 3), "what": what}
        ev.update(kw)
        self._events.append(ev)
        return ev

    def note_internal_error(self, where: str, exc: BaseException) -> None:
        """For callers (the reader callback) that caught something they must not re-raise."""
        self._internal_error(where, exc)

    def _internal_error(self, where: str, exc: BaseException) -> None:
        self.totals["internal_errors"] += 1
        self._rate_log("internal:" + where, logging.ERROR, "dave_guard internal error in %s: %r", where, exc, every=10.0)

    # ------------------------------------------------------------------ the frame path

    def admit(self, packet: Any) -> List[Any]:
        """One transport-decrypted RTP packet in; the packets (0..n) that may go on to the decoder out.

        Never raises.  May return older held frames first (released because the mapping
        has arrived since).  `packet.decrypted_data` of every returned packet is Opus.
        """
        try:
            with self._flow:
                return self._admit(packet)
        except Exception as e:  # never raise into the socket-reader thread
            self._internal_error("admit", e)
            return []

    def _admit(self, p: Any) -> List[Any]:
        now = self._clock()
        out: List[Any] = []
        release: List[Tuple[float, Any, bytes]] = []
        with self._lock:
            if self._first_frame_t is None:
                self._first_frame_t = now
            self._last_frame_t = now
            self.totals["rtp"] += 1
            if getattr(p, "version", 2) != 2:
                self.totals["bad_version"] += 1
                return out
            if getattr(p, "payload", OPUS_PAYLOAD_TYPE) != OPUS_PAYLOAD_TYPE:
                self.totals["non_audio"] += 1  # video, screen share, RTX
                return out
            data = getattr(p, "decrypted_data", None)
            if not isinstance(data, (bytes, bytearray, memoryview)):
                self.totals["no_payload"] += 1  # bytes(<int>) would silently build that many zero bytes
                return out
            data = bytes(data)
            if getattr(p, "padding", False):
                stripped = strip_rtp_padding(data)
                if stripped is None:
                    self.totals["bad_padding"] += 1
                    return out
                data = stripped
                self.totals["padding_stripped"] += 1
            if not data:
                self.totals["empty"] += 1
                return out
            ssrc = p.ssrc
            if self._is_duplicate(ssrc, getattr(p, "sequence", None)):
                self.totals["duplicates"] += 1
                return out
            self._last_frame_by_ssrc[ssrc] = now
            uid = self._id_for_ssrc(ssrc)
            if uid is None:
                self._hold(ssrc, p, data, now)
                self._sweep(now)
                return out
            release = self._take_held(ssrc, now)
        # davey is called outside the guard lock: it can take a moment and the lock is shared
        # with the event-loop thread (on_mapping) and the router thread (note_decode).
        for _t, hp, hdata in release:
            r = self._one(hp, hdata, uid, now, from_hold=True)
            if r is not None:
                out.append(r)
        r = self._one(p, data, uid, now)
        if r is not None:
            out.append(r)
        with self._lock:
            self._sweep(now)
        return out

    def _is_duplicate(self, ssrc: int, seq: Optional[int]) -> bool:
        """True when this RTP sequence number was one of the last 128 seen on `ssrc` (lock held)."""
        if seq is None:
            return False
        entry = self._seen.get(ssrc)
        if entry is None:
            entry = self._seen[ssrc] = (collections.deque(maxlen=128), set())
        order, seen = entry
        if seq in seen:
            return True
        if len(order) == order.maxlen:
            seen.discard(order[0])
        order.append(seq)
        seen.add(seq)
        return False

    def _hold(self, ssrc: int, p: Any, data: bytes, now: float) -> None:
        if data == OPUS_SILENCE:
            # a silence frame of an unknown SSRC carries no speech and nothing to wait for
            self.totals["silence_unmapped"] += 1
            return
        dq = self._held.get(ssrc)
        if dq is None:
            dq = self._held[ssrc] = collections.deque()
        dq.append((now, p, data))
        self._speech_in.append(now)  # counted once, here: the release later goes through _one(from_hold=True)
        self.totals["held"] += 1
        self._burst_touch(ssrc, now)
        while len(dq) > self.cfg.hold_max_frames:
            dq.popleft()
            self._expired[ssrc] += 1
            self.totals["held_expired"] += 1

    def _take_held(self, ssrc: int, now: float) -> List[Tuple[float, Any, bytes]]:
        dq = self._held.pop(ssrc, None)
        if not dq:
            return []
        keep: List[Tuple[float, Any, bytes]] = []
        for item in dq:
            if now - item[0] > self.cfg.hold_seconds:
                self._expired[ssrc] += 1
                self.totals["held_expired"] += 1
            else:
                keep.append(item)
        return keep

    def _sweep(self, now: float) -> None:
        """Drop held ciphertext older than hold_seconds (called with the lock held)."""
        for ssrc in list(self._held):
            dq = self._held[ssrc]
            while dq and now - dq[0][0] > self.cfg.hold_seconds:
                dq.popleft()
                self._expired[ssrc] += 1
                self.totals["held_expired"] += 1
            if not dq:
                del self._held[ssrc]

    def on_mapping(self, ssrc: int, user_id: int) -> None:
        """voice-ws op 5/12 told us who `ssrc` is.  Called from the event-loop thread.

        Releases what was held for this SSRC straight away instead of waiting for the next
        frame (the speaker may pause); released frames go through `deliver`.
        """
        try:
            outs: List[Any] = []
            with self._flow:  # decrypt the held (older) frames before any newer frame of this SSRC
                now = self._clock()
                with self._lock:
                    release = self._take_held(ssrc, now)
                for _t, hp, hdata in release:
                    r = self._one(hp, hdata, user_id, now, from_hold=True)
                    if r is not None:
                        outs.append(r)
            if outs and self._deliver is not None:  # outside _flow: the router has its own lock
                for r in outs:
                    self._deliver(r)
        except Exception as e:
            self._internal_error("on_mapping", e)

    def _one(self, p: Any, data: bytes, uid: int, now: float, from_hold: bool = False) -> Optional[Any]:
        """Decide one frame of one MAPPED user.  Returns the packet to decode or None to drop."""
        own = self._own_id()
        if own is not None and uid == own:
            with self._lock:
                self.totals["self_frames"] += 1  # the SFU must not echo us; if it does, never transcribe it
            return None
        try:
            allowed = True if self._allow is None else bool(self._allow(uid))
        except Exception as e:
            self._internal_error("allow_user", e)
            allowed = False
        if not allowed:
            with self._lock:
                self._user(uid).ignored += 1
            return None

        with self._lock:
            u = self._user(uid)
            if from_hold:
                u.unmapped += 1
            if data == OPUS_SILENCE:
                u.silence += 1
                p.decrypted_data = OPUS_SILENCE
                return p
            self._burst_touch(p.ssrc, now)
            if not from_hold:  # a held frame was counted when it was held
                self._speech_in.append(now)

        session, version = self._state_safe()

        if version == 0:
            # E2EE is not in use on this call (a stage channel, or a downgrade): frames are plain
            return self._plain(p, data, uid, now)
        if not data.endswith(DAVE_MARKER) and self.cfg.plaintext == "accept":
            # a plaintext frame needs no session at all: before the upgrade transition of a call
            # executes (a second person joins) the other side still sends plaintext
            return self._plain(p, data, uid, now)
        if session is None:
            self._count(uid, "not_ready")
            return None
        try:
            ready = bool(getattr(session, "ready", True))
        except Exception:
            ready = False
        if not ready:
            self._count(uid, "not_ready")
            return None
        try:
            plain = session.decrypt(int(uid), MEDIA_AUDIO, data)
            if not plain:
                raise ValueError("empty plaintext")
        except Exception as e:
            return self._failed(p, uid, now, classify_decrypt_error(e))
        with self._lock:
            u = self._user(uid)
            u.ok += 1
            u.last_ok_t = now
            if u.first_ok_t is None:
                u.first_ok_t = now
            if self._first_ok_t is None:
                self._first_ok_t = now
            self._attempts.append((now, uid, False))
            if self._past_warmup(now):
                self.post_warmup["ok"] += 1
            self._burst_delivered(p.ssrc, now)
            self._speech_out.append(now)
        p.decrypted_data = bytes(plain)
        return p

    def _state_safe(self) -> Tuple[Any, int]:
        try:
            return self._state()
        except Exception as e:
            self._internal_error("state_provider", e)
            return None, 1  # unknown: do not decode, count as not ready

    def _plain(self, p: Any, data: bytes, uid: int, now: float) -> Any:
        with self._lock:
            u = self._user(uid)
            u.plain += 1
            key = "%d:%02x" % (len(data), data[0])  # size : first byte (the Opus TOC byte)
            if key in u.plain_sizes or len(u.plain_sizes) < 32:
                u.plain_sizes[key] = u.plain_sizes.get(key, 0) + 1
            if self._past_warmup(now):
                self.post_warmup["plain"] += 1
            self._burst_delivered(p.ssrc, now)
            self._speech_out.append(now)
        p.decrypted_data = data
        return p

    def _count(self, uid: int, field_name: str) -> None:
        with self._lock:
            u = self._user(uid)
            setattr(u, field_name, getattr(u, field_name) + 1)
            if field_name == "not_ready":
                now = self._clock()
                if self._past_warmup(now):
                    self.post_warmup["not_ready"] += 1

    def _failed(self, p: Any, uid: int, now: float, reason: str) -> Any:
        with self._lock:
            u = self._user(uid)
            u.fail += 1
            u.substituted += 1
            u.fail_reasons[reason] = u.fail_reasons.get(reason, 0) + 1
            self._attempts.append((now, uid, True))
            if self._past_warmup(now):
                self.post_warmup["fail"] += 1
        self._rate_log("fail:%s:%s" % (uid, reason), logging.INFO,
                       "DAVE decrypt failed for user %s (%s); frame replaced by silence", uid, reason, every=5.0)
        p.decrypted_data = OPUS_SILENCE
        p.substituted = True
        return p

    def _past_warmup(self, now: float) -> bool:
        # "after the first 2 s of a run" (plan, Stage 0 done test): counted from the moment the
        # guard was built, i.e. from listen(), so a call that fails from frame one still shows
        # in the post-warm-up figures instead of leaving them empty.
        return now - self._t0 >= self.cfg.warmup_s

    # ---------------------------------------------------------- utterance onsets

    def _burst_touch(self, ssrc: int, now: float) -> None:
        b = self._bursts.get(ssrc)
        if b is not None and now - b.last > self.cfg.burst_gap_s:
            self._close_burst(ssrc, b)
            b = None
        if b is None:
            self._bursts[ssrc] = _Burst(now)
        else:
            b.last = now

    def _burst_delivered(self, ssrc: int, now: float) -> None:
        b = self._bursts.get(ssrc)
        if b is not None and b.first_ok is None:
            b.first_ok = now

    def _close_burst(self, ssrc: int, b: _Burst) -> None:
        lost_whole = b.first_ok is None
        loss = (b.last if lost_whole else b.first_ok) - b.start
        try:
            uid = self._id_for_ssrc(ssrc)
        except Exception:
            uid = None
        self._onsets.append({
            "user": uid, "ssrc": ssrc, "t_s": round(b.start - self._t0, 3),
            "loss_s": round(loss, 3), "lost_whole": lost_whole,
        })
        self._bursts.pop(ssrc, None)

    # ------------------------------------------------------- events from the rest of the stack

    def note_decode(self, user_id: Optional[int], ok: bool, plc: bool = False) -> None:
        """PacketDecoder reports every Opus decode (router thread).  Never raises."""
        try:
            with self._lock:
                if user_id is None:
                    self.totals["decode_ok" if ok else "decode_fail_unknown_user"] += 1
                    return
                u = self._user(user_id)
                if plc:
                    u.plc += 1
                elif ok:
                    u.decode_ok += 1
                else:
                    u.decode_fail += 1
                    if self._past_warmup(self._clock()):
                        self.post_warmup["decode_fail"] += 1
        except Exception as e:
            self._internal_error("note_decode", e)

    def note_router_error(self, exc: BaseException) -> None:
        """The router thread caught an exception and carried on (instead of dying: issue #51)."""
        with self._lock:
            self.totals["router_errors"] += 1
        self._rate_log("router", logging.WARNING, "receive router error (continuing): %r", exc, every=5.0)

    def note_transport(self, ok: bool, kind: str = "crypto") -> None:
        """Transport-layer result of one datagram: ok, or a failure of `kind` (crypto/malformed)."""
        try:
            now = self._clock()
            with self._lock:
                if ok:
                    self.transport["ok"] += 1
                    self._transport.append((now, False))
                else:
                    self.transport[kind] += 1
                    if kind == "crypto":
                        self._transport.append((now, True))
            if not ok and kind == "crypto":
                self._rate_log("crypto", logging.WARNING, "transport CryptoError on a voice datagram", every=10.0)
        except Exception as e:
            self._internal_error("note_transport", e)

    def note_speaking(self, user_id: int, ssrc: int, flags: int) -> None:
        """voice-ws op 5: a user starts/stops speaking (flags 0 = stopped).  Event-loop thread."""
        try:
            if user_id == self._own_id():
                # The SFU never sends her audio back, so an echoed op 5 for her own SSRC would look like a
                # 'speaking op with no audio' and two of her utterances inside 60 s would flag silent_stop.
                return
            now = self._clock()
            with self._lock:
                self.totals["speaking_ops"] += 1
                if flags:
                    self._speak_pending[user_id] = (now, ssrc)
                else:
                    self._speak_pending.pop(user_id, None)
        except Exception as e:
            self._internal_error("note_speaking", e)

    def note_keepalive(self, sent: bool = False, echo: bool = False) -> None:
        with self._lock:
            now = self._clock()
            if sent:
                self.keepalive["sent"] += 1
                self.keepalive["last_sent"] = now
            if echo:
                self.keepalive["echo"] += 1
                self.keepalive["last_echo"] = now

    # ------------------------------------------------------------------------ the watchdog

    def tick(self, now: Optional[float] = None) -> List[str]:
        """Evaluate the watchdog once.  Returns the new event names.  Never raises."""
        try:
            return self._tick(self._clock() if now is None else now)
        except Exception as e:
            self._internal_error("tick", e)
            return []

    def _flag(self, reason: str, now: float, events: List[str]) -> None:
        events.append(reason)
        key = reason.split(":")[0]
        if now - self._last_flag.get(key, -1e18) >= 10.0:  # one log row per kind per 10 s, not one per tick
            self._last_flag[key] = now
            self._event("watchdog", reason=reason)
        if not self.needs_rejoin:
            self.needs_rejoin = True
            self.rejoin_reason = reason
            self.rejoin_at_s = round(now - self._t0, 3)
            log.warning("receive watchdog: needs_rejoin (%s)", reason)

    def _tick(self, now: float) -> List[str]:
        cfg = self.cfg
        events: List[str] = []
        with self._lock:
            horizon = now - max(cfg.window_s, cfg.storm_window_s) - 1.0
            while self._attempts and self._attempts[0][0] < horizon:
                self._attempts.popleft()
            while self._transport and self._transport[0][0] < now - cfg.transport_storm_window_s - 1.0:
                self._transport.popleft()
            self._sweep(now)
            keep_from = now - cfg.no_delivery_window_s - 1.0
            while self._speech_in and self._speech_in[0] < keep_from:
                self._speech_in.popleft()
            while self._speech_out and self._speech_out[0] < keep_from:
                self._speech_out.popleft()

            # the plan's 10 s window figure (evaluated once per tick after the warm-up)
            if self._past_warmup(now):
                ok10 = fail10 = 0
                for t, _u, is_fail in self._attempts:
                    if t >= now - cfg.window_s:
                        fail10 += 1 if is_fail else 0
                        ok10 += 0 if is_fail else 1
                n = ok10 + fail10
                if n >= cfg.window_min_attempts:
                    ratio = fail10 / n
                    self.window["evaluated"] += 1
                    self.window["max_ratio"] = max(self.window["max_ratio"], round(ratio, 4))
                    if ratio > cfg.window_bad_ratio:
                        self.window["over"] += 1

            # decrypt-failure storm, everyone together and one user at a time
            ok5 = fail5 = 0
            per_user: Dict[int, List[int]] = {}
            for t, uid, is_fail in self._attempts:
                if t >= now - cfg.storm_window_s:
                    row = per_user.setdefault(uid, [0, 0])
                    row[1 if is_fail else 0] += 1
                    fail5 += 1 if is_fail else 0
                    ok5 += 0 if is_fail else 1
            n5 = ok5 + fail5
            if n5 >= cfg.storm_min_attempts and fail5 / n5 >= cfg.storm_ratio:
                self._flag("decrypt_storm: %d of %d frames failed in %.0f s" % (fail5, n5, cfg.storm_window_s), now, events)
            for uid, (okc, failc) in per_user.items():
                nu = okc + failc
                if nu >= cfg.user_storm_min_attempts and failc / nu >= cfg.storm_ratio:
                    self._flag("decrypt_storm_user %s: %d of %d" % (uid, failc, nu), now, events)

            # transport CryptoError storm: only if (almost) nothing decrypts at the transport layer
            tfail = sum(1 for t, bad in self._transport if bad and t >= now - cfg.transport_storm_window_s)
            tok = sum(1 for t, bad in self._transport if not bad and t >= now - cfg.transport_storm_window_s)
            if tfail >= cfg.transport_storm_min and tfail > 4 * max(tok, 1):
                self._flag("transport_crypto_storm: %d CryptoErrors, %d good datagrams" % (tfail, tok), now, events)

            # a speaking op that was never followed by any audio frame of that SSRC
            if self.expect_audio:
                for uid, (t_s, ssrc) in list(self._speak_pending.items()):
                    if self._last_frame_by_ssrc.get(ssrc, -1e18) >= t_s:
                        del self._speak_pending[uid]
                    elif now - t_s >= cfg.silent_stop_s:
                        del self._speak_pending[uid]
                        self.totals["silent_speaking_ops"] += 1
                        self._silent_stops.append(now)
                        recent = sum(1 for t in self._silent_stops if now - t <= cfg.silent_stop_window_s)
                        self._event("silent_speaking_op", user=uid, recent=recent)
                        if recent >= cfg.silent_stop_count:
                            self._flag("silent_stop: %d speaking ops without audio in %.0f s (last: user %s)"
                                       % (recent, cfg.silent_stop_window_s, uid), now, events)

            # speech arrives but nothing reaches the decoder (not_ready / unmapped / filtered): not a decrypt
            # failure, so only this rule sees it.  A handshake that finishes inside the window does not flag.
            if self.expect_audio:
                lo = now - cfg.no_delivery_window_s
                n_in = sum(1 for t in self._speech_in if t >= lo)
                n_out = sum(1 for t in self._speech_out if t >= lo)
                if n_in >= cfg.no_delivery_min_frames and n_out == 0 and now - self._t0 >= cfg.no_delivery_window_s:
                    nr = sum(u.not_ready for u in self._users.values())
                    self._flag("no_delivery: %d speech frames in %.0f s, none reached the decoder "
                               "(not_ready %d, held %d, expired %d, non_audio %d)"
                               % (n_in, cfg.no_delivery_window_s, nr, self.totals["held"],
                                  self.totals["held_expired"], self.totals["non_audio"]), now, events)

            # the UDP path itself: keepalive echoes, enforced only once one echo has been seen
            ka = self.keepalive
            if ka["last_echo"] is not None and ka["last_sent"] is not None:
                if now - ka["last_echo"] > cfg.udp_silent_s and now - ka["last_sent"] < cfg.udp_silent_s:
                    self._flag("udp_silent: no keepalive echo for %.0f s" % (now - ka["last_echo"]), now, events)

            for ssrc, b in list(self._bursts.items()):
                if now - b.last > cfg.burst_gap_s:
                    self._close_burst(ssrc, b)

        if self._liveness is not None:
            try:
                dead = self._liveness()
            except Exception as e:
                dead = "liveness probe raised %r" % (e,)
            if dead:
                with self._lock:
                    self._flag("receiver_dead: %s" % dead, now, events)
        return events

    def reset_rejoin(self) -> None:
        """The owner has rejoined; clear the flag (a fresh guard per listen() makes this rare)."""
        with self._lock:
            self.needs_rejoin = False
            self.rejoin_reason = None
            self.rejoin_at_s = None
            self._attempts.clear()
            self._transport.clear()

    # a thread so the owner does not have to remember to call tick()
    def start(self, interval: float = 1.0) -> None:
        if self._thread is not None:
            return
        self._stop.clear()

        def run() -> None:
            while not self._stop.wait(interval):
                self.tick()

        self._thread = threading.Thread(target=run, name="dave-guard-watchdog", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        t, self._thread = self._thread, None
        if t is not None and t is not threading.current_thread():
            t.join(2.0)

    # ------------------------------------------------------------------------- reporting

    def snapshot(self) -> Dict[str, Any]:
        """JSON-friendly counters and the plan's done-test figures.  Never raises."""
        try:
            with self._lock:
                t0 = self._t0
                now = self._clock()
                for ssrc, b in list(self._bursts.items()):
                    if now - b.last > self.cfg.burst_gap_s:
                        self._close_burst(ssrc, b)
                onsets = list(self._onsets)
                late = [o["loss_s"] for o in onsets if o["t_s"] >= self.cfg.warmup_s]
                pw = dict(self.post_warmup)
                denom = pw["ok"] + pw["plain"] + pw["fail"] + pw["not_ready"]
                good = pw["ok"] + pw["plain"] - pw["decode_fail"]
                users = {str(uid): u.as_dict(t0) for uid, u in self._users.items()}
                return {
                    "elapsed_s": round(now - t0, 3),
                    "started_wall": round(self._wall0, 3),
                    "time_to_first_frame_s": None if self._first_frame_t is None else round(self._first_frame_t - t0, 3),
                    "time_to_first_ok_s": None if self._first_ok_t is None else round(self._first_ok_t - t0, 3),
                    "users": users,
                    "unmapped_expired_by_ssrc": {str(k): v for k, v in self._expired.items()},
                    "held_now": sum(len(d) for d in self._held.values()),
                    "totals": dict(self.totals),
                    "transport": dict(self.transport),
                    "keepalive": {k: (round(v - t0, 3) if k.startswith("last") and v is not None else v)
                                  for k, v in self.keepalive.items()},
                    "post_warmup": pw,
                    "voiced_success_rate": None if denom == 0 else round(good / denom, 4),
                    "window10": dict(self.window),
                    "onsets": onsets[-30:],
                    "max_onset_loss_s": max((o["loss_s"] for o in onsets), default=None),
                    "max_onset_loss_after_warmup_s": max(late, default=None),
                    "plaintext_policy": self.cfg.plaintext,
                    "needs_rejoin": self.needs_rejoin,
                    "rejoin_reason": self.rejoin_reason,
                    "rejoin_at_s": self.rejoin_at_s,
                    "events": list(self._events),
                }
        except Exception as e:  # pragma: no cover - reporting must not kill the owner
            self._internal_error("snapshot", e)
            return {"error": repr(e)}
