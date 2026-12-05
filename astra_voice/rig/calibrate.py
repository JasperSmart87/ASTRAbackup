"""Reproduce the numbers behind the segmenter's defaults (and the Stage-0 report).

Run (voice venv, cwd = tree root):
    python -m astra_voice.rig.calibrate [--quick]

Prints, with the real libopus in the loop at 64 kbps:
  1. the gate and the eight non-speech clips (segments per occurrence, and false segments per
     simulated hour of each clip played back to back),
  2. how quiet a talker can be before words are lost,
  3. segment boundary errors in milliseconds against the answer sheet,
  4. resampling quality (passband, aliasing),
  5. cost per frame and real-time factor.
Nothing is written to disk and nothing leaves the machine. --quick skips the hour-long runs.
"""
from __future__ import annotations

import argparse
import time

import numpy as np
from scipy import signal

from . import clips as _clips
from .drive import Collector, FakeClock, drive, events
from .render import CLEAN, HARSH, render
from .scenario import Participant, Scenario, three_speakers
from .score import score
from .corpus import human_ids
from ..segment import _DECIM_FIR, Segmenter, resample_48k_to_16k


def _p(x, q):
    return float(np.percentile(x, q)) if len(x) else float("nan")


def clip_table(reps: int = 3) -> None:
    print("1a. non-speech clips through Opus 64 kbps: segments over %d occurrences each" % reps)
    print("    %-20s %-34s %s" % ("clip", "level", "room floor -62 / none ; vad continuous / dtx"))
    for spec in _clips.SPECS:
        cells = []
        for floor in (-62.0, -120.0):
            for vad in ("continuous", "dtx"):
                sc = Scenario([Participant(1, "u", noise_floor_db=floor, vad=vad)], seed=5)
                t = 1.0
                for _ in range(reps):
                    t = sc.clip(1, spec.name, t) + 1.0
                sc.duration_s = t + 3.0
                call = render(sc, CLEAN)
                col, clk = Collector(), FakeClock()
                drive(Segmenter(col, clk), events(call, time_mode="capture"), clk)
                cells.append(len(col.segments))
        lvl = ("%.0f dBFS %s" % (spec.level_dbfs, "peak" if spec.peak else "RMS")) if spec.level_dbfs > -100 else "digital zero"
        print("    %-20s %-34s %s" % (spec.name, lvl, cells))


def false_per_hour(hours: float = 1.0) -> None:
    print("1b. false segments per simulated hour of each clip played back to back (Opus decoded once, replayed)")
    total = 0
    for spec in _clips.SPECS:
        sc = Scenario([Participant(1, "u", noise_floor_db=-62.0, vad="continuous")], seed=5)
        end = sc.clip(1, spec.name, 0.5) + 1.0
        sc.duration_s = end
        call = render(sc, CLEAN)
        base = [(u, p, t) for (u, p, t) in call.frames(time_mode="capture")]
        period = call.duration_s
        loops = int(hours * 3600.0 / period)
        col, clk = Collector(), FakeClock()
        seg = Segmenter(col, clk)

        def gen():
            for k in range(loops):
                for (u, p, t) in base:
                    yield ("frame", u, p, t + k * period)
        t0 = time.perf_counter()
        drive(seg, gen(), clk)
        n = len(col.segments)
        total += n
        print("    %-20s %5d false segments in %.2f h (%d loops of %.0f s)   [%.0f s wall]"
              % (spec.name, n, loops * period / 3600.0, loops, period, time.perf_counter() - t0))
    print("    total over 8 hours of non-speech: %d" % total)


def level_sweep() -> None:
    print("2. quiet talkers (12 sentences each, Opus, capture times); active speech RMS in dBFS")
    for floor in (-62.0, -50.0):
        for vad, hints in (("dtx", False), ("dtx", True)):
            row = []
            for gain in (0, -6, -10, -14, -18, -22):
                sc = Scenario([Participant(1, "u", gain_db=gain, noise_floor_db=floor, vad=vad)], seed=2)
                t = 1.0
                for sid in human_ids():
                    t = sc.say(1, sid, t) + 1.4
                call = render(sc, CLEAN)
                col, clk = Collector(), FakeClock()
                drive(Segmenter(col, clk), events(call, hints=hints, time_mode="capture"), clk)
                s = score(call.truth, col.segments, offset_s=call.offset_s("capture"))
                row.append("%d:%d/%d" % (-23 + gain, len(s.matches), len(human_ids())))
            print("    room floor %4.0f dBFS, hints=%-5s  heard (level:n/12): %s" % (floor, hints, "  ".join(row)))


def boundary_errors() -> None:
    print("3. boundary errors in ms (positive start = began late, positive end = ended late), Opus in the loop")

    def pooled(label, imp, time_mode, hints, policy):
        st, en, n_truth, n_match, wrong, false = [], [], 0, 0, 0, 0
        calls = [render(three_speakers(), imp)]
        for voice, gain in (("a", 0), ("b", -5), ("c", -9)):
            sc = Scenario([Participant(1, "u", voice=voice, gain_db=gain, vad="dtx")], seed=2)
            t = 1.0
            for sid in human_ids():
                t = sc.say(1, sid, t) + 1.4
            calls.append(render(sc, imp))
        for call in calls:
            col, clk = Collector(), FakeClock()
            drive(Segmenter(col, clk), events(call, hints=hints, time_mode=time_mode, **policy), clk)
            s = score(call.truth, col.segments, offset_s=call.offset_s(time_mode))
            st += s.start_err_ms
            en += s.end_err_ms
            n_truth += len([t for t in call.truth if t.kind == "speech" and not t.bot])
            n_match += len(s.matches)
            wrong += len(s.wrong_user)
            false += len(s.false_segments)
        st, en = np.array(st), np.array(en)
        print("    %-34s n=%2d/%2d  start: mean %+4.0f p50 %+4.0f p95 %+4.0f max|.| %3.0f   end: mean %+4.0f p50 %+4.0f p95 %+4.0f max|.| %3.0f   wrong-user %d false %d"
              % (label, n_match, n_truth, st.mean(), _p(st, 50), _p(st, 95), np.abs(st).max(), en.mean(), _p(en, 50), _p(en, 95),
                 np.abs(en).max(), wrong, false))

    pooled("clean, arrival times", CLEAN, "arrival", False, {})
    pooled("clean, capture times", CLEAN, "capture", False, {})
    pooled("clean, capture, speaking hints", CLEAN, "capture", True, {})
    pooled("HARSH, capture, no hints", HARSH, "capture", False, dict(plaintext="accept", bad="silence"))
    pooled("HARSH, capture, speaking hints", HARSH, "capture", True, dict(plaintext="accept", bad="silence"))


def resampling() -> None:
    print("4. resampling 48 -> 16 kHz (level of a 0.5-amplitude tone after conversion, dB re the input tone)")
    fs = 48000
    t = np.arange(fs * 2) / fs
    row = []
    for f in (100, 1000, 3000, 5000, 7000, 7500):
        x = 0.5 * np.sin(2 * np.pi * f * t)
        y = resample_48k_to_16k(np.clip(np.rint(x * 32768), -32768, 32767).astype(np.int16)).astype(np.float64)[800:-800] / 32768
        row.append("%d Hz %+.2f" % (f, 10 * np.log10(np.mean(y ** 2) / np.mean(x ** 2))))
    print("    passband:  " + "  ".join(row))
    # float path, because the int16 output rounds an alias below 1 LSB (-98 dBFS) to exactly zero
    for label, fn in (("ours (float)", lambda x: signal.resample_poly(x, 1, 3, window=_DECIM_FIR)),
                      ("scipy default", lambda x: signal.resample_poly(x, 1, 3))):
        row = []
        for f in (9000, 10000, 12000, 15000, 20000):
            x = 0.5 * np.sin(2 * np.pi * f * t)
            y = fn(x)[800:-800]
            row.append("%d Hz %.1f" % (f, 10 * np.log10(np.mean(y ** 2) / np.mean(x ** 2) + 1e-30)))
        print("    aliasing %-14s " % label + "  ".join(row))


def cost() -> None:
    print("5. cost")
    rng = np.random.default_rng(0)
    noise = (rng.standard_normal(1920) * 30).astype(np.int16).tobytes()
    seg = Segmenter(lambda s: None, lambda: 0.0)
    n = 20000
    t0 = time.perf_counter()
    for i in range(n):
        seg.feed(1, noise, i * 0.02)
    print("    idle frame: %.1f us (%.2f%% of one core per user at 50 frames/s)" % ((time.perf_counter() - t0) / n * 1e6,
                                                                              (time.perf_counter() - t0) / n * 50 * 100))
    call = render(three_speakers(), CLEAN)
    sp = [(u, p, t) for (u, p, t) in call.frames(time_mode="capture")]
    col = Collector()
    clk = FakeClock()
    s2 = Segmenter(col, clk)
    t0 = time.perf_counter()
    drive(s2, (("frame", u, p, t) for (u, p, t) in sp), clk)
    dt = time.perf_counter() - t0
    print("    three-speaker call (%d frames, %d segments): %.1f us/frame average incl. resample and checks, %.0fx realtime"
          % (len(sp), len(col.segments), dt / len(sp) * 1e6, call.duration_s / dt))
    ok = [p for p in call.packets if p.kind == "ok"]
    mean_bytes = np.mean([len(p.payload) for p in ok])
    print("    Opus voip 64 kbps target: mean payload %.0f bytes = %.1f kbps while transmitting; %d of %d packets sent over the %.0f s call"
          % (mean_bytes, mean_bytes * 8 * 50 / 1000.0, len(call.packets), int(call.duration_s * 50), call.duration_s))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true", help="skip the hour-long false-segment runs")
    args = ap.parse_args(argv)
    seg = Segmenter(lambda s: None)
    print("defaults: gate on %.0f / off %.0f dBFS (after 120 Hz high-pass), floor margin +%.0f/+%.0f dB, onset %d blocks, "
          "hangover %.1f s, pre-roll %.1f s, tail %.1f s, cap %.0f s, min %.2f s, hint relief %.0f dB"
          % (seg.gate_on_db, seg.gate_off_db, seg.floor_margin_on_db, seg.floor_margin_off_db, seg.onset_blocks, seg.hangover_s,
             seg.preroll_blocks * 0.02, seg.tail_blocks * 0.02, seg.cap_blocks * 0.02, seg.min_segment_s, seg.hint_relief_db))
    clip_table()
    if not args.quick:
        false_per_hour()
    level_sweep()
    boundary_errors()
    resampling()
    cost()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
