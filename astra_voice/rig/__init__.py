"""Synthetic call rig for the astra_voice tests: scripted speech and noise from several accounts,
pushed through real libopus with network damage, plus the answer sheet to score against.

    from astra_voice.rig import three_speakers, render, HARSH, FakeClock, Collector, drive, events, score
    sc = three_speakers()                      # who says what, when (the answer sheet)
    call = render(sc, HARSH)                   # Opus packets with loss, jitter, plaintext, bad frames
    seg_cb = Collector(); clk = FakeClock()
    seg = Segmenter(seg_cb, clk)
    drive(seg, events(call, hints=True, time_mode="capture"), clk)
    result = score(call.truth, seg_cb.segments, offset_s=0.0)

Frames for any other consumer: `for uid, pcm3840, t in call.frames(): ...`.
"""
from .clips import CLIP_NAMES, SPECS as CLIP_SPECS, make_clip, to_int16
from .corpus import Utterance, corpus_available, her_ids, human_ids, load_corpus
from .drive import Collector, FakeClock, drive, events, segment_call
from .receiver import Frame, ReceiverModel
from .render import CLEAN, HARSH, Impairments, Packet, RenderedCall, render
from .scenario import BOTTY, JASPIE, MORGAN, SAM, Participant, Scenario, Truth, three_speakers
from .score import Score, score

__all__ = [
    "CLIP_NAMES", "CLIP_SPECS", "make_clip", "to_int16", "Utterance", "corpus_available", "her_ids", "human_ids",
    "load_corpus", "Collector", "FakeClock", "drive", "events", "segment_call", "Frame", "ReceiverModel", "CLEAN", "HARSH",
    "Impairments", "Packet", "RenderedCall", "render", "BOTTY", "JASPIE", "MORGAN", "SAM", "Participant",
    "Scenario", "Truth", "three_speakers", "Score", "score",
]
