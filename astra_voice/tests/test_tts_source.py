"""tts_source.py: frames, stop, underruns, the reply cap, and her real voice.

The first half runs on fake synthesis (a sine wave generator, no Piper, no
sleeping on real time: an injected clock and Events). The second half loads the
real en_GB-alba-medium voice from her repo, read in place.
"""
import threading
import time

import numpy as np
import pytest

import discord

from astra_voice import tts_source as T
from astra_voice.tts_source import FRAME_BYTES, PiperSource
from astra_voice.tests import t_support as S

SR = 22050


def sine(seconds, freq=440.0, amp=0.5, sr=SR):
    t = np.arange(int(round(seconds * sr))) / sr
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def fake_chunks(*seconds, gate=None, after_first=None):
    """A chunks= callable yielding one sine chunk per duration (22.05 kHz mono)."""
    def chunks(text):
        for i, s in enumerate(seconds):
            if gate is not None and i == 0:
                gate.wait(10)
            if after_first is not None and i == 1:
                after_first.wait(10)
            yield SR, sine(s)
    return chunks


def drain(src, limit=100000):
    out = []
    for _ in range(limit):
        d = src.read()
        if not d:
            break
        out.append(d)
    return out


# ---- frames ---------------------------------------------------------------------

def test_every_frame_is_exactly_3840_bytes_and_the_end_is_empty_bytes():
    src = PiperSource("anything", chunks=fake_chunks(0.5, 0.33))
    assert src.wait_ready(5)
    assert src.join(5)
    frames = drain(src)
    assert all(len(f) == FRAME_BYTES == 3840 for f in frames)
    # 0.83 s of audio = 41.5 frames -> 42, the last one zero-padded
    assert len(frames) == 42
    assert src.read() == b"" and src.read() == b""            # and it stays ended
    assert src.finished and src.underruns == 0 and src.error is None


def test_last_frame_is_zero_padded_not_truncated():
    src = PiperSource("x", chunks=fake_chunks(0.5), gain=1.0)     # 0.5 s = exactly 25 frames: no padding needed
    src.join(5)
    assert len(drain(src)) == 25
    src = PiperSource("x", chunks=fake_chunks(0.505), gain=1.0)   # 0.505 s = 25.25 frames -> 26, last one mostly zeros
    src.join(5)
    frames = drain(src)
    assert len(frames) == 26
    last = np.frombuffer(frames[-1], np.int16)
    assert np.all(last[int(0.25 * 960) * 2 + 8:] == 0)           # the tail after the real samples is silence
    assert np.any(last[:int(0.25 * 960) * 2 - 8] != 0)           # and the head is the signal


def test_resample_22050_to_48000_is_exact_and_stereo():
    mono = sine(1.0, freq=1000.0, amp=0.5)
    pcm = T.to_pcm48k_stereo(mono, SR, gain=1.0)
    st = np.frombuffer(pcm, np.int16).reshape(-1, 2)
    assert st.shape[0] == 48000                                   # 22050 * 320 / 147 = 48000, no drift
    assert np.array_equal(st[:, 0], st[:, 1])
    spec = np.abs(np.fft.rfft(st[:, 0].astype(np.float64)))
    peak_hz = float(np.argmax(spec)) * 48000.0 / st.shape[0]
    assert abs(peak_hz - 1000.0) <= 1.0                           # pitch unchanged by the conversion
    assert 0.45 * 32767 < st.max() <= 0.55 * 32767


def test_gain_scales_and_never_clips():
    loud = T.to_pcm48k_stereo(np.clip(sine(0.2, amp=1.0) * 1.3, -1, 1), SR, gain=1.0)
    a = np.frombuffer(loud, np.int16)
    assert a.max() <= 32767 and a.min() >= -32768              # int16 range respected (clipped, not wrapped)
    quiet = np.frombuffer(T.to_pcm48k_stereo(sine(0.2, amp=1.0), SR, gain=0.5), np.int16)
    assert 0.4 * 32767 < quiet.max() < 0.62 * 32767


def test_is_opus_false_and_is_an_audio_source():
    src = PiperSource("x", chunks=fake_chunks(0.1))
    assert src.is_opus() is False
    assert isinstance(src, discord.AudioSource)
    src.cleanup()


def test_empty_or_unspeakable_text_ends_at_once():
    src = PiperSource("   ***   ", chunks=fake_chunks(1.0))
    src.join(5)
    assert src.read() == b""
    src2 = PiperSource("", chunks=lambda t: iter(()))
    src2.join(5)
    assert src2.read() == b""


# ---- stop -------------------------------------------------------------------------

def test_stop_takes_effect_on_the_very_next_read():
    src = PiperSource("x", chunks=fake_chunks(2.0))
    assert src.wait_ready(5)
    for _ in range(10):
        assert len(src.read()) == FRAME_BYTES
    t0 = time.perf_counter()
    src.stop()
    nxt = src.read()
    dt = time.perf_counter() - t0
    assert nxt == b"" and src.read() == b""
    assert dt < 0.001, "stop() -> read() took %.3f ms" % (dt * 1000)       # well inside one 20 ms frame
    src.stop()                                                              # idempotent
    src.cleanup()


def test_stop_while_the_worker_is_still_synthesising_ends_the_worker():
    release = threading.Event()
    src = PiperSource("x", chunks=fake_chunks(0.4, 5.0, after_first=release))
    assert src.wait_ready(5)                                      # first chunk is in; the worker waits for `release`
    src.stop()
    assert src.read() == b""
    release.set()
    assert src.join(5), "worker did not end after stop()"
    assert src.read() == b"" and not list(src._frames)            # nothing was queued after the stop


def test_cleanup_is_what_the_player_calls_and_is_safe_twice():
    src = PiperSource("x", chunks=fake_chunks(1.0))
    src.wait_ready(5)
    src.cleanup()
    src.cleanup()
    assert src.read() == b""


# ---- underrun, stall, failure -----------------------------------------------------

def test_silence_while_the_next_frame_is_not_ready_never_the_end():
    gate = threading.Event()
    src = PiperSource("x", chunks=fake_chunks(0.2, gate=gate))
    for _ in range(25):
        f = src.read()
        assert f == bytes(FRAME_BYTES)                           # a frame of silence, NOT b"" (that would end playback)
    assert src.underruns == 25
    gate.set()
    assert src.wait_ready(5)
    frames = drain(src)
    assert len(frames) == 10 and any(np.any(np.frombuffer(f, np.int16)) for f in frames)


def test_a_stalled_worker_ends_the_source_instead_of_hanging():
    fc = S.FakeClock()
    gate = threading.Event()
    src = PiperSource("x", chunks=fake_chunks(1.0, gate=gate), clock=fc, stall_s=5.0)
    assert src.read() == bytes(FRAME_BYTES)
    fc.advance(4.9)
    assert src.read() == bytes(FRAME_BYTES)
    fc.advance(0.2)
    assert src.read() == b""
    assert "stalled" in (src.error or "")
    gate.set()


def test_a_synthesis_error_plays_what_was_made_then_ends_with_the_reason():
    def chunks(text):
        yield SR, sine(0.1)
        raise RuntimeError("onnx exploded")
    src = PiperSource("x", chunks=chunks)
    assert src.join(5)
    frames = drain(src)
    assert len(frames) == 5
    assert "onnx exploded" in src.error and src.read() == b""


def test_missing_voice_fails_at_construction_not_inside_the_worker(tmp_path):
    with pytest.raises(FileNotFoundError):
        PiperSource("hello", voice_path=str(tmp_path / "no-such-voice.onnx"))
    # and an explicit path is never quietly replaced by the default voice
    with pytest.raises(FileNotFoundError):
        T.find_piper_voice(str(tmp_path / "no-such-voice.onnx"))


# ---- the player thread against a fake clock ----------------------------------------

def test_player_thread_on_a_fake_clock_gets_silence_then_audio_then_the_end():
    """discord.py's pacing loop (replicated in t_support.PlayerLoop) driven by a
    fake clock: no real 20 ms sleeps. While synthesis is blocked the player must get
    steady silence frames and never wait; once released, audio; then b'' exactly once."""
    fc = S.FakeClock()
    gate = threading.Event()
    src = PiperSource("x", chunks=fake_chunks(1.0, gate=gate), clock=fc, stall_s=1e9)

    def tick(dt):                       # a fake 'sleep': advance the clock, yield the CPU a hair
        fc.advance(dt)
        time.sleep(0.0003)
    player = S.PlayerLoop(src, encode=False, clock=fc, sleep=tick)
    player.start()
    deadline = time.time() + 5
    while len(player.called_at) < 60 and time.time() < deadline:
        time.sleep(0.001)
    assert len(player.called_at) >= 60
    gate.set()
    player.join(10)
    assert not player.is_alive() and player.error is None and player.finished_by_source
    assert set(player.sizes) == {FRAME_BYTES}
    assert player.sizes.count(FRAME_BYTES) == len(player.sizes)
    assert src.underruns >= 60
    audio_frames = src.frames_read
    assert audio_frames == 50                                     # 1.0 s of speech = 50 frames, all delivered
    assert max(player.read_s) < 0.005                             # read() never waited on the worker
    # on the fake clock the schedule is exactly one frame per 20 ms
    j = S.jitter_stats(player.called_at)
    assert j["p99_ms"] < 1e-6, j


# ---- text: markup, sentences, the cap -----------------------------------------------

def test_clean_for_speech_removes_what_piper_would_pronounce():
    assert T.clean_for_speech("**Hello** there, ## friend") == "Hello there, friend"
    assert T.clean_for_speech("see https://example.com/a?b=1 now") == "see a link now"
    assert T.clean_for_speech("great " + chr(0x1F600) + " day") == "great day"
    assert T.clean_for_speech("- one\n- two\n3. three") == "one two three"
    assert T.clean_for_speech(None) == ""


def test_split_sentences_handles_abbreviations_and_decimals():
    assert T.split_sentences("Hello there. How are you? Fine!") == ["Hello there.", "How are you?", "Fine!"]
    assert T.split_sentences("Dr. Smith said it costs 3.5 pounds. Then he left.") == \
        ["Dr. Smith said it costs 3.5 pounds.", "Then he left."]
    assert T.split_sentences("So do I. Anyway, let us go.") == ["So do I.", "Anyway, let us go."]
    assert T.split_sentences("J. Smith arrived. Good.") == ["J. Smith arrived.", "Good."]
    assert T.split_sentences("no punctuation at all") == ["no punctuation at all"]
    assert T.split_sentences("") == []


LONG_REPLY = ("I think the rain changes how a room sounds, and I like that. It makes everything feel closer, and a "
              "little slower. When I was looking at the garden earlier the pond was full of small rings, and each "
              "one disappeared before I could decide what it reminded me of. I would like to hear what you were "
              "thinking about.")


def test_cap_reply_two_sentences_by_default():
    out = T.cap_reply(LONG_REPLY)
    assert out == "I think the rain changes how a room sounds, and I like that. It makes everything feel closer, and a little slower."
    assert T.cap_reply(LONG_REPLY, max_sentences=1) == "I think the rain changes how a room sounds, and I like that."
    assert T.cap_reply(LONG_REPLY, max_sentences=9, max_seconds=1000).count(".") == 4


def test_cap_reply_respects_the_time_budget():
    out = T.cap_reply(LONG_REPLY, max_sentences=4, max_seconds=8.0)
    assert T.estimate_seconds(out) <= 8.0
    assert out.startswith("I think the rain")
    # one huge sentence is cut at a clause boundary and closed with a full stop
    huge = ("I was thinking about the way the light moves across the garden in the morning, and how it changes the colour "
            "of everything it touches, and how slow the afternoon feels when nobody is talking, and what that means.")
    cut = T.cap_reply(huge, max_seconds=5.0)
    assert T.estimate_seconds(cut) <= 5.0 and cut.endswith(".") and len(cut) < len(huge)
    assert huge.startswith(cut[:-1])


def test_cap_reply_edge_cases():
    assert T.cap_reply("") == "" and T.cap_reply("   ") == "" and T.cap_reply(None) == ""
    assert T.cap_reply("Yes.") == "Yes."
    assert T.cap_reply("**Yes**, of course.") == "Yes, of course."
    # a reply that is already short comes back unchanged (modulo whitespace)
    assert T.cap_reply("Sure.  Give me a   moment.") == "Sure. Give me a moment."


def test_estimate_seconds_is_monotonic_in_words_and_pauses():
    a = T.estimate_seconds("one two three four five")
    b = T.estimate_seconds("one two three four five six")
    c = T.estimate_seconds("one, two, three, four, five")
    assert 0 < a < b and c > a
    assert T.estimate_seconds("") == 0.0


# ---- her real voice ------------------------------------------------------------------

REPLIES = [
    "I think the rain changes how a room sounds, and I like that.",
    "It makes everything feel closer, and a little slower.",
    "Yes, I remember. The garden was quiet and the light was low.",
    "I was looking at the pond earlier, and the surface was full of small rings.",
    "Each one disappeared before I could decide what it reminded me of.",
    "I would like to hear what you were thinking about.",
    "Not much, honestly. I read for a while and then watched the window.",
    "That is a good question, and I am not sure I have a good answer yet.",
    "Morgan, it is lovely to meet you. Jasper has told me a little about you.",
    "I am here, I can hear you, and I am happy to keep listening.",
    "Maybe. It depends on what you mean by that, and who is asking.",
    "Sure, give me a moment to think it over.",
    "The film was slow, but the ending stayed with me for a long time, which is more than I can say for most things I watch.",
    "No, I had not noticed that. Thank you for telling me.",
    "We could meet at the station at half past seven, if that suits everyone.",
    "Hello, I am Astra. It is good to be on the call with you both.",
]


def test_voice_is_found_in_her_repo_and_never_copied():
    p = T.find_piper_voice()
    assert p.replace("\\", "/").endswith("en_GB-alba-medium.onnx")
    import os
    assert os.path.isfile(p + ".json")


def test_synthesize_to_pcm48k_whole_frames_audible_unclipped_and_estimate_matches():
    errs = []
    for text in REPLIES:
        pcm = T.synthesize_to_pcm48k(text)
        assert len(pcm) % FRAME_BYTES == 0 and len(pcm) > 0
        a = np.frombuffer(pcm, np.int16).reshape(-1, 2)
        assert np.array_equal(a[:, 0], a[:, 1])
        assert 0.5 * 32767 < np.abs(a).max() <= 0.8 * 32767 + 1500    # audible; gain 0.8 plus resampler overshoot, no clipping
        secs = len(pcm) / FRAME_BYTES * T.FRAME_S
        errs.append((T.estimate_seconds(text) - secs, secs))
    e = np.array([x[0] for x in errs])
    total_est = sum(T.estimate_seconds(t) for t in REPLIES)
    total_real = sum(x[1] for x in errs)
    S_ = "[measured] estimate_seconds vs her voice on %d replies: mean abs error %.2f s, worst %.2f s, total est %.1f s vs real %.1f s" % (
        len(REPLIES), float(np.mean(np.abs(e))), float(np.max(np.abs(e))), total_est, total_real)
    print(S_)
    assert np.mean(np.abs(e)) < 0.8 and np.max(np.abs(e)) < 1.6
    assert abs(total_est - total_real) / total_real < 0.12


def test_capped_reply_really_speaks_within_the_budget():
    capped = T.cap_reply(LONG_REPLY * 2, max_sentences=2, max_seconds=10.0)
    secs = len(T.synthesize_to_pcm48k(capped)) / FRAME_BYTES * T.FRAME_S
    full = len(T.synthesize_to_pcm48k(LONG_REPLY * 2)) / FRAME_BYTES * T.FRAME_S
    print("[measured] cap_reply: %.1f s of speech instead of %.1f s (limit 10 s)" % (secs, full))
    assert secs <= 10.0 * 1.2 and full > 2 * secs


def test_piper_source_streams_her_voice_in_whole_frames():
    text = "Hello, I am Astra. It is good to be on the call with you both. I am listening."
    T.warm()
    src = PiperSource(text)
    assert src.wait_ready(10)
    assert src.join(10) and src.error is None
    frames = drain(src)
    assert len(frames) > 100 and all(len(f) == FRAME_BYTES for f in frames)
    assert src.read() == b""
    ref = len(T.synthesize_to_pcm48k(text)) / FRAME_BYTES
    assert abs(len(frames) - ref) / ref < 0.15                    # same voice, same text, same length (Piper is stochastic)
    print("[measured] PiperSource: %d frames (%.1f s), first audio after %.2f s, %d underruns" % (
        len(frames), len(frames) * T.FRAME_S, src.first_audio_s, src.underruns))
    assert src.first_audio_s < 2.0


def test_stop_latency_with_the_real_voice():
    src = PiperSource(LONG_REPLY * 3)
    assert src.wait_ready(10)
    got = [src.read() for _ in range(25)]
    assert all(len(g) == FRAME_BYTES for g in got)
    lat = []
    t0 = time.perf_counter()
    src.stop()
    nxt = src.read()
    lat.append(time.perf_counter() - t0)
    assert nxt == b""
    assert src.join(5), "the synthesis worker kept running after stop()"
    print("[measured] stop() -> next read() returned b'' in %.3f ms; worker ended" % (lat[0] * 1000))
    assert lat[0] < 0.005


def test_her_frames_are_valid_opus_encoder_input_at_play_kwargs():
    S.load_opus()
    import discord.opus as opus
    enc = opus.Encoder(**T.PLAY_KWARGS)
    src = PiperSource("Good evening. I am here, and I can hear you.")
    assert src.wait_ready(10)
    assert src.join(10)
    sizes = []
    for f in drain(src):
        pkt = enc.encode(f, enc.SAMPLES_PER_FRAME)
        assert 0 < len(pkt) <= 1275
        sizes.append(len(pkt))
    kbps = np.mean(sizes) * 8 / 0.02 / 1000.0
    print("[measured] her voice at voip/64k: %.1f kbps mean over %d packets" % (kbps, len(sizes)))
    assert T.PLAY_KWARGS == {"application": "voip", "bitrate": 64}
