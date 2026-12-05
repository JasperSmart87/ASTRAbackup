"""stt.py without a model: the gate, the prompt, the queue, the worker's lifecycle.

A fake Whisper (t_support.FakeWhisper) stands in for faster-whisper, so these
run in about a second and never load 150 MB. The real model is exercised in
test_stt_model.py.
"""
import threading
import time

import numpy as np
import pytest

from astra_voice import stt
from astra_voice.stt import GateConfig, Transcript, Transcriber, build_prompt, judge
from astra_voice.tests import t_support as S
from astra_voice.tests.t_support import FakeWhisper, fseg

NAMES = ["Jasper", "Morgan"]


def kept_text(segs, names=NAMES, **kw):
    r = judge(segs, names, **kw)
    return r.text if r.kept else None


def reason(segs, names=NAMES, **kw):
    r = judge(segs, names, **kw)
    return r.reason


# ---- Transcript ---------------------------------------------------------------

def test_transcript_agreed_field_order_and_defaults():
    # calllog may build one positionally: the first seven fields are the interface.
    t = Transcript(7, "hello", 1.0, 2.5, -0.3, 0.01, 2)
    assert (t.user_id, t.text, t.start, t.end, t.avg_logprob, t.no_speech_prob, t.dropped_before) == \
        (7, "hello", 1.0, 2.5, -0.3, 0.01, 2)
    t2 = Transcript(7, "hello", 1.0, 2.5, -0.3, 0.01)
    assert t2.dropped_before == 0 and t2.overlapped is False and t2.clipped is False


# ---- the gate: what is rejected ------------------------------------------------

def test_gate_keeps_ordinary_speech():
    r = judge([fseg("Astra, can you hear me?", 0, 2.0, -0.25, 0.01)], NAMES)
    assert r.kept and r.text == "Astra, can you hear me?" and r.reason is None
    assert r.avg_logprob == pytest.approx(-0.25) and r.no_speech_prob == pytest.approx(0.01)


def test_gate_no_segments_and_blank_text():
    assert reason([]) == "no_text"
    assert reason([fseg("   ")]) == "empty"


def test_gate_rejects_annotations_but_keeps_words_around_them():
    notes = chr(0x266A)
    assert reason([fseg("[MUSIC]")]) == "annotation"
    assert reason([fseg("(laughs)")]) == "annotation"
    assert reason([fseg("*sigh*")]) == "annotation"
    assert reason([fseg(notes + " " + notes)]) == "annotation"
    assert kept_text([fseg("I went (laughs) to the shop yesterday")]) == "I went to the shop yesterday"


def test_gate_whisper_scores():
    # Each of Whisper's own signals rejects ALONE (faster-whisper needs two together).
    assert reason([fseg("what a lovely day", no_speech_prob=0.7, avg_logprob=-0.2)]) == "no_speech"
    assert reason([fseg("what a lovely day", no_speech_prob=0.01, avg_logprob=-1.2)]) == "low_logprob"
    assert reason([fseg("what a lovely day", compression_ratio=3.0)]) == "compression"
    # just inside every threshold is kept
    assert kept_text([fseg("what a lovely day", no_speech_prob=0.59, avg_logprob=-0.99, compression_ratio=2.39)])


def test_gate_repetition_loops():
    assert reason([fseg("no no no no no no")]) == "repetition"
    assert reason([fseg("thank you thank you thank you")]) == "repetition"
    assert reason([fseg("I am not a bad guy I am not a bad guy I am not a bad guy")]) == "repetition"
    # real emphasis is not a loop
    assert kept_text([fseg("no no no")]) == "no no no"
    assert kept_text([fseg("ha ha ha ha")]) == "ha ha ha ha"


def test_gate_loop_that_whisper_is_confident_about_is_caught_by_compression():
    # Measured on the breath-bursts clip with VAD off: avg_logprob -0.17 (!), ratio 15.9.
    text = " ".join(["I'm a bad guy."] * 30)
    assert reason([fseg(text, avg_logprob=-0.17, no_speech_prob=0.49, compression_ratio=15.9)]) == "compression"
    # and the utterance-level check catches it even if a segment reported no ratio
    assert reason([fseg(text, avg_logprob=-0.17, no_speech_prob=0.49, compression_ratio=0.0)]) in ("repetition", "compression")


def test_gate_silence_phrases_only_when_the_decode_is_weak():
    strong = dict(avg_logprob=-0.15, no_speech_prob=0.01)
    weak_np = dict(avg_logprob=-0.15, no_speech_prob=0.40)
    weak_lp = dict(avg_logprob=-0.95, no_speech_prob=0.01)  # below weak_avg_logprob (-0.9, moved from -0.5)
    assert kept_text([fseg("Thank you.", **strong)]) == "Thank you."          # a real thanks to her
    assert reason([fseg("Thank you.", **weak_np)]) == "hallucination_phrase"
    assert reason([fseg("Thank you.", **weak_lp)]) == "hallucination_phrase"
    assert reason([fseg("Thanks for watching!", **weak_np)]) == "hallucination_phrase"
    assert reason([fseg("Please subscribe to my channel", **weak_lp)]) == "hallucination_phrase"
    assert reason([fseg("Bye bye.", **weak_np)]) == "hallucination_phrase"
    assert reason([fseg("I'm sorry.", **weak_lp)]) == "hallucination_phrase"
    assert kept_text([fseg("I'm sorry.", **strong)]) == "I'm sorry."           # a real apology


def test_gate_subtitle_credits_are_never_speech():
    assert reason([fseg("Subtitles by the Amara.org community", avg_logprob=-0.1, no_speech_prob=0.0)]) == "hallucination_phrase"
    assert reason([fseg("Transcribed by someone else", avg_logprob=-0.1, no_speech_prob=0.0)]) == "hallucination_phrase"


def test_gate_single_words_need_a_name_or_turn_word_and_a_confident_decode():
    ok = dict(avg_logprob=-0.2, no_speech_prob=0.02)
    assert reason([fseg("you", **ok)]) == "too_few_words"
    assert reason([fseg("So", **ok)]) == "too_few_words"
    assert reason([fseg("Morgan.", **ok)], names=[]) == "too_few_words"       # unknown word
    assert kept_text([fseg("Morgan.", **ok)], names=NAMES) == "Morgan."        # on the roster
    assert kept_text([fseg("Astra.", **ok)]) == "Astra."                       # her own name
    assert kept_text([fseg("Yes.", **ok)]) == "Yes."
    assert kept_text([fseg("Stop!", **ok)]) == "Stop!"
    # same words, shaky decode: rejected
    assert reason([fseg("Astra.", avg_logprob=-1.1, no_speech_prob=0.02)]) == "low_logprob"   # below min_avg_logprob (-1.0)
    assert reason([fseg("Yes.", avg_logprob=-0.2, no_speech_prob=0.4)]) == "too_few_words"
    # a one-word decode at -0.8 is a normal score for a correct "Astra." (base int8 averages over so little);
    # the audio review kept 57% of correct short replies with the old -0.6 floor and 92% with -1.0
    assert kept_text([fseg("Astra.", avg_logprob=-0.8, no_speech_prob=0.02)]) == "Astra."


def test_gate_keeps_the_short_replies_that_real_decodes_score_low():
    # Medians measured on 210 clean synthetic utterances (audio review 2026-10-05): the text was right, the
    # score was low because there are one or two tokens to average.  Every one of these was thrown away
    # by the first floors (-0.6 / -0.5).
    for text, alp in (("Yes.", -0.71), ("No.", -0.68), ("Okay.", -0.61), ("Astra?", -0.64), ("Hey Astra.", -0.50)):
        assert kept_text([fseg(text, 0.0, 0.6, alp, 0.05)]) == text, (text, alp)
    # and the junk shapes Whisper writes over noise stay out: a lone "Hey." near -1.2, a "Hey." loop
    assert reason([fseg("Hey.", avg_logprob=-1.2, no_speech_prob=0.1)]) is not None
    assert reason([fseg(" ".join(["Hey."] * 8), avg_logprob=-0.05, no_speech_prob=0.6, compression_ratio=27.0)]) is not None


def test_gate_prompt_echo():
    # Whisper reads the initial_prompt back on near-silence: "Hey Astra. Hey Jasper. Hey Morgan."
    shaky = dict(avg_logprob=-0.3, no_speech_prob=0.1)
    assert reason([fseg("Astra, Jasper, Morgan.", **shaky)]) == "prompt_echo"
    assert reason([fseg("Hey Astra. Hey Jasper. Hey Morgan.", avg_logprob=-0.1, no_speech_prob=0.0)]) == "prompt_echo"
    assert reason([fseg("Jasper Morgan", **shaky)]) == "prompt_echo"
    # a name inside a real sentence is fine
    assert kept_text([fseg("Jasper, Astra is here with us", **shaky)])


def test_gate_hey_astra_is_how_people_call_her_so_only_a_shaky_one_is_an_echo():
    assert kept_text([fseg("Hey Astra.", avg_logprob=-0.2, no_speech_prob=0.02)]) == "Hey Astra."
    assert kept_text([fseg("Hey, Astra!", avg_logprob=-0.3, no_speech_prob=0.05)]) == "Hey, Astra!"
    assert reason([fseg("Hey Astra.", avg_logprob=-0.2, no_speech_prob=0.5)]) == "prompt_echo"
    assert reason([fseg("Hey Astra.", avg_logprob=-0.95, no_speech_prob=0.02)]) == "prompt_echo"
    assert kept_text([fseg("Hey Astra.", avg_logprob=-0.8, no_speech_prob=0.02)]) == "Hey Astra."  # not weak since -0.9
    # with a roster that names someone else, "Hey Jasper" alone is also a real sentence
    assert kept_text([fseg("Hey Jasper.", avg_logprob=-0.2, no_speech_prob=0.02)]) == "Hey Jasper."


def test_gate_the_hey_loops_whisper_writes_on_noise_with_the_hey_prompt():
    # Measured with the VAD off (75 noise bursts + 32 clips): "Hey. Hey. Hey. ..." at
    # avg_logprob -0.05 / compression 26-29 / no_speech 0.5-0.8, or a lone "Hey." at -1.2.
    loop = " ".join(["Hey."] * 8)
    assert reason([fseg(loop, avg_logprob=-0.05, no_speech_prob=0.57, compression_ratio=29.4)]) == "compression"
    assert reason([fseg(loop, avg_logprob=-0.05, no_speech_prob=0.3, compression_ratio=0.0)]) == "repetition"
    assert reason([fseg("Hi. " * 12, avg_logprob=-0.07, no_speech_prob=0.8, compression_ratio=26.2)]) == "no_speech"
    assert reason([fseg("Hey.", avg_logprob=-1.2, no_speech_prob=0.59, compression_ratio=0.7)]) == "low_logprob"
    # the same lone word, decoded like real speech, is a real (one-word) greeting
    assert kept_text([fseg("Hey.", avg_logprob=-0.25, no_speech_prob=0.02, compression_ratio=0.7)]) == "Hey."


def test_gate_foreign_script_is_the_decoder_lost():
    assert reason([fseg(chr(0x4F60) + chr(0x597D) + chr(0x4E16) + chr(0x754C) + " hello")]) == "script"
    assert kept_text([fseg("Zo" + chr(0xEB) + " is coming tonight")])


def test_gate_vad_kept_almost_nothing():
    assert reason([fseg("okay then")], duration_after_vad=0.05) == "short_vad"
    assert kept_text([fseg("okay then")], duration_after_vad=0.6) == "okay then"


def test_gate_mixed_segments_keep_only_the_good_ones():
    segs = [fseg("Thank you.", 0.0, 1.0, avg_logprob=-0.9, no_speech_prob=0.8),
            fseg("so what did you think of the film", 1.0, 4.0, avg_logprob=-0.2, no_speech_prob=0.01)]
    r = judge(segs, NAMES)
    assert r.kept and r.text == "so what did you think of the film" and r.n_segments_dropped == 1
    assert r.avg_logprob == pytest.approx(-0.2)        # confidence of what was kept, not of the junk


def test_gate_confidence_is_duration_weighted_and_no_speech_is_pessimistic():
    segs = [fseg("one two three four", 0.0, 1.0, avg_logprob=-0.8, no_speech_prob=0.05),
            fseg("five six seven eight", 1.0, 4.0, avg_logprob=-0.2, no_speech_prob=0.30)]
    r = judge(segs, NAMES)
    assert r.avg_logprob == pytest.approx((-0.8 * 1.0 + -0.2 * 3.0) / 4.0)
    assert r.no_speech_prob == pytest.approx(0.30)


def test_gate_config_is_adjustable():
    cfg = GateConfig(min_words=1)                          # no minimum: one word is enough ...
    assert judge([fseg("you")], NAMES, cfg=cfg).kept
    # ... but the silence-phrase list still applies to a shaky decode of it
    assert judge([fseg("you", no_speech_prob=0.4)], NAMES, cfg=cfg).reason == "hallucination_phrase"
    cfg2 = GateConfig(max_no_speech_prob=0.9)
    assert judge([fseg("what a lovely day", no_speech_prob=0.7)], NAMES, cfg=cfg2).kept


# ---- the prompt ---------------------------------------------------------------

def test_prompt_has_her_name_first_and_everyone_present():
    assert build_prompt(["Jasper", "Morgan"]) == "Hey Astra. Hey Jasper. Hey Morgan."
    assert build_prompt(["Morgan"]) == "Hey Astra. Hey Morgan."
    # case-insensitive dedupe, her own name never repeated (repeating it measured worse)
    assert build_prompt(["Jasper", "astra", "JASPER", "Morgan"]) == "Hey Astra. Hey Jasper. Hey Morgan."


def test_prompt_with_nobody_else_still_has_two_names():
    # Measured: "Hey Astra." alone 75/84, with a second distinct name 84/84.
    assert build_prompt([]) == "Hey Astra. Hey Jasper."
    assert build_prompt(["Astra"]) == "Hey Astra. Hey Jasper."
    assert build_prompt([], companions=()) == "Hey Astra."
    assert build_prompt([], companions=("Sam",)) == "Hey Astra. Hey Sam."
    assert stt.prompt_names([]) == ["Astra", "Jasper"]


def test_prompt_is_sanitised_and_bounded():
    p = build_prompt(["Jas\nper!!", "<script>", "x" * 100, "", None])
    assert "\n" not in p and "<" not in p and "!" not in p
    assert p.startswith("Hey Astra. Hey Jasper. Hey script. Hey " + "x" * 24 + ".")
    many = build_prompt(["Name%d" % i for i in range(100)])
    assert len(many) <= 160 and many.startswith("Hey Astra. Hey Name0.")
    assert many.count("Hey ") <= 12


# ---- finding the model: never the network ---------------------------------------

def test_resolve_model_from_local_cache_dir(tmp_path, monkeypatch):
    snap = tmp_path / "models--Systran--faster-whisper-tiny" / "snapshots" / "abc123"
    snap.mkdir(parents=True)
    (snap / "model.bin").write_bytes(b"x")
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    assert stt.resolve_whisper_model("tiny") == str(snap)
    assert stt.resolve_whisper_model(str(snap)) == str(snap)       # a directory is used as given


def test_resolve_model_missing_fails_loudly_and_offline(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    monkeypatch.setenv("HF_HOME", str(tmp_path))
    import socket

    def no_net(*a, **k):
        raise AssertionError("resolve_whisper_model touched the network")
    monkeypatch.setattr(socket, "socket", no_net)
    monkeypatch.setattr(socket, "create_connection", no_net)
    with pytest.raises(FileNotFoundError, match="never"):
        stt.resolve_whisper_model("no-such-model-size")
    empty = tmp_path / "emptydir"
    empty.mkdir()
    with pytest.raises(FileNotFoundError):
        stt.resolve_whisper_model(str(empty))


def test_real_base_model_is_in_the_local_cache():
    p = stt.resolve_whisper_model("base")
    import os
    assert os.path.isfile(os.path.join(p, "model.bin")) and "faster-whisper-base" in p


# ---- the transcriber with a fake model ------------------------------------------

def collect():
    got, lock = [], threading.Lock()

    def cb(t):
        with lock:
            got.append(t)
    return got, cb


def make(model, cb, **kw):
    tr = Transcriber("base", cb, model=model, **kw)
    tr.start()
    return tr


def test_transcript_carries_user_and_flags_and_model_gets_her_options():
    got, cb = collect()
    fw = FakeWhisper([[fseg("hello Astra how are you", 0.1, 1.9, -0.3, 0.02)]])
    roster = {"names": ["Jasper"]}
    tr = make(fw, cb, names_fn=lambda: roster["names"])
    try:
        seg = S.make_seg(4242, np.full(16000, 800, np.int16), start=12.0, overlapped=True, clipped=True)
        assert tr.submit(seg)
        assert tr.wait_idle(5)
    finally:
        assert tr.stop(5)
    assert len(got) == 1
    t = got[0]
    assert t.user_id == 4242 and t.text == "hello Astra how are you"
    assert (t.start, t.end) == (seg.start, seg.end)
    assert t.overlapped is True and t.clipped is True and t.dropped_before == 0
    assert t.avg_logprob == pytest.approx(-0.3)
    kw = fw.calls[0]
    assert kw["language"] == "en" and kw["beam_size"] == 1 and kw["vad_filter"] is True
    assert kw["condition_on_previous_text"] is False
    assert kw["initial_prompt"] == "Hey Astra. Hey Jasper."


def test_names_fn_is_read_at_every_decode_and_a_broken_one_is_survived():
    got, cb = collect()
    fw = FakeWhisper()
    roster = {"names": ["Jasper"], "boom": False}

    def names():
        if roster["boom"]:
            raise RuntimeError("roster unavailable")
        return roster["names"]
    tr = make(fw, cb, names_fn=names)
    try:
        for step in range(3):
            if step == 1:
                roster["names"] = ["Jasper", "Morgan"]
            if step == 2:
                roster["boom"] = True
            tr.submit(S.tone_seg(1))
            assert tr.wait_idle(5)
    finally:
        tr.stop(5)
    assert [c["initial_prompt"] for c in fw.calls] == [
        "Hey Astra. Hey Jasper.", "Hey Astra. Hey Jasper. Hey Morgan.",
        "Hey Astra. Hey Jasper."]       # a broken roster falls back to her companions
    assert len(got) == 3


def test_names_fn_returning_a_bare_string_is_one_name_not_letters():
    fw = FakeWhisper()
    tr = make(fw, lambda t: None, names_fn=lambda: "Morgan")
    try:
        tr.submit(S.tone_seg(1))
        assert tr.wait_idle(5)
    finally:
        tr.stop(5)
    assert fw.calls[0]["initial_prompt"] == "Hey Astra. Hey Morgan."


def test_queue_drops_the_oldest_and_the_next_transcript_reports_it():
    got, cb = collect()
    hold = threading.Event()
    fw = FakeWhisper(hold=hold)
    tr = make(fw, cb, max_queue=3)
    try:
        tr.submit(S.tone_seg(1, tag=0.01))                 # taken by the worker, blocks in the decode
        assert fw.entered.wait(5)
        for i in range(10):                                # tags .02 .. .11 -> queue holds 3, drops 7 oldest
            assert tr.submit(S.tone_seg(2 + i, tag=0.02 + 0.01 * i))
        st = tr.stats()
        assert st["queue_len"] == 3 and st["dropped_overflow"] == 7
        hold.set()
        assert tr.wait_idle(10)
    finally:
        hold.set()
        tr.stop(5)
    assert [t.user_id for t in got] == [1, 9, 10, 11]      # the in-flight one, then the three NEWEST
    assert [t.dropped_before for t in got] == [0, 7, 0, 0]
    # the model really saw the newest three (first sample carries the tag)
    seen = [c["first"] for c in fw.calls[1:]]
    assert seen == [pytest.approx(0.09, abs=0.005), pytest.approx(0.10, abs=0.005), pytest.approx(0.11, abs=0.005)]


def test_dropped_before_survives_a_gated_segment_in_between():
    got, cb = collect()
    hold = threading.Event()
    script = [
        [fseg("first words said here")],                               # in flight while the queue overflows
        [fseg("Thank you.", avg_logprob=-0.9, no_speech_prob=0.7)],    # gated: not speech
        [fseg("and then they spoke again")],
    ]
    fw = FakeWhisper(script, hold=hold)
    tr = make(fw, cb, max_queue=1)
    try:
        tr.submit(S.tone_seg(1))
        assert fw.entered.wait(5)
        tr.submit(S.tone_seg(2))
        tr.submit(S.tone_seg(3))                          # evicts user 2
        tr.submit(S.tone_seg(4))                          # evicts user 3
        hold.set()
        assert tr.wait_idle(5)
        tr.submit(S.tone_seg(5))
        assert tr.wait_idle(5)
    finally:
        hold.set()
        tr.stop(5)
    # decodes: user 1 (kept), user 4 (gated), user 5 (kept)
    assert [t.user_id for t in got] == [1, 5]
    assert got[0].dropped_before == 0
    assert got[1].dropped_before == 2                     # the gap is not forgotten behind the gated one
    st = tr.stats()
    assert st["gated"] == 1 and st["gate_reasons"] == {"no_speech": 1}


def test_a_failed_decode_does_not_kill_the_worker_and_counts_as_a_gap():
    got, cb = collect()
    fw = FakeWhisper(raise_on=[0])
    tr = make(fw, cb)
    try:
        tr.submit(S.tone_seg(1))
        assert tr.wait_idle(5)
        tr.submit(S.tone_seg(2))
        assert tr.wait_idle(5)
    finally:
        tr.stop(5)
    assert [t.user_id for t in got] == [2]
    assert got[0].dropped_before == 1                     # audio we could not read is a gap
    assert tr.stats()["errors"] == 1


def test_a_raising_callback_does_not_kill_the_worker():
    seen = []

    def cb(t):
        seen.append(t.user_id)
        raise ValueError("consumer bug")
    tr = make(FakeWhisper(), cb)
    try:
        tr.submit(S.tone_seg(1))
        tr.submit(S.tone_seg(2))
        assert tr.wait_idle(5)
    finally:
        tr.stop(5)
    assert seen == [1, 2]
    assert tr.stats()["callback_errors"] == 2


def test_segments_too_short_or_silent_are_not_even_decoded():
    got, cb = collect()
    fw = FakeWhisper()
    tr = make(fw, cb)
    try:
        tr.submit(S.make_seg(1, np.full(1000, 500, np.int16)))            # 62 ms
        tr.submit(S.make_seg(2, np.zeros(16000, np.int16)))               # a second of digital silence
        tr.submit(S.make_seg(3, np.zeros(0, np.int16)))                   # empty
        assert tr.wait_idle(5)
    finally:
        tr.stop(5)
    assert fw.calls == [] and got == []
    assert tr.stats()["gate_reasons"] == {"too_short": 2, "silent": 1}


def test_float32_audio_is_accepted_unchanged():
    fw = FakeWhisper()
    tr = make(fw, lambda t: None)
    try:
        tr.submit(S.make_seg(1, np.full(16000, 0.1, np.float32)))
        assert tr.wait_idle(5)
    finally:
        tr.stop(5)
    assert len(fw.calls) == 1 and fw.calls[0]["first"] == pytest.approx(0.1)


def test_submit_never_blocks_even_with_the_worker_stuck():
    hold = threading.Event()
    fw = FakeWhisper(hold=hold)
    tr = make(fw, lambda t: None, max_queue=8)
    try:
        tr.submit(S.tone_seg(1))
        assert fw.entered.wait(5)
        t0 = time.perf_counter()
        for i in range(2000):
            tr.submit(S.tone_seg(i))
        assert time.perf_counter() - t0 < 1.0
        assert tr.stats()["queue_len"] == 8
    finally:
        hold.set()
        tr.stop(5)


def test_wait_ms_uses_the_injected_clock():
    got, cb = collect()
    clock = S.FakeClock(500.0)
    hold = threading.Event()
    fw = FakeWhisper(hold=hold)
    tr = make(fw, cb, clock=clock)
    try:
        tr.submit(S.tone_seg(1))
        assert fw.entered.wait(5)
        clock.advance(2.5)
        hold.set()
        assert tr.wait_idle(5)
    finally:
        hold.set()
        tr.stop(5)
    assert got[0].wait_ms == pytest.approx(2500.0)


def _worker_threads():
    return [t for t in threading.enumerate() if t.name == "astra-stt" and t.is_alive()]


def test_clean_stop_joins_the_worker_and_refuses_new_work():
    before = len(_worker_threads())
    tr = make(FakeWhisper(), lambda t: None)
    tr.start()                                            # idempotent: still one thread
    assert len(_worker_threads()) == before + 1
    t0 = time.perf_counter()
    assert tr.stop(5) is True
    assert time.perf_counter() - t0 < 1.0
    assert len(_worker_threads()) == before
    assert tr.submit(S.tone_seg(1)) is False
    assert tr.stop(1) is True                             # stopping twice is fine


def test_stop_discards_the_queue_and_reports_a_decode_it_cannot_interrupt():
    hold = threading.Event()
    fw = FakeWhisper(hold=hold)
    tr = make(fw, lambda t: None)
    tr.submit(S.tone_seg(1))
    assert fw.entered.wait(5)
    for i in range(4):
        tr.submit(S.tone_seg(10 + i))
    assert tr.stop(0.2) is False                          # still inside the decode
    assert tr.stats()["discarded_on_stop"] == 4
    hold.set()
    deadline = time.time() + 5
    while _worker_threads() and time.time() < deadline:
        time.sleep(0.02)
    assert _worker_threads() == []                        # ended with that one decode
    assert len(fw.calls) == 1                             # the discarded four were never decoded


def test_restart_after_stop_reuses_the_loaded_model():
    got, cb = collect()
    fw = FakeWhisper()
    tr = make(fw, cb)
    tr.submit(S.tone_seg(1))
    assert tr.wait_idle(5)
    tr.stop(5)
    tr.start()
    try:
        assert tr.submit(S.tone_seg(2))
        assert tr.wait_idle(5)
    finally:
        tr.stop(5)
    assert [t.user_id for t in got] == [1, 2]


def test_start_after_a_timed_out_stop_waits_for_the_old_decode_instead_of_running_two():
    got, cb = collect()
    hold = threading.Event()
    fw = FakeWhisper(hold=hold)
    tr = make(fw, cb)
    tr.submit(S.tone_seg(1))
    assert fw.entered.wait(5)
    assert tr.stop(0.1) is False                          # decode in flight
    threading.Timer(0.3, hold.set).start()
    t0 = time.perf_counter()
    tr.start()                                            # blocks until the old worker is done, then restarts
    assert 0.15 < time.perf_counter() - t0 < 5
    try:
        assert len(_worker_threads()) == 1
        assert tr.submit(S.tone_seg(2))
        assert tr.wait_idle(5)
    finally:
        tr.stop(5)
    # user 1 was mid-decode when stop() was called: its text is discarded, not
    # delivered to a consumer that already shut down; only user 2 arrives.
    assert [t.user_id for t in got] == [2]


def test_a_segment_without_audio_is_an_error_not_a_dead_worker():
    got, cb = collect()
    tr = make(FakeWhisper(), cb)
    try:
        tr.submit(object())                               # no pcm16k attribute at all
        assert tr.wait_idle(5)
        tr.submit(S.tone_seg(2))
        assert tr.wait_idle(5)
    finally:
        tr.stop(5)
    assert [t.user_id for t in got] == [2] and got[0].dropped_before == 1
    assert tr.stats()["errors"] == 1


def test_stats_have_a_stable_shape():
    tr = Transcriber("base", None, model=FakeWhisper())
    st = tr.stats()
    for k in ("submitted", "transcribed", "gated", "dropped_overflow", "errors", "callback_errors",
              "discarded_on_stop", "rejected_stopped", "gate_reasons", "queue_len", "busy", "last_decode_ms"):
        assert k in st


def test_a_missing_model_fails_at_start_not_mid_call(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    monkeypatch.setenv("HF_HOME", str(tmp_path))
    before = len(_worker_threads())
    tr = Transcriber("base-does-not-exist", lambda t: None)
    with pytest.raises(FileNotFoundError):
        tr.start()
    assert len(_worker_threads()) == before               # the failed start left no thread behind


def test_self_check_reports_the_model_without_loading_it():
    from astra_voice import tts_source
    r = stt.self_check()
    assert r["ok"] and r["model_dir"] and r["faster_whisper"] and r["problems"] == []
    t = tts_source.self_check()
    assert t["ok"] and t["voice"].replace("\\", "/").endswith("en_GB-alba-medium.onnx") and t["piper"] and t["libopus"]
