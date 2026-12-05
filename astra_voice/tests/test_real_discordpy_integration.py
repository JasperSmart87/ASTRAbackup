# -*- coding: utf-8 -*-
"""The vendored receiver on the REAL discord.py 2.7.1 classes (no fakes of discord.py itself), with a localhost UDP
socket pair standing in for Discord's voice server and a fake aiohttp websocket.  Nothing leaves this machine.

Why this file exists: every other receive test drives our code through FakeVoiceClient.  The review of 2026-10-05
(DAVE lens) ran these two experiments as scripts and they were the only evidence that the subclass constructs on
discord.py's real VoiceClient / VoiceConnectionState / SocketReader, that listen() registers with the real socket
reader thread, that the voice-ws hook is called the way discord.py really calls it, and that a second SESSION_DESCRIPTION
(op 4, after a fast reconnect) refreshes the key of a running reader (voice-recv issue #59).  The spike is the first time
these classes meet Discord; this is the closest offline rehearsal.

What it cannot show: Discord's op ordering, real epoch transitions, real jitter.  Those stay live-only.
"""
import asyncio
import socket
import threading
import time

import davey
import discord
import pytest
from discord.gateway import DiscordVoiceWebSocket
from discord.voice_state import ConnectionFlowState

from astra_voice.recv import CallbackSink, DaveGuard, GuardConfig, OPUS_SILENCE, VoiceRecvClient
from astra_voice.recv.reader import UDPKeepAlive
from astra_voice.tests.dave_sim import DaveGroup
from astra_voice.tests.recv_helpers import build_datagram, real_opus_frames, wait_until

BOT, U1 = 9000, 1001
KEY = bytes(range(32))
KEY2 = bytes(range(100, 132))
OUR_THREADS = ("packet-router", "sink-event", "speaking-timer", "voice-udp-keepalive", "dave-guard", "audioreader")


class _Guild:
    id = 1

    def get_member(self, uid):
        return None


class _Channel:
    id = 927310423890473011
    guild = _Guild()


class _User:
    id = BOT


def _real_voice_client():
    client = discord.Client(intents=discord.Intents(guilds=True, voice_states=True))
    client._connection.user = _User()  # a ClientUser stand-in: the reader only reads .id
    return VoiceRecvClient(client, _Channel())


def _our_threads():
    return sorted(t.name for t in threading.enumerate() if any(k in t.name for k in OUR_THREADS))


def test_real_voice_client_real_socket_reader_real_davey_frames_arrive_decrypted(monkeypatch):
    monkeypatch.setattr(UDPKeepAlive, "delay", 0.3)          # 5 s in production
    threads_before = set(_our_threads())
    vc = _real_voice_client()
    conn = vc._connection
    assert type(conn).__name__ == "VoiceConnectionState" and conn.hook is not None   # our hook is installed

    group = DaveGroup()
    group.add_member(BOT)
    group.add_member(U1)
    conn.mode = "aead_xchacha20_poly1305_rtpsize"
    conn.secret_key = list(KEY)
    conn.dave_session = group.session(BOT)
    conn.dave_protocol_version = 1
    conn.ssrc = 4000

    srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    srv.bind(("127.0.0.1", 0))
    srv.settimeout(0.05)
    cli = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    cli.setblocking(False)
    cli.connect(srv.getsockname())
    conn.socket = cli
    conn._socket_reader.resume()                            # what _create_socket() does at the voice server update
    conn.state = ConnectionFlowState.connected             # sets the event the keepalive thread waits on
    assert vc.is_connected()

    got = []
    guard = DaveGuard.for_voice_client(vc, config=GuardConfig())
    stop_srv = threading.Event()
    keepalives = []

    def server():
        # the "voice server": echoes every 8-byte keepalive back (discord.js measures ping this way)
        while not stop_srv.is_set():
            try:
                data, addr = srv.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                return
            if len(data) == 8:
                keepalives.append(data)
                srv.sendto(data, addr)

    th = threading.Thread(target=server, daemon=True)
    try:
        vc.listen(CallbackSink(lambda uid, d: got.append((uid, d))), guard=guard)
        assert vc.is_listening()
        vc._add_ssrc(U1, 111)                               # the effect of the hook's op 5 / op 12
        th.start()
        frames = real_opus_frames(30, 440.0)
        enc = group.session(U1)
        target = cli.getsockname()
        time.sleep(0.2)
        for i in range(30):
            srv.sendto(build_datagram(KEY, seq=i, ts=i * 960, ssrc=111, payload=enc.encrypt_opus(frames[i]),
                                      nonce_counter=i + 1, ext_words=2), target)
            time.sleep(0.004)
        for k in (30, 31):
            srv.sendto(build_datagram(KEY, seq=k, ts=k * 960, ssrc=111, payload=OPUS_SILENCE, nonce_counter=100 + k), target)
        assert wait_until(lambda: guard.snapshot()["users"].get(str(U1), {}).get("ok", 0) >= 30, timeout=8.0)
        assert wait_until(lambda: len([1 for _u, d in got if not d.silence and not d.substituted]) >= 29, timeout=8.0)
        assert wait_until(lambda: guard.snapshot()["keepalive"]["echo"] >= 1, timeout=5.0)
        snap = guard.snapshot()
        u = snap["users"][str(U1)]
        assert u["ok"] == 30 and u["fail"] == 0 and u["not_ready"] == 0 and snap["transport"].get("crypto", 0) == 0
        assert {uid for uid, _d in got} == {U1}             # every frame attributed to the account the SSRC mapped to
        assert snap["totals"].get("internal_errors", 0) == 0
        assert keepalives and all(len(k) == 8 for k in keepalives) and snap["keepalive"]["sent"] >= 1
        assert conn._socket_reader.is_alive() and vc._reader._liveness() is None
    finally:
        vc.stop_listening()
        stop_srv.set()
        # only the threads THIS test started: other tests of the suite may leave a daemon thread of theirs behind
        # (the first full run failed here on 'speaking-timer-...' of an earlier test's reader)
        deadline = time.time() + 5.0
        while time.time() < deadline and [n for n in _our_threads() if n not in threads_before]:
            time.sleep(0.05)
        left = [n for n in _our_threads() if n not in threads_before]
        srv.close()
        cli.close()
        conn._socket_reader.stop()
    assert left == [], "threads of ours survived stop_listening(): %s" % left


def test_discordpys_own_message_loop_calls_our_hook_and_a_new_key_reaches_the_running_reader():
    """Drive the REAL DiscordVoiceWebSocket.received_message with ops 4, 5, 12 and 13 (a fake aiohttp socket)."""
    async def go():
        loop = asyncio.get_running_loop()
        vc = _real_voice_client()
        conn = vc._connection

        class Sock:
            def __init__(self):
                self.sent = []

            async def send_str(self, s, *a, **k):
                self.sent.append(("text", s))

            async def send_bytes(self, b, *a, **k):
                self.sent.append(("bin", bytes(b)[:1]))

        sock = Sock()
        ws = DiscordVoiceWebSocket(sock, loop, hook=conn.hook)   # exactly how from_connection_state wires it
        ws._connection = conn
        conn.ws = ws
        conn.mode = "aead_xchacha20_poly1305_rtpsize"
        conn.secret_key = ws.secret_key = list(KEY)
        conn.state = ConnectionFlowState.connected
        conn.dave_protocol_version = 1
        conn.ssrc = 4000
        conn.dave_session = davey.DaveSession(1, BOT, _Channel.id)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        conn.socket = s
        conn._socket_reader.resume()
        vc.listen(CallbackSink(lambda uid, d: None), guard=DaveGuard.for_voice_client(vc, config=GuardConfig()))
        try:
            # op 5 (speaking) and op 12 (client connect) through discord.py's real dispatcher into our hook
            await ws.received_message({"op": 5, "d": {"user_id": str(U1), "ssrc": 777, "speaking": 1}})
            await ws.received_message({"op": 12, "d": {"user_id": "1002", "audio_ssrc": 888, "video_ssrc": 0}})
            assert vc._get_id_from_ssrc(777) == U1 and vc._get_id_from_ssrc(888) == 1002
            assert U1 in vc._reader.guard._speak_pending      # op 5 also told the guard who is speaking

            # op 4 again: a fast reconnect handed out a NEW secret key; the running reader must pick it up (#59)
            assert vc._reader._secret_key == KEY
            await ws.received_message({"op": 4, "d": {"mode": "aead_xchacha20_poly1305_rtpsize",
                                                      "secret_key": list(KEY2), "dave_protocol_version": 1}})
            assert vc._reader._secret_key == KEY2

            # op 13 (client disconnect) removes the mapping
            await ws.received_message({"op": 13, "d": {"user_id": str(U1)}})
            assert vc._get_id_from_ssrc(777) is None and vc._get_id_from_ssrc(888) == 1002
        finally:
            vc.stop_listening()
            s.close()
            conn._socket_reader.stop()
        await asyncio.sleep(0.2)

    asyncio.run(go())


def test_a_poller_task_that_ended_is_seen_by_the_real_liveness_probe():
    """The fix for the DAVE-lens finding, against the REAL VoiceConnectionState attribute (not a fake)."""
    async def go():
        vc = _real_voice_client()
        conn = vc._connection
        conn.state = ConnectionFlowState.connected
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        conn.socket = s
        conn._socket_reader.resume()
        conn.dave_session = davey.DaveSession(1, BOT, _Channel.id)
        conn.dave_protocol_version = 1
        conn.mode = "aead_xchacha20_poly1305_rtpsize"
        conn.secret_key = list(KEY)
        vc.listen(CallbackSink(lambda uid, d: None), guard=DaveGuard.for_voice_client(vc, config=GuardConfig()))
        try:
            async def poller():                              # discord.py's _poll_voice_ws, ended by a bare davey error
                raise ValueError("Failed to process proposals: NoGroup")

            conn._runner = asyncio.ensure_future(poller())
            await asyncio.sleep(0.05)
            assert conn._runner.done()
            assert "poller" in vc._reader._liveness()
            vc._reader.guard.tick()
            assert vc._reader.guard.needs_rejoin and "receiver_dead" in vc._reader.guard.rejoin_reason
            conn._runner.exception()                         # retrieve it, so asyncio does not log it at GC
        finally:
            vc.stop_listening()
            s.close()
            conn._socket_reader.stop()
        await asyncio.sleep(0.2)

    asyncio.run(go())
