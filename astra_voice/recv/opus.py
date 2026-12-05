# -*- coding: utf-8 -*-
#
# Vendored from discord-ext-voice-recv @ ac04ea7b0941112e83767cf1c1469b408fa06748 (MIT; see
# LICENSE and NOTICE in this folder).  LOCAL CHANGES, each one answering a failure seen in the
# upstream issue tracker or in the plan's done test:
#   * VoiceData carries `user_id` (the id the DAVE guard decrypted for), `silence` and
#     `substituted`; the old router dropped data whose discord.Member was not cached.
#   * An Opus decode error no longer propagates: the stock router thread died on the first
#     "corrupted stream" and the bot stayed deaf with no further error (issues #43, #51, #61).
#     A failed decode is concealed (PLC) or replaced by 20 ms of silence, counted through the
#     guard, and after DECODER_RESET_AFTER failures in a row the libopus decoder is recreated.
#   * A sequence gap of 1..MAX_PLC frames is concealed (FEC from the next packet for the last
#     missing frame, PLC for earlier ones) so the PCM timeline stays whole.
#   * The jitter buffer holds 96 packets, not 10: dave_guard releases the frames it held for an
#     unmapped SSRC (up to 80) in one burst, and a 10-packet heap dropped all but the newest ten,
#     i.e. exactly the onset of the first utterance.
#   * Packets the jitter buffer flushes on a gap are all delivered (queued in `_pending`);
#     upstream returned only the first and silently threw the rest away ("N packets were lost
#     being flushed"), i.e. one lost packet cost two.
# DAVE decryption is NOT here: by the time a packet reaches the decoder, dave_guard has
# already replaced its payload with plain Opus (or with a silence frame).

from __future__ import annotations

import collections
import logging

from typing import TYPE_CHECKING, Final

from .buffer import HeapJitterBuffer as JitterBuffer
from .rtp import FakePacket
from .utils import add_wrapped

from discord.opus import Decoder

if TYPE_CHECKING:
    from typing import Optional, Tuple, Dict, Callable, Any
    from .rtp import AudioPacket
    from .sinks import AudioSink
    from .router import PacketRouter
    from .voice_client import VoiceRecvClient
    from .aliases import MemberOrUser as User

    EventCB = Callable[..., Any]
    EventData = Tuple[str, Tuple[Any, ...], Dict[str, Any]]

log = logging.getLogger(__name__)

__all__ = [
    'VoiceData',
]

SILENCE_PCM: Final = b'\0' * Decoder.FRAME_SIZE
JITTER_MAXSIZE: Final = 96
MAX_PLC: Final = 3
DECODER_RESET_AFTER: Final = 5


class VoiceData:
    """Container object for audio data and source user."""

    __slots__ = ('packet', 'source', 'pcm', 'user_id', 'silence', 'substituted')

    def __init__(
        self,
        packet: AudioPacket,
        source: Optional[User],
        *,
        pcm: Optional[bytes] = None,
        user_id: Optional[int] = None,
    ):
        self.packet: AudioPacket = packet
        self.source: Optional[User] = source
        self.pcm: bytes = pcm if pcm else b''
        self.user_id: Optional[int] = user_id
        self.silence: bool = bool(packet.is_silence()) if hasattr(packet, 'is_silence') else False
        self.substituted: bool = bool(getattr(packet, 'substituted', False))

    @property
    def opus(self) -> Optional[bytes]:
        return self.packet.decrypted_data


class PacketDecoder:
    def __init__(self, router: PacketRouter, ssrc: int):
        self.router: PacketRouter = router
        self.ssrc: int = ssrc

        self._decoder: Optional[Decoder] = None if self.sink.wants_opus() else Decoder()
        self._buffer: JitterBuffer = JitterBuffer(maxsize=JITTER_MAXSIZE)
        self._pending: collections.deque = collections.deque()
        self._cached_id: Optional[int] = None
        self._decode_fail_streak: int = 0

        self._last_seq: int = -1
        self._last_ts: int = -1

    @property
    def sink(self) -> AudioSink:
        return self.router.sink

    def _guard(self) -> Any:
        reader = getattr(self.router, 'reader', None)
        return getattr(reader, 'guard', None)

    def _get_user(self, user_id: int) -> Optional[User]:
        vc: VoiceRecvClient = self.sink.voice_client  # type: ignore
        return vc.guild.get_member(user_id) or vc.client.get_user(user_id)

    def _get_cached_member(self) -> Optional[User]:
        return self._get_user(self._cached_id) if self._cached_id else None

    def _flag_ready_state(self):
        if self._pending or self._buffer.peek():
            self.router.waiter.register(self)
        else:
            self.router.waiter.unregister(self)

    def push_packet(self, packet: AudioPacket) -> None:
        self._buffer.push(packet)
        self._flag_ready_state()

    def pop_data(self, *, timeout: float = 0) -> Optional[VoiceData]:
        packet = self._get_next_packet(timeout)
        self._flag_ready_state()

        if packet is None:
            return

        return self._process_packet(packet)

    def set_user_id(self, user_id: int) -> None:
        self._cached_id = user_id

    def reset(self) -> None:
        self._buffer.reset()
        self._pending.clear()
        self._decoder = None if self.sink.wants_opus() else Decoder()
        self._decode_fail_streak = 0
        self._last_seq = self._last_ts = -1
        self._flag_ready_state()

    def destroy(self) -> None:
        self._buffer.reset()
        self._pending.clear()
        self._decoder = None
        self._flag_ready_state()

    def _get_next_packet(self, timeout: float) -> Optional[AudioPacket]:
        if self._pending:
            return self._pending.popleft()

        packet = self._buffer.pop(timeout=timeout)

        if packet is None:
            # The head of the buffer is not the next sequence number and at least two packets
            # are waiting: the missing one is not coming.  Take everything out in order.
            if self._buffer:
                packets = self._buffer.flush()
                if packets:
                    self._pending.extend(packets[1:])
                    return packets[0]
            return
        elif not packet:
            packet = self._make_fakepacket()

        return packet

    def _make_fakepacket(self) -> FakePacket:
        seq = add_wrapped(self._last_seq, 1)
        ts = add_wrapped(self._last_ts, Decoder.SAMPLES_PER_FRAME, wrap=2**32)
        return FakePacket(self.ssrc, seq, ts)

    def _process_packet(self, packet: AudioPacket) -> VoiceData:
        pcm = None

        member = self._get_cached_member()

        if member is None:
            if self._cached_id is None:
                self._cached_id = self.sink.voice_client._get_id_from_ssrc(self.ssrc)  # type: ignore
            member = self._get_cached_member()

        if not self.sink.wants_opus():
            packet, pcm = self._decode_packet(packet)

        data = VoiceData(packet, member, pcm=pcm, user_id=self._cached_id)
        self._last_seq = packet.sequence
        self._last_ts = packet.timestamp

        return data

    # ------------------------------------------------------------------ decode, never raising

    def _note(self, ok: bool, plc: bool = False) -> None:
        guard = self._guard()
        if guard is not None:
            guard.note_decode(self._cached_id, ok, plc=plc)

    def _conceal(self) -> bytes:
        """20 ms of packet-loss concealment, or silence if even that fails."""
        try:
            assert self._decoder is not None
            pcm = self._decoder.decode(None, fec=False)
            self._note(True, plc=True)
            return pcm
        except Exception:
            self._note(False)
            return SILENCE_PCM

    def _decode_one(self, packet: AudioPacket) -> bytes:
        assert self._decoder is not None
        try:
            pcm = self._decoder.decode(packet.decrypted_data, fec=False)
        except Exception as e:
            self._decode_fail_streak += 1
            self._note(False)
            log.debug('Opus decode failed for ssrc %s (%s), concealing', self.ssrc, e)
            if self._decode_fail_streak >= DECODER_RESET_AFTER:
                # a libopus decoder can be left in a bad state by a corrupt frame
                self._decoder = Decoder()
                self._decode_fail_streak = 0
            return self._conceal()
        self._decode_fail_streak = 0
        self._note(True)
        return pcm

    def _gap_pcm(self, packet: AudioPacket) -> bytes:
        """Concealment for 1..MAX_PLC frames missing in front of `packet`."""
        if self._last_seq < 0 or not packet:
            return b''
        gap = (packet.sequence - self._last_seq - 1) & 0xFFFF
        if gap < 1 or gap > MAX_PLC:
            return b''
        out = []
        for _ in range(gap - 1):
            out.append(self._conceal())
        # the last missing frame: ask libopus to rebuild it from the redundancy in this packet
        try:
            assert self._decoder is not None
            out.append(self._decoder.decode(packet.decrypted_data, fec=True))
            self._note(True, plc=True)
        except Exception:
            out.append(self._conceal())
        return b''.join(out)

    def _decode_packet(self, packet: AudioPacket) -> Tuple[AudioPacket, bytes]:
        assert self._decoder is not None

        # Decode as per usual
        if packet:
            lead = self._gap_pcm(packet)
            return packet, lead + self._decode_one(packet)

        # Fake packet, need to check next one to use fec
        next_packet = self._buffer.peek_next()

        if next_packet is not None:
            nextdata: bytes = next_packet.decrypted_data  # type: ignore

            log.debug(
                "Generating fec packet: fake=%s, fec=%s",
                packet.sequence,
                next_packet.sequence,
            )
            try:
                pcm = self._decoder.decode(nextdata, fec=True)
                self._note(True, plc=True)
            except Exception:
                pcm = self._conceal()

        # Need to drop a packet
        else:
            pcm = self._conceal()

        return packet, pcm
