# -*- coding: utf-8 -*-
"""dave_guard against REAL davey sessions in a real MLS group (the offline simulator of dave_sim.py).

Frames are encrypted by one davey session and decrypted by another one through the guard, with
real libopus frames, real AES-GCM, real epoch changes: the calls the receive path makes live.
"""
import random

import davey
import pytest

from astra_voice.recv.dave_guard import DAVE_MARKER, OPUS_SILENCE, DaveGuard, GuardConfig
from astra_voice.tests.dave_sim import DaveGroup, ExternalSender, Reader, ecdsa_sign, ecdsa_verify, public_key, sign_content
from astra_voice.tests.recv_helpers import Clock, FakeRTP, dominant_hz, real_opus_frames

BOT, U1, U2, U3 = 9000, 1001, 1002, 1003
AUDIO = davey.MediaType.audio


@pytest.fixture()
def group():
    g = DaveGroup()
    g.add_member(BOT)  # the founder: a pending group of one, as when the bot joins an empty channel
    g.add_member(U1)
    g.add_member(U2)
    return g


def guard_for(group, mapping, **cfg):
    clk = Clock()
    delivered = []
    g = DaveGuard(
        state_provider=lambda: (group.sessions[BOT], 1),
        id_for_ssrc=mapping.get,
        own_user_id=BOT,
        deliver=delivered.append,
        clock=clk,
        config=GuardConfig(**cfg),
    )
    return g, clk, delivered


# ------------------------------------------------------------------ the simulator itself

def test_the_simulator_forms_a_real_group_of_three(group):
    assert all(s.ready for s in group.sessions.values())
    assert sorted(group.session(BOT).get_user_ids()) == sorted(str(u) for u in (BOT, U1, U2))
    assert group.session(U1).epoch == group.session(U2).epoch == group.session(BOT).epoch


def test_davey_rejects_a_proposal_that_our_server_did_not_sign():
    """Proves the simulator's signature really is checked: flip one bit and davey refuses it."""
    srv = ExternalSender()
    s = davey.DaveSession(1, BOT, 927310423890473011)
    s.set_external_sender(srv.data)
    kp = davey.DaveSession(1, U1, 927310423890473011)
    kp.set_external_sender(srv.data)
    good = srv.add_proposals(927310423890473011, 0, [kp.get_serialized_key_package()])
    bad = bytearray(good)
    bad[-5] ^= 0x01  # inside the external sender's signature
    s.get_serialized_key_package()
    with pytest.raises(Exception):
        s.process_proposals(davey.ProposalsOperationType.append, bytes(bad))
    s.process_proposals(davey.ProposalsOperationType.append, good)  # the untouched one is accepted


def test_ecdsa_sign_verify_roundtrip_and_tamper():
    d = 0xC0FFEE1234567890
    pub = public_key(d)
    sig = ecdsa_sign(d, b"hello")
    assert ecdsa_verify(pub, b"hello", sig)
    assert not ecdsa_verify(pub, b"hellp", sig)
    assert not ecdsa_verify(public_key(d + 1), b"hello", sig)


# davey's own test suite (davey-python/test/test_session.py, MIT, Snazzah) carries one canned
# Add proposal signed by a fixed external sender.  If OUR reading of the MLS framing (the
# FramedContentTBS layout and the label) were wrong, its signature would not verify here.
_CANNED_SENDER = bytes.fromhex(
    "404104ca1a2b102501d0672bd45ed74ffb83e078b2ba5b12c3f69fad56f083b6a35fc989c6736b5852b5aecdfcdf206e"
    "156d3d1dba8e3e5b2f89fc0c16f11614e84e4a00010100"
)
_CANNED_PROPOSALS = bytes.fromhex(
    "41f000010001080cde77eadc823033000000000000000002000000000002000100010002404104a61acd34ff0548e6f7"
    "67cc4df9619b51ba5814d52ee558284fc554405768e9e741ba32276414941b7c0190dcb5dfc3349a168f1247ecbdf6fc"
    "69f3eecab3765d404104f44da24e5aa9f73796fa38be115556e6b7d4f6ba55d2ecc3f1b9d198af6237e3fc8fc635996b"
    "6c76e77b4acace33f5cfd745ad0d540dd6f03f0da85c82e14714404104e7793985ed074af49568b53cf2e3974688279f"
    "02ee8d7c7df099ce3c7a1a28e747f59a7c7c23e9ef4f7815fb3469f39ea124f8b76712c41b763a55b867e6b48b000108"
    "02333999400200000200010200020000020001010000000000000000ffffffffffffffff0040483046022100d874dc77"
    "7d4ede7e6d3374f737bc1394ac0ffd0635abdc9d02b3e359e059466a022100e62e97aefd5c6b32ff0ac5c5159dbe94f6"
    "f5a01bd0dd14a9dcc4d1e6248972ac004047304502205168abdf8d83a48daf8d5960afb305022de707c7496087feb430"
    "04c9fd2be5e80221008312a6f6df1ff593671a39f9966f6d1caef43e0c6d53c74300ba089ceeecfbf440473045022100"
    "cdbe804ba06a9be17615fe3c7f9055f31a6d0ea9402dd9fda6d109e9a3cb632b022067409e59f6b7f0a3eddd330a092a"
    "6c13d99d12abaebe0d6d40a0dae435c2a7a2"
)


def test_our_framing_matches_davey_canned_signature():
    r = Reader(_CANNED_PROPOSALS)
    r.varint()
    r.u16(), r.u16()  # version, wire_format
    content_start = r.i
    r.opaque(), r.u64(), r.u8(), r.u32(), r.opaque(), r.u8(), r.u16()  # group_id .. proposal_type
    r.u16(), r.u16(), r.opaque(), r.opaque(), r.opaque(), r.u16(), r.opaque()  # key package head
    [r.opaque() for _ in range(5)]  # capabilities
    r.u8(), r.u64(), r.u64(), r.opaque(), r.opaque(), r.opaque(), r.opaque()  # source, lifetime, ext, sigs
    content_end = r.i
    sig = r.opaque()
    pub = Reader(_CANNED_SENDER).opaque()
    tbs = (1).to_bytes(2, "big") + (1).to_bytes(2, "big") + _CANNED_PROPOSALS[content_start:content_end]
    assert ecdsa_verify(pub, sign_content("FramedContentTBS", tbs), sig)


# ------------------------------------------------------------------ the guard on real ciphertext

def test_real_frames_decrypt_to_the_original_opus_and_decode_to_the_right_tone(group):
    from discord import opus

    u1 = group.session(U1)
    plain = real_opus_frames(25, freq=440.0)
    g, clk, _ = guard_for(group, {111: U1})
    dec = opus.Decoder()
    pcm = b""
    for i, f in enumerate(plain):
        ct = u1.encrypt_opus(f)
        assert ct.endswith(DAVE_MARKER) and ct != f  # really encrypted
        out = g.admit(FakeRTP(111, i, ct))
        assert len(out) == 1 and out[0].decrypted_data == f and not out[0].substituted
        pcm += dec.decode(out[0].decrypted_data, fec=False)
        clk.advance(0.02)
    assert 420 <= dominant_hz(pcm[len(pcm) // 4:]) <= 460
    u = g.snapshot()["users"][str(U1)]
    assert (u["ok"], u["fail"]) == (25, 0)


def test_the_original_bug_ciphertext_through_libopus_is_not_the_tone(group):
    """What every un-patched receiver did: hand the E2EE ciphertext to the Opus decoder."""
    from discord import opus

    f = real_opus_frames(1)[0]
    ct = group.session(U1).encrypt_opus(f)
    dec = opus.Decoder()
    try:
        pcm = b"".join(dec.decode(ct, fec=False) for _ in range(10))
    except Exception:
        return  # "corrupted stream": the failure the upstream issues report
    assert dominant_hz(pcm) is not None  # or garbled noise: either way it is not the 440 Hz tone
    assert not (420 <= dominant_hz(pcm) <= 460)


def test_two_speakers_are_decrypted_for_the_right_users(group):
    g, clk, _ = guard_for(group, {111: U1, 222: U2})
    f1, f2 = real_opus_frames(10, 440.0), real_opus_frames(10, 880.0)
    for i in range(10):
        a = g.admit(FakeRTP(111, i, group.session(U1).encrypt_opus(f1[i])))
        b = g.admit(FakeRTP(222, i, group.session(U2).encrypt_opus(f2[i])))
        assert a[0].decrypted_data == f1[i] and b[0].decrypted_data == f2[i]
    snap = g.snapshot()["users"]
    assert snap[str(U1)]["ok"] == 10 and snap[str(U2)]["ok"] == 10


def test_a_wrong_ssrc_mapping_fails_instead_of_misattributing(group):
    g, *_ = guard_for(group, {111: U1, 222: U1})  # U2's SSRC wrongly mapped to U1
    f = real_opus_frames(1)[0]
    out = g.admit(FakeRTP(222, 0, group.session(U2).encrypt_opus(f)))
    assert out[0].substituted and out[0].decrypted_data == OPUS_SILENCE
    assert g.snapshot()["users"][str(U1)]["fail_reasons"] == {"no_valid_cryptor": 1}


def test_reordered_frames_decrypt_once_the_first_one_has_set_davey_baseline(group):
    u1 = group.session(U1)
    frames = real_opus_frames(30)
    cts = [u1.encrypt_opus(f) for f in frames]
    g, *_ = guard_for(group, {111: U1})
    assert g.admit(FakeRTP(111, 0, cts[0]))[0].decrypted_data == frames[0]
    order = list(range(1, 30))
    random.Random(5).shuffle(order)
    for i in order:  # any order after the first: every nonce is newer or in davey's "skipped" list
        out = g.admit(FakeRTP(111, i, cts[i]))
        assert out and not out[0].substituted and out[0].decrypted_data == frames[i]


def test_a_duplicate_rtp_packet_is_dropped_before_decrypt_not_counted_as_a_failure(group):
    # davey refuses a nonce it has already processed (replay protection); without the dedupe a
    # duplicate would become a counted failure plus an extra silence frame with the same sequence
    u1 = group.session(U1)
    f = real_opus_frames(1)[0]
    ct = u1.encrypt_opus(f)
    g, *_ = guard_for(group, {111: U1})
    assert len(g.admit(FakeRTP(111, 7, ct))) == 1
    assert g.admit(FakeRTP(111, 7, ct)) == []
    snap = g.snapshot()
    assert snap["totals"]["duplicates"] == 1 and snap["users"][str(U1)]["fail"] == 0
    st = group.session(BOT).get_decryption_stats(U1)
    assert st.successes == 1 and st.failures == 0  # davey was asked once (attempts counts cipher managers tried)


def test_davey_refuses_a_replayed_frame_which_is_why_the_guard_dedupes(group):
    u1, bot = group.session(U1), group.session(BOT)
    ct = u1.encrypt_opus(real_opus_frames(1)[0])
    assert bot.decrypt(U1, AUDIO, ct)
    with pytest.raises(ValueError, match="NoValidCryptorFound"):
        bot.decrypt(U1, AUDIO, ct)


def test_a_frame_older_than_the_first_one_davey_saw_is_refused_known_limit(group):
    """Documented limit of decrypting before the jitter buffer: reordering at the VERY start of a
    stream loses the earlier frames.  If davey ever relaxes this the test will say so."""
    u1 = group.session(U1)
    frames = real_opus_frames(6)
    cts = [u1.encrypt_opus(f) for f in frames]
    g, *_ = guard_for(group, {111: U1})
    results = []
    for i in (3, 0, 1, 2, 4, 5):  # frame 3 happens to arrive first
        out = g.admit(FakeRTP(111, i, cts[i]))
        results.append(bool(out) and not out[0].substituted)
    assert results == [True, False, False, False, True, True]


def test_held_frames_are_decrypted_before_a_newer_frame_of_the_same_ssrc(group):
    """The ordering the flow lock protects: on_mapping (event loop) vs admit (socket thread)."""
    u1 = group.session(U1)
    frames = real_opus_frames(6)
    cts = [u1.encrypt_opus(f) for f in frames]
    mapping = {}
    g, clk, delivered = guard_for(group, mapping)
    for i in range(3):
        g.admit(FakeRTP(111, i, cts[i]))  # held
    mapping[111] = U1
    out = g.admit(FakeRTP(111, 3, cts[3]))  # the lazy release path: older frames first
    assert [o.decrypted_data for o in out] == frames[:4]
    g.on_mapping(111, U1)  # nothing left to release
    assert delivered == []


def test_frames_from_before_an_epoch_change_still_decrypt_after_it(group):
    u1 = group.session(U1)
    f = real_opus_frames(1)[0]
    old = u1.encrypt_opus(f)
    epoch0 = group.session(BOT).epoch
    group.add_member(U3)  # a commit: a new epoch for everybody
    assert group.session(BOT).epoch == epoch0 + 1
    g, *_ = guard_for(group, {111: U1, 333: U3})
    out = g.admit(FakeRTP(111, 0, old))  # in flight across the transition
    assert out[0].decrypted_data == f and not out[0].substituted
    new = u1.encrypt_opus(f)
    assert g.admit(FakeRTP(111, 1, new))[0].decrypted_data == f
    f3 = real_opus_frames(1, 600.0)[0]
    assert g.admit(FakeRTP(333, 0, group.session(U3).encrypt_opus(f3)))[0].decrypted_data == f3


def test_a_member_who_is_not_in_the_group_is_no_decryptor(group):
    g, *_ = guard_for(group, {777: 4242})
    ct = group.session(U1).encrypt_opus(real_opus_frames(1)[0])
    out = g.admit(FakeRTP(777, 0, ct))
    assert out[0].substituted
    assert g.snapshot()["users"]["4242"]["fail_reasons"] == {"no_decryptor": 1}


def test_silence_frame_passes_a_real_session_untouched(group):
    g, *_ = guard_for(group, {111: U1})
    out = g.admit(FakeRTP(111, 0, OPUS_SILENCE))
    assert out[0].decrypted_data == OPUS_SILENCE
    st = group.session(BOT).get_decryption_stats(U1)
    assert st.attempts == 0  # the guard never even asked davey


def test_plaintext_with_a_real_session_default_policy_accepts_it(group):
    f = real_opus_frames(1)[0]
    g, *_ = guard_for(group, {111: U1})
    out = g.admit(FakeRTP(111, 0, f))  # no DAVE trailer
    assert out[0].decrypted_data == f
    assert g.snapshot()["users"][str(U1)]["plain"] == 1
    assert group.session(BOT).get_decryption_stats(U1).attempts == 0


def test_plaintext_with_policy_davey_is_refused_unless_passthrough_is_on(group):
    f = real_opus_frames(1)[0]
    g, *_ = guard_for(group, {111: U1}, plaintext="davey")
    assert g.admit(FakeRTP(111, 0, f))[0].substituted
    assert g.snapshot()["users"][str(U1)]["fail_reasons"] == {"unencrypted": 1}
    group.session(BOT).set_passthrough_mode(True, 10)
    out = g.admit(FakeRTP(111, 1, f))
    assert out[0].decrypted_data == f and not out[0].substituted  # davey passed it through


def test_rtp_padding_after_the_dave_trailer_has_to_be_stripped(group):
    f = real_opus_frames(1)[0]
    ct = group.session(U1).encrypt_opus(f)
    padded = ct + b"\x00\x00\x00\x04"  # RTP padding: P bit, last octet = 4
    # without the strip davey does not even see the DAVE trailer
    with pytest.raises(Exception):
        group.session(BOT).decrypt(U1, AUDIO, padded)
    g, *_ = guard_for(group, {111: U1})
    out = g.admit(FakeRTP(111, 0, padded, padding=True))
    assert out[0].decrypted_data == f


def test_the_bot_cannot_decrypt_its_own_frames_so_the_guard_drops_them(group):
    """Experiment 1 pinned: davey creates no decryptor for the local user."""
    bot = group.session(BOT)
    ct = bot.encrypt_opus(real_opus_frames(1)[0])
    with pytest.raises(ValueError, match="NoDecryptorForUser"):
        bot.decrypt(BOT, AUDIO, ct)
    g, *_ = guard_for(group, {5: BOT})
    assert g.admit(FakeRTP(5, 0, ct)) == [] and g.totals["self_frames"] == 1


def test_a_session_that_is_not_ready_yet_drops_instead_of_decoding_ciphertext():
    lonely = DaveGroup()
    lonely.add_member(BOT)  # a group of one: pending, not ready
    other = DaveGroup()
    other.add_member(BOT)
    other.add_member(U1)
    ct = other.session(U1).encrypt_opus(real_opus_frames(1)[0])
    clk = Clock()
    g = DaveGuard(state_provider=lambda: (lonely.session(BOT), 1), id_for_ssrc={111: U1}.get, own_user_id=BOT, clock=clk)
    assert g.admit(FakeRTP(111, 0, ct)) == []
    assert g.snapshot()["users"][str(U1)]["not_ready"] == 1


def test_held_real_ciphertext_is_released_and_decrypts_once_the_mapping_arrives(group):
    u1 = group.session(U1)
    frames = real_opus_frames(5)
    mapping = {}
    g, clk, delivered = guard_for(group, mapping)
    for i, f in enumerate(frames):
        assert g.admit(FakeRTP(111, i, u1.encrypt_opus(f))) == []
        clk.advance(0.02)
    assert group.session(BOT).get_decryption_stats(U1).attempts == 0  # nothing was decrypted early
    mapping[111] = U1
    g.on_mapping(111, U1)
    assert [d.decrypted_data for d in delivered] == frames


def test_decryption_counters_of_davey_agree_with_the_guard(group):
    g, *_ = guard_for(group, {111: U1})
    u1 = group.session(U1)
    for i, f in enumerate(real_opus_frames(12)):
        g.admit(FakeRTP(111, i, u1.encrypt_opus(f)))
    st = group.session(BOT).get_decryption_stats(U1)
    assert st.successes == 12 and st.failures == 0
    assert g.snapshot()["users"][str(U1)]["ok"] == 12
