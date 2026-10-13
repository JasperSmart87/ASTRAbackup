"""Real-time checks (about 40 s): the 20 ms player thread's jitter while Whisper is busy, and RSS.

The voice process runs the discord.py AudioPlayer thread, the Piper synthesis
worker and the Whisper worker in ONE process (plan 3.2). The player thread is the
clock of the outgoing voice: if read() is called late, the listener hears it.
The plan's bar is p99 jitter <= 5 ms with STT busy; if this fails the answer is
to move the engines into a child process (not built, by decision).

PlayerLoop (t_support) copies discord.py's AudioPlayer._do_run pacing and does
the real libopus encode of every frame, which is the work send_audio_packet does
on that thread besides the socket write. Run with -s to see the numbers.
"""
import time

import numpy as np

from astra_voice import tts_source as T
from astra_voice.tests import t_support as S

SECONDS = 20.0

# ~28 s of her speech, so the player never reaches the end inside the window.
LONG = ("I think the rain changes how a room sounds, and I like that. It makes everything feel closer, and a little "
        "slower, and it gives me a reason to stay with one thought for longer than I usually would. When I was "
        "looking at the garden earlier the surface of the pond was full of small rings, and each one disappeared "
        "before I could decide what it reminded me of. I would like to hear what you were thinking about, and I "
        "would like to hear it slowly, with nothing else going on. Tell me about your evening, and what you ate, "
        "and whether the film was any good. I have been wondering about the way the light falls on the water.")


def _long_segment():
    """~14 s of speech: the 'long segment' STT is busy on."""
    parts = [S.call_clip(S.CALL_SENTENCES[i][0], lead_s=0.2, tail_s=0.2, seed=i) for i in (0, 1, 2)]
    parts.append(S.call_clip(S.CALL_SENTENCES[4][0], lead_s=0.2, tail_s=0.8, seed=9))
    return np.concatenate(parts)


def _run(stt_busy: bool, seconds: float):
    T.warm()
    long_pcm = _long_segment()
    got = []
    tr = S.make_transcriber(got.append, lambda: ["Jasper", "Morgan"])
    tr.start()
    src = T.PiperSource(LONG)
    player = S.PlayerLoop(src)
    t0 = time.perf_counter()
    player.start()
    n = 0
    while time.perf_counter() - t0 < seconds:
        if stt_busy and tr.stats()["queue_len"] < 2:
            tr.submit(S.make_seg(1, long_pcm, start=float(n)))
            n += 1
        time.sleep(0.05)
    elapsed = time.perf_counter() - t0
    player.end.set()
    player.join(3)
    src.stop()
    stats = tr.stats()
    tr.stop(10)
    assert player.error is None, player.error
    busy_s = sum(t.decode_ms for t in got) / 1000.0
    return dict(player=player, src=src, stats=stats, got=got, elapsed=elapsed, busy_frac=busy_s / elapsed,
                seg_s=len(long_pcm) / 16000.0)


def test_player_jitter_p99_with_stt_busy_for_20_seconds(quiet_machine):
    # quiet_machine (conftest): this measures TIME, so it skips with the reason on a busy box instead of
    # failing on the load (hygiene review: p99 25 ms at about 100% CPU, 1.97 ms at 25-30%)
    r = _run(True, SECONDS)
    p, src = r["player"], r["src"]
    j = S.jitter_stats(p.called_at)
    rd = np.array(p.read_s) * 1000.0
    print("[measured] STT busy (%.0f%% of %.0f s decoding %d x %.1f s segments, last decode %.0f ms), Piper source playing:"
          % (100 * r["busy_frac"], r["elapsed"], r["stats"]["transcribed"], r["seg_s"], r["stats"]["last_decode_ms"]))
    print("[measured]   %d frames; jitter vs the 20 ms grid: p50 %.2f ms, p99 %.2f ms, max %.2f ms, >5 ms %.2f%%, >20 ms %d frames"
          % (j["n"], j["p50_ms"], j["p99_ms"], j["max_ms"], 100 * j["over_5ms"], j["over_20ms"]))
    print("[measured]   interval error p99 %.2f ms max %.2f ms; read() itself p99 %.3f ms max %.3f ms; underruns %d (first audio %.2f s)"
          % (j["interval_p99_ms"], j["interval_max_ms"], np.percentile(rd, 99), rd.max(), src.underruns, src.first_audio_s))
    assert r["busy_frac"] > 0.6, "STT was not actually busy: the measurement is meaningless"
    assert set(p.sizes) == {T.FRAME_BYTES} and not p.finished_by_source
    assert j["p99_ms"] <= 5.0, "plan bar missed: move the engines to a child process (not built)"
    assert j["over_20ms"] <= 5
    # the only silence is the lead-in before Piper's first sentence (<= first audio + two frames)
    assert src.underruns * T.FRAME_S <= (src.first_audio_s or 0) + 0.1


def test_player_jitter_baseline_with_nothing_else_running(quiet_machine):
    r = _run(False, 6.0)
    j = S.jitter_stats(r["player"].called_at)
    print("[measured] idle baseline (Piper playing only): p50 %.2f ms, p99 %.2f ms, max %.2f ms over %d frames"
          % (j["p50_ms"], j["p99_ms"], j["max_ms"], j["n"]))
    assert j["p99_ms"] <= 5.0


def test_process_rss_with_both_engines_loaded_and_busy():
    """Whole-process figure: discord + libopus + Whisper base + Piper loaded and used.
    The pytest process itself is included, so this is an upper bound for the voice
    process. Plan bar: <= 1.0 GB for the whole voice process."""
    T.warm()
    S.shared_whisper()
    got, tr = [], None
    tr = S.make_transcriber(got.append)
    tr.start()
    tr.submit(S.make_seg(1, _long_segment()))
    pcm = T.synthesize_to_pcm48k(LONG)
    assert tr.wait_idle(60) and len(pcm) > 0
    tr.stop(10)
    cur, peak = S.rss_mb(), S.peak_rss_mb()
    print("[measured] RSS of the test process with discord, Opus, Whisper base int8 and Piper loaded: current %.0f MB, peak %.0f MB (plan <= 1000 MB)"
          % (cur, peak))
    assert cur <= 1000.0 and peak <= 1000.0
