# -*- coding: utf-8 -*-
"""Tests for the DAVE-receive review fixes of 2026-10-05 and the finalizer's own (they fail on the merged tree they were written against)."""
import struct
import threading
import time
import types

import nacl.secret
import pytest

from astra_voice.recv import rtp
from astra_voice.recv.dave_guard import DaveGuard, GuardConfig
from astra_voice.recv.reader import AudioReader, PacketDecryptor
from astra_voice.recv.sinks import CallbackSink
from astra_voice.tests.recv_helpers import Clock, FakeRTP, FakeSession, FakeVoiceClient, fake_encrypt

BOT, U1 = 9000, 1001
OPUS = b"\x78" + bytes(range(1, 40))
KEY = bytes(range(32))
MODE = "aead_xchacha20_poly1305_rtpsize"


def guard(session, mapping, **kw):
    clk = Clock()
    return DaveGuard(state_provider=lambda: (session, 1), id_for_ssrc=mapping.get, own_user_id=BOT, clock=clk,
                     config=GuardConfig(**kw)), clk


# ------------------------------------------------------------------ frames arrive, none is delivered

def run_speech(g, clk, ssrc, seconds, payload_for):
    """`seconds` of 50 fps speech from one SSRC, one watchdog tick per second.

    The RTP sequence number CONTINUES across calls (kept on the test's clock): the guard drops a repeated
    sequence number as a duplicate, so a helper that restarted at 0 on every call fed it nothing after the first
    second and made 'a handshake that completes after 3 s' pass vacuously (found by the finalizer's mutation
    check: removing the warm-up guard of the rule survived)."""
    if not hasattr(clk, "next_seq_by"):
        clk.next_seq_by = {}
    seq = clk.next_seq_by.get(ssrc, 0)
    for sec in range(int(seconds)):
        for _ in range(50):
            g.admit(FakeRTP(ssrc, seq, payload_for(seq)))
            seq += 1
            clk.advance(0.02)
        g.tick()
    clk.next_seq_by[ssrc] = seq


def test_a_session_that_never_becomes_ready_is_flagged_not_silently_deaf():
    g, clk = guard(FakeSession(ready=False), {111: U1})
    run_speech(g, clk, 111, 12, lambda i: fake_encrypt(U1, OPUS))
    assert g.needs_rejoin and g.rejoin_reason.startswith("no_delivery")


def test_a_ssrc_that_is_never_mapped_is_flagged():
    g, clk = guard(FakeSession(), {})
    run_speech(g, clk, 111, 12, lambda i: fake_encrypt(U1, OPUS))
    assert g.needs_rejoin and g.rejoin_reason.startswith("no_delivery")


def test_a_handshake_that_completes_in_a_few_seconds_is_not_flagged():
    sess = FakeSession(ready=False)
    g, clk = guard(sess, {111: U1})
    for sec in range(12):
        if sec == 3:
            sess.ready = True  # the MLS welcome arrived after 3 s
        run_speech(g, clk, 111, 1, lambda i: fake_encrypt(U1, OPUS))
    assert not g.needs_rejoin


def test_people_who_only_send_silence_frames_never_make_a_no_delivery_flag():
    g, clk = guard(FakeSession(ready=False), {111: U1})
    run_speech(g, clk, 111, 12, lambda i: b"\xf8\xff\xfe")
    assert not g.needs_rejoin


def test_frames_of_users_we_ignore_are_not_expected_to_be_delivered():
    clk = Clock()
    g = DaveGuard(state_provider=lambda: (FakeSession(), 1), id_for_ssrc={111: 4242}.get, own_user_id=BOT,
                  allow_user=lambda uid: False, clock=clk)
    run_speech(g, clk, 111, 12, lambda i: fake_encrypt(4242, OPUS))
    assert not g.needs_rejoin


# ------------------------------------------------------------------ her own speaking op

def test_her_own_speaking_ops_cannot_trigger_silent_stop():
    g, clk = guard(FakeSession(), {555: BOT})
    for _ in range(3):
        g.note_speaking(BOT, 555, 1)  # the SFU never sends her audio back
        clk.advance(4.0)
        g.tick()
        g.note_speaking(BOT, 555, 0)
        clk.advance(5.0)
    assert not g.needs_rejoin and g.totals.get("silent_speaking_ops", 0) == 0


# ------------------------------------------------------------------ the dead voice-websocket poller

class _Task:
    def __init__(self, done):
        self._d = done

    def done(self):
        return self._d


def test_a_dead_voice_websocket_poller_is_a_dead_receiver():
    vc = FakeVoiceClient(KEY)
    reader = AudioReader(CallbackSink(lambda *a: None), vc)
    vc._reader = reader
    reader.start()
    try:
        vc._connection._runner = _Task(False)
        assert reader._liveness() is None
        vc._connection._runner = _Task(True)  # discord.py's _poll_voice_ws ended with an exception
        assert "poller" in reader._liveness()
        reader.guard.tick()
        assert reader.guard.needs_rejoin and "receiver_dead" in reader.guard.rejoin_reason
        vc.connected = False  # reconnecting / disconnected on purpose: nothing is expected
        assert reader._liveness() is None
    finally:
        reader.stop()


# ------------------------------------------------------------------ RTP header layouts (Discord: CSRC + extension preamble are AAD)

def datagram(cc=0, ext_words=0, ext_elements=b"", payload=OPUS, ctr=1):
    b0 = 0x80 | (0x10 if ext_words else 0) | cc
    header = bytes([b0, 0x78]) + struct.pack(">HII", 7, 7 * 960, 4242)
    csrcs = b"".join(struct.pack(">I", 1000 + i) for i in range(cc))
    ext_pre = b"\xbe\xde" + struct.pack(">H", ext_words) if ext_words else b""
    aad = header + csrcs + ext_pre
    plain = (ext_elements.ljust(ext_words * 4, b"\x00") if ext_words else b"") + payload
    nonce = bytearray(24)
    nonce[:4] = struct.pack(">I", ctr)
    return aad + nacl.secret.Aead(KEY).encrypt(plain, aad, bytes(nonce)).ciphertext + bytes(nonce[:4])


@pytest.mark.parametrize("kw", [
    {"cc": 2},
    {"cc": 1, "ext_words": 1, "ext_elements": bytes([0x10, 0x55])},
    {"ext_words": 4, "ext_elements": bytes([0x10, 0x55]), "payload": b"\xf8\xff\xfe"},  # more words than elements
    {"ext_words": 3, "ext_elements": bytes([0x10, 0x55]), "payload": b"\x00\x00\x00"},
])
def test_every_legal_rtp_header_layout_decrypts(kw):
    p = rtp.decode_rtp(datagram(**kw))
    assert PacketDecryptor(MODE, KEY).decrypt_rtp(p) == kw.get("payload", OPUS)


# ------------------------------------------------------------------ the edges of the no_delivery rule

def test_one_speaker_stuck_while_another_is_heard_is_not_a_dead_receiver():
    # The rule is "nothing at all reaches the decoder": a call where someone is heard is working, and the
    # stuck speaker shows in the per-user counters instead (not_ready, unmapped_expired_by_ssrc)
    clk = Clock()
    g = DaveGuard(state_provider=lambda: (FakeSession(), 1), id_for_ssrc={111: U1}.get, own_user_id=BOT, clock=clk)
    seq = 0
    for _ in range(12):
        for _ in range(50):
            g.admit(FakeRTP(111, seq, fake_encrypt(U1, OPUS)))      # heard
            g.admit(FakeRTP(222, seq, fake_encrypt(2002, OPUS)))    # never mapped
            seq += 1
            clk.advance(0.02)
        g.tick()
    assert not g.needs_rejoin
    assert g.snapshot()["users"][str(U1)]["ok"] == 600 and g.totals["held_expired"] > 0


def test_a_deafened_receiver_expects_nothing():
    g, clk = guard(FakeSession(ready=False), {111: U1})
    g.expect_audio = False
    run_speech(g, clk, 111, 12, lambda i: fake_encrypt(U1, OPUS))
    assert not g.needs_rejoin


def test_a_mapping_that_arrives_inside_the_hold_is_not_a_stuck_path():
    # 0.6 s of an utterance waits for its SSRC mapping, then everything flows: held frames count as 'in' once
    # and as 'out' when released, so nothing is flagged however long the call runs afterwards
    mapping = {}
    g, clk = guard(FakeSession(), mapping)
    seq = 0
    for i in range(30):
        g.admit(FakeRTP(111, seq, fake_encrypt(U1, OPUS)))
        seq += 1
        clk.advance(0.02)
    mapping[111] = U1
    g.on_mapping(111, U1)
    for sec in range(12):
        for _ in range(50):
            g.admit(FakeRTP(111, seq, fake_encrypt(U1, OPUS)))
            seq += 1
            clk.advance(0.02)
        g.tick()
    assert not g.needs_rejoin and g.snapshot()["users"][str(U1)]["unmapped"] == 30


def test_a_stuck_path_that_clears_after_the_flag_stays_flagged_until_reset():
    # needs_rejoin is sticky by design (the owner decides): the rule must not un-flag by itself
    sess = FakeSession(ready=False)
    g, clk = guard(sess, {111: U1})
    run_speech(g, clk, 111, 10, lambda i: fake_encrypt(U1, OPUS))
    assert g.needs_rejoin and g.rejoin_reason.startswith("no_delivery")
    sess.ready = True
    run_speech(g, clk, 111, 10, lambda i: fake_encrypt(U1, OPUS))
    assert g.needs_rejoin
    g.reset_rejoin()
    assert not g.needs_rejoin


def test_the_no_delivery_numbers_are_in_the_reason_so_the_stats_file_explains_itself():
    g, clk = guard(FakeSession(ready=False), {111: U1})
    run_speech(g, clk, 111, 12, lambda i: fake_encrypt(U1, OPUS))
    assert "speech frames" in g.rejoin_reason and "not_ready" in g.rejoin_reason


def test_her_own_frames_and_her_own_speaking_op_never_count_as_speech_in():
    clk = Clock()
    g = DaveGuard(state_provider=lambda: (FakeSession(ready=False), 1), id_for_ssrc={555: BOT}.get, own_user_id=BOT, clock=clk)
    for sec in range(12):
        for i in range(50):
            g.admit(FakeRTP(555, sec * 50 + i, fake_encrypt(BOT, OPUS)))
            clk.advance(0.02)
        g.tick()
    assert not g.needs_rejoin and g.totals["self_frames"] == 600


# ------------------------------------------------------------------ the drift check covers what the fixes lean on

def test_the_real_private_api_check_is_clean_and_covers_the_poller_task_and_the_modes():
    from astra_voice.recv.apicheck import check_private_apis
    r = check_private_apis()
    assert r["ok"], r["failed"]
    names = [c[0] for c in r["checks"]]
    assert any("_runner" in n for n in names)
    assert any("every mode discord.py can negotiate" in n for n in names)
    assert any("VoiceClient.mode / .secret_key" in n for n in names)
    assert r["version_drift"] == {}                      # the venv is the pinned one


def test_a_mode_discordpy_could_negotiate_that_we_cannot_decrypt_is_named_before_any_connection(monkeypatch):
    import discord
    from astra_voice.recv.apicheck import check_private_apis
    monkeypatch.setattr(discord.VoiceClient, "supported_modes",
                        tuple(discord.VoiceClient.supported_modes) + ("aead_aes256_gcm_rtpsize",))
    r = check_private_apis()
    assert not r["ok"] and any("every mode" in n for n in r["failed"])
    detail = [c[2] for c in r["checks"] if "every mode" in c[0]][0]
    assert "aead_aes256_gcm_rtpsize" in detail


def test_a_version_drift_is_printed_by_the_check_not_hidden():
    from astra_voice.check import check
    import io
    import contextlib
    api = lambda: {"ok": True, "checks": [("x", True, "")], "failed": [], "version_drift": {"discord.py": ("2.8.0", "2.7.1")}}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        check(["--check"], api_check=api)
    assert "versions differ from the tested ones: discord.py 2.8.0 (tested 2.7.1)" in buf.getvalue()


def test_plaintext_frames_that_are_decoded_count_as_delivered_so_the_plaintext_phase_is_not_a_dead_path():
    # a call that is still in its passthrough phase (frames without the DAVE trailer, decoded as plain Opus)
    # delivers audio; the rule must read that as working, however long the phase lasts
    g, clk = guard(FakeSession(ready=False), {111: U1})
    run_speech(g, clk, 111, 15, lambda i: OPUS)
    assert not g.needs_rejoin
    assert g.snapshot()["users"][str(U1)]["plain"] == 750


def test_silence_frames_of_an_unmapped_ssrc_are_not_speech_that_should_have_been_delivered():
    # a client that stays in the channel sends the 3-byte silence frame; if its SSRC is never mapped (a muted
    # listener, a bot) there is no speech and nothing to deliver, so no stuck-path flag
    g, clk = guard(FakeSession(), {})
    run_speech(g, clk, 111, 12, lambda i: b"\xf8\xff\xfe")
    assert not g.needs_rejoin and g.totals["silence_unmapped"] == 600


# ------------------------------------------------------------------ the speaking timer thread always ends

def test_a_speaking_timer_whose_stop_pulse_was_lost_still_ends():
    # SpeakingTimer's stop signal is a PULSE (Event.set(); clear()).  A pulse that arrives while the thread is
    # between two waits is lost, and upstream's untimed wait() then blocked for good.  Here the pulse is never
    # sent at all (the worst case of a lost one): the end flag alone must end the thread within its idle wake-up.
    from astra_voice.recv.reader import SpeakingTimer
    vc = FakeVoiceClient(KEY)
    t = SpeakingTimer(types.SimpleNamespace(voice_client=vc))
    before = threading.active_count()
    t.start()
    time.sleep(0.1)
    assert t.is_alive() and threading.active_count() == before + 1
    t._end_thread.set()
    t.join(3.0)
    assert not t.is_alive()


def test_a_speaking_timer_that_is_stopped_the_normal_way_ends_at_once_and_still_reports_who_spoke():
    from astra_voice.recv.reader import SpeakingTimer
    vc = FakeVoiceClient(KEY)
    vc._ssrc_to_id[111] = U1
    got = []
    vc.dispatch_sink = lambda event, *a: got.append((event, a))
    t = SpeakingTimer(types.SimpleNamespace(voice_client=vc))
    vc.guild.get_member = lambda uid: None
    t.start()
    t.notify(111)                                              # a packet of SSRC 111 arrived: speaking start
    deadline = time.time() + 3.0
    while time.time() < deadline and not [e for e, _a in got if e == "voice_member_speaking_stop"]:
        time.sleep(0.02)
    kinds = [e for e, _a in got]
    assert "voice_member_speaking_start" in kinds and "voice_member_speaking_stop" in kinds
    t0 = time.time()
    t.stop()
    t.join(3.0)
    assert not t.is_alive() and time.time() - t0 < 1.5


@pytest.mark.parametrize("cache", [{}, {111: 1.0}])
def test_a_speaking_timer_parked_in_either_idle_wait_ends_without_a_pulse(cache):
    # past the first wait the thread sits in one of two more: no ssrc known at all ({}), or an ssrc known but
    # nobody speaking ({111: 1.0}).  An end flag with no pulse must reach it from both.
    from astra_voice.recv.reader import SpeakingTimer
    vc = FakeVoiceClient(KEY)
    t = SpeakingTimer(types.SimpleNamespace(voice_client=vc))
    t._IDLE_WAKE_S = 0.1                       # the real value is 1 s; the logic is the same, the test is faster
    t.speaking_cache = dict(cache)
    t.last_speaking_state = {k: False for k in cache}
    t.start()
    time.sleep(0.5)                            # several idle wake-ups: it is parked in the later waits now
    assert t.is_alive()
    t._end_thread.set()
    t.join(2.0)
    assert not t.is_alive()
