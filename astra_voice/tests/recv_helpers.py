# -*- coding: utf-8 -*-
"""Shared test support for the receive stack: fake clock, fake DAVE session, fake RTP packets,
a transport-layer datagram builder (real nacl AEAD, the layout Discord uses), real Opus frames
and a fake VoiceRecvClient.  No network, no Discord, no sleeping on real time."""
from __future__ import annotations

import math
import struct
import threading
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from astra_voice.recv.dave_guard import DAVE_MARKER, OPUS_SILENCE


class Clock:
    """Injected clock: the guard and the tests advance it by hand."""

    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> float:
        self.t += dt
        return self.t


class FakeRTP:
    """What the guard reads off a packet; `substituted` and `decrypted_data` are written back."""

    def __init__(self, ssrc: int, seq: int, payload: bytes, *, pt: int = 120, version: int = 2,
                 padding: bool = False, ts: Optional[int] = None) -> None:
        self.ssrc, self.sequence, self.payload, self.version, self.padding = ssrc, seq, pt, version, padding
        self.timestamp = ts if ts is not None else seq * 960
        self.decrypted_data: Optional[bytes] = payload
        self.substituted = False
        self.nonce = b""

    def is_silence(self) -> bool:
        return self.decrypted_data == OPUS_SILENCE


def fake_encrypt(uid: int, plain: bytes) -> bytes:
    """The fake cipher: 'E' + sender id + plaintext + the DAVE trailer.  Only the right user decrypts."""
    return b"E" + uid.to_bytes(8, "big") + plain + DAVE_MARKER


class FakeSession:
    """Stands in for davey.DaveSession in guard tests (decrypt/ready are all the guard touches)."""

    def __init__(self, ready: bool = True, members: Optional[set] = None) -> None:
        self.ready = ready
        self.members = members  # None = every user is a member
        self.calls: List[Tuple[int, Any, bytes]] = []
        self.script: Optional[Any] = None  # callable(user_id, packet) -> bytes, may raise

    def decrypt(self, user_id: int, media_type: Any, packet: bytes) -> bytes:
        self.calls.append((user_id, media_type, bytes(packet)))
        if self.script is not None:
            return self.script(user_id, packet)
        if self.members is not None and user_id not in self.members:
            raise ValueError("Failed to decrypt: NoDecryptorForUser")
        if not packet.endswith(DAVE_MARKER):
            raise ValueError("Failed to decrypt: DecryptionFailed(UnencryptedWhenPassthroughDisabled)")
        if not packet.startswith(b"E" + user_id.to_bytes(8, "big")):
            raise ValueError("Failed to decrypt: DecryptionFailed(NoValidCryptorFound { media_type: AUDIO })")
        return packet[9:-2]


def real_opus_frames(n: int, freq: float = 440.0, amp: int = 9000, start: int = 0) -> List[bytes]:
    """n real 20 ms Opus frames of a sine, from libopus (the same encoder discord.py uses)."""
    from discord import opus

    enc = opus.Encoder()
    frames = []
    for k in range(start, start + n):
        t = (np.arange(960) + k * 960) / 48000.0
        mono = (amp * np.sin(2 * math.pi * freq * t)).astype(np.int16)
        pcm = np.repeat(mono[:, None], 2, axis=1).tobytes()
        frames.append(enc.encode(pcm, 960))
    return frames


def dominant_hz(pcm_stereo_48k: bytes) -> float:
    x = np.frombuffer(pcm_stereo_48k, dtype=np.int16).reshape(-1, 2).mean(axis=1)
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return float(np.argmax(spec) * 48000.0 / len(x))


# ------------------------------------------------------------------ transport layer (nacl)

def build_datagram(
    secret_key: bytes,
    *,
    seq: int,
    ts: int,
    ssrc: int,
    payload: bytes,
    nonce_counter: int = 0,
    ext_words: int = 0,
    padding: int = 0,
    pt: int = 120,
    marker: bool = False,
) -> bytes:
    """One Discord voice datagram in mode aead_xchacha20_poly1305_rtpsize.

    Header (12 bytes) in the clear, then (if ext_words) the 4-byte RTP extension header 0xBEDE+length
    in the clear, then AEAD over [extension words | payload | RTP padding] with the header + extension
    header as AAD, then the 4-byte nonce counter.  `padding` > 0 sets the P bit and appends that many
    padding octets whose last octet is the count (RFC 3550).
    """
    import nacl.secret

    b0 = 0x80 | (0x10 if ext_words else 0) | (0x20 if padding else 0)
    b1 = (0x80 if marker else 0) | pt
    header = bytes([b0, b1]) + struct.pack(">HII", seq & 0xFFFF, ts & 0xFFFFFFFF, ssrc)
    aad = header
    ext_header = b""
    plain = payload
    if ext_words:
        ext_header = b"\xbe\xde" + struct.pack(">H", ext_words)
        aad = header + ext_header
        # one-byte-header extension elements: id 1 (audio level) and, when more words, id 3 (unknown)
        elements = bytearray()
        i = 0
        while len(elements) < ext_words * 4:
            eid = 1 if i == 0 else 3
            elements += bytes([(eid << 4) | 0, 0x55 + i])  # one data byte each
            i += 1
        elements = bytes(elements[: ext_words * 4]).ljust(ext_words * 4, b"\x00")
        plain = elements + payload
    if padding:
        plain = plain + b"\x00" * (padding - 1) + bytes([padding])
    nonce = bytearray(24)
    nonce[:4] = struct.pack(">I", nonce_counter)
    ct = nacl.secret.Aead(secret_key).encrypt(plain, aad, bytes(nonce)).ciphertext
    return header + ext_header + ct + bytes(nonce[:4])


# ------------------------------------------------------------------ a fake VoiceRecvClient


class FakeGuild:
    def get_member(self, uid: int) -> None:
        return None


class FakeClient:
    def get_user(self, uid: int) -> None:
        return None


class FakeUser:
    def __init__(self, uid: int) -> None:
        self.id = uid


class FakeConnection:
    def __init__(self) -> None:
        self.listeners: List[Any] = []
        self.dave_session: Any = None
        self.dave_protocol_version: int = 1
        self.can_encrypt: bool = True
        self.sent: List[bytes] = []
        self._socket_reader = None

    def add_socket_listener(self, cb: Any) -> None:
        self.listeners.append(cb)

    def remove_socket_listener(self, cb: Any) -> None:
        if cb in self.listeners:
            self.listeners.remove(cb)

    def send_packet(self, packet: bytes) -> None:
        self.sent.append(packet)


class FakeVoiceClient:
    """The slice of VoiceRecvClient that AudioReader / PacketDecoder / the gateway hook use."""

    BOT_ID = 9000

    def __init__(self, secret_key: bytes, mode: str = "aead_xchacha20_poly1305_rtpsize") -> None:
        self.secret_key = list(secret_key)
        self.mode = mode
        self._connection = FakeConnection()
        self.guild = FakeGuild()
        self.client = FakeClient()
        self.user = FakeUser(self.BOT_ID)
        self._ssrc_to_id: Dict[int, int] = {}
        self._id_to_ssrc: Dict[int, int] = {}
        self._reader: Any = None
        self.connected = True
        self.events: List[Tuple[str, tuple]] = []

    def is_connected(self) -> bool:
        return self.connected

    def wait_until_connected(self, timeout: Optional[float] = None) -> bool:
        return self.connected

    def stop_listening(self) -> None:
        pass

    def dispatch_sink(self, event: str, *args: Any) -> None:
        self.events.append((event, args))

    def _get_id_from_ssrc(self, ssrc: int) -> Optional[int]:
        return self._ssrc_to_id.get(ssrc)

    def _get_ssrc_from_id(self, uid: int) -> Optional[int]:
        return self._id_to_ssrc.get(uid)

    def _add_ssrc(self, user_id: int, ssrc: int) -> None:  # same as VoiceRecvClient._add_ssrc
        self._ssrc_to_id[ssrc] = user_id
        self._id_to_ssrc[user_id] = ssrc
        if self._reader:
            self._reader.packet_router.set_user_id(ssrc, user_id)
            self._reader.guard.on_mapping(ssrc, user_id)


def wait_until(pred: Any, timeout: float = 5.0) -> bool:
    """Bounded wait for a thread to get somewhere (used by the single threaded-router test only)."""
    ev = threading.Event()
    waited = 0.0
    while waited < timeout:
        if pred():
            return True
        ev.wait(0.01)
        waited += 0.01
    return bool(pred())
