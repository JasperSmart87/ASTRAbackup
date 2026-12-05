"""Segmenter: boundaries, hangover, pre-roll, cap, overlap, hint, minimum length, threading.

Timing tests use exact block-aligned signals from rig.signals and switch the non-speech
checks off (a steady white-noise burst is, correctly, judged to be a fan); the checks have
their own tests in test_segment_nonspeech.py. No network, no Discord, no sleeping: every
time value comes from a fake clock or from the `t` argument.
"""
import threading

import numpy as np
import pytest

from astra_voice.rig import signals as sg
from astra_voice.rig.drive import Collector, FakeClock
from astra_voice.segment import BLOCK_BYTES, Segment, Segmenter, block_dbfs, stereo_to_mono

T0 = 100.0
EXACT = dict(reject_tonal=False, reject_steady=False)   # timing tests: bursts are steady noise on purpose


class Rig:
    """A segmenter with a fake clock and a collector, and a way to feed a float signal."""

    def __init__(self, **kw):
        self.clock = FakeClock(T0)
        self.col = Collector()
        self.seg = Segmenter(self.col, self.clock, **kw)

    def feed(self, user, x, t0=T0, hint_at=None):
        frames = sg.to_frames(x)
        for i, fr in enumerate(frames):
            t = t0 + i * 0.02
            self.clock.set(t)
            self.seg.feed(user, fr, t)
        return t0 + len(frames) * 0.02

    @property
    def segments(self):
        return self.col.segments


def timeline(*parts):
    return np.concatenate(parts)


def quiet(d):
    return sg.noise(d, -70.0, seed=11)


def loud(d, seed=1, db=-25.0):
    return sg.noise(d, db, seed=seed)


# ---------------------------------------------------------------- boundaries

def test_clean_utterance_boundaries_are_exact():
    r = Rig(**EXACT)
    end = r.feed(1, timeline(quiet(5.0), loud(1.0), quiet(3.0)))
    r.clock.set(end + 1.0)
    r.seg.poll()
    assert len(r.segments) == 1
    s = r.segments[0]
    assert s.user_id == 1 and not s.overlapped and not s.clipped
    assert s.start == pytest.approx(T0 + 5.0, abs=1e-6)       # first block of the burst
    assert s.end == pytest.approx(T0 + 6.0, abs=1e-6)         # end of the last block of the burst
    assert s.duration == pytest.approx(1.0, abs=1e-6)
    # 300 ms of pre-roll before, 300 ms of tail after, 16 kHz mono int16
    assert s.pcm_start == pytest.approx(T0 + 4.7, abs=1e-6)
    assert s.pcm_end == pytest.approx(T0 + 6.3, abs=1e-6)
    assert s.pcm16k.dtype == np.int16 and s.pcm16k.ndim == 1
    assert len(s.pcm16k) == 25600
    assert s.level_dbfs == pytest.approx(-25.0, abs=1.5)


def test_segment_is_delivered_when_the_hangover_runs_out_not_before():
    r = Rig(**EXACT)
    frames = sg.to_frames(timeline(quiet(1.0), loud(1.0), quiet(1.5)))
    delivered_at = None
    for i, fr in enumerate(frames):
        t = T0 + i * 0.02
        r.clock.set(t)
        r.seg.feed(1, fr, t)
        if r.segments and delivered_at is None:
            delivered_at = t
    # burst ends at T0+2.0; the 40th quiet block (0.8 s) completes at T0+2.78
    assert delivered_at is not None
    assert delivered_at == pytest.approx(T0 + 2.78, abs=0.021)


def test_hangover_bridges_a_pause_shorter_than_0_8_s_and_splits_a_longer_one():
    r = Rig(**EXACT)
    r.feed(1, timeline(quiet(1.0), loud(0.5, 1), quiet(0.7), loud(0.5, 2), quiet(2.0)))
    r.clock.set(T0 + 20)
    r.seg.poll()
    assert len(r.segments) == 1
    assert r.segments[0].duration == pytest.approx(0.5 + 0.7 + 0.5, abs=1e-6)

    r2 = Rig(**EXACT)
    r2.feed(1, timeline(quiet(1.0), loud(0.5, 1), quiet(0.9), loud(0.5, 2), quiet(2.0)))
    r2.clock.set(T0 + 20)
    r2.seg.poll()
    assert [round(s.duration, 2) for s in r2.segments] == [0.5, 0.5]


def test_preroll_keeps_the_soft_sound_before_the_onset():
    # 0.2 s of very quiet noise (below the gate) right before the burst belongs in the pcm, not in `start`
    r = Rig(**EXACT)
    r.feed(1, timeline(quiet(2.0), sg.noise(0.2, -48.0, seed=5), loud(1.0), quiet(2.0)))
    r.clock.set(T0 + 30)
    r.seg.poll()
    s = r.segments[0]
    assert s.start == pytest.approx(T0 + 2.2, abs=1e-6)
    assert s.pcm_start == pytest.approx(T0 + 1.9, abs=1e-6)
    pre = s.pcm16k[: int(0.1 * 16000)]                                  # the 0.1 s before the soft sound
    soft = s.pcm16k[int(0.12 * 16000): int(0.28 * 16000)]               # the soft sound itself
    assert block_dbfs(pre) < -64
    # white noise at -48 dBFS over 24 kHz keeps only 1/3 of its power below 8 kHz: -48 - 4.8 = -52.8
    assert -56 < block_dbfs(soft) < -50


def test_preroll_is_shorter_when_the_stream_just_started():
    r = Rig(**EXACT)
    r.feed(1, timeline(loud(1.0), quiet(2.0)))                          # speech from the first frame
    r.clock.set(T0 + 30)
    r.seg.poll()
    s = r.segments[0]
    assert s.start == pytest.approx(T0, abs=1e-6)
    assert s.pcm_start == pytest.approx(T0, abs=1e-6)


def test_minimum_length_drops_a_cough():
    r = Rig(**EXACT)
    r.feed(1, timeline(quiet(1.0), loud(0.2), quiet(2.0)))
    r.clock.set(T0 + 30)
    r.seg.poll()
    assert r.segments == []
    assert r.seg.stats()["short_dropped"] == 1
    r2 = Rig(**EXACT)
    r2.feed(1, timeline(quiet(1.0), loud(0.3), quiet(2.0)))
    r2.clock.set(T0 + 30)
    r2.seg.poll()
    assert len(r2.segments) == 1


def test_a_run_of_three_blocks_is_needed_to_open():
    # two loud blocks (40 ms) separated by quiet never open a segment; this is what keeps typing out
    r = Rig(**EXACT)
    x = timeline(quiet(1.0), loud(0.04), quiet(0.2), loud(0.04), quiet(0.2), loud(0.04), quiet(2.0))
    r.feed(1, x)
    r.clock.set(T0 + 30)
    r.seg.poll()
    assert r.segments == [] and r.seg.stats()["short_dropped"] == 0


# ---------------------------------------------------------------- cap

def test_cap_cuts_at_12_s_marks_clipped_and_continues():
    r = Rig()
    x = timeline(quiet(1.0), sg.speechlike(20.0, -25.0, seed=3), quiet(2.0))
    r.feed(1, x)
    r.clock.set(T0 + 60)
    r.seg.poll()
    segs = r.segments
    assert len(segs) == 2
    assert segs[0].clipped and not segs[1].clipped
    for s in segs:
        assert s.pcm_end - s.pcm_start <= 12.0 + 0.021
        assert len(s.pcm16k) <= 12.0 * 16000 + 400
    # nothing of the monologue is lost between the two pieces
    assert segs[1].start - segs[0].end < 0.5
    assert sum(s.duration for s in segs) > 19.0
    assert r.seg.stats()["clipped"] == 1


def test_cap_cut_lands_in_a_quiet_spot():
    r = Rig()
    sig = sg.speechlike(20.0, -25.0, seed=3)
    r.feed(1, timeline(quiet(1.0), sig, quiet(2.0)))
    r.clock.set(T0 + 60)
    r.seg.poll()
    first = r.segments[0]
    # syllable dips are 20 dB deep: the cut block must be one of the quiet ones of the last 2 s
    blocks = sig[: (len(sig) // 960) * 960].reshape(-1, 960)
    e = np.sqrt((blocks ** 2).mean(axis=1))
    k = int(round((first.end - (T0 + 1.0)) / 0.02)) - 1      # signal block that ended the first segment
    window = e[k - 100: k + 1]
    assert e[k] <= np.percentile(window, 30)


# ---------------------------------------------------------------- overlap

def test_two_users_talking_over_each_other_are_two_flagged_segments_never_merged():
    r = Rig()
    n = 14.0
    a = timeline(quiet(5.0), sg.speechlike(2.0, -25, seed=1), quiet(n - 7.0))
    b = timeline(quiet(6.0), sg.speechlike(2.0, -25, seed=2), quiet(n - 8.0))
    c = timeline(quiet(11.0), sg.speechlike(1.5, -25, seed=3), quiet(n - 12.5))
    fa, fb, fc = sg.to_frames(a), sg.to_frames(b), sg.to_frames(c)
    for i in range(len(fa)):
        t = T0 + i * 0.02
        r.clock.set(t)
        for uid, fr in ((1, fa[i]), (2, fb[i]), (3, fc[i])):
            r.seg.feed(uid, fr, t)
    r.clock.set(T0 + 40)
    r.seg.poll()
    by = {s.user_id: s for s in r.segments}
    assert sorted(by) == [1, 2, 3] and len(r.segments) == 3
    assert by[1].overlapped and by[2].overlapped        # both ways round
    assert not by[3].overlapped
    assert by[1].end - by[1].start == pytest.approx(2.0, abs=0.3)
    assert by[2].end - by[2].start == pytest.approx(2.0, abs=0.3)
    assert by[1].start < by[2].start < by[1].end        # still two separate spans


@pytest.mark.parametrize("b_start,expect_overlap", [(6.9, False), (6.7, True)])
def test_overlap_threshold_is_0_2_s(b_start, expect_overlap):
    # A speaks 5.0-7.0; B starts 0.1 s (not overlap) or 0.3 s (overlap) before A stops
    r = Rig(**EXACT)
    a = timeline(quiet(5.0), loud(2.0, 1), quiet(8.0))
    b = timeline(quiet(b_start), loud(2.0, 2), quiet(15.0 - b_start - 2.0))
    fa, fb = sg.to_frames(a), sg.to_frames(b)
    for i in range(len(fa)):
        t = T0 + i * 0.02
        r.clock.set(t)
        r.seg.feed(1, fa[i], t)
        r.seg.feed(2, fb[i], t)
    r.clock.set(T0 + 40)
    r.seg.poll()
    assert len(r.segments) == 2
    assert all(s.overlapped == expect_overlap for s in r.segments)


def test_long_after_the_other_user_finished_is_not_overlap():
    r = Rig(**EXACT)
    r.feed(1, timeline(quiet(1.0), loud(1.0), quiet(2.0)), t0=T0)
    r.feed(2, timeline(quiet(1.0), loud(1.0), quiet(2.0)), t0=T0 + 20)
    r.clock.set(T0 + 60)
    r.seg.poll()
    assert len(r.segments) == 2 and not any(s.overlapped for s in r.segments)


# ---------------------------------------------------------------- the caller's speaking signal

def test_hint_lets_a_very_quiet_talker_through_and_expires_when_stale():
    x = timeline(quiet(1.0), sg.noise(1.0, -49.0, seed=4), quiet(2.0))
    r = Rig(**EXACT)
    r.feed(1, x)
    r.clock.set(T0 + 30)
    r.seg.poll()
    assert r.segments == []                                  # -49 dBFS is under the -45 gate

    r = Rig(**EXACT)
    r.clock.set(T0)
    r.seg.speaking(1, True)
    r.feed(1, x)
    r.clock.set(T0 + 30)
    r.seg.poll()
    assert len(r.segments) == 1                              # the client said speaking: -53 dBFS gate

    r = Rig(**EXACT)
    r.clock.set(T0)
    r.seg.speaking(1, True)                                  # ... but 'on' was heard 10 s ago and never turned off
    r.feed(1, x, t0=T0 + 10.0)
    r.clock.set(T0 + 40)
    r.seg.poll()
    assert r.segments == []                                  # the stale hint (ttl 3 s) no longer helps


def test_hint_off_does_not_cut_a_segment_short():
    r = Rig(**EXACT)
    r.clock.set(T0)
    r.seg.speaking(1, True)
    frames = sg.to_frames(timeline(quiet(1.0), loud(2.0), quiet(2.0)))
    for i, fr in enumerate(frames):
        t = T0 + i * 0.02
        r.clock.set(t)
        r.seg.feed(1, fr, t)
        if i == 100:                                         # client says "stopped" in the middle of the burst
            r.seg.speaking(1, False)
    r.clock.set(T0 + 30)
    r.seg.poll()
    assert len(r.segments) == 1 and r.segments[0].duration == pytest.approx(2.0, abs=1e-6)


def test_speaking_for_an_unknown_user_is_harmless():
    r = Rig()
    r.seg.speaking(99, True)
    r.seg.speaking(99, False)
    assert r.segments == []


# ---------------------------------------------------------------- holes in the stream (client stopped sending)

def test_a_hole_inside_a_segment_is_filled_with_silence_so_the_pause_keeps_its_length():
    r = Rig(**EXACT)
    f1 = sg.to_frames(loud(0.5, 1))
    f2 = sg.to_frames(loud(0.5, 2))
    t = T0
    for fr in f1:
        r.clock.set(t)
        r.seg.feed(1, fr, t)
        t += 0.02
    t += 0.4                                                 # the client sent nothing for 400 ms
    for fr in f2:
        r.clock.set(t)
        r.seg.feed(1, fr, t)
        t += 0.02
    r.seg.flush()
    assert len(r.segments) == 1
    s = r.segments[0]
    assert s.start == pytest.approx(T0, abs=1e-6)
    assert s.duration == pytest.approx(1.4, abs=0.03)
    assert len(s.pcm16k) / 16000.0 == pytest.approx(s.pcm_end - s.pcm_start, abs=0.001)
    assert r.seg.stats()["gap_fills"] >= 19
    mid = s.pcm16k[int(0.6 * 16000): int(0.8 * 16000)]       # inside the hole
    assert int(np.abs(mid).max()) == 0


def test_a_hole_longer_than_the_hangover_ends_the_utterance():
    r = Rig(**EXACT)
    t = T0
    for fr in sg.to_frames(loud(0.6, 1)):
        r.clock.set(t)
        r.seg.feed(1, fr, t)
        t += 0.02
    t += 1.5
    for fr in sg.to_frames(loud(0.6, 2)):
        r.clock.set(t)
        r.seg.feed(1, fr, t)
        t += 0.02
    r.seg.flush()
    assert [round(s.duration, 1) for s in r.segments] == [0.6, 0.6]


def test_jitter_inside_the_tolerance_is_not_mistaken_for_a_hole():
    r = Rig(**EXACT)
    rng = np.random.default_rng(3)
    frames = sg.to_frames(timeline(loud(1.0, 1), quiet(1.5)))
    for i, fr in enumerate(frames):
        t = T0 + i * 0.02 + float(rng.uniform(0.0, 0.04))    # 0-40 ms late, independently per frame
        r.clock.set(t)
        r.seg.feed(1, fr, t)
    r.clock.set(T0 + 30)
    r.seg.poll()
    assert len(r.segments) == 1
    assert r.seg.stats()["gap_fills"] == 0
    assert r.segments[0].duration == pytest.approx(1.0, abs=0.05)


# ---------------------------------------------------------------- timer / flush / close

def test_poll_closes_a_segment_when_no_frames_arrive_at_all():
    r = Rig(**EXACT)
    end = r.feed(1, timeline(quiet(1.0), loud(1.0)))          # stream just stops: the user fell silent
    assert r.segments == []
    r.clock.set(end + 0.7)
    assert r.seg.poll() == 0
    r.clock.set(end + 0.85)
    assert r.seg.poll() == 1
    assert len(r.segments) == 1
    assert r.seg.poll(end + 5) == 0


def test_other_users_frames_also_close_a_silent_users_segment():
    r = Rig(**EXACT)
    t = T0
    for fr in sg.to_frames(timeline(quiet(0.5), loud(0.6))):
        r.clock.set(t)
        r.seg.feed(1, fr, t)
        t += 0.02
    for fr in sg.to_frames(quiet(2.0)):                       # user 2 keeps sending quiet frames
        r.clock.set(t)
        r.seg.feed(2, fr, t)
        t += 0.02
    assert len(r.segments) == 1 and r.segments[0].user_id == 1


def test_flush_delivers_the_open_segment_and_close_stops_everything():
    r = Rig(**EXACT)
    r.feed(1, timeline(quiet(0.5), loud(1.0)))
    r.feed(2, timeline(quiet(0.5), loud(1.0)))
    r.seg.flush(1)
    assert [s.user_id for s in r.segments] == [1]
    r.seg.close()
    assert sorted(s.user_id for s in r.segments) == [1, 2]
    n = len(r.segments)
    r.feed(3, timeline(quiet(0.5), loud(1.0), quiet(2.0)), t0=T0 + 50)
    r.seg.flush()
    assert len(r.segments) == n                                # closed: later frames are ignored


def test_a_failing_callback_never_reaches_the_receiver_thread():
    calls = []

    def boom(seg):
        calls.append(seg.user_id)
        raise RuntimeError("downstream queue exploded")

    clock = FakeClock(T0)
    s = Segmenter(boom, clock, **EXACT)
    for uid in (1, 2):
        t = T0
        for fr in sg.to_frames(timeline(quiet(0.5), loud(0.6), quiet(1.5))):
            clock.set(t)
            s.feed(uid, fr, t)                                 # must not raise
            t += 0.02
    assert calls == [1, 2]
    assert s.stats()["callback_errors"] == 2


def test_chunks_of_any_whole_sample_size_give_the_same_segments():
    x = timeline(quiet(1.0), loud(1.0, 7), quiet(2.0))
    ref = Rig(**EXACT)
    ref.feed(1, x)
    ref.clock.set(T0 + 30)
    ref.seg.poll()
    data = b"".join(sg.to_frames(x))
    for chunk in (1000, 7680, 1996):
        r = Rig(**EXACT)
        for off in range(0, len(data), chunk):
            t = T0 + off / 192000.0
            r.clock.set(t)
            r.seg.feed(1, data[off:off + chunk], t)
        r.clock.set(T0 + 30)
        r.seg.poll()
        assert len(r.segments) == 1, chunk
        assert r.segments[0].start == pytest.approx(ref.segments[0].start, abs=0.021), chunk
        assert r.segments[0].end == pytest.approx(ref.segments[0].end, abs=0.021), chunk


def test_garbage_input_is_counted_not_raised():
    r = Rig(**EXACT)
    r.seg.feed(1, b"", T0)
    r.seg.feed(1, b"abc", T0)
    r.seg.feed(1, None, T0)
    assert r.segments == []
    assert r.seg.stats()["bad_chunks"] >= 2


def test_stereo_to_mono_mixes_both_channels():
    n = 960
    t = np.arange(n) / 48000.0
    x = (8000 * np.sin(2 * np.pi * 440 * t)).astype(np.int16)
    same = stereo_to_mono(sg.stereo_bytes(x, x))
    assert np.array_equal(same, x)
    left_only = stereo_to_mono(sg.stereo_bytes(x, np.zeros_like(x)))
    assert np.abs(left_only.astype(int) - (x.astype(int) // 2)).max() <= 1       # half amplitude, not dropped
    right_only = stereo_to_mono(sg.stereo_bytes(np.zeros_like(x), x))
    assert np.abs(right_only.astype(int) - (x.astype(int) // 2)).max() <= 1
    cancel = stereo_to_mono(sg.stereo_bytes(x, (-x.astype(np.int32)).astype(np.int16)))
    assert int(np.abs(cancel).max()) <= 1                       # documented: anti-phase stereo cancels


def test_speech_in_only_one_channel_is_still_heard():
    # her old mic path took one channel; a call can deliver one-sided stereo (a mono mic in a stereo
    # pair, a client that pans), and dropping a channel would make that person inaudible to her
    sig = timeline(quiet(1.0), loud(1.0, 3), quiet(2.0))
    pcm = np.clip(np.rint(sig * 32768.0), -32768, 32767).astype(np.int16)
    zero = np.zeros_like(pcm)
    for left, right in ((pcm, zero), (zero, pcm)):
        r = Rig(**EXACT)
        data = sg.stereo_bytes(left, right)
        for i in range(0, len(data), BLOCK_BYTES):
            t = T0 + i / 192000.0
            r.clock.set(t)
            r.seg.feed(1, data[i:i + BLOCK_BYTES], t)
        r.clock.set(T0 + 30)
        r.seg.poll()
        assert len(r.segments) == 1
        assert r.segments[0].level_dbfs == pytest.approx(-25.0 - 6.0, abs=1.5)      # (L+R)/2: half amplitude


def test_odd_sized_chunks_are_counted_and_never_raise():
    r = Rig(**EXACT)
    data = b"".join(sg.to_frames(timeline(quiet(0.5), loud(0.5))))
    for i in range(0, len(data), 1001):
        r.seg.feed(1, data[i:i + 1001], T0 + i / 192000.0)
    assert r.seg.stats()["bad_chunks"] > 100


def test_a_hint_never_lets_room_noise_count_as_voice():
    # Measured before the fix: with the hint relief applied after the room-noise floor, a -50 dBFS room
    # kept every hinted segment open for as long as the hint lasted (+260 ms on every utterance, up to
    # 3 s when the client forgot to say it stopped).
    r = Rig(**EXACT)
    room = lambda d, s: sg.noise(d, -50.0, seed=s)
    r.clock.set(T0)
    r.seg.speaking(1, True)
    r.feed(1, timeline(room(1.0, 1), loud(1.0, 2), room(2.5, 3)))
    r.clock.set(T0 + 30)
    r.seg.poll()
    assert len(r.segments) == 1
    assert r.segments[0].duration == pytest.approx(1.0, abs=0.1)


def test_overlap_history_and_idle_users_are_pruned():
    r = Rig(**EXACT, user_ttl_s=60.0)
    for k in range(30):                                       # 30 utterances, a minute apart
        r.feed(1 + (k % 3), timeline(quiet(0.5), loud(0.5, k)), t0=T0 + 60.0 * k)
    r.clock.set(T0 + 60.0 * 30 + 5)
    r.seg.poll()
    st = r.seg.stats()
    assert len(r.segments) == 30
    assert st["recent_spans"] <= 2                            # only the last ~40 s of spans are kept
    assert st["tracked_users"] <= 3
    r2 = Rig(**EXACT, user_ttl_s=30.0)
    r2.feed(7, timeline(quiet(0.5), loud(0.5, 1), quiet(1.5)), t0=T0)
    r2.feed(8, timeline(quiet(0.5), loud(0.5, 2), quiet(1.5)), t0=T0 + 100)     # user 7 has been silent for 100 s
    r2.clock.set(T0 + 110)
    r2.seg.poll()
    assert sorted(r2.seg.stats()["users"]) == [8] and r2.seg.stats()["evicted"] == 1


# ---------------------------------------------------------------- threads

def test_frames_from_many_threads_and_a_timer_thread_keep_users_apart():
    clock = FakeClock(T0)

    class Serial(Collector):
        """Fails the test if the segmenter ever runs the callback on two threads at once."""
        def __init__(self):
            super().__init__()
            self.busy = threading.Lock()
            self.overlaps = 0

        def __call__(self, s):
            if not self.busy.acquire(blocking=False):
                self.overlaps += 1
                return
            try:
                super().__call__(s)
                for _ in range(2000):                      # keep the callback busy long enough to be caught
                    pass
            finally:
                self.busy.release()

    col = Serial()
    seg = Segmenter(col, clock, **EXACT)
    users = [11, 12, 13, 14]
    script = timeline(quiet(0.5), loud(0.6, 1), quiet(1.2), loud(0.6, 2), quiet(1.2), loud(0.6, 3), quiet(2.0))
    frames = sg.to_frames(script)
    errors = []
    horizon = [T0]
    # One shared call clock in production: keep the feeders in lock-step (one frame each per round)
    # so their `t` values agree, and let the OS interleave the work inside each round.
    barrier = threading.Barrier(len(users) + 1, timeout=30)

    def feeder(uid):
        try:
            for i, fr in enumerate(frames):
                t = T0 + i * 0.02
                seg.feed(uid, fr, t)
                horizon[0] = max(horizon[0], t)
                barrier.wait()
        except Exception as e:                                   # pragma: no cover
            errors.append(e)
            barrier.abort()

    def poller():
        try:
            for _ in range(len(frames)):
                seg.poll(now=horizon[0])
                barrier.wait()
        except Exception as e:                                   # pragma: no cover
            errors.append(e)
            barrier.abort()

    threads = [threading.Thread(target=feeder, args=(u,)) for u in users] + [threading.Thread(target=poller)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=60)
    assert not errors
    seg.poll(now=T0 + 100)
    seg.flush()
    for u in users:
        mine = [s for s in col.segments if s.user_id == u]
        assert len(mine) == 3, (u, len(mine))
        starts = sorted(s.start - T0 for s in mine)
        assert starts == pytest.approx([0.5, 2.3, 4.1], abs=0.03)
    assert seg.stats()["callback_errors"] == 0
    assert col.overlaps == 0                                   # one drainer at a time, on whichever thread finished a segment


def test_start_runs_a_timer_thread_that_closes_segments():
    # The timer thread polls the REAL clock, so this one test waits (briefly) on an event, with a
    # failsafe timeout; it does not sleep a fixed time.
    import time
    got = threading.Event()
    seg = Segmenter(lambda s: got.set(), time.monotonic, hangover_s=0.05, preroll_s=0.0, tail_s=0.0, **EXACT)
    seg.start(interval_s=0.01)
    try:
        t = time.monotonic()
        for i, fr in enumerate(sg.to_frames(timeline(loud(0.5, 1)))):
            seg.feed(1, fr, t + i * 0.02)
        # frames carry times up to t+0.5; the timer must close the segment about 0.05 s after the clock passes that
        assert got.wait(timeout=10.0)
    finally:
        seg.close()
    assert seg._timer is None or not seg._timer.is_alive()
