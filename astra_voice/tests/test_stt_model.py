"""stt.py against the real model: faster-whisper base, int8, CPU, loaded from her HF cache.

The audio is her own Piper voice standing in for callers (the machine has no
second voice and there is no Discord here): speech scaled to a mic-like level,
a -58 dBFS noise floor, lead/tail silence, then a REAL libopus encode/decode at
64 kbps (discord.opus), 48 kHz stereo -> mono -> resample_poly(1, 3) to 16 kHz,
which is the receive path. One synthetic voice says nothing about accents or
real Discord noise suppression: these numbers are the floor of what the
pipeline can do, not a prediction for real calls.

Run with -s to see the "[measured]" lines.

Thresholds are regression guards with room for Piper's run-to-run randomness
(its noise inputs are not seedable); the plan's own bars (WER <= 0.15, name
recall >= 90%) are printed next to what was measured.
"""
import time

import numpy as np
import pytest

from astra_voice import stt
from astra_voice.tests import t_support as S

NAMES = ["Jasper", "Morgan"]
USERS = [111, 222, 333]


def measured(msg):
    print("[measured] " + msg)


@pytest.fixture(scope="module")
def whisper():
    return S.shared_whisper()


# ---- the Opus stage is real ----------------------------------------------------

def test_opus_roundtrip_is_lossy_but_faithful_and_near_64kbps():
    pcm = S.speech48("That is a good point, I had not thought about it that way.")
    out = S.opus_roundtrip(pcm, 64)
    assert len(out) == len(pcm) and out != pcm
    a = np.frombuffer(pcm, np.int16).astype(np.float64)
    b = np.frombuffer(out, np.int16).astype(np.float64)
    # Opus adds a few ms of codec delay; compare at the best small lag.
    best = max(float(np.corrcoef(a[: len(a) - 2 * lag], b[2 * lag:])[0, 1]) for lag in range(0, 400, 8))
    assert best > 0.85
    import discord.opus as opus
    enc = opus.Encoder(application="voip", bitrate=64)
    sizes = [len(enc.encode(pcm[i:i + S.FRAME_BYTES], 960)) for i in range(0, len(pcm) - S.FRAME_BYTES, S.FRAME_BYTES)]
    kbps = float(np.mean(sizes)) * 8 / 0.02 / 1000.0
    measured("opus voip 64 kbps on her voice: mean %.1f kbps over %d packets, best waveform correlation %.3f" % (kbps, len(sizes), best))
    assert 8 < kbps < 80


# ---- the synthetic call: attribution, WER, names --------------------------------

def test_synthetic_call_attribution_wer_and_name_recall(whisper):
    clips = [S.call_clip(t, seed=i) for i, (t, _) in enumerate(S.CALL_SENTENCES)]
    got = []
    tr = S.make_transcriber(got.append, lambda: NAMES, max_queue=16)
    tr.start()
    try:
        for i, pcm in enumerate(clips):
            assert tr.submit(S.make_seg(USERS[i % 3], pcm, start=float(i)))
        assert tr.wait_idle(180)
        stats = tr.stats()
    finally:
        tr.stop(10)
    assert len(got) == 10, "gated or lost: %s" % stats
    wers, name_hits, name_total = [], 0, 0
    for i, ((ref, has_name), t) in enumerate(zip(S.CALL_SENTENCES, got)):
        assert t.user_id == USERS[i % 3], "segment %d attributed to the wrong account" % i
        assert t.start == float(i) and t.dropped_before == 0
        w = S.wer(ref, t.text)
        wers.append(w)
        if has_name:
            name_total += 1
            name_hits += "astra" in S.norm_words(t.text)
        print("   %2d user=%d WER=%.2f alp=%.2f nsp=%.3f decode=%4.0fms | %s" % (i, t.user_id, w, t.avg_logprob, t.no_speech_prob, t.decode_ms, t.text))
    mean_wer = float(np.mean(wers))
    dec = [t.decode_ms for t in got]
    measured("synthetic call (10 sentences, Opus 64 kbps, 3 accounts): mean WER %.3f (plan <= 0.15), attribution 10/10, "
             "name recall in the call %d/%d, decode median %.0f ms max %.0f ms" % (
                 mean_wer, name_hits, name_total, float(np.median(dec)), max(dec)))
    assert mean_wer <= 0.15
    assert name_hits >= name_total - 2        # 4 phrases: one unlucky 'Astor' is allowed; the 56-clip test is the real figure


@pytest.fixture(scope="module")
def name_clips():
    """28 name-bearing phrases x 2 independent Piper syntheses, mixed levels."""
    texts = [t for t, has in S.CALL_SENTENCES if has] + S.NAME_SENTENCES
    rng = np.random.default_rng(3)
    out = []
    for rep in range(2):
        for j, t in enumerate(texts):
            S._speech_cache.pop((t, S.tts_mod.DEFAULT_GAIN), None)     # a fresh synthesis each repetition
            out.append((t, S.call_clip(t, peak=float(rng.choice([0.3, 0.15, 0.5])), seed=500 * rep + j)))
    return out


def test_her_name_recall_with_the_prompt(whisper, name_clips):
    got = []
    tr = S.make_transcriber(got.append, lambda: NAMES, max_queue=len(name_clips) + 1)
    tr.start()
    t0 = time.perf_counter()
    try:
        for i, (_, pcm) in enumerate(name_clips):
            tr.submit(S.make_seg(USERS[i % 3], pcm, start=float(i)))
        assert tr.wait_idle(300)
    finally:
        tr.stop(10)
    by_start = {t.start: t for t in got}           # start = the clip's index
    hits = sum(1 for i in range(len(name_clips))
               if float(i) in by_start and "astra" in S.norm_words(by_start[float(i)].text))
    heard = len(by_start)
    wers = [S.wer(name_clips[int(s)][0], t.text) for s, t in by_start.items()]
    recall = hits / float(len(name_clips))
    measured("name recall WITH prompt: %d/%d = %.1f%% (plan >= 90%%); %d/%d utterances heard; mean WER %.3f; %.0f s total" % (
        hits, len(name_clips), 100 * recall, heard, len(name_clips), float(np.mean(wers)), time.perf_counter() - t0))
    assert heard == len(name_clips)
    assert recall >= 0.80            # a regression guard: 0.27 without the prompt, ~0.99 with the hey-style one


def test_hey_astra_needs_the_prompt_shaped_like_the_speech(whisper):
    """'Hey Astra, ...' is how people call her. 18 held-out greeting forms x 2 syntheses.
    Measured when the prompt was chosen: none 0/54, "Astra, Jasper, Morgan." 32/54,
    "Hey Astra. Hey Jasper. Hey Morgan." 53/54."""
    rng = np.random.default_rng(8)
    clips = []
    for rep in range(2):
        for j, t in enumerate(S.HEY_SENTENCES):
            S._speech_cache.pop((t, S.tts_mod.DEFAULT_GAIN), None)
            clips.append((t, S.call_clip(t, peak=float(rng.choice([0.3, 0.15, 0.5])), seed=700 + 50 * rep + j)))
    results = {}
    for label, prompt in (("hey-prompt", stt.build_prompt(NAMES)), ("glossary", "Astra, Jasper, Morgan."), ("none", None)):
        hits = 0
        for _, pcm in clips:
            segs, _info = whisper.transcribe(pcm.astype(np.float32) / 32768.0, language="en", beam_size=1,
                                             vad_filter=True, condition_on_previous_text=False,
                                             temperature=0.0, initial_prompt=prompt)
            hits += "astra" in S.norm_words(" ".join(s.text for s in segs))
        results[label] = hits
    measured("'Hey/Hello/Hi Astra' recall on %d clips: hey-style prompt %d, glossary prompt %d, no prompt %d" % (
        len(clips), results["hey-prompt"], results["glossary"], results["none"]))
    assert results["hey-prompt"] >= 0.85 * len(clips)
    assert results["none"] <= 0.25 * len(clips)
    assert results["hey-prompt"] > results["glossary"]


def test_without_the_prompt_her_name_is_mostly_lost(whisper, name_clips):
    """The lever the prompt is for: the same audio, the same model, no initial_prompt."""
    sub = name_clips[:14]
    with_prompt = without = 0
    for prompt in (stt.build_prompt(NAMES), None):
        hits = 0
        for _, pcm in sub:
            segs, _info = whisper.transcribe(pcm.astype(np.float32) / 32768.0, language="en", beam_size=1,
                                             vad_filter=True, condition_on_previous_text=False,
                                             temperature=0.0, initial_prompt=prompt)
            hits += "astra" in S.norm_words(" ".join(s.text for s in segs))
        if prompt:
            with_prompt = hits
        else:
            without = hits
    measured("name recall on 14 clips: with prompt %d/14, without %d/14" % (with_prompt, without))
    assert without <= 9 and with_prompt >= 11 and with_prompt > without + 3


# ---- non-speech: nothing may come out --------------------------------------------

def test_eight_non_speech_clips_produce_no_text(whisper):
    clips = S.non_speech_clips()
    assert len(clips) == 8
    got = []
    tr = S.make_transcriber(got.append, lambda: NAMES)
    tr.start()
    try:
        for i, (name, x) in enumerate(clips.items()):
            tr.submit(S.make_seg(900 + i, S.to_i16(x), start=float(i)))
        assert tr.wait_idle(120)
        stats = tr.stats()
    finally:
        tr.stop(10)
    measured("8 non-speech clips through VAD + gate: %d transcripts; gated %s" % (len(got), stats["gate_reasons"]))
    assert got == [], [(t.user_id, t.text) for t in got]
    assert stats["gated"] == 8 and stats["transcribed"] == 0


def test_the_gate_alone_stops_what_whisper_invents_when_the_vad_lets_noise_through(whisper):
    """The VAD is the first line and removes all of these (test above). This is the
    second line: what if a VAD false positive hands noise to Whisper? With
    vad_filter=False it is forced to decode the 8 clips plus 18 short bursts, and
    with the "Hey Astra." prompt it writes "Hey. Hey. Hey." loops or a lone "Hey."
    on almost all of them (the prompt that fixes her name has this price). The gate
    must keep none: loops fail the compression ratio / repetition checks, a lone
    "Hey." fails avg_logprob (about -1.2 on noise, -0.2 for a real one)."""
    pn = stt.prompt_names(NAMES)
    clips = dict(S.non_speech_clips())
    clips.update(S.noise_bursts())
    invented, kept, reasons = [], [], {}
    for name, x in clips.items():
        segs, info = whisper.transcribe(x, language="en", beam_size=1, vad_filter=False,
                                        condition_on_previous_text=False, temperature=0.0,
                                        initial_prompt=stt.build_prompt(NAMES))
        segs = list(segs)
        res = stt.judge(segs, pn, duration_after_vad=info.duration_after_vad)
        if any(s.text.strip() for s in segs):
            invented.append(name)
            reasons[res.reason] = reasons.get(res.reason, 0) + 1
        if res.kept:
            kept.append((name, res.text))
    measured("VAD OFF: Whisper wrote text on %d/%d noise clips; gate kept %d; rejected for %s" % (
        len(invented), len(clips), len(kept), reasons))
    assert len(invented) >= 10, "no hallucination to test against: the clips no longer exercise the gate"
    assert kept == []


def test_speech_like_non_speech_is_informational_and_not_a_false_name(whisper):
    """Reversed speech and a far talker are speech-shaped; report what the gate does
    (not asserted: these are not in the plan's bar) but her name must never appear."""
    txt = "Honestly I think we should order food and watch a film tonight."
    base = S.call_clip(txt, seed=3)
    cases = {
        "reversed speech": base[::-1].copy(),
        "far talker (peak 0.01, noise -42 dBFS)": S.call_clip(txt, peak=0.01, noise_dbfs=-42, seed=6),
        "very quiet talker (peak 0.003)": S.call_clip(txt, peak=0.003, seed=4),
    }
    out, _ = S.transcribe_all(list(cases.values()), lambda: NAMES)
    for (name, _), t in zip(cases.items(), out):
        measured("%s -> %s" % (name, repr(t.text) if t else "(nothing)"))
        assert t is None or "astra" not in S.norm_words(t.text)


# ---- the queue with the real model ------------------------------------------------

def test_overload_drops_oldest_and_the_gap_is_reported(whisper):
    clips = [S.call_clip(t, seed=40 + i) for i, (t, _) in enumerate(S.CALL_SENTENCES)]
    got = []
    tr = S.make_transcriber(got.append, lambda: NAMES, max_queue=3)
    tr.start()
    try:
        tr.submit(S.make_seg(1, clips[0], start=0.0))
        deadline = time.time() + 5
        while not tr.stats()["busy"] and time.time() < deadline:
            time.sleep(0.005)
        assert tr.stats()["busy"]
        for i in range(1, 9):                       # 8 more while the first is decoding: 3 fit, 5 are dropped
            tr.submit(S.make_seg(1 + i, clips[i], start=float(i)))
        assert tr.wait_idle(120)
        stats = tr.stats()
    finally:
        tr.stop(10)
    assert stats["dropped_overflow"] == 5
    assert [t.user_id for t in got] == [1, 7, 8, 9]            # the first, then the newest three
    assert sum(t.dropped_before for t in got) == 5 and got[1].dropped_before == 5
    measured("overload: 9 segments into a queue of 3 -> %d transcribed, 5 dropped oldest-first, reported as dropped_before=%s" % (
        len(got), [t.dropped_before for t in got]))
