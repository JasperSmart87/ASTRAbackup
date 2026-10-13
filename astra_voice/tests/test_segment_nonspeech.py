"""What the segmenter must NOT turn into an utterance, and the speech it must not lose doing so.

The Stage-0 done-test says "no text from the 8 non-speech clips". Whisper is the second line of
defence (vad_filter, the hallucination gate); this file is the first: silence, a quiet room, a loud
fan, hum, typing, a notification ping, desk knocks and breathing, all through a real 64 kbps Opus
encode and decode, must give no segment at all; and every sentence of real speech, in all three
voices, must still come out as exactly one segment.
"""
import numpy as np
import pytest

from astra_voice.rig import (CLEAN, CLIP_NAMES, Collector, FakeClock, Participant, Scenario, drive, events, render,
                             score)
from astra_voice.rig import signals as sg
from astra_voice.rig.corpus import human_ids, her_ids
from astra_voice.rig.render import _speech48
from astra_voice.segment import Segmenter

EXACT = dict(reject_tonal=False, reject_steady=False)


def run_clip(name, floor_db=-62.0, vad="continuous", reps=2, at=1.0, **seg_kw):
    sc = Scenario([Participant(1, "u", noise_floor_db=floor_db, vad=vad)], seed=5)
    t = at
    for _ in range(reps):
        t = sc.clip(1, name, t) + 1.0
    sc.duration_s = t + 3.0
    call = render(sc, CLEAN)                                  # real libopus, 64 kbps
    col, clk = Collector(), FakeClock()
    seg = Segmenter(col, clk, **seg_kw)
    drive(seg, events(call, time_mode="capture"), clk)
    return col.segments, seg


@pytest.mark.parametrize("floor_db", [-62.0, -120.0])
@pytest.mark.parametrize("name", CLIP_NAMES)
def test_no_segment_from_any_of_the_eight_non_speech_clips(name, floor_db):
    segs, seg = run_clip(name, floor_db)
    assert segs == [], "%s produced %s" % (name, [(round(s.start, 2), round(s.duration, 2)) for s in segs])


@pytest.mark.parametrize("name", CLIP_NAMES)
def test_dtx_mode_clips_are_also_silent(name):
    # the client sends only what its own voice detection passes; the gate must still say nothing
    segs, _ = run_clip(name, vad="dtx")
    assert segs == []


def test_each_check_earns_its_place():
    # Switch the checks off one at a time and the clip they exist for gets through.
    segs, _ = run_clip("notification_chime", reject_tonal=False)
    assert len(segs) >= 1                                  # a loud ping is louder than a quiet talker
    segs, _ = run_clip("keyboard_clicks", onset_blocks=1)
    assert len(segs) >= 1                                  # one loud block is a key press, not a word
    # a fan at -40 dBFS is over a (here deliberately lowered) -50 dBFS gate
    segs, seg = run_clip("fan_noise", adaptive_floor=False, reject_steady=False, gate_on_db=-50.0, gate_off_db=-55.0)
    assert len(segs) >= 1
    segs, _ = run_clip("fan_noise", adaptive_floor=False, gate_on_db=-50.0, gate_off_db=-55.0)
    assert segs == []                                      # the steady-level check alone catches it (even when it switches on abruptly)
    # present from the first frame, the user's own noise floor lifts the gate over it
    segs, _ = run_clip("fan_noise", reject_steady=False, at=0.0, reps=1, gate_on_db=-50.0, gate_off_db=-55.0)
    assert segs == []
    segs, _ = run_clip("fan_noise", reject_steady=False, adaptive_floor=False, at=0.0, reps=1, gate_on_db=-50.0, gate_off_db=-55.0)
    assert len(segs) >= 1


def test_a_pure_tone_is_not_speech_and_a_hold_note_is_rejected_but_counted():
    x = np.concatenate([sg.silence(1.0), 0.056 * np.sin(2 * np.pi * 1000 * np.arange(48000) / 48000), sg.silence(2.0)])
    for kw, expect in (({}, 0), (dict(reject_tonal=False, reject_steady=False), 1)):
        col, clk = Collector(), FakeClock(0.0)
        s = Segmenter(col, clk, **kw)
        for i, fr in enumerate(sg.to_frames(x)):
            clk.set(i * 0.02)
            s.feed(1, fr, i * 0.02)
        s.flush()
        assert len(col.segments) == expect
    col, clk = Collector(), FakeClock(0.0)
    s = Segmenter(col, clk)
    for i, fr in enumerate(sg.to_frames(x)):
        clk.set(i * 0.02)
        s.feed(1, fr, i * 0.02)
    s.flush()
    assert s.stats()["tonal_dropped"] == 1                 # visible in the counters, not silently lost


def test_steady_noise_over_the_gate_is_not_an_utterance():
    x = np.concatenate([sg.noise(3.0, -30.0, seed=2), sg.silence(2.0)])
    for kw, expect in (({}, 0), (EXACT, 1)):
        col, clk = Collector(), FakeClock(0.0)
        s = Segmenter(col, clk, **kw)
        for i, fr in enumerate(sg.to_frames(x)):
            clk.set(i * 0.02)
            s.feed(1, fr, i * 0.02)
        s.flush()
        assert len(col.segments) == expect


# ---------------------------------------------------------------- the speech must survive all that

def _speech_stream(sid, voice, lead=1.0, trail=2.0, gain_db=0.0):
    x = _speech48(sid, voice) * 10 ** (gain_db / 20.0)
    return np.concatenate([sg.noise(lead, -62.0, seed=1), x, sg.noise(trail, -62.0, seed=2)])


@pytest.mark.parametrize("voice", ["a", "b", "c"])
def test_every_corpus_sentence_is_exactly_one_segment_and_none_is_mistaken_for_a_tone(voice):
    for sid in human_ids() + her_ids():
        col, clk = Collector(), FakeClock(0.0)
        s = Segmenter(col, clk)
        for i, fr in enumerate(sg.to_frames(_speech_stream(sid, voice))):
            clk.set(i * 0.02)
            s.feed(1, fr, i * 0.02)
        s.flush()
        assert len(col.segments) == 1, (sid, voice, len(col.segments))
        assert s.stats()["tonal_dropped"] == 0, (sid, voice)
        seg = col.segments[0]
        assert seg.start >= 0.95 and seg.duration > 0.25


@pytest.mark.parametrize("gain_db", [0, -6, -10, -14])
def test_quiet_talkers_down_to_minus_37_dbfs_are_all_heard(gain_db):
    # active speech RMS is -23 dBFS plus the gain: -23 ... -37 dBFS in a quiet room
    sc = Scenario([Participant(1, "u", gain_db=gain_db, noise_floor_db=-62.0, vad="continuous")], seed=2)
    t = 1.0
    for sid in human_ids():
        t = sc.say(1, sid, t) + 1.4
    call = render(sc, CLEAN)
    col, clk = Collector(), FakeClock()
    drive(Segmenter(col, clk), events(call, time_mode="capture"), clk)
    s = score(call.truth, col.segments, offset_s=call.offset_s("capture"))
    assert len(s.matches) == len(human_ids()) and not s.missed and not s.false_segments
