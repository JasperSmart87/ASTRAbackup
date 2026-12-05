"""A hundred minutes of call, on a fake clock: fast, with memory that does not grow.

WHY: a voice call can last hours and the receiver thread never restarts; a per-frame leak of even
a few hundred bytes is a slow crash, and a segmenter that is only quick on a ten-second test is
no proof. The call is the three-speaker scenario (real Opus, bot dropped) repeated back to back
with advancing time: about 146 repetitions, 1,460 utterances.
"""
import time
import tracemalloc

import pytest

from astra_voice.rig import CLEAN, FakeClock, JASPIE, MORGAN, SAM, drive, render, three_speakers
from astra_voice.segment import Segmenter

SIM_MINUTES = 100


class Tally:
    """Counts segments and drops the audio, so the TEST does not hold 1,460 x 100 kB."""

    def __init__(self):
        self.n = 0
        self.by_user = {}
        self.overlapped = 0
        self.clipped = 0
        self.max_pcm_s = 0.0
        self.last_start = -1.0
        self.ordered = True

    def __call__(self, s):
        self.n += 1
        self.by_user[s.user_id] = self.by_user.get(s.user_id, 0) + 1
        self.overlapped += int(s.overlapped)
        self.clipped += int(s.clipped)
        self.max_pcm_s = max(self.max_pcm_s, len(s.pcm16k) / 16000.0)


def test_100_simulated_minutes_run_fast_and_memory_stays_flat():
    call = render(three_speakers(), CLEAN)
    frames = [(u, p, t) for (u, p, t) in call.frames(time_mode="capture")]       # decoded once, replayed
    period = call.duration_s + 1.0
    loops = int(SIM_MINUTES * 60 / period)
    tally = Tally()
    clk = FakeClock(0.0)
    seg = Segmenter(tally, clk)
    trace = {}

    def gen():
        for k in range(loops):
            if k == loops - 25:                                  # steady state: start measuring memory
                tracemalloc.start()
                trace["before"] = tracemalloc.get_traced_memory()[0]
            dt = k * period
            for (u, pcm, t) in frames:
                yield ("frame", u, pcm, t + dt)

    t0 = time.perf_counter()
    try:
        drive(seg, gen(), clk)
        cur, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    wall = time.perf_counter() - t0
    simulated = loops * period
    print("\nsimulated %.0f min in %.1f s wall (%.0fx realtime), %d frames, %d segments"
          % (simulated / 60, wall, simulated / wall, len(frames) * loops, tally.n))

    # every repetition: ten utterances on three accounts, the overlapping pair flagged, never merged
    assert tally.n == 10 * loops
    assert tally.by_user == {JASPIE: 4 * loops, MORGAN: 3 * loops, SAM: 3 * loops}
    assert tally.overlapped == 2 * loops
    assert tally.clipped == 0 and tally.max_pcm_s < 12.0
    st = seg.stats()
    assert st["callback_errors"] == 0 and st["queued"] == 0
    assert st["tracked_users"] <= 3 and st["recent_spans"] <= 40         # per-user and overlap bookkeeping is pruned
    assert all(u["buffered_blocks"] < 700 and not u["active"] for u in st["users"].values())
    # fast: 6,000 s of audio in well under a minute even on a busy machine (measured: about 100x realtime or better)
    assert wall < 90.0
    # flat: the last 25 repetitions (17 simulated minutes) did not grow the heap
    growth = cur - trace["before"]
    assert growth < 1_000_000, "heap grew %d bytes over 25 repetitions" % growth
    assert peak - trace["before"] < 20_000_000
