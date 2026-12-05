# -*- coding: utf-8 -*-
#
# Vendored from discord-ext-voice-recv @ ac04ea7b0941112e83767cf1c1469b408fa06748 (MIT; see
# LICENSE and NOTICE in this folder).  LOCAL CHANGES (each one is a failure that was seen):
#   * AudioReader owns a DaveGuard; every transport-decrypted RTP packet goes through
#     guard.admit() before it can reach a decoder (Discord voice is end-to-end encrypted since
#     2026-03-01: without this the Opus decoder sees MLS ciphertext, "corrupted stream").
#   * callback() cannot raise and counts what it drops.  Upstream logged a full traceback per
#     malformed datagram and stopped the whole reader if the router raised.
#   * A transport CryptoError first re-reads voice_client.secret_key and retries once
#     (voice-recv issue #59: after a fast reconnect the reader kept a stale key and logged
#     CryptoError forever); a real storm is flagged by the guard watchdog.
#   * An 8-byte datagram is not RTP: if the SFU echoes our UDP keepalive (unverified; the keepalive
#     itself is what discord.js sends) it is counted instead of logged as an error, and gives the
#     watchdog a heartbeat on the UDP path once the first echo has been seen.
#   * UDPKeepAlive slept `delay` = 5000 SECONDS between packets (the unit was meant to be ms) and
#     busy-looped on a send error; now 5 s, with a back-off on error.
#   * update_crypto() also takes the new encryption mode, not only the key.
#   * SpeakingTimer hands sinks a UserRef when the member is not in the cache, and its untimed waits
#     wake once a second (a lost stop pulse left the thread blocked forever: one leaked thread per call).
#   * _liveness() also reports discord.py's voice-websocket poller task having ended (review 2026-10-05).

from __future__ import annotations

import time
import logging
import threading

from operator import itemgetter
from typing import TYPE_CHECKING

from . import rtp
from .dave_guard import DaveGuard
from .sinks import AudioSink
from .router import PacketRouter, SinkEventRouter

try:
    import nacl.secret
    from nacl.exceptions import CryptoError
except ImportError as e:
    raise RuntimeError("pynacl is required") from e

if TYPE_CHECKING:
    from typing import Optional, Callable, Any, Dict, Literal, Union

    from discord import Member
    from discord.types.voice import SupportedModes
    from .voice_client import VoiceRecvClient
    from .rtp import RTPPacket

    DecryptRTP = Callable[[RTPPacket], bytes]
    DecryptRTCP = Callable[[bytes], bytes]
    AfterCB = Callable[[Optional[Exception]], Any]
    SpeakingEvent = Literal['voice_member_speaking_start', 'voice_member_speaking_stop']
    EncryptionBox = Union[nacl.secret.SecretBox, nacl.secret.Aead]

log = logging.getLogger(__name__)

__all__ = [
    'AudioReader',
    'UserRef',
]


class UserRef:
    """Stand-in for a discord.Member we only know by id (the member cache can be empty)."""

    __slots__ = ('id',)
    bot = False
    display_name = None

    def __init__(self, user_id: int):
        self.id: int = user_id

    def __repr__(self) -> str:
        return '<UserRef id=%s>' % self.id


class AudioReader:
    def __init__(
        self,
        sink: AudioSink,
        voice_client: VoiceRecvClient,
        *,
        after: Optional[AfterCB] = None,
        guard: Optional[DaveGuard] = None,
    ):
        if after is not None and not callable(after):
            raise TypeError('Expected a callable for the "after" parameter.')

        self.sink: AudioSink = sink
        self.voice_client: VoiceRecvClient = voice_client
        self.after: Optional[AfterCB] = after
        self.guard: DaveGuard = guard if guard is not None else DaveGuard.for_voice_client(voice_client)

        # No need for the whole set_sink() call
        self.sink._voice_client = voice_client

        self.active: bool = False
        self.error: Optional[Exception] = None
        self.packet_router: PacketRouter = PacketRouter(sink, self)
        self.event_router: SinkEventRouter = SinkEventRouter(sink, self)
        self._secret_key: bytes = bytes(voice_client.secret_key)
        self.decryptor: PacketDecryptor = PacketDecryptor(voice_client.mode, self._secret_key)
        self.speaking_timer: SpeakingTimer = SpeakingTimer(self)
        self.keepalive: UDPKeepAlive = UDPKeepAlive(voice_client, self.guard)

    def is_listening(self) -> bool:
        return self.active

    def update_secret_key(self, secret_key: bytes) -> None:
        self._secret_key = bytes(secret_key)
        self.decryptor.update_secret_key(self._secret_key)

    def update_crypto(self, mode: SupportedModes, secret_key: bytes) -> None:
        """voice-ws op 4 (SESSION_DESCRIPTION) arrived again: new key, maybe a new mode."""
        self._secret_key = bytes(secret_key)
        if mode == self.decryptor.mode:
            self.decryptor.update_secret_key(self._secret_key)
        else:
            self.decryptor = PacketDecryptor(mode, self._secret_key)

    def start(self) -> None:
        if self.active:
            log.debug('Reader is already started', exc_info=True)
            return

        self.guard.bind(deliver=self._feed, liveness=self._liveness)
        self.speaking_timer.start()
        self.event_router.start()
        self.packet_router.start()
        self.voice_client._connection.add_socket_listener(self.callback)
        self.keepalive.start()
        self.guard.start()
        self.active = True

    def stop(self) -> None:
        if not self.active:
            log.debug('Tried to stop an inactive reader', exc_info=True)
            return

        self.voice_client._connection.remove_socket_listener(self.callback)
        self.active = False
        self.speaking_timer.notify()

        threading.Thread(target=self._stop, name=f'audioreader-stopper-{id(self):x}').start()

    def _stop(self) -> None:
        try:
            self.packet_router.stop()
        except Exception as e:
            self.error = e
            log.exception('Error stopping packet router')

        try:
            self.event_router.stop()
        except Exception as e:
            self.error = e
            log.exception('Error stopping event router')

        self.speaking_timer.stop()
        self.keepalive.stop()
        self.guard.stop()

        if self.after:
            try:
                self.after(self.error)
            except Exception:
                log.exception('Error calling listener after function')

        for sink in self.sink.root.walk_children(with_self=True):
            try:
                sink.cleanup()
            except Exception:
                log.exception('Error calling cleanup() for %s', sink)

    def set_sink(self, sink: AudioSink) -> AudioSink:
        """Sets the new sink for the reader and returns the old one.
        Does not call cleanup()
        """
        # This whole function is potentially very racy
        old_sink = self.sink
        old_sink._voice_client = None
        sink._voice_client = self.voice_client
        self.packet_router.set_sink(sink)
        self.sink = sink

        return old_sink

    def _is_ip_discovery_packet(self, data: bytes) -> bool:
        return len(data) == 74 and data[1] == 0x02

    def _liveness(self) -> Optional[str]:
        """None while the receive machinery is healthy; the guard watchdog calls this each second."""
        if not self.active:
            return None  # stopping on purpose
        if self.error:
            return 'reader error %r' % (self.error,)
        try:
            if not self.voice_client.is_connected():
                return None  # reconnecting: discord.py owns that, nothing is expected from us yet
            if not self.packet_router.is_alive():
                return 'packet router thread is not running'
            if not self.event_router.is_alive():
                return 'sink event router thread is not running'
            reader_thread = getattr(self.voice_client._connection, '_socket_reader', None)  # private
            if reader_thread is not None and not reader_thread.is_alive():
                return 'discord.py socket reader thread is not running'
            # Private: discord.py's 'Voice websocket poller' task.  Its message loop catches only
            # ConnectionClosed / TimeoutError, and received_binary_message calls davey's set_external_sender
            # and process_proposals bare, so one davey ValueError (NoGroup, AlreadyInGroup: an op 25/27
            # arriving in an unexpected state) ends the task while the state stays 'connected': no more op 5
            # mappings, no DAVE transitions, no heartbeat acks, no auto-reconnect, and the exception shows only
            # as asyncio's 'never retrieved' line at GC (the likeliest mechanism of voice-recv issue #51;
            # review 2026-10-05, reproduced against the real DiscordVoiceWebSocket).  _runner is None or
            # cancelled whenever discord.py disconnects on purpose, and is_connected() is False then, so this
            # cannot fire during an ordinary leave or reconnect.
            runner = getattr(self.voice_client._connection, '_runner', None)
            if runner is not None and runner.done():
                return 'discord.py voice websocket poller task has ended'
        except Exception as e:
            return 'liveness check failed: %r' % (e,)
        return None

    def _resync_key(self) -> bool:
        """True when voice_client's key or mode differs from ours and we adopted it (issue #59)."""
        try:
            key = bytes(self.voice_client.secret_key)
            mode = self.voice_client.mode
        except Exception:
            return False
        if key == self._secret_key and mode == self.decryptor.mode:
            return False
        self.update_crypto(mode, key)
        return True

    def _feed(self, packet: RTPPacket) -> None:
        """A packet the guard let through goes to the speaking timer and the per-SSRC decoder."""
        self.speaking_timer.notify(packet.ssrc)
        try:
            self.packet_router.feed_rtp(packet)
        except Exception as e:
            self.guard.note_router_error(e)

    def callback(self, packet_data: bytes) -> None:
        """Runs in discord.py's voice-socket-reader thread for every UDP datagram.  Never raises."""
        try:
            self._callback(packet_data)
        except Exception as e:  # the thread must survive anything; the count shows it happened
            self.guard.note_internal_error('reader.callback', e)

    def _callback(self, packet_data: bytes) -> None:
        guard = self.guard

        if len(packet_data) == 8:
            guard.note_keepalive(echo=True)
            return
        if len(packet_data) < 12 or self._is_ip_discovery_packet(packet_data):
            if len(packet_data) < 12:
                guard.note_transport(False, 'malformed')
            return

        if rtp.is_rtcp(packet_data):
            try:
                packet = rtp.decode_rtcp(self.decryptor.decrypt_rtcp(packet_data))
            except CryptoError:
                guard.note_transport(False, 'crypto')
                return
            except Exception:
                guard.note_transport(False, 'malformed')
                return
            if not isinstance(packet, rtp.ReceiverReportPacket):
                log.info("Received unexpected rtcp packet: type=%s, %s", packet.type, type(packet))
            self.packet_router.feed_rtcp(packet)
            return

        try:
            packet = rtp.decode_rtp(packet_data)
        except Exception:
            guard.note_transport(False, 'malformed')
            return

        try:
            try:
                packet.decrypted_data = self.decryptor.decrypt_rtp(packet)
            except CryptoError:
                if not self._resync_key():
                    raise
                packet = rtp.decode_rtp(packet_data)  # decrypt_rtp rewrote header/data; start clean
                packet.decrypted_data = self.decryptor.decrypt_rtp(packet)
        except CryptoError:
            guard.note_transport(False, 'crypto')
            return
        except Exception:
            guard.note_transport(False, 'malformed')
            return

        guard.note_transport(True)
        for ready in guard.admit(packet):
            self._feed(ready)

        if self.error:
            self.stop()


class PacketDecryptor:
    supported_modes: list[SupportedModes] = [
        'aead_xchacha20_poly1305_rtpsize',
        'xsalsa20_poly1305_lite',
        'xsalsa20_poly1305_suffix',
        'xsalsa20_poly1305',
    ]

    def __init__(self, mode: SupportedModes, secret_key: bytes) -> None:
        self.mode: SupportedModes = mode
        try:
            self.decrypt_rtp: DecryptRTP = getattr(self, '_decrypt_rtp_' + mode)
            self.decrypt_rtcp: DecryptRTCP = getattr(self, '_decrypt_rtcp_' + mode)
        except AttributeError as e:
            raise NotImplementedError(mode) from e

        self.box: EncryptionBox = self._make_box(secret_key)

    def _make_box(self, secret_key: bytes) -> EncryptionBox:
        if self.mode.startswith("aead"):
            return nacl.secret.Aead(secret_key)
        else:
            return nacl.secret.SecretBox(secret_key)

    def update_secret_key(self, secret_key: bytes) -> None:
        self.box = self._make_box(secret_key)

    def _decrypt_rtp_xsalsa20_poly1305(self, packet: RTPPacket) -> bytes:
        nonce = bytearray(24)
        nonce[:12] = packet.header
        result = self.box.decrypt(bytes(packet.data), bytes(nonce))

        if packet.extended:
            offset = packet.update_ext_headers(result)
            result = result[offset:]

        return result

    def _decrypt_rtcp_xsalsa20_poly1305(self, data: bytes) -> bytes:
        nonce = bytearray(24)
        nonce[:8] = data[:8]
        result = self.box.decrypt(data[8:], bytes(nonce))

        return data[:8] + result

    def _decrypt_rtp_xsalsa20_poly1305_suffix(self, packet: RTPPacket) -> bytes:
        nonce = packet.data[-24:]
        voice_data = packet.data[:-24]
        result = self.box.decrypt(bytes(voice_data), bytes(nonce))

        if packet.extended:
            offset = packet.update_ext_headers(result)
            result = result[offset:]

        return result

    def _decrypt_rtcp_xsalsa20_poly1305_suffix(self, data: bytes) -> bytes:
        nonce = data[-24:]
        header = data[:8]
        result = self.box.decrypt(data[8:-24], nonce)

        return header + result

    def _decrypt_rtp_xsalsa20_poly1305_lite(self, packet: RTPPacket) -> bytes:
        nonce = bytearray(24)
        nonce[:4] = packet.data[-4:]
        voice_data = packet.data[:-4]
        result = self.box.decrypt(bytes(voice_data), bytes(nonce))

        if packet.extended:
            offset = packet.update_ext_headers(result)
            result = result[offset:]

        return result

    def _decrypt_rtcp_xsalsa20_poly1305_lite(self, data: bytes) -> bytes:
        nonce = bytearray(24)
        nonce[:4] = data[-4:]
        header = data[:8]
        result = self.box.decrypt(data[8:-4], bytes(nonce))

        return header + result

    def _decrypt_rtp_aead_xchacha20_poly1305_rtpsize(self, packet: RTPPacket) -> bytes:
        packet.adjust_rtpsize()

        nonce = bytearray(24)
        nonce[:4] = packet.nonce
        voice_data = packet.data

        # Blob vomit
        assert isinstance(self.box, nacl.secret.Aead)
        result = self.box.decrypt(bytes(voice_data), bytes(packet.header), bytes(nonce))

        if packet.extended:
            offset = packet.update_ext_headers(result)
            result = result[offset:]

        return result

    def _decrypt_rtcp_aead_xchacha20_poly1305_rtpsize(self, data: bytes) -> bytes:
        nonce = bytearray(24)
        nonce[:4] = data[-4:]
        header = data[:8]

        assert isinstance(self.box, nacl.secret.Aead)
        result = self.box.decrypt(data[8:-4], bytes(header), bytes(nonce))

        return header + result


class SpeakingTimer(threading.Thread):
    def __init__(self, reader: AudioReader):
        super().__init__(daemon=True, name=f'speaking-timer-{id(self):x}')

        self.reader: AudioReader = reader
        self.voice_client = reader.voice_client
        self.speaking_timeout_delay: float = 0.2
        self._IDLE_WAKE_S: float = 1.0
        self.last_speaking_state: Dict[int, bool] = {}
        self.speaking_cache: Dict[int, float] = {}
        self.speaking_timer_event: threading.Event = threading.Event()
        self._end_thread: threading.Event = threading.Event()

    def _lookup_member(self, ssrc: int) -> Optional[Member]:
        whoid = self.voice_client._get_id_from_ssrc(ssrc)
        if not whoid:
            return None
        return self.voice_client.guild.get_member(whoid) or UserRef(whoid)

    def maybe_dispatch_speaking_start(self, ssrc: int) -> None:
        tlast = self.speaking_cache.get(ssrc)
        if tlast is None or tlast + self.speaking_timeout_delay < time.perf_counter():
            self.dispatch('voice_member_speaking_start', ssrc)

    def dispatch(self, event: SpeakingEvent, ssrc: int) -> None:
        who = self._lookup_member(ssrc)
        if not who:
            return
        self.voice_client.dispatch_sink(event, who)

    def notify(self, ssrc: Optional[int] = None) -> None:
        if ssrc is not None:
            self.last_speaking_state[ssrc] = True
            self.maybe_dispatch_speaking_start(ssrc)
            self.speaking_cache[ssrc] = time.perf_counter()

        self.speaking_timer_event.set()
        self.speaking_timer_event.clear()

    def drop_ssrc(self, ssrc: int) -> None:
        self.speaking_cache.pop(ssrc, None)
        state = self.last_speaking_state.pop(ssrc, None)
        if state:
            self.dispatch('voice_member_speaking_stop', ssrc)
        self.notify()

    def get_speaking(self, ssrc: int) -> Optional[bool]:
        return self.last_speaking_state.get(ssrc)

    def stop(self) -> None:
        self._end_thread.set()
        self.notify()

    def run(self) -> None:
        _i1 = itemgetter(1)

        def get_next_entry():
            cache = sorted(self.speaking_cache.items(), key=_i1)
            for ssrc, tlast in cache:
                # only return pair if speaking
                if self.last_speaking_state.get(ssrc):
                    return ssrc, tlast

            return None, None

        # LOCAL CHANGE (2026-10-05 finalizer): every wait that had no timeout now wakes once a second.  The event is
        # used as a PULSE (set(); clear()), and a pulse that arrives while this thread is between two waits is lost;
        # stop() sets _end_thread and pulses, so a lost pulse left the thread blocked in an untimed wait() for good:
        # one leaked daemon thread per call that ended at the wrong moment (seen as 'speaking-timer-...' threads
        # surviving stop_listening() in the full test suite, in both file orders).  Now it ends within a second.
        self.speaking_timer_event.wait(self._IDLE_WAKE_S)
        while not self._end_thread.is_set():
            if not self.speaking_cache:
                self.speaking_timer_event.wait(self._IDLE_WAKE_S)
                if self._end_thread.is_set():
                    break

            tnow = time.perf_counter()
            ssrc, tlast = get_next_entry()

            # no ssrc has been speaking, nothing to timeout
            if ssrc is None or tlast is None:
                self.speaking_timer_event.wait(self._IDLE_WAKE_S)
                continue

            self.speaking_timer_event.wait(tlast + self.speaking_timeout_delay - tnow)

            if time.perf_counter() < tlast + self.speaking_timeout_delay:
                continue

            self.dispatch('voice_member_speaking_stop', ssrc)
            self.last_speaking_state[ssrc] = False


# TODO: unify into a single thread that does all keepalives
class UDPKeepAlive(threading.Thread):
    delay: float = 5.0

    def __init__(self, voice_client: VoiceRecvClient, guard: Optional[DaveGuard] = None):
        super().__init__(daemon=True, name=f"voice-udp-keepalive-{id(self):x}")

        self.voice_client: VoiceRecvClient = voice_client
        self.guard: Optional[DaveGuard] = guard

        self.last_time: float = 0
        self.counter: int = 0
        self._end_thread: threading.Event = threading.Event()

    def _packet(self) -> bytes:
        # discord.js (@discordjs/voice VoiceUDPSocket.ts) sends a uint32 little-endian counter in an
        # 8-byte buffer immediately and every 5 s; same wire format here.
        return (self.counter & 0xFFFFFFFF).to_bytes(4, 'little') + b'\0\0\0\0'

    def run(self) -> None:
        self.voice_client.wait_until_connected()

        while not self._end_thread.is_set():
            vc = self.voice_client
            try:
                vc._connection.send_packet(self._packet())
            except Exception as e:
                log.debug("Error sending keepalive to socket: %s: %s", e.__class__.__name__, e)
                # upstream looped here without sleeping while the voice client still said
                # "connected": a closed socket pinned a core
                if self._end_thread.wait(1.0):
                    break
                vc.wait_until_connected(timeout=5.0)
                continue
            else:
                self.counter += 1
                if self.guard is not None:
                    self.guard.note_keepalive(sent=True)
                if self._end_thread.wait(self.delay):
                    break

    def stop(self) -> None:
        self._end_thread.set()
