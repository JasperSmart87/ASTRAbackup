# -*- coding: utf-8 -*-
"""The whole call, offline: one place where every builder's part meets the others.

    synthetic call rig  (real libopus, scripted speakers, a bot, typing and a chime, her echo)
      -> DAVE encrypt     (real davey sessions in a real MLS group, tests/dave_sim.py)
      -> transport layer  (real PyNaCl AEAD datagrams, the layout Discord uses)
      -> vendored AudioReader + DaveGuard + jitter buffer + Opus decode   (astra_voice.recv)
      -> Segmenter        (astra_voice.segment)
      -> Transcriber      (astra_voice.stt: real faster-whisper base int8, CPU)
      -> CallLog          (astra_voice.calllog, with addressee guesses and the EchoGuard)

WHY this exists: every builder tested their own part against fakes of the others. This file
is the only test that runs the real parts together, so an interface that only looks agreed
(a field that is not carried, a time base that differs, a thread that blocks another) fails
here and not in the first live call.

Two clocks, on purpose.
  * The PIPELINE runs on a fake clock (rig.FakeClock): the guard, the Segmenter and the
    EchoGuard all read it, so "the hangover ran out" and "the SSRC mapping came 0.5 s late"
    are statements about audio time, not about how busy this machine was.
  * STT runs in REAL time (real Whisper in its worker thread). The fake clock outruns it,
    so a segment can wait in the queue far longer than it would in a call; the latency
    figures therefore replay the measured decode times through a one-server FIFO queue
    (`fifo_latency`) instead of reporting the queue wait of a test that is faster than life.

What the glue here does is what the production glue (Stage 1) has to do; it lives in this
test support, not in the package, because Stage 0 builds no bot. The pieces of it:
  * sink callback -> Segmenter.feed(user, pcm, None): no capture time, so frames carry the
    clock of the datagram that released them (the default glue; rig time_mode "arrival").
  * voice-ws mapping  -> vc._add_ssrc(user, ssrc) (what the gateway hook does), speaking ops
    -> guard.note_speaking + Segmenter.speaking (advisory hint), humans only for the hint.
  * her lines -> CallLog.her_line (which tells the EchoGuard) at the time she says them.
  * Transcriber.on_transcript -> CallLog.add; Segmenter.on_segment -> Transcriber.submit.

Run `python -m astra_voice.tests.e2e_support --help` for the measuring report; the tests in
test_e2e_pipeline.py use the same functions.
"""
from __future__ import annotations

import argparse
import collections
import dataclasses
import gc
import json
import os
import sys
import tempfile
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from astra_voice.calllog import CallLog
from astra_voice.echo import EchoGuard
from astra_voice.recv.dave_guard import DAVE_MARKER, DaveGuard, GuardConfig
from astra_voice.recv.reader import AudioReader
from astra_voice.recv.sinks import CallbackSink
from astra_voice.rig import (CLEAN, FakeClock, Impairments, JASPIE, MORGAN, SAM, BOTTY, Scenario, render,
                             three_speakers)
from astra_voice.segment import Segmenter
from astra_voice.stt import Transcriber
from astra_voice.tests.dave_sim import DaveGroup
from astra_voice.tests.recv_helpers import FakeVoiceClient, build_datagram, real_opus_frames
from astra_voice.tests.t_support import make_transcriber, percentile, peak_rss_mb, rss_mb, wer

HER_ID = FakeVoiceClient.BOT_ID          # 9000: her own account in the fake voice client
KEY = bytes(range(32))                   # the voice session's transport key (fixed: deterministic)
LOOP_SSRC = 0x5B000001                   # an SSRC that Discord should never send us: her own
HUMANS = {JASPIE: "Jaspie", MORGAN: "Morgan", SAM: "Sam"}

# The mixture of a hostile hour, minus the 1 s unmapped start: the guard holds ciphertext for an
# unmapped SSRC for exactly 1.0 s, so a mapping that arrives 1.0 s after the first frame loses the
# first frames by construction (rig HARSH does that on purpose; it is its own test, below).
# 0.5 s is "late but inside the hold".
HARSH_E2E = Impairments(seed=7, base_delay_ms=60.0, jitter_ms=(10.0, 40.0), loss=0.03, loss_burst=2.0, reorder=0.03,
                        plaintext=0.05, bad=0.01, unmapped_first_s=0.5)


# ------------------------------------------------------------------ the scenario

def e2e_scenario() -> Scenario:
    """Three people and a bot (rig.three_speakers: turn-taking and two overlapping utterances), then:
    she speaks and her line leaks from Jaspie's speakers into Jaspie's microphone (the echo), while
    Sam types and Morgan's phone pings; Morgan answers her; a desk knock; she speaks again and nobody
    leaks it. Everything the answer sheet says is a Truth row (rig.scenario)."""
    sc = three_speakers()
    t = max(x.t1 for x in sc.truth) + 1.5
    her_end = sc.her("h01", t)
    sc.echo("Jaspie", "h01", t, delay_s=0.2, gain_db=-14.0)
    sc.clip(SAM, "keyboard_clicks", t + 0.3)
    sc.clip(MORGAN, "notification_chime", t + 1.0)
    t2 = her_end + 1.3
    sc.say(MORGAN, "s12", t2, to="astra")          # "No, not really." straight after her line
    sc.clip(SAM, "mouse_thumps", t2 + 2.0)
    sc.her("h02", t2 + 5.0)                        # a second line of hers that nobody's speakers leak
    return sc


# ------------------------------------------------------------------ the wire

class Wire:
    """The send side of the call: one real DAVE session per account in one MLS group, and a datagram
    builder with a running transport nonce. `payload_for` and `datagram` turn what the rig sent
    (plain Opus, a silence frame, a plaintext frame, a bad frame) into what Discord would carry."""

    def __init__(self, call, her_id: int = HER_ID):
        self.group = DaveGroup()
        self.group.add_member(her_id)
        for uid in call.scenario.participants:
            self.group.add_member(uid)
        self.her_id = her_id
        self._nonce = 0
        self._rng = np.random.default_rng(5)

    def datagram(self, seq: int, ts: int, ssrc: int, payload: bytes) -> bytes:
        self._nonce = (self._nonce + 1) & 0xFFFFFFFF
        return build_datagram(KEY, seq=seq, ts=ts, ssrc=ssrc, payload=payload, nonce_counter=self._nonce)

    def payloads(self, packets: Sequence[Any]) -> Dict[int, bytes]:
        """id(packet) -> the bytes inside the transport layer. Encryption happens in SEND order per
        account (the DAVE nonce counter is the send order), the caller delivers in ARRIVAL order."""
        by_user: Dict[int, List[Any]] = collections.defaultdict(list)
        for q in packets:
            by_user[q.user_id].append(q)
        out: Dict[int, bytes] = {}
        for uid, pk in by_user.items():
            sess = self.group.session(uid)
            for q in sorted(pk, key=lambda x: x.send_t):
                if q.kind == "ok":
                    out[id(q)] = bytes(sess.encrypt_opus(q.payload))
                elif q.kind == "bad":
                    out[id(q)] = bytes(q.payload) + DAVE_MARKER       # claims to be DAVE, is not decryptable
                else:                                                  # 'silence' (F8 FF FE) and 'plaintext' go as they are
                    out[id(q)] = bytes(q.payload)
        return out


def cycle_events(call, wire: Wire, *, k: int = 0, with_map: bool = True,
                 own_frames: int = 0) -> List[tuple]:
    """Every event of one pass of the call, as (t, priority, kind, ...) tuples on the receiver's clock.
    Pass k continues pass k-1 (time, RTP sequence and timestamp all advance) so a long call is the same
    call repeated; k=0 is the call itself."""
    nframes = int(np.ceil(call.duration_s / 0.02))
    period = nframes * 0.02
    dt = k * period
    ts_off = (k * nframes * 960) & 0xFFFFFFFF
    evs: List[tuple] = []
    if with_map:
        for ssrc, uid in call.user_of.items():
            ready = call.map_ready[ssrc]
            evs.append((-1.0 if ready <= 0.0 else dt + ready, 0, "map", uid, ssrc))
    for (t, uid, on) in call.speaking:
        evs.append((dt + t, 1, "speak", uid, bool(on)))
    for tr in call.truth:
        if tr.kind == "her":
            evs.append((dt + tr.t0, 2, "her", tr.text, dt + tr.t0, dt + tr.t1))
    pay = wire.payloads(call.packets)
    for q in call.packets:
        seq = (q.seq + k * call.sent[q.user_id]) & 0xFFFF
        ts = (q.rtp_ts + ts_off) & 0xFFFFFFFF
        evs.append((dt + q.arrival_t, 3, "pkt", wire.datagram(seq, ts, q.ssrc, pay[id(q)])))
    if own_frames:
        # Discord does not send a bot its own audio back; if it ever did, her voice must go nowhere.
        her = wire.group.session(wire.her_id)
        for i, f in enumerate(real_opus_frames(own_frames, 440.0)):
            evs.append((dt + 20.0 + 0.02 * i, 3, "pkt", wire.datagram(100 + i, 960 * i, LOOP_SSRC, bytes(her.encrypt_opus(f)))))
        evs.append((-1.0, 0, "map", wire.her_id, LOOP_SSRC))
    evs.sort(key=lambda e: (e[0], e[1]))
    return evs


# ------------------------------------------------------------------ the pipeline

class Pipeline:
    """Reader -> guard -> Segmenter -> Transcriber -> CallLog, wired like the Stage 1 glue, on a fake clock."""

    def __init__(self, workdir: str, *, transcriber: Optional[Transcriber] = None, transcriber_factory: Optional[Callable] = None,
                 plaintext: str = "accept", hints: bool = True, bots: Iterable[int] = (BOTTY,),
                 max_queue: int = 64, her_id: int = HER_ID, people: Optional[Dict[int, str]] = None,
                 keep: bool = True):
        # keep=False is for the long soak: the test itself must not hold every segment's audio (1,400
        # segments of 2-4 s are 110 MB; the first 100-minute run of this file reported that as a "leak")
        self.keep = keep
        self.n_segments = 0
        self.n_transcripts = 0
        self.clk = FakeClock(0.0)
        self.wall0 = time.time()
        self.bots = set(bots)
        self.hints = hints
        self.her_id = her_id
        self.echo = EchoGuard(self.clk)
        self.log = CallLog(os.path.join(workdir, "calls"), lambda: self.wall0 + self.clk(), echo_guard=self.echo, her_id=her_id)
        self.log.open_call(guild=1, channel=2, owner=JASPIE)
        for uid, name in (people if people is not None else HUMANS).items():
            self.log.participant(uid, name)
        self.segments: List[Tuple[Any, float]] = []                 # (Segment, fake time it was delivered)
        self.transcripts: List[Any] = []
        self.frames_fed: Dict[int, int] = collections.Counter()
        self.seg = Segmenter(self._on_segment, self.clk)
        # the default shares one Whisper model for the whole process (t_support): a second copy is 150 MB
        # that this machine does not have, and the queue is deep because the fake clock outruns STT
        factory = transcriber_factory or (lambda cb, names: make_transcriber(cb, names, max_queue=max_queue))
        self.tr = transcriber or factory(self._on_transcript, lambda: list(self.log.participants.values()))
        self.tr.start()

        self.vc = FakeVoiceClient(KEY)
        self.vc._connection.dave_session = None                     # set by attach_group
        self.vc._connection.dave_protocol_version = 1
        self.guard = DaveGuard.for_voice_client(
            self.vc, config=GuardConfig(plaintext=plaintext), clock=self.clk,
            allow_user=lambda uid: uid not in self.bots)
        self.sink = CallbackSink(self._on_pcm)
        self.reader = AudioReader(self.sink, self.vc, guard=self.guard)
        self.vc._reader = self.reader
        self.guard.bind(deliver=self.reader._feed)
        self._next_poll: Optional[float] = None
        self._polls = 0
        self.timings: Dict[str, float] = collections.defaultdict(float)
        self.events_run = 0

    # -- callbacks (each runs on the thread the production glue would run it on)
    def _on_pcm(self, uid: int, data: Any) -> None:
        self.frames_fed[uid] += 1
        self.seg.feed(uid, data.pcm, None)

    def _on_segment(self, seg: Any) -> None:
        self.n_segments += 1
        if self.keep:
            self.segments.append((seg, self.clk()))
        self.tr.submit(seg)

    def _on_transcript(self, tr: Any) -> None:
        self.n_transcripts += 1
        if self.keep:
            self.transcripts.append(tr)
        self.log.add(tr)

    # -- driving
    def attach_group(self, wire: Wire) -> None:
        self.vc._connection.dave_session = wire.group.session(self.her_id)

    def drain(self, limit: int = 4000) -> None:
        router = self.reader.packet_router
        for _ in range(limit):
            items = list(router.waiter.items)
            if not items:
                return
            for dec in items:
                data = dec.pop_data()
                if data is not None:
                    router.sink.write(data.source, data)

    def _advance(self, t: float) -> None:
        if self._next_poll is None:
            self._next_poll = max(0.0, t)
        while self._next_poll + 0.05 <= t:
            self._next_poll += 0.05
            self.clk.set(self._next_poll)
            self.seg.poll()
            self._polls += 1
            if self._polls % 20 == 0:
                self.guard.tick()
        self.clk.set(t)

    def run(self, events: Sequence[tuple], call: Any) -> None:
        t0 = time.perf_counter()
        for ev in events:
            self._advance(max(ev[0], 0.0))
            kind = ev[2]
            if kind == "pkt":
                self.reader.callback(ev[3])
                self.drain()
            elif kind == "map":
                self.vc._add_ssrc(ev[3], ev[4])
                self.drain()
            elif kind == "speak":
                uid, on = ev[3], ev[4]
                self.guard.note_speaking(uid, call.ssrc_of[uid], 1 if on else 0)
                if self.hints and uid not in self.bots:
                    self.seg.speaking(uid, on)
            elif kind == "her":
                self.log.her_line(ev[3], ev[4], ev[5])
            self.events_run += 1
        self.timings["pipeline_wall_s"] += time.perf_counter() - t0

    def finish(self, stt_timeout: float = 400.0) -> bool:
        """The call is over: let hangovers run out, flush, wait for STT to empty, close the log."""
        self.clk.advance(3.0)
        self.guard.tick()
        self.seg.poll()
        self.seg.flush()
        t0 = time.perf_counter()
        idle = self.tr.wait_idle(stt_timeout)
        self.timings["stt_drain_wall_s"] += time.perf_counter() - t0
        self.tr.stop()
        self.log.close_call("test")
        return idle


@dataclasses.dataclass
class E2EResult:
    call: Any
    pipe: Pipeline
    rows: List[dict]
    wall_s: float
    peak_rss_mb: float
    idle: bool


def run_e2e(workdir: str, impairments: Impairments = CLEAN, *, scenario: Optional[Scenario] = None, own_frames: int = 25,
            plaintext: str = "accept", hints: bool = True, transcriber_factory: Optional[Callable] = None) -> E2EResult:
    t0 = time.perf_counter()
    sc = scenario or e2e_scenario()
    call = render(sc, impairments)
    pipe = Pipeline(workdir, plaintext=plaintext, hints=hints, transcriber_factory=transcriber_factory)
    pipe.timings["render_s"] = time.perf_counter() - t0
    wire = Wire(call)
    pipe.attach_group(wire)
    t1 = time.perf_counter()
    evs = cycle_events(call, wire, own_frames=own_frames)
    pipe.timings["wire_s"] = time.perf_counter() - t1
    pipe.run(evs, call)
    idle = pipe.finish()
    rows = pipe.log.read_call()
    return E2EResult(call, pipe, rows, time.perf_counter() - t0, peak_rss_mb(), idle)


# ------------------------------------------------------------------ scoring

def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


@dataclasses.dataclass
class Match:
    truth: Any
    row: dict
    transcript: Any
    wer: float
    pipeline_latency_s: float          # speaker's last word -> segment delivered (fake clock, network included)
    decode_s: float                    # real Whisper time for this segment
    delivered_at: float


def fifo_latency(delivered_and_service: Sequence[Tuple[float, float]]) -> List[float]:
    """Finish times of a one-server FIFO queue: jobs are (delivered_at, service_s), in delivery order.
    The STT worker is that server; the fake clock outruns it, so the measured service times are replayed
    here against the fake delivery times instead of reporting the queue wait of a test that runs
    faster than life."""
    out, free = [], 0.0
    for (t, s) in sorted(delivered_and_service):
        start = max(t, free)
        free = start + s
        out.append(free)
    return out


@dataclasses.dataclass
class Report:
    matches: List[Match]
    missed: List[Any]                      # human speech truths with no row from that account
    false_rows: List[dict]                 # utt rows that match no truth of that account
    wrong_user_rows: List[dict]            # ... and whose words are another account's truth
    bot_rows: List[dict]
    echo_truths: List[Any]
    echo_rows: List[dict]                  # k == 'echo' rows (her voice coming back, filed apart)
    echo_as_person: List[dict]             # utt rows that overlap an echo truth on the leaking account
    her_rows: List[dict]
    human_truths: List[Any]
    addressing: Dict[str, Any]
    latency_total_s: List[float]           # end of speech -> row, fake pipeline + real STT (+ queue replay)
    stats: Dict[str, Any]

    @property
    def attribution_rate(self) -> float:
        n = len(self.human_truths)
        return len(self.matches) / n if n else 1.0

    @property
    def mean_wer(self) -> float:
        return float(np.mean([m.wer for m in self.matches])) if self.matches else float("nan")


def analyse(res: E2EResult) -> Report:
    call, pipe = res.call, res.pipe
    d = call.base_delay_s + 0.02
    human = [t for t in call.truth if t.kind == "speech" and not t.bot]
    bot_ids = {str(b) for b in pipe.bots}
    utts = [r for r in res.rows if r.get("k") == "utt"]
    echoes = [r for r in res.rows if r.get("k") == "echo"]
    hers = [r for r in res.rows if r.get("k") == "her"]
    tr_by_key = {(str(x.user_id), round(x.start, 3)): x for x in pipe.transcripts}
    seg_by_key = {(str(s.user_id), round(s.start, 3)): (s, t) for (s, t) in pipe.segments}

    used: set = set()
    matches: List[Match] = []
    missed: List[Any] = []
    for t in sorted(human, key=lambda x: x.t0):
        best, best_ov = None, 0.0
        for i, r in enumerate(utts):
            if i in used or r["user_id"] != str(t.user_id) or r.get("t0") is None:
                continue
            ov = _overlap(r["t0"], r["t1"], t.t0 + d, t.t1 + d)
            if ov > best_ov:
                best, best_ov = i, ov
        if best is None or best_ov < 0.4 * (t.t1 - t.t0):
            missed.append(t)
            continue
        used.add(best)
        r = utts[best]
        key = (r["user_id"], round(r["t0"], 3))
        tr = tr_by_key.get(key)
        seg_t = seg_by_key.get(key)
        delivered = seg_t[1] if seg_t else float("nan")
        matches.append(Match(t, r, tr, wer(t.text, r["text"]), delivered - t.t1,
                             (tr.decode_ms / 1000.0) if tr else float("nan"), delivered))
    false_rows = [r for i, r in enumerate(utts) if i not in used]
    wrong: List[dict] = []
    for r in false_rows:
        for t in human:
            if str(t.user_id) != r["user_id"] and wer(t.text, r["text"]) <= 0.5 and \
                    _overlap(r["t0"], r["t1"], t.t0 + d - 0.5, t.t1 + d + 0.5) > 0:
                wrong.append(r)
                break
    bot_rows = [r for r in res.rows if r.get("user_id") in bot_ids and r.get("k") in ("utt", "echo")]
    echo_truths = [t for t in call.truth if t.kind == "echo"]
    echo_rows = [r for r in echoes]
    echo_as_person = [r for r in utts if any(
        str(t.user_id) == r["user_id"] and _overlap(r["t0"], r["t1"], t.t0, t.t1 + 1.0) > 0.2 for t in echo_truths)]

    # addressee guesses against what the answer sheet says each line was meant for
    expect = {"astra": "astra", "morgan": str(MORGAN), "room": None}
    cls: Dict[str, List[bool]] = collections.defaultdict(list)
    false_astra = 0
    for m in matches:
        who = (m.row.get("said_to") or {}).get("who")
        if m.truth.to in expect:
            cls[m.truth.to].append(who == expect[m.truth.to])
        if who == "astra" and m.truth.to != "astra":
            false_astra += 1
    addressing = {k: {"n": len(v), "right": sum(v)} for k, v in cls.items()}
    addressing["false_astra"] = false_astra

    # latency: speaker's last word -> row written, with the measured STT times replayed through a FIFO
    jobs = [(m.delivered_at, m.decode_s) for m in matches if m.transcript is not None]
    fin = fifo_latency(jobs)
    order = sorted((m for m in matches if m.transcript is not None), key=lambda m: m.delivered_at)
    total = [f - m.truth.t1 for f, m in zip(fin, order)]

    stats = {
        "segments": len(pipe.segments), "transcripts": len(pipe.transcripts), "rows": len(res.rows),
        "stt": pipe.tr.stats(), "segmenter": pipe.seg.stats(), "guard": pipe.guard.snapshot(),
        "calllog": pipe.log.stats(), "wall_s": res.wall_s, "peak_rss_mb": res.peak_rss_mb,
        "timings": dict(pipe.timings), "frames_fed": dict(pipe.frames_fed),
    }
    return Report(matches, missed, false_rows, wrong, bot_rows, echo_truths, echo_rows, echo_as_person, hers, human,
                  addressing, total, stats)


def summarize(rep: Report, label: str = "") -> str:
    """The numbers, as text (the report script prints it; the tests print it under -s)."""
    lat = rep.latency_total_s
    pl = [m.pipeline_latency_s for m in rep.matches]
    dec = [m.decode_s for m in rep.matches if m.transcript is not None]
    g = rep.stats["guard"]
    lines = [
        "== E2E %s" % label,
        "human utterances %d   attributed to the right account %d (%.1f%%)   missed %d   wrong-account rows %d   false rows %d   bot rows %d"
        % (len(rep.human_truths), len(rep.matches), 100.0 * rep.attribution_rate, len(rep.missed),
           len(rep.wrong_user_rows), len(rep.false_rows), len(rep.bot_rows)),
        "WER mean %.3f   max %.3f   per sentence %s" % (
            rep.mean_wer, max([m.wer for m in rep.matches] or [float("nan")]),
            ", ".join("%s:%.2f" % (m.truth.ref, m.wer) for m in rep.matches)),
        "echo: truths %d   filed as k=echo %d   filed as a person %d   her rows %d"
        % (len(rep.echo_truths), len(rep.echo_rows), len(rep.echo_as_person), len(rep.her_rows)),
        "addressing %s" % json.dumps(rep.addressing, sort_keys=True),
        "latency end-of-speech -> segment (fake clock, network+hangover) p50 %.2f p95 %.2f max %.2f s"
        % (percentile(pl, 50), percentile(pl, 95), max(pl or [float("nan")])),
        "STT decode (real time) p50 %.2f p95 %.2f max %.2f s   (%d decodes)" % (
            percentile(dec, 50), percentile(dec, 95), max(dec or [float("nan")]), len(dec)),
        "latency end-of-speech -> row (pipeline + STT, FIFO replay) p50 %.2f p95 %.2f max %.2f s"
        % (percentile(lat, 50), percentile(lat, 95), max(lat or [float("nan")])),
        "guard: ok %d plain %d fail %d silence %d unmapped(held) %d, voiced success %s, onset loss max %s s, needs_rejoin %s, internal errors %s"
        % (sum(u["ok"] for u in g["users"].values()), sum(u["plain"] for u in g["users"].values()),
           sum(u["fail"] for u in g["users"].values()), sum(u["silence"] for u in g["users"].values()),
           sum(u["unmapped"] for u in g["users"].values()), g.get("voiced_success_rate"),
           g.get("max_onset_loss_s"), g["needs_rejoin"], g["totals"].get("internal_errors", 0)),
        "segmenter %s" % json.dumps({k: v for k, v in rep.stats["segmenter"].items() if k != "users"}, sort_keys=True, default=str),
        "stt %s" % json.dumps(rep.stats["stt"], sort_keys=True, default=str),
        "wall %.1f s (render %.1f, wire %.1f, pipeline %.1f, stt drain %.1f)   peak RSS %.0f MB" % (
            rep.stats["wall_s"], rep.stats["timings"].get("render_s", 0), rep.stats["timings"].get("wire_s", 0),
            rep.stats["timings"].get("pipeline_wall_s", 0), rep.stats["timings"].get("stt_drain_wall_s", 0),
            rep.stats["peak_rss_mb"]),
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------ smaller calls

def nonspeech_scenario() -> Scenario:
    """Four accounts and nothing anybody would call speech: breathing, a fan, mains hum, typing, a phone
    ping, desk knocks, a bot's idle line. Every clip of the rig, each on a live account, so the whole path
    (segmenter, guard, STT gate) is asked to say nothing."""
    from astra_voice.rig import Participant
    people = [Participant(JASPIE, "Jaspie"), Participant(MORGAN, "Morgan", gain_db=-5.0, voice="b"),
              Participant(SAM, "Sam", gain_db=-9.0, voice="c"), Participant(BOTTY, "Botty", bot=True)]
    sc = Scenario(people, seed=11)
    sc.clip(JASPIE, "breathing", 1.0)
    sc.clip(MORGAN, "fan_noise", 1.0)
    sc.clip(SAM, "keyboard_clicks", 1.0)
    sc.clip(BOTTY, "room_hiss_quiet", 1.0)
    sc.clip(JASPIE, "mains_hum", 11.0)
    sc.clip(MORGAN, "notification_chime", 11.0)
    sc.clip(SAM, "mouse_thumps", 11.0)
    sc.clip(BOTTY, "digital_silence", 11.0)
    return sc


def echo_only_scenario(seed: int, sid: str, *, gain_db: float = -14.0, delay_s: float = 0.2) -> Scenario:
    """One person talks, then she says `sid` and it leaks out of Jaspie's speakers into Jaspie's microphone."""
    from astra_voice.rig import Participant
    people = [Participant(JASPIE, "Jaspie"), Participant(MORGAN, "Morgan", gain_db=-4.0, voice="b")]
    sc = Scenario(people, seed=seed)
    sc.say(MORGAN, "s04", 1.0)
    sc.her(sid, 8.0)
    sc.echo("Jaspie", sid, 8.0, delay_s=delay_s, gain_db=gain_db)
    sc.duration_s = 14.0
    return sc


def echo_battery(workdir: str, impairments: Callable[[int], Impairments], *, lines: Sequence[str] = ("h01", "h02", "h03"),
                 seeds: Sequence[int] = (1, 2, 3)) -> List[Dict[str, Any]]:
    """Her line leaks into a person's microphone, through the whole path and REAL Whisper, once per
    (line, seed): what became of it? 'echo' = filed as her voice coming back, 'person' = filed as what
    Jaspie said (the failure the owner called dangerous), 'none' = no row (lost or gated)."""
    out: List[Dict[str, Any]] = []
    for sid in lines:
        for seed in seeds:
            call = render(echo_only_scenario(seed, sid), impairments(seed))
            pipe = Pipeline(os.path.join(workdir, "%s_%d" % (sid, seed)))
            wire = Wire(call)
            pipe.attach_group(wire)
            pipe.run(cycle_events(call, wire), call)
            pipe.finish()
            rows = [r for r in pipe.log.read_call() if r.get("k") in ("utt", "echo") and r["user_id"] == str(JASPIE)]
            if not rows:
                out.append({"line": sid, "seed": seed, "outcome": "none", "score": 0.0, "text": ""})
            for r in rows:
                ex = pipe.echo.explain(r["text"], r["t0"], r["t1"])
                out.append({"line": sid, "seed": seed, "outcome": "echo" if r["k"] == "echo" else "person",
                            "score": ex["score"], "text": r["text"]})
    return out


# ------------------------------------------------------------------ the long call

def soak(minutes: float, workdir: str, *, impairments: Optional[Impairments] = None, sample_cycles: int = 5,
         log: Callable[[str], None] = print) -> Dict[str, Any]:
    """`minutes` of call through the WHOLE receive path (encrypt -> transport -> guard -> decode ->
    Segmenter -> Transcriber -> CallLog) on a fake clock: the e2e call repeated back to back, each pass
    continuing the last (time, RTP sequence, RTP timestamp, DAVE nonce). Whisper is replaced by a
    constant fake so a hundred minutes does not take sixteen of STT; every other part is the real one.
    Memory (RSS and live objects) is sampled after every `sample_cycles` passes."""
    from astra_voice.tests.t_support import FakeWhisper
    imp = impairments or Impairments(seed=7, base_delay_ms=60.0, jitter_ms=(10.0, 40.0), loss=0.02, loss_burst=1.5,
                                     reorder=0.02, plaintext=0.02, bad=0.005)
    sc = e2e_scenario()
    call = render(sc, imp)
    wire = Wire(call)
    nframes = int(np.ceil(call.duration_s / 0.02))
    period = nframes * 0.02
    passes = max(1, int(minutes * 60.0 / period))
    model = FakeWhisper(None)
    pipe = Pipeline(workdir, transcriber_factory=lambda cb, names: Transcriber("base", cb, names, max_queue=64, model=model),
                    keep=False)
    pipe.attach_group(wire)
    samples: List[Dict[str, Any]] = []
    t0 = time.perf_counter()
    proc_rss0 = rss_mb()
    for k in range(passes):
        pipe.run(cycle_events(call, wire, k=k, with_map=(k == 0), own_frames=(25 if k == 0 else 0)), call)
        pipe.tr.wait_idle(60.0)
        model.calls.clear()                                      # the fake model logs every decode; the test must not grow
        if k and (k % sample_cycles == 0 or k == passes - 1):
            gc.collect()
            samples.append({"pass": k, "sim_min": round((k + 1) * period / 60.0, 1), "rss_mb": round(rss_mb(), 1),
                            "objects": len(gc.get_objects()), "rows": pipe.log.rows_written,
                            "wall_s": round(time.perf_counter() - t0, 1)})
            log("  soak pass %d/%d  sim %.1f min  rss %.1f MB  objects %d  rows %d  wall %.0f s" % (
                k + 1, passes, (k + 1) * period / 60.0, samples[-1]["rss_mb"], samples[-1]["objects"],
                samples[-1]["rows"], samples[-1]["wall_s"]))
    pipe.finish()
    g = pipe.guard.snapshot()
    return {
        "passes": passes, "period_s": period, "sim_min": passes * period / 60.0, "wall_s": time.perf_counter() - t0,
        "rss_start_mb": proc_rss0, "samples": samples, "peak_rss_mb": peak_rss_mb(),
        "segments": pipe.n_segments, "transcripts": pipe.n_transcripts, "rows": pipe.log.rows_written,
        "log_errors": pipe.log.errors, "stt": pipe.tr.stats(), "segmenter": pipe.seg.stats(), "guard": g,
        "events": pipe.events_run,
    }


def growth(samples: Sequence[Dict[str, Any]], key: str, skip: int = 2) -> Tuple[float, float]:
    """(first, last) of a sampled value after `skip` warm-up samples, and nothing fancier: the claim is flatness."""
    vals = [x[key] for x in samples]
    s = vals[skip:] if len(vals) >= skip + 2 else vals          # a short run has no warm-up to skip
    return (float(s[0]), float(s[-1])) if len(s) >= 2 else (float("nan"), float("nan"))


# ------------------------------------------------------------------ the report

def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="End-to-end offline call: measuring report")
    ap.add_argument("--harsh", action="store_true", help="the hostile impairment mixture (loss, jitter, plaintext, bad frames, late mapping)")
    ap.add_argument("--piper", action="store_true", help="also load Piper and synthesise one reply, so peak RSS is the voice process's")
    ap.add_argument("--soak-minutes", type=float, default=0.0, help="instead of the call: this many simulated minutes through the whole path")
    ap.add_argument("--out", default=None, help="folder for the call log (default: a new folder under the voice dir)")
    args = ap.parse_args(argv)
    from astra_voice import voice_dir
    base = os.path.join(voice_dir(), "e2e")
    os.makedirs(base, exist_ok=True)
    out = args.out or tempfile.mkdtemp(prefix="e2e-", dir=base)
    os.makedirs(out, exist_ok=True)
    if args.soak_minutes > 0:
        r = soak(args.soak_minutes, out)
        s0, s1 = growth(r["samples"], "rss_mb")
        o0, o1 = growth(r["samples"], "objects")
        print("SOAK %.1f simulated min (%d passes of %.1f s) in %.0f s wall; %d events, %d segments, %d rows; log errors %d"
              % (r["sim_min"], r["passes"], r["period_s"], r["wall_s"], r["events"], r["segments"], r["rows"], r["log_errors"]))
        print("RSS start %.0f MB; after warm-up %.1f -> %.1f MB (%+.1f MB); peak %.0f MB; live objects %d -> %d (%+d)"
              % (r["rss_start_mb"], s0, s1, s1 - s0, r["peak_rss_mb"], o0, o1, o1 - o0))
        print("guard needs_rejoin %s internal_errors %s; segmenter %s" % (
            r["guard"]["needs_rejoin"], r["guard"]["totals"].get("internal_errors", 0),
            json.dumps({k: v for k, v in r["segmenter"].items() if k != "users"}, sort_keys=True, default=str)))
        return 0
    res = run_e2e(out, HARSH_E2E if args.harsh else CLEAN)
    rep = analyse(res)
    if args.piper:
        from astra_voice import tts_source
        tts_source.warm()
        pcm = tts_source.synthesize_to_pcm48k(tts_source.cap_reply("I liked the ending best, though it did feel a little quick."))
        res.peak_rss_mb = peak_rss_mb()
        rep.stats["peak_rss_mb"] = res.peak_rss_mb
        print("piper synthesised %.1f s of reply" % (len(pcm) / 192000.0))
    print(summarize(rep, "harsh" if args.harsh else "clean"))
    print("call log: %s" % res.pipe.log.path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
