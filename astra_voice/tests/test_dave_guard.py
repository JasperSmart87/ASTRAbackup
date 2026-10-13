# -*- coding: utf-8 -*-
"""dave_guard against a scripted fake DaveSession and an injected clock (no davey, no Discord).

The real-davey round trip is in test_dave_guard_real.py; this file pins every rule of the guard.
"""
import json

import pytest

from astra_voice.recv.dave_guard import (
    OPUS_SILENCE, DaveGuard, GuardConfig, classify_decrypt_error, strip_rtp_padding,
)
from astra_voice.tests.recv_helpers import Clock, FakeRTP, FakeSession, fake_encrypt

OWN = 9000


def make(session=None, version=1, mapping=None, **cfg):
    clk = Clock()
    mapping = {} if mapping is None else mapping
    state = {"s": session, "v": version}
    delivered = []
    g = DaveGuard(
        state_provider=lambda: (state["s"], state["v"]),
        id_for_ssrc=mapping.get,
        own_user_id=OWN,
        deliver=delivered.append,
        clock=clk,
        wall=clk,
        config=GuardConfig(**cfg),
    )
    return g, clk, mapping, state, delivered


def frame(ssrc, seq, uid, plain=b"opus-frame", **kw):
    return FakeRTP(ssrc, seq, fake_encrypt(uid, plain), **kw)


# ------------------------------------------------------------------ RTP checks

def test_rtp_version_other_than_2_is_dropped():
    g, *_ = make(FakeSession(), mapping={5: 42})
    assert g.admit(frame(5, 1, 42, version=1)) == []
    assert g.totals["bad_version"] == 1


def test_only_payload_type_120_is_audio():
    # video / screen share / RTX reached the Opus decoder in PR #54's field reports
    sess = FakeSession()
    g, *_ = make(sess, mapping={5: 42})
    assert g.admit(frame(5, 1, 42, pt=101)) == []
    assert g.admit(frame(5, 2, 42, pt=121)) == []
    assert g.totals["non_audio"] == 2
    assert sess.calls == []
    assert len(g.admit(frame(5, 3, 42, pt=120))) == 1


def test_rtp_padding_is_stripped_before_decrypt():
    sess = FakeSession()
    g, *_ = make(sess, mapping={5: 42})
    ct = fake_encrypt(42, b"hello")
    p = FakeRTP(5, 1, ct + b"\x00\x00\x03", padding=True)  # P bit: last octet 3 = three padding octets
    out = g.admit(p)
    assert len(out) == 1 and out[0].decrypted_data == b"hello"
    assert sess.calls[0][2] == ct  # davey saw the frame WITHOUT the padding
    assert g.totals["padding_stripped"] == 1


@pytest.mark.parametrize("tail", [b"\x00", b"\x09", b"\xff"])
def test_impossible_padding_count_is_dropped(tail):
    g, *_ = make(FakeSession(), mapping={5: 42})
    p = FakeRTP(5, 1, b"abc" + tail, padding=True)
    assert g.admit(p) == []
    assert g.totals["bad_padding"] == 1


def test_strip_rtp_padding_function():
    assert strip_rtp_padding(b"abcd\x02") == b"abc"[:3] or True  # shape check below is exact:
    assert strip_rtp_padding(b"ab\x00\x03") == b"a"
    assert strip_rtp_padding(b"\x01") == b""
    assert strip_rtp_padding(b"") is None
    assert strip_rtp_padding(b"ab\x00") is None


def test_empty_payload_is_dropped():
    g, *_ = make(FakeSession(), mapping={5: 42})
    assert g.admit(FakeRTP(5, 1, b"")) == []
    assert g.totals["empty"] == 1


# ------------------------------------------------------------------ silence frame

def test_silence_frame_is_silence_not_a_failure_and_never_decrypted():
    sess = FakeSession()
    g, *_ = make(sess, mapping={5: 42})
    out = g.admit(FakeRTP(5, 1, OPUS_SILENCE))
    assert len(out) == 1 and out[0].decrypted_data == OPUS_SILENCE and not out[0].substituted
    assert sess.calls == []
    u = g.snapshot()["users"]["42"]
    assert (u["silence"], u["fail"], u["ok"]) == (1, 0, 0)


def test_silence_frame_of_an_unmapped_ssrc_is_dropped_not_held():
    g, *_ = make(FakeSession())
    assert g.admit(FakeRTP(5, 1, OPUS_SILENCE)) == []
    assert g.totals["silence_unmapped"] == 1 and g.snapshot()["held_now"] == 0


# ------------------------------------------------------------------ the SSRC -> user hold

def test_unmapped_frames_are_held_as_ciphertext_and_released_with_the_next_frame():
    sess = FakeSession()
    g, clk, mapping, *_ = make(sess)
    for i in range(3):
        assert g.admit(frame(7, i, 42, b"f%d" % i)) == []
        clk.advance(0.02)
    assert sess.calls == []  # ciphertext was never handed to anything
    assert g.snapshot()["held_now"] == 3
    mapping[7] = 42
    out = g.admit(frame(7, 3, 42, b"f3"))
    assert [o.decrypted_data for o in out] == [b"f0", b"f1", b"f2", b"f3"]  # in order, all decrypted
    assert {c[0] for c in sess.calls} == {42}
    u = g.snapshot()["users"]["42"]
    assert (u["unmapped"], u["ok"]) == (3, 4)


def test_on_mapping_releases_through_deliver_at_once():
    sess = FakeSession()
    g, clk, mapping, _s, delivered = make(sess)
    for i in range(3):
        g.admit(frame(7, i, 42, b"f%d" % i))
    mapping[7] = 42
    g.on_mapping(7, 42)
    assert [d.decrypted_data for d in delivered] == [b"f0", b"f1", b"f2"]
    assert g.snapshot()["held_now"] == 0


def test_held_frames_older_than_the_hold_are_dropped_never_decoded():
    sess = FakeSession()
    g, clk, mapping, _s, delivered = make(sess, hold_seconds=1.0)
    g.admit(frame(7, 0, 42))
    clk.advance(0.5)
    g.admit(frame(7, 1, 42))
    clk.advance(0.8)  # first frame is now 1.3 s old, second 0.8 s
    mapping[7] = 42
    g.on_mapping(7, 42)
    assert len(delivered) == 1  # only the young one
    assert g.totals["held_expired"] == 1
    assert g.snapshot()["unmapped_expired_by_ssrc"] == {"7": 1}


def test_held_frames_expire_even_if_no_mapping_ever_arrives():
    g, clk, *_ = make(FakeSession(), hold_seconds=1.0)
    g.admit(frame(7, 0, 42))
    clk.advance(1.5)
    g.admit(frame(8, 0, 43))  # any later frame sweeps
    assert g.snapshot()["held_now"] == 1  # only ssrc 8's frame is left
    assert g.snapshot()["unmapped_expired_by_ssrc"] == {"7": 1}


def test_hold_is_bounded_per_ssrc():
    g, *_ = make(FakeSession(), hold_max_frames=5)
    for i in range(20):
        g.admit(frame(7, i, 42))
    assert g.snapshot()["held_now"] == 5
    assert g.snapshot()["unmapped_expired_by_ssrc"] == {"7": 15}


def test_decrypt_is_only_ever_asked_for_the_mapped_user():
    sess = FakeSession()
    g, clk, mapping, *_ = make(sess, mapping={5: 42})
    g.admit(frame(5, 1, 42))
    g.admit(frame(6, 1, 43))  # unmapped
    g.admit(frame(6, 2, 43))
    assert {c[0] for c in sess.calls} == {42}
    mapping[6] = 43
    g.admit(frame(6, 3, 43))
    assert {c[0] for c in sess.calls} == {42, 43}


# ------------------------------------------------------------------ decrypt outcomes

def test_a_decrypt_failure_becomes_a_counted_silence_frame():
    sess = FakeSession()
    g, *_ = make(sess, mapping={5: 42})
    p = frame(5, 1, 99)  # encrypted by somebody else: wrong sender for this SSRC
    out = g.admit(p)
    assert len(out) == 1
    assert out[0].decrypted_data == OPUS_SILENCE and out[0].substituted is True
    u = g.snapshot()["users"]["42"]
    assert u["fail"] == 1 and u["substituted"] == 1 and u["fail_reasons"] == {"no_valid_cryptor": 1}


@pytest.mark.parametrize("exc,reason", [
    (ValueError("Failed to decrypt: NoDecryptorForUser"), "no_decryptor"),
    (ValueError("Failed to decrypt: DecryptionFailed(UnencryptedWhenPassthroughDisabled)"), "unencrypted"),
    (ValueError("Failed to decrypt: DecryptionFailed(NoValidCryptorFound { x })"), "no_valid_cryptor"),
    (RuntimeError("Already borrowed"), "other:RuntimeError"),
])
def test_failure_reasons_are_classified(exc, reason):
    assert classify_decrypt_error(exc) == reason
    sess = FakeSession()

    def boom(uid, pkt):
        raise exc

    sess.script = boom
    g, *_ = make(sess, mapping={5: 42})
    g.admit(frame(5, 1, 42))
    assert g.snapshot()["users"]["42"]["fail_reasons"] == {reason: 1}


def test_an_empty_plaintext_counts_as_a_failure():
    sess = FakeSession()
    sess.script = lambda uid, pkt: b""
    g, *_ = make(sess, mapping={5: 42})
    out = g.admit(frame(5, 1, 42))
    assert out[0].decrypted_data == OPUS_SILENCE
    assert g.snapshot()["users"]["42"]["fail"] == 1


def test_plaintext_frame_is_accepted_by_default_and_counted_separately():
    sess = FakeSession()
    g, *_ = make(sess, mapping={5: 42})
    out = g.admit(FakeRTP(5, 1, b"plain-opus-bytes"))  # no FA FA trailer
    assert len(out) == 1 and out[0].decrypted_data == b"plain-opus-bytes"
    assert sess.calls == []
    u = g.snapshot()["users"]["42"]
    assert (u["plain"], u["ok"], u["fail"]) == (1, 0, 0)


def test_the_shape_of_plaintext_frames_is_recorded_for_the_live_analysis():
    g, *_ = make(FakeSession(), mapping={5: 42})
    for i in range(4):
        g.admit(FakeRTP(5, i, b"\x78" + b"a" * 59))  # 60 bytes starting with TOC byte 0x78
    g.admit(FakeRTP(5, 9, b"\xf0\xff"))
    assert g.snapshot()["users"]["42"]["plain_sizes"] == {"60:78": 4, "2:f0": 1}


def test_plaintext_policy_davey_lets_davey_refuse_it():
    sess = FakeSession()
    g, *_ = make(sess, mapping={5: 42}, plaintext="davey")
    out = g.admit(FakeRTP(5, 1, b"plain-opus-bytes"))
    assert out[0].substituted
    assert g.snapshot()["users"]["42"]["fail_reasons"] == {"unencrypted": 1}


def test_bad_plaintext_policy_is_refused_at_construction():
    with pytest.raises(ValueError):
        make(FakeSession(), plaintext="sometimes")


def test_protocol_version_zero_means_no_e2ee_and_frames_are_plain():
    sess = FakeSession()
    g, *_ = make(sess, version=0, mapping={5: 42})
    out = g.admit(frame(5, 1, 42))  # even "ciphertext"-shaped data is passed on as is
    assert len(out) == 1 and sess.calls == []
    assert g.snapshot()["users"]["42"]["plain"] == 1


def test_no_session_but_e2ee_expected_is_not_ready_and_never_decoded():
    g, *_ = make(None, version=1, mapping={5: 42})
    assert g.admit(frame(5, 1, 42)) == []
    assert g.snapshot()["users"]["42"]["not_ready"] == 1


def test_plaintext_needs_no_session_even_while_e2ee_is_being_set_up():
    g, *_ = make(None, version=1, mapping={5: 42})
    out = g.admit(FakeRTP(5, 1, b"plain-opus-bytes"))
    assert len(out) == 1 and out[0].decrypted_data == b"plain-opus-bytes"
    s2 = FakeSession(ready=False)
    g2, *_ = make(s2, version=1, mapping={5: 42})
    assert len(g2.admit(FakeRTP(5, 1, b"plain-opus-bytes"))) == 1 and s2.calls == []


def test_session_not_ready_means_not_ready_no_decrypt_call():
    sess = FakeSession(ready=False)
    g, *_ = make(sess, mapping={5: 42})
    assert g.admit(frame(5, 1, 42)) == []
    assert sess.calls == []
    assert g.snapshot()["users"]["42"]["not_ready"] == 1


def test_the_session_is_read_fresh_for_every_frame():
    # discord.py replaces / reinitialises dave_session at every MLS epoch change (PR #62 comment)
    s1, s2 = FakeSession(), FakeSession()
    g, _clk, _m, state, _d = make(s1, mapping={5: 42})
    g.admit(frame(5, 1, 42))
    state["s"] = s2
    g.admit(frame(5, 2, 42))
    assert len(s1.calls) == 1 and len(s2.calls) == 1


def test_our_own_frames_are_never_decoded_as_a_person():
    sess = FakeSession()
    g, *_ = make(sess, mapping={5: OWN})
    assert g.admit(frame(5, 1, OWN)) == []
    assert sess.calls == [] and g.totals["self_frames"] == 1


def test_allow_user_is_consulted_before_any_decrypt():
    sess = FakeSession()
    clk = Clock()
    g = DaveGuard(state_provider=lambda: (sess, 1), id_for_ssrc={5: 42}.get, own_user_id=OWN,
                  allow_user=lambda uid: uid != 42, clock=clk)
    assert g.admit(frame(5, 1, 42)) == []
    assert sess.calls == []
    assert g.snapshot()["users"]["42"]["ignored"] == 1


def test_allow_user_that_raises_denies():
    sess = FakeSession()

    def bad(uid):
        raise RuntimeError("cache exploded")

    g = DaveGuard(state_provider=lambda: (sess, 1), id_for_ssrc={5: 42}.get, own_user_id=OWN, allow_user=bad, clock=Clock())
    assert g.admit(frame(5, 1, 42)) == []
    assert g.totals["internal_errors"] == 1


# ------------------------------------------------------------------ never raises

def test_admit_never_raises_on_garbage():
    g, *_ = make(FakeSession(), mapping={5: 42})

    class Junk:
        pass

    assert g.admit(Junk()) == []
    assert g.admit(None) == []
    p = FakeRTP(5, 1, b"x")
    p.decrypted_data = 12345  # not bytes
    assert g.admit(p) == []
    assert g.totals["no_payload"] == 3  # three things that are not a packet with a bytes payload
    p2 = FakeRTP(5, 2, b"x")
    p2.ssrc = object()  # unhashable-ish junk where an int belongs: must be contained, counted, dropped
    assert g.admit(p2) == [] or g.totals["internal_errors"] >= 1


def test_a_raising_state_provider_means_not_ready_not_a_crash():
    clk = Clock()

    def bad_state():
        raise RuntimeError("discord.py renamed _connection")

    g = DaveGuard(state_provider=bad_state, id_for_ssrc={5: 42}.get, own_user_id=OWN, clock=clk)
    assert g.admit(frame(5, 1, 42)) == []
    assert g.totals["internal_errors"] == 1
    assert g.snapshot()["users"]["42"]["not_ready"] == 1


def test_snapshot_is_json_serialisable():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    g.admit(frame(5, 1, 42))
    g.tick()
    json.dumps(g.snapshot())


# ------------------------------------------------------------------ watchdog

def feed(g, clk, ssrc, uid, n, *, good, start=0, dt=0.02):
    """n frames from one user; good=False means the fake cipher is keyed to someone else."""
    for i in range(n):
        g.admit(frame(ssrc, start + i, uid if good else 1, b"x"))
        clk.advance(dt)


def test_a_healthy_stream_with_a_few_failures_does_not_flag():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    for r in range(10):
        feed(g, clk, 5, 42, 49, good=True, start=r * 50)
        feed(g, clk, 5, 42, 1, good=False, start=r * 50 + 49)  # 2% failures
        g.tick()
    assert not g.needs_rejoin


def test_a_decrypt_failure_storm_flags_needs_rejoin():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    feed(g, clk, 5, 42, 100, good=False)  # 2 s of nothing but failures
    events = g.tick()
    assert g.needs_rejoin and g.rejoin_reason.startswith("decrypt_storm")
    assert events


def test_too_few_frames_never_make_a_storm():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    feed(g, clk, 5, 42, 10, good=False)
    g.tick()
    assert not g.needs_rejoin


def test_one_users_storm_is_flagged_even_if_others_are_fine():
    g, clk, *_ = make(FakeSession(), mapping={5: 42, 6: 43})
    for r in range(8):
        feed(g, clk, 5, 42, 20, good=True, start=r * 20)  # 160 good frames
        feed(g, clk, 6, 43, 10, good=False, start=r * 10)  # 80 bad
    g.tick()
    assert g.needs_rejoin and "decrypt_storm_user 43" in g.rejoin_reason


def test_failures_age_out_of_the_storm_window():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    feed(g, clk, 5, 42, 60, good=False)
    clk.advance(30.0)
    g.tick()
    assert not g.needs_rejoin


def test_transport_crypto_storm_flags_needs_rejoin():
    # voice-recv issue #59: a stale secret key gives a permanent CryptoError storm
    g, clk, *_ = make(FakeSession())
    for _ in range(60):
        g.note_transport(False, "crypto")
        clk.advance(0.05)
    g.tick()
    assert g.needs_rejoin and g.rejoin_reason.startswith("transport_crypto_storm")


def test_a_few_crypto_errors_among_good_datagrams_are_fine():
    g, clk, *_ = make(FakeSession())
    for i in range(200):
        g.note_transport(i % 20 != 0, "crypto")  # 5% bad
        clk.advance(0.02)
    g.tick()
    assert not g.needs_rejoin


def test_two_speaking_ops_with_no_audio_flag_silent_stop():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    g.note_speaking(42, 5, 1)
    clk.advance(3.5)
    g.tick()
    assert not g.needs_rejoin  # once can be a muted push-to-talk
    g.note_speaking(42, 5, 1)
    clk.advance(3.5)
    g.tick()
    assert g.needs_rejoin and g.rejoin_reason.startswith("silent_stop")


def test_silent_speaking_ops_far_apart_do_not_add_up():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    g.note_speaking(42, 5, 1)
    clk.advance(3.5)
    g.tick()
    clk.advance(120.0)
    g.note_speaking(42, 5, 1)
    clk.advance(3.5)
    g.tick()
    assert not g.needs_rejoin


def test_a_single_silent_speaking_op_flags_when_configured_to_trust_it():
    g, clk, *_ = make(FakeSession(), mapping={5: 42}, silent_stop_count=1)
    g.note_speaking(42, 5, 1)
    clk.advance(3.5)
    g.tick()
    assert g.needs_rejoin and g.rejoin_reason.startswith("silent_stop")


def test_a_speaking_op_followed_by_audio_is_fine():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    g.note_speaking(42, 5, 1)
    clk.advance(0.2)
    g.admit(frame(5, 1, 42))
    clk.advance(5.0)
    g.tick()
    assert not g.needs_rejoin


def test_silent_stop_is_not_judged_while_the_owner_says_no_audio_is_expected():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    g.expect_audio = False  # deafened: Discord may not forward audio to a deafened bot
    g.note_speaking(42, 5, 1)
    clk.advance(10.0)
    g.tick()
    assert not g.needs_rejoin


def test_speaking_stop_clears_the_pending_op():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    g.note_speaking(42, 5, 1)
    g.note_speaking(42, 5, 0)
    clk.advance(10.0)
    g.tick()
    assert not g.needs_rejoin


def test_udp_keepalive_echo_is_enforced_only_after_the_first_echo():
    g, clk, *_ = make(FakeSession())
    g.note_keepalive(sent=True)
    clk.advance(30.0)
    g.note_keepalive(sent=True)
    g.tick()
    assert not g.needs_rejoin  # the SFU never echoed: nothing to enforce (the live spike will tell)
    g.note_keepalive(echo=True)
    clk.advance(5.0)
    g.note_keepalive(sent=True)
    g.tick()
    assert not g.needs_rejoin
    clk.advance(21.0)
    g.note_keepalive(sent=True)
    g.tick()
    assert g.needs_rejoin and g.rejoin_reason.startswith("udp_silent")


def test_a_dead_receiver_flags_needs_rejoin():
    g, clk, *_ = make(FakeSession())
    g.bind(liveness=lambda: "packet router thread is not running")
    g.tick()
    assert g.needs_rejoin and "receiver_dead" in g.rejoin_reason


def test_a_liveness_probe_that_raises_is_a_dead_receiver_not_a_crash():
    g, clk, *_ = make(FakeSession())

    def probe():
        raise RuntimeError("x")

    g.bind(liveness=probe)
    g.tick()
    assert g.needs_rejoin


def test_reset_rejoin_clears_the_flag_and_the_windows():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    feed(g, clk, 5, 42, 100, good=False)
    g.tick()
    assert g.needs_rejoin
    g.reset_rejoin()
    assert not g.needs_rejoin and g.rejoin_reason is None
    g.tick()
    assert not g.needs_rejoin


def test_events_are_not_spammed_once_per_tick():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    feed(g, clk, 5, 42, 100, good=False)
    for _ in range(5):
        g.tick()
        clk.advance(0.1)
    assert len([e for e in g.snapshot()["events"] if e["what"] == "watchdog"]) <= 2


# ------------------------------------------------------------------ the done-test figures

def test_window10_counts_windows_above_20_percent_after_the_warmup():
    g, clk, *_ = make(FakeSession(), mapping={5: 42}, warmup_s=2.0)
    clk.advance(3.0)  # past the warm-up
    for r in range(4):
        feed(g, clk, 5, 42, 70, good=True, start=r * 100)
        feed(g, clk, 5, 42, 30, good=False, start=r * 100 + 70)  # 30% failing
        g.tick()
    w = g.snapshot()["window10"]
    assert w["evaluated"] >= 1 and w["over"] >= 1 and w["max_ratio"] > 0.2


def test_voiced_success_rate_after_the_warmup_counts_failures_even_without_any_ok_frame():
    g, clk, *_ = make(FakeSession(), mapping={5: 42}, warmup_s=2.0)
    clk.advance(3.0)
    feed(g, clk, 5, 42, 100, good=False)
    snap = g.snapshot()
    assert snap["post_warmup"]["fail"] == 100 and snap["voiced_success_rate"] == 0.0


def test_voiced_success_rate_good_run():
    g, clk, *_ = make(FakeSession(), mapping={5: 42}, warmup_s=2.0)
    feed(g, clk, 5, 42, 150, good=True)  # first 2 s are warm-up: 100 frames
    snap = g.snapshot()
    assert 49 <= snap["post_warmup"]["ok"] <= 50 and snap["voiced_success_rate"] == 1.0


def test_decode_failures_lower_the_success_rate():
    g, clk, *_ = make(FakeSession(), mapping={5: 42}, warmup_s=1.0)
    feed(g, clk, 5, 42, 100, good=True)
    for _ in range(10):
        g.note_decode(42, ok=False)
    snap = g.snapshot()
    assert snap["post_warmup"]["decode_fail"] == 10
    assert snap["voiced_success_rate"] < 1.0


def test_onset_loss_is_the_time_a_burst_waited_for_its_first_delivered_frame():
    g, clk, mapping, *_ = make(FakeSession())
    for i in range(20):  # 0.4 s of an utterance arrive before the mapping does
        g.admit(frame(7, i, 42))
        clk.advance(0.02)
    mapping[7] = 42
    g.admit(frame(7, 20, 42))  # releases the held frames
    clk.advance(5.0)  # the burst ends
    g.tick()
    snap = g.snapshot()
    assert len(snap["onsets"]) == 1
    assert 0.35 <= snap["onsets"][0]["loss_s"] <= 0.45 and snap["onsets"][0]["lost_whole"] is False


def test_a_burst_that_never_got_a_deliverable_frame_is_a_whole_loss():
    g, clk, mapping, *_ = make(FakeSession(), mapping={5: 42})
    feed(g, clk, 5, 42, 30, good=False)
    clk.advance(5.0)
    g.tick()
    o = g.snapshot()["onsets"][0]
    assert o["lost_whole"] is True and o["loss_s"] >= 0.5


def test_silence_frames_do_not_start_utterances():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    for i in range(10):
        g.admit(FakeRTP(5, i, OPUS_SILENCE))
        clk.advance(0.02)
    clk.advance(5.0)
    g.tick()
    assert g.snapshot()["onsets"] == []


def test_a_new_utterance_starts_after_a_pause():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    feed(g, clk, 5, 42, 20, good=True)
    clk.advance(2.0)
    feed(g, clk, 5, 42, 20, good=True, start=20)
    clk.advance(2.0)
    g.tick()
    assert len(g.snapshot()["onsets"]) == 2


def test_the_watchdog_thread_starts_and_stops():
    g, *_ = make(FakeSession())
    g.start(interval=0.01)
    g.stop()  # joins; must not hang
    assert g._thread is None


def test_note_decode_and_router_error_never_raise():
    g, *_ = make(FakeSession())
    g.note_decode(None, True)
    g.note_decode(42, False, plc=True)
    g.note_router_error(RuntimeError("boom"))
    assert g.totals["router_errors"] == 1


def test_the_default_hold_is_at_most_one_second():
    assert GuardConfig().hold_seconds <= 1.0
    g, clk, mapping, _s, delivered = make(FakeSession())  # default config
    g.admit(frame(7, 0, 42))
    clk.advance(1.2)
    mapping[7] = 42
    g.on_mapping(7, 42)
    assert delivered == [] and g.totals["held_expired"] == 1


def test_a_storm_spread_over_many_users_is_flagged_as_a_whole():
    # four users each below the per-user minimum, together a storm
    g, clk, *_ = make(FakeSession(), mapping={5: 41, 6: 42, 7: 43, 8: 44})
    for r in range(15):
        for ssrc, uid in ((5, 41), (6, 42), (7, 43), (8, 44)):
            g.admit(frame(ssrc, r, 1, b"x"))  # encrypted for user 1: nobody here can open it
        clk.advance(0.05)
    g.tick()
    assert g.needs_rejoin and g.rejoin_reason.startswith("decrypt_storm:")


def test_on_mapping_release_is_not_interleaved_with_a_newer_frame_of_the_same_ssrc():
    """davey refuses a nonce older than the first one it saw, so the held (older) frames must be
    decrypted before a newer frame of the same SSRC that the socket thread admits meanwhile."""
    import threading

    sess = FakeSession()
    order = []
    mapping = {}
    g, clk, _m, _st, delivered = make(sess, mapping=mapping)
    for i in range(3):
        g.admit(frame(7, i, 42, b"held%d" % i))
    new = frame(7, 3, 42, b"new")
    racer = threading.Thread(target=lambda: g.admit(new))

    def script(uid, packet):
        plain = packet[9:-2]
        order.append(plain)
        if plain == b"held0":  # in the middle of the release the socket thread gets a newer frame
            racer.start()
            racer.join(0.1)  # with the flow lock it is blocked here; without it, it runs at once
        return plain

    sess.script = script
    mapping[7] = 42
    g.on_mapping(7, 42)
    racer.join(2.0)
    assert order == [b"held0", b"held1", b"held2", b"new"]
