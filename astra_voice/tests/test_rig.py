"""The synthetic-call rig must tell the truth: a test rig that is wrong gives confidence for nothing.

Checked here: the corpus and clips are what they claim to be; the answer sheet matches the audio the
rig really renders (times, levels, who); the impairments do what their names say, measured, not
assumed; the modelled receiver puts packets back in order, conceals loss, holds unmapped audio and
refuses garbage the way its policy says; and the scorer classifies correctly.
"""
import collections
import dataclasses
import hashlib
import json
import os

import numpy as np
import pytest

from astra_voice.rig import (BOTTY, CLEAN, CLIP_NAMES, CLIP_SPECS, HARSH, JASPIE, MORGAN, SAM, Collector, FakeClock,
                             Impairments, Participant, ReceiverModel, Scenario, Truth, drive, events, load_corpus,
                             make_clip, render, score, three_speakers)
from astra_voice.rig import corpus as corpus_mod
from astra_voice.rig import signals as sg
from astra_voice.rig.render import FRAME, FRAME_S
from astra_voice.segment import Segmenter, block_dbfs

FRAME_BYTES = FRAME * 4


def frame_db(pcm):
    st = np.frombuffer(pcm, dtype="<i2").reshape(-1, 2)
    return block_dbfs(st[:, 0])


# ---------------------------------------------------------------- corpus and clips

def test_corpus_is_the_committed_set_and_matches_its_manifest():
    u = load_corpus()
    assert len(u) == 15 and sum(1 for x in u.values() if x.role == "her") == 3
    man = corpus_mod.manifest()
    assert man["voice"].startswith("en_GB-alba-medium")
    for item in man["items"]:
        x = u[item["id"]]
        assert x.sr == 22050 and x.pcm.dtype == np.int16
        assert hashlib.sha1(x.pcm.tobytes()).hexdigest() == item["sha1"]
        assert x.text == item["text"]
        assert abs(x.duration_s - item["duration_s"]) < 0.001


def test_corpus_speech_is_trimmed_and_at_the_documented_level():
    for x in load_corpus().values():
        pcm = x.pcm.astype(np.float64)
        act = pcm[np.abs(pcm) > 0.02 * np.abs(pcm).max()]
        assert -25.0 < 20 * np.log10(np.sqrt(np.mean(act ** 2)) / 32768.0) < -21.0      # -23 dBFS active RMS
        assert np.abs(pcm[: int(0.05 * 22050)]).max() > 32768 * 10 ** (-50 / 20)         # speech starts at once
        assert np.abs(pcm[-int(0.05 * 22050):]).max() > 32768 * 10 ** (-50 / 20)         # and ends at once


def test_the_eight_clips_exist_are_deterministic_and_at_their_stated_levels():
    assert len(CLIP_NAMES) == 8 and len(set(CLIP_NAMES)) == 8
    for spec in CLIP_SPECS:
        x = make_clip(spec.name)
        assert len(x) == int(round(spec.duration_s * 48000))
        assert np.array_equal(x, make_clip(spec.name))                       # same seed, same samples
        assert not np.array_equal(x, make_clip(spec.name, seed=9)) or spec.name in ("digital_silence", "mains_hum", "notification_chime")   # no randomness in these
        assert np.max(np.abs(x)) <= 1.0
        if spec.name == "digital_silence":
            assert not x.any()
        elif spec.peak:
            assert 20 * np.log10(np.max(np.abs(x))) == pytest.approx(spec.level_dbfs, abs=0.1)
        else:
            assert 10 * np.log10(np.mean(x ** 2)) == pytest.approx(spec.level_dbfs, abs=0.1)


# ---------------------------------------------------------------- the answer sheet matches the audio

@pytest.fixture(scope="module")
def raw_call():
    """Three speakers rendered WITHOUT the codec: exact PCM, so measurements are about the rig, not libopus."""
    return render(three_speakers(vad="dtx"), CLEAN, codec=False)


def test_truth_times_match_the_audio_that_was_rendered(raw_call):
    call = raw_call
    by_user = collections.defaultdict(list)
    for f in call.frames_ex(time_mode="capture", drop_bots=False):
        by_user[f.user_id].append(f)
    off = call.offset_s("capture")
    for t in call.truth:
        if t.kind != "speech":
            continue
        fr = [f for f in by_user[t.user_id] if t.t0 + off - 0.3 <= f.t <= t.t1 + off + 0.3]
        loud_frames = [f for f in fr if frame_db(f.pcm) > -45.0]
        assert loud_frames, t
        assert abs(loud_frames[0].t - (t.t0 + off)) <= 0.05, (t.ref, loud_frames[0].t - (t.t0 + off))
        assert abs((loud_frames[-1].t + FRAME_S) - (t.t1 + off)) <= 0.10, (t.ref, loud_frames[-1].t + FRAME_S - (t.t1 + off))


def test_participant_gain_and_voice_shape_the_audio(raw_call):
    call = raw_call
    levels = {}
    for t in call.truth:
        if t.kind != "speech":
            continue
        fr = [f for f in call.frames_ex(time_mode="capture", drop_bots=False)
              if f.user_id == t.user_id and t.t0 + call.offset_s("capture") <= f.t <= t.t1 + call.offset_s("capture") - FRAME_S]
        db = [frame_db(f.pcm) for f in fr]
        act = [d for d in db if d > -45]
        levels.setdefault(t.user_id, []).append(10 * np.log10(np.mean([10 ** (d / 10) for d in act])))
    assert np.mean(levels[JASPIE]) == pytest.approx(-23.0, abs=2.0)
    assert np.mean(levels[MORGAN]) == pytest.approx(-28.0, abs=2.0)           # gain -5
    assert np.mean(levels[SAM]) == pytest.approx(-32.0, abs=2.0)              # gain -9
    sc = call.scenario
    d_a = [t.t1 - t.t0 for t in sc.truth if t.ref == "s05"][0]                # Jaspie, voice a
    sc2 = Scenario([Participant(1, "x", voice="b"), Participant(2, "y", voice="c")])
    sc2.say(1, "s05", 0.0)
    sc2.say(2, "s05", 0.0)
    d_b, d_c = [t.t1 - t.t0 for t in sc2.truth]
    assert d_b > d_a > d_c                                                    # deeper = slower, brighter = faster


def test_echo_is_her_voice_delayed_quieter_and_in_someone_elses_stream():
    sc = Scenario([Participant(1, "Jaspie", vad="continuous"), Participant(2, "Morgan", vad="continuous")], seed=4)
    sc.say(1, "s02", 0.5)
    end_her = sc.her("h02", 3.0)
    sc.echo("Morgan", "h02", 3.0, delay_s=0.25, gain_db=-14.0, noise_db=-55.0)
    kinds = [(t.kind, t.user_id, t.ref) for t in sc.truth]
    assert ("her", 0, "h02") in kinds and ("echo", 2, "h02") in kinds
    echo = [t for t in sc.truth if t.kind == "echo"][0]
    assert echo.t0 == pytest.approx(3.25) and echo.text == "It starts at half past seven tonight."
    call = render(sc, CLEAN, codec=False)
    fr = {u: [f for f in call.frames_ex(time_mode="capture") if f.user_id == u] for u in (1, 2)}
    off = call.offset_s("capture")
    morgan = [f for f in fr[2] if echo.t0 + off <= f.t <= echo.t1 + off]
    levels = [frame_db(f.pcm) for f in morgan]
    act = [d for d in levels if d > -50]
    assert len(act) > 25
    assert 10 * np.log10(np.mean([10 ** (d / 10) for d in act])) == pytest.approx(-37.0, abs=4.0)   # -23 + (-14)
    assert max(frame_db(f.pcm) for f in fr[2] if f.t < echo.t0 + off - 0.1) < -50           # nothing before it
    assert not any(f.t > 3.4 + off and frame_db(f.pcm) > -45 for f in fr[1])               # Jaspie never hears her directly


# ---------------------------------------------------------------- real Opus

def test_audio_goes_through_real_libopus_at_about_64_kbps_and_comes_back_intact():
    sc = Scenario([Participant(1, "u", vad="continuous")], seed=2)
    sc.say(1, "s08", 0.5)
    sc.duration_s = 5.0
    call = render(sc, CLEAN, codec=True)
    ok = [p for p in call.packets if p.kind == "ok"]
    assert len(ok) == 250
    speech = [p for p in ok if 0.5 <= p.send_t <= 3.9]
    mean_bytes = np.mean([len(p.payload) for p in speech])
    kbps = mean_bytes * 8 * 50 / 1000.0
    assert 24.0 <= kbps <= 80.0, kbps                                     # VBR voip at a 64 kbps target (measured below)
    raw = render(sc, CLEAN, codec=False)
    src = [f for f in raw.frames(time_mode="capture") if True]
    dec = [f for f in call.frames(time_mode="capture") if True]
    assert len(src) == len(dec) == 250 and all(len(f[1]) == FRAME_BYTES for f in dec)
    a = np.mean([frame_db(f[1]) for f in src[40:150] if frame_db(f[1]) > -45])
    b = np.mean([frame_db(f[1]) for f in dec[40:150] if frame_db(f[1]) > -45])
    assert abs(a - b) < 2.0                                               # Opus keeps the level of speech


# ---------------------------------------------------------------- impairments do what they say

def packets_of(call, uid):
    return [p for p in call.packets if p.user_id == uid]


def test_loss_rate_burst_length_and_determinism():
    sc = three_speakers(vad="continuous")
    n_sent = None
    got = {}
    for burst in (1.0, 4.0):
        call = render(sc, Impairments(seed=3, loss=0.08, loss_burst=burst), codec=False)
        sent = sum(call.sent.values())
        got[burst] = (len(call.packets) / sent, call)
    assert 0.80 < got[1.0][0] < 0.95                                    # about 8% independent loss ...
    assert got[4.0][0] < 0.9                                            # ... and bursts remove more per start

    def mean_gap(call):
        gaps = []
        for uid in call.user_of.values():
            seqs = sorted(p.seq if p.seq >= 60000 else p.seq + 65536 for p in packets_of(call, uid))
            gaps += [b - a - 1 for a, b in zip(seqs, seqs[1:]) if b - a > 1]
        return np.mean(gaps)
    assert mean_gap(got[4.0][1]) > mean_gap(got[1.0][1]) + 1.0
    again = render(sc, Impairments(seed=3, loss=0.08, loss_burst=1.0), codec=False)
    assert [(p.user_id, p.seq) for p in again.packets] == [(p.user_id, p.seq) for p in got[1.0][1].packets]
    other = render(sc, Impairments(seed=4, loss=0.08, loss_burst=1.0), codec=False)
    assert [(p.user_id, p.seq) for p in other.packets] != [(p.user_id, p.seq) for p in again.packets]


def test_jitter_of_10_to_40_ms_reorders_packets_and_the_receiver_puts_them_back():
    call = render(three_speakers(vad="continuous"), Impairments(seed=2, jitter_ms=(10.0, 40.0)), codec=False)
    inversions = 0
    total = 0
    for uid in call.user_of.values():
        seqs = [p.seq if p.seq >= 60000 else p.seq + 65536 for p in packets_of(call, uid)]
        inversions += sum(1 for a, b in zip(seqs, seqs[1:]) if b < a)
        total += len(seqs)
    assert 0.03 < inversions / total < 0.10          # uniform 10-40 ms vs 20 ms spacing: theory says 5.6% of neighbours swap
    rm = ReceiverModel(time_mode="capture", drop_bots=False)
    frames = list(rm.run(call))
    assert len(frames) == sum(call.sent.values())                       # every packet delivered once ...
    assert rm.stats["plc"] == 0 and rm.stats["late_dropped"] == 0       # ... none given up on (60 ms wait > 40 ms jitter)
    for uid in call.user_of.values():
        caps = [f.capture_t for f in frames if f.user_id == uid]
        assert all(b > a for a, b in zip(caps, caps[1:]))               # in order again


def test_lost_packets_are_concealed_by_opus_plc_one_for_one():
    sc = Scenario([Participant(1, "u", vad="continuous")], seed=2)
    sc.say(1, "s08", 0.5)
    sc.duration_s = 6.0
    call = render(sc, Impairments(seed=5, loss=0.05), codec=True)
    lost = call.sent[1] - len(call.packets)
    assert lost >= 5
    rm = ReceiverModel(time_mode="capture")
    frames = list(rm.run(call))
    assert abs(rm.stats["plc"] - lost) <= 3                             # a lost LAST packet cannot be noticed
    assert all(len(f.pcm) == FRAME_BYTES for f in frames)
    assert sum(1 for f in frames if f.kind == "plc") == rm.stats["plc"]


def test_plaintext_and_undecryptable_fractions_and_the_policy_for_each():
    sc = Scenario([Participant(1, "u", vad="continuous")], seed=2)
    sc.say(1, "s08", 0.5)
    sc.duration_s = 8.0
    call = render(sc, Impairments(seed=7, plaintext=0.10, bad=0.10), codec=True)
    kinds = collections.Counter(p.kind for p in call.packets)
    n = len(call.packets)
    assert 0.06 < kinds["plaintext"] / n < 0.14 and 0.06 < kinds["bad"] / n < 0.14
    # no guard at all: undecryptable bytes go straight into libopus and come out as loud noise
    naive = ReceiverModel(time_mode="capture", bad="decode")
    garbage = [frame_db(f.pcm) for f in naive.run(call) if f.kind == "bad"]
    assert len(garbage) > 30 and np.mean([g > -35 for g in garbage]) > 0.2
    # the guard's choices
    for policy in ("silence", "plc"):
        rm = ReceiverModel(time_mode="capture", bad=policy)
        bad = [f for f in rm.run(call) if f.kind == "bad"]
        assert len(bad) > 30
        if policy == "silence":
            assert all(not any(f.pcm) for f in bad)
        else:
            # PLC extrapolates the last good frame, so it is as loud as speech can be, never louder
            loudest_ok = max(frame_db(f.pcm) for f in ReceiverModel(time_mode="capture").run(call) if f.kind == "ok")
            assert max(frame_db(f.pcm) for f in bad) < loudest_ok + 1.0
    rm = ReceiverModel(time_mode="capture", plaintext="drop")
    list(rm.run(call))
    assert rm.stats["plaintext_dropped"] == kinds["plaintext"]


def test_rtp_sequence_numbers_wrap_and_stay_consecutive_across_silence():
    call = render(three_speakers(vad="dtx"), CLEAN, codec=False)
    seqs = [p.seq for p in packets_of(call, JASPIE)]
    assert max(seqs) > 65000 and min(seqs) < 600                        # crossed the 16-bit wrap
    ext = [s if s >= 60000 else s + 65536 for s in seqs]
    assert ext == sorted(ext) and all(b - a == 1 for a, b in zip(ext, ext[1:]))     # silence sends nothing, seq goes on
    ts = [p.rtp_ts for p in packets_of(call, JASPIE)]
    assert any(((b - a) & 0xFFFFFFFF) > 5 * FRAME for a, b in zip(ts, ts[1:]))      # ... but the timestamp jumps


def test_clients_send_five_silence_frames_and_nothing_between_utterances():
    call = render(three_speakers(vad="dtx"), CLEAN, codec=True)
    mine = packets_of(call, JASPIE)
    sil = [p for p in mine if p.kind == "silence"]
    assert all(p.payload == bytes([0xF8, 0xFF, 0xFE]) for p in sil)
    assert len(sil) == 5 * 4                                           # four utterances, four spurts
    assert len(mine) < 0.5 * (call.duration_s / FRAME_S)               # most of the call nothing was sent


def test_unmapped_first_second_is_held_then_released_as_a_burst_or_lost():
    sc = three_speakers(vad="dtx")
    call = render(sc, Impairments(unmapped_first_s=1.0), codec=False)
    first_arrival = min(p.arrival_t for p in packets_of(call, JASPIE))
    ready = call.map_ready[call.ssrc_of[JASPIE]]
    assert ready == pytest.approx(first_arrival + 1.0)
    burst = [f for f in call.frames_ex(time_mode="arrival") if f.user_id == JASPIE][:30]
    n_at_release = sum(1 for f in burst if abs(f.t - ready) < 1e-9)
    assert n_at_release >= 20                                           # released at once, as a burst
    cap = [f for f in call.frames_ex(time_mode="capture") if f.user_id == JASPIE][:30]
    assert all(abs((b.t - a.t) - FRAME_S) < 1e-9 for a, b in zip(cap, cap[1:]))   # capture times stay evenly spaced
    rm = ReceiverModel(time_mode="capture", hold_s=0.5)
    short = [f for f in rm.run(call) if f.user_id == JASPIE]
    assert rm.stats["held_expired"] > 0                                 # held longer than the buffer allows: lost
    full = [f for f in call.frames_ex(time_mode="capture") if f.user_id == JASPIE]
    assert len(short) < len(full)
    rm = ReceiverModel(time_mode="capture", unmapped="drop")
    list(rm.run(call))
    assert rm.stats["unmapped_dropped"] > 0


def test_bots_are_dropped_at_frame_level_unless_asked_otherwise():
    call = render(three_speakers(vad="dtx"), CLEAN, codec=False)
    assert BOTTY in call.bot_ids
    assert BOTTY not in {u for u, _, _ in call.frames()}
    assert BOTTY in {u for u, _, _ in call.frames(drop_bots=False)}


def test_rendering_is_deterministic():
    def digest(call):
        h = hashlib.sha1()
        for p in call.packets:
            h.update(p.payload + bytes([p.seq & 255]) + str(round(p.arrival_t, 6)).encode())
        return h.hexdigest()
    a = digest(render(three_speakers(), HARSH))
    b = digest(render(three_speakers(), HARSH))
    assert a == b
    assert a != digest(render(three_speakers(), dataclasses.replace(HARSH, seed=9)))


def test_scenario_rejects_nonsense():
    with pytest.raises(ValueError):
        Scenario([])
    with pytest.raises(ValueError):
        Scenario([Participant(1, "a"), Participant(1, "b")])
    with pytest.raises(ValueError):
        Scenario([Participant(1, "a", voice="z")])
    sc = Scenario([Participant(1, "a")])
    with pytest.raises(ValueError):
        sc.say(1, "h01", 0.0)                       # her line is not a human's
    with pytest.raises(ValueError):
        sc.her("s01", 0.0)
    with pytest.raises(KeyError):
        sc.say("nobody", "s01", 0.0)


# ---------------------------------------------------------------- driving and scoring

def test_drive_ticks_the_timer_through_a_long_silence_so_segments_close_on_time():
    clk = FakeClock(0.0)
    delivered = []
    seg = Segmenter(lambda s: delivered.append(clk()), clk, reject_tonal=False, reject_steady=False)
    evs = [("frame", 1, fr, 1.0 + i * 0.02) for i, fr in enumerate(sg.to_frames(sg.noise(1.0, -25.0, seed=1)))]
    evs.append(("frame", 1, sg.to_frames(sg.silence(0.02))[0], 60.0))      # next event a minute later
    drive(seg, evs, clk, finish_s=1.0)
    assert len(delivered) == 1
    assert delivered[0] == pytest.approx(2.0 + 0.8, abs=0.06)             # not at t=60


def test_fake_clock_never_goes_backwards():
    c = FakeClock(5.0)
    c.set(3.0)
    assert c() == 5.0
    c.advance(1.5)
    assert c() == 6.5


def _seg(uid, a, b):
    from astra_voice.segment import Segment
    return Segment(uid, a, b, np.zeros(10, dtype=np.int16))


def test_scorer_classifies_matches_merges_splits_misses_false_and_wrong_user():
    T = lambda uid, a, b, kind="speech", bot=False: Truth(uid, kind, "x", "", a, b, None, bot)
    truths = [T(1, 0, 2), T(1, 3, 5), T(1, 6, 8), T(2, 10, 12), T(2, 20, 22), T(1, 30, 32, "clip"),
              T(3, 40, 42, bot=True), T(0, 50, 52, "her")]
    segs = [
        _seg(1, 0.1, 2.05),          # match T0: +100 ms start, +50 ms end
        _seg(1, 3.0, 8.0),           # merges T1 and T2
        _seg(1, 10.2, 11.9),         # user 1 on user 2's speech: wrong user
        _seg(2, 10.0, 12.0),         # right user: match
        _seg(2, 20.0, 20.9),         # half of T4 ... and
        _seg(2, 21.1, 22.0),         # ... the other half: split
        _seg(1, 30.1, 31.9),         # a segment on a clip: false
        _seg(1, 60.0, 61.0),         # nothing there: false
        _seg(3, 40.0, 42.0),         # the bot was heard: false (bots are not expected)
    ]
    s = score(truths, segs)
    assert [round(m.start_err_ms) for m in s.matches] == [100, 0]
    assert [round(m.end_err_ms) for m in s.matches] == [50, 0]
    assert len(s.merged) == 1 and s.merged[0] is segs[1]
    assert len(s.wrong_user) == 1 and s.wrong_user[0] is segs[2]
    assert len(s.split) == 1 and s.split[0].t0 == 20
    assert not s.missed
    assert set(map(id, s.false_segments)) == {id(segs[6]), id(segs[7]), id(segs[8])}
    assert len(s.by_kind["clip"]) == 1 and len(s.by_kind["bot"]) == 1
    # with nothing heard everything expected is missed (her own line and the clip and the bot are not)
    s2 = score(truths, [])
    assert len(s2.missed) == 5 and not s2.false_segments
