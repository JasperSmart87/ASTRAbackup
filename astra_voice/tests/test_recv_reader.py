# -*- coding: utf-8 -*-
"""The whole receive path offline: real nacl transport layer, real DAVE group, real libopus,
the vendored reader / guard / jitter buffer / decoder, a fake VoiceRecvClient.  No Discord."""
import os
import struct

import numpy as np
import pytest

from astra_voice.recv.dave_guard import OPUS_SILENCE, DaveGuard, GuardConfig
from astra_voice.recv.reader import AudioReader
from astra_voice.recv.sinks import CallbackSink
from astra_voice.tests.dave_sim import DaveGroup
from astra_voice.tests.recv_helpers import FakeVoiceClient, build_datagram, dominant_hz, real_opus_frames, wait_until

BOT, U1, U2 = FakeVoiceClient.BOT_ID, 1001, 1002
SSRC1, SSRC2 = 111, 222
ALL_KEY = bytes(range(32))


@pytest.fixture()
def group():
    g = DaveGroup()
    g.add_member(BOT)
    g.add_member(U1)
    g.add_member(U2)
    return g


class Rig:
    """A reader + guard + sink wired to a fake client, driven synchronously (no threads started)."""

    def __init__(self, group, key=ALL_KEY, mapping=None, plaintext="accept", version=1):
        self.group, self.key = group, key
        self.vc = FakeVoiceClient(key)
        self.vc._connection.dave_session = group.session(BOT) if group else None
        self.vc._connection.dave_protocol_version = version
        for ssrc, uid in (mapping or {}).items():
            self.vc._ssrc_to_id[ssrc] = uid
            self.vc._id_to_ssrc[uid] = ssrc
        self.got = []  # (user_id, VoiceData)
        self.sink = CallbackSink(lambda uid, data: self.got.append((uid, data)))
        self.guard = DaveGuard.for_voice_client(self.vc, config=GuardConfig(plaintext=plaintext))
        self.reader = AudioReader(self.sink, self.vc, guard=self.guard)
        self.vc._reader = self.reader
        self.guard.bind(deliver=self.reader._feed)
        self.counter = 0

    def send(self, ssrc, seq, payload, **kw):
        self.counter += 1
        self.reader.callback(build_datagram(self.key, seq=seq, ts=seq * 960, ssrc=ssrc, payload=payload,
                                            nonce_counter=self.counter, **kw))

    def drain(self, limit=2000):
        router = self.reader.packet_router
        for _ in range(limit):
            items = router.waiter.items
            if not items:
                return
            for dec in items:
                data = dec.pop_data()
                if data is not None:
                    router.sink.write(data.source, data)

    def pcm_of(self, uid):
        return b"".join(d.pcm for u, d in self.got if u == uid and not d.silence)


def encrypt_stream(group, uid, frames):
    s = group.session(uid)
    return [s.encrypt_opus(f) for f in frames]


# ------------------------------------------------------------------ end to end

def test_two_speakers_end_to_end_real_dave_real_opus_real_nacl(group):
    rig = Rig(group, mapping={SSRC1: U1, SSRC2: U2})
    f1, f2 = real_opus_frames(30, 440.0), real_opus_frames(30, 880.0)
    c1, c2 = encrypt_stream(group, U1, f1), encrypt_stream(group, U2, f2)
    for i in range(30):
        rig.send(SSRC1, i, c1[i], ext_words=2)  # two extension elements: audio level + an unknown id (issue #60)
        rig.send(SSRC2, i, c2[i])  # no extension
    for k in (30, 31):  # the client's trailing silence frames let the last voiced frame out of the buffer
        rig.send(SSRC1, k, OPUS_SILENCE)
        rig.send(SSRC2, k, OPUS_SILENCE)
    rig.drain()
    assert 420 <= dominant_hz(rig.pcm_of(U1)[3840 * 5:]) <= 460
    assert 860 <= dominant_hz(rig.pcm_of(U2)[3840 * 5:]) <= 900
    snap = rig.guard.snapshot()
    assert snap["users"][str(U1)]["ok"] == 30 and snap["users"][str(U2)]["ok"] == 30
    assert snap["users"][str(U1)]["decode_fail"] == 0
    assert snap["transport"]["ok"] == 64 and snap["transport"].get("crypto", 0) == 0
    assert all(d.user_id in (U1, U2) for _u, d in rig.got)
    assert snap["voiced_success_rate"] in (None, 1.0)


def test_rtp_padding_goes_through_the_whole_stack(group):
    rig = Rig(group, mapping={SSRC1: U1})
    f = real_opus_frames(12, 440.0)
    cts = encrypt_stream(group, U1, f)
    for i in range(12):
        rig.send(SSRC1, i, cts[i], padding=4, ext_words=1)
    rig.send(SSRC1, 12, OPUS_SILENCE)
    rig.drain()
    assert 420 <= dominant_hz(rig.pcm_of(U1)[3840 * 3:]) <= 460
    assert rig.guard.snapshot()["totals"]["padding_stripped"] == 12


def test_video_and_other_payload_types_never_reach_a_decoder(group):
    rig = Rig(group, mapping={SSRC1: U1})
    ct = encrypt_stream(group, U1, real_opus_frames(1))[0]
    for i in range(5):
        rig.send(SSRC1, i, ct, pt=101)  # H264-ish video on the audio SSRC's neighbour
    rig.drain()
    assert rig.reader.packet_router.decoders == {} and rig.got == []
    assert rig.guard.snapshot()["totals"]["non_audio"] == 5


def test_an_unmapped_start_is_held_and_released_when_the_ssrc_is_mapped(group):
    rig = Rig(group)  # nobody mapped yet: op 5 has not arrived
    f = real_opus_frames(20, 440.0)
    cts = encrypt_stream(group, U1, f)
    for i in range(10):
        rig.send(SSRC1, i, cts[i])
    rig.drain()
    assert rig.got == [] and rig.reader.packet_router.decoders == {}  # ciphertext went nowhere
    rig.vc._add_ssrc(U1, SSRC1)  # the voice-ws SPEAKING op arrives
    for i in range(10, 20):
        rig.send(SSRC1, i, cts[i])
    rig.send(SSRC1, 20, OPUS_SILENCE)
    rig.drain()
    pcm = rig.pcm_of(U1)
    assert len(pcm) >= 3840 * 18  # the onset was NOT lost
    assert 420 <= dominant_hz(pcm[3840 * 3:]) <= 460
    assert rig.guard.snapshot()["users"][str(U1)]["unmapped"] == 10


def test_ten_percent_loss_is_concealed_and_nothing_next_to_a_hole_is_thrown_away(group):
    rig = Rig(group, mapping={SSRC1: U1})
    n = 40
    cts = encrypt_stream(group, U1, real_opus_frames(n, 440.0))
    lost = {7, 15, 22, 31}
    for i in range(n):
        if i not in lost:
            rig.send(SSRC1, i, cts[i])
    rig.send(SSRC1, n, OPUS_SILENCE)
    rig.send(SSRC1, n + 1, OPUS_SILENCE)
    rig.drain()
    got = [d for u, d in rig.got if u == U1 and not d.silence]
    assert len(got) == n - len(lost)  # upstream's flush kept one packet of each pair and dropped the rest
    total = sum(len(d.pcm) for d in got)
    assert total == n * 3840  # every hole filled with 20 ms of PLC/FEC audio: the timeline is whole
    assert rig.guard.snapshot()["users"][str(U1)]["plc"] >= len(lost)


def test_reordered_packets_are_resequenced_before_decode(group):
    rig = Rig(group, mapping={SSRC1: U1})
    cts = encrypt_stream(group, U1, real_opus_frames(20, 440.0))
    order = [0, 1, 2, 3, 4, 6, 5, 7, 8, 10, 9, 11, 12, 13, 14, 15, 16, 17, 18, 19]
    for i in order:
        rig.send(SSRC1, i, cts[i])
    rig.send(SSRC1, 20, OPUS_SILENCE)
    rig.send(SSRC1, 21, OPUS_SILENCE)
    rig.drain()
    seqs = [d.packet.sequence for u, d in rig.got if u == U1]
    assert seqs[:20] == list(range(20))


def test_rtp_sequence_wraparound_keeps_the_order(group):
    rig = Rig(group, mapping={SSRC1: U1})
    cts = encrypt_stream(group, U1, real_opus_frames(8, 440.0))
    seqs = [65532, 65533, 65534, 65535, 0, 1, 2, 3]
    for s, ct in zip([65532, 65533, 65535, 65534, 0, 2, 1, 3], cts):
        rig.send(SSRC1, s, ct)
    rig.send(SSRC1, 4, OPUS_SILENCE)
    rig.send(SSRC1, 5, OPUS_SILENCE)
    rig.drain()
    assert [d.packet.sequence for u, d in rig.got if u == U1][:8] == seqs


def test_garbage_plain_frames_are_concealed_and_counted_never_fatal(group):
    # a plaintext frame that is not valid Opus (policy accept): libopus raises, the decoder conceals
    rig = Rig(group, mapping={SSRC1: U1})
    rng = np.random.default_rng(3)
    for i in range(30):
        rig.send(SSRC1, i, bytes(rng.integers(0, 255, 60, dtype=np.uint8)))
    rig.send(SSRC1, 30, OPUS_SILENCE)
    rig.drain()
    snap = rig.guard.snapshot()["users"][str(U1)]
    assert snap["plain"] == 30
    assert len(rig.got) >= 29  # every frame produced PCM, valid or concealed
    assert all(len(d.pcm) > 0 for _u, d in rig.got)  # random bytes can be a valid 10 ms or 40 ms Opus frame
    assert snap["decode_fail"] + snap["decode_ok"] >= 29


def test_substituted_frames_arrive_as_flagged_silence(group):
    rig = Rig(group, mapping={SSRC1: U1})
    other = DaveGroup()  # another group: its ciphertext cannot be opened by ours
    other.add_member(BOT)
    other.add_member(U1)
    cts = encrypt_stream(other, U1, real_opus_frames(10))
    for i, ct in enumerate(cts):
        rig.send(SSRC1, i, ct)
    rig.send(SSRC1, 10, OPUS_SILENCE)
    rig.drain()
    assert rig.got and all(d.substituted for u, d in rig.got if d.packet.sequence < 10)
    assert all(d.pcm == b"\0" * 3840 for u, d in rig.got if d.substituted)
    assert rig.guard.snapshot()["users"][str(U1)]["fail"] == 10


# ------------------------------------------------------------------ the transport layer

def test_a_stale_secret_key_is_resynced_from_the_voice_client_once(group):
    # voice-recv issue #59: after a fast reconnect voice_client.secret_key changed but the reader kept the old one
    rig = Rig(group, mapping={SSRC1: U1})
    new_key = os.urandom(32)
    rig.vc.secret_key = list(new_key)
    cts = encrypt_stream(group, U1, real_opus_frames(3))
    rig.key = new_key
    rig.send(SSRC1, 0, cts[0])
    assert rig.guard.snapshot()["users"][str(U1)]["ok"] == 1
    assert rig.reader._secret_key == new_key and rig.guard.transport.get("crypto", 0) == 0


def test_a_wrong_key_is_counted_not_raised(group):
    rig = Rig(group, mapping={SSRC1: U1})
    ct = encrypt_stream(group, U1, real_opus_frames(1))[0]
    rig.key = os.urandom(32)  # neither the reader's key nor the voice client's
    rig.send(SSRC1, 0, ct)
    assert rig.guard.transport["crypto"] == 1 and rig.got == []


def test_keepalive_echoes_and_malformed_datagrams_never_raise(group):
    rig = Rig(group, mapping={SSRC1: U1})
    rig.reader.callback(struct.pack("<I", 7) + b"\0\0\0\0")  # the SFU echoes our 8-byte keepalive
    rig.reader.callback(b"\x80")
    rig.reader.callback(b"")  # empty
    rig.reader.callback(os.urandom(100))
    rig.reader.callback(b"\x80\xc9" + os.urandom(40))  # looks like an RTCP receiver report, is junk
    rig.reader.callback(b"\x00" * 74)
    assert rig.guard.keepalive["echo"] == 1
    assert rig.guard.transport["malformed"] + rig.guard.transport.get("crypto", 0) >= 3
    assert rig.guard.totals.get("internal_errors", 0) == 0


def test_update_crypto_takes_a_new_mode(group):
    rig = Rig(group, mapping={SSRC1: U1})
    rig.reader.update_crypto("xsalsa20_poly1305_lite", os.urandom(32))
    assert rig.reader.decryptor.mode == "xsalsa20_poly1305_lite"


# ------------------------------------------------------------------ gateway hook

class FakeWS:
    READY, SESSION_DESCRIPTION, SPEAKING = 2, 4, 5

    def __init__(self, vc):
        self._connection = type("C", (), {"voice_client": vc, "mode": "aead_xchacha20_poly1305_rtpsize"})()
        self.secret_key = list(ALL_KEY)


def run_hook(ws, msg):
    import asyncio
    from astra_voice.recv.gateway import hook
    asyncio.run(hook(ws, msg))


def test_the_gateway_hook_maps_ssrcs_and_tells_the_guard_who_speaks(group):
    rig = Rig(group)
    ws = FakeWS(rig.vc)
    run_hook(ws, {"op": 5, "d": {"user_id": str(U1), "ssrc": SSRC1, "speaking": 1}})
    assert rig.vc._get_id_from_ssrc(SSRC1) == U1
    assert U1 in rig.guard._speak_pending
    run_hook(ws, {"op": 12, "d": {"user_id": str(U2), "audio_ssrc": SSRC2, "video_ssrc": 0, "streams": []}})
    assert rig.vc._get_id_from_ssrc(SSRC2) == U2
    run_hook(ws, {"op": 12, "d": {"user_id": "5", "audio_ssrc": 0}})  # no audio ssrc: nothing mapped
    assert rig.vc._get_id_from_ssrc(0) is None
    run_hook(ws, {"op": 4, "d": {}})  # SESSION_DESCRIPTION re-sends the key and mode
    assert rig.reader._secret_key == ALL_KEY


def test_the_gateway_hook_cannot_raise_into_discord_py(group):
    rig = Rig(group)
    ws = FakeWS(rig.vc)
    run_hook(ws, {"op": 5, "d": {"ssrc": 1}})  # no user_id: KeyError inside, swallowed
    run_hook(ws, {"op": 13, "d": {"user_id": "77"}})  # a user who was never mapped
    run_hook(ws, {"op": 99, "d": None})
    run_hook(ws, {})  # not even an op


# ------------------------------------------------------------------ threads (bounded waits)

def test_the_real_threads_start_deliver_survive_a_raising_sink_and_stop(group):
    rig = Rig(group, mapping={SSRC1: U1})
    calls = {"n": 0}

    def on_pcm(uid, data):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("sink bug")  # upstream: the router thread died here, deaf from then on
        rig.got.append((uid, data))

    rig.reader.sink = rig.reader.packet_router.sink = CallbackSink(on_pcm)
    rig.reader.sink._voice_client = rig.vc
    after = []
    rig.reader.after = after.append
    rig.reader.start()
    try:
        assert rig.vc._connection.listeners  # the reader registered for datagrams
        cts = encrypt_stream(group, U1, real_opus_frames(25, 440.0))
        for i in range(25):
            rig.send(SSRC1, i, cts[i])
        rig.send(SSRC1, 25, OPUS_SILENCE)
        rig.send(SSRC1, 26, OPUS_SILENCE)
        assert wait_until(lambda: len(rig.got) >= 20)
        assert rig.reader.packet_router.is_alive()
        assert rig.guard.snapshot()["totals"]["router_errors"] == 1
        assert wait_until(lambda: rig.vc._connection.sent)  # the keepalive thread sent its first packet
        assert len(rig.vc._connection.sent[0]) == 8
        assert rig.reader._liveness() is None
    finally:
        rig.reader.stop()
    assert wait_until(lambda: after == [None])
    assert wait_until(lambda: not rig.reader.packet_router.is_alive())
    assert rig.vc._connection.listeners == []


def test_the_liveness_probe_notices_a_dead_router_thread(group):
    rig = Rig(group)
    rig.reader.start()
    try:
        rig.reader.packet_router.stop()
        assert wait_until(lambda: not rig.reader.packet_router.is_alive())
        assert "packet router" in rig.reader._liveness()
        rig.guard.tick()
        assert rig.guard.needs_rejoin and "receiver_dead" in rig.guard.rejoin_reason
    finally:
        rig.reader.stop()


def test_the_keepalive_thread_does_not_spin_when_sending_keeps_failing():
    # upstream looped without sleeping while the voice client still said "connected": a closed
    # socket pinned a core
    from astra_voice.recv.reader import UDPKeepAlive

    rig = Rig(None)
    calls = []

    def boom(packet):
        calls.append(packet)
        raise OSError("socket closed")

    rig.vc._connection.send_packet = boom
    ka = UDPKeepAlive(rig.vc, rig.guard)
    ka.start()
    try:
        assert wait_until(lambda: len(calls) >= 1)
        wait_until(lambda: False, timeout=0.3)  # give a busy loop the chance to show itself
        assert len(calls) <= 3
    finally:
        ka.stop()
        ka.join(3.0)
    assert not ka.is_alive()
