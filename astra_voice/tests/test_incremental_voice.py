"""Incremental voice (Wren for Jasper, 3 Dec 2026), bridge side: ASTRA_VOICE_EARLY_DRAFT, ASTRA_VOICE_NOISE_GATE,
ASTRA_VOICE_FIRST. No Discord, no app, no network (conftest records the hold instead of sending it)."""
import asyncio
import collections
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import astra_voice.runtime as rt

SAID = {"who": "astra", "confidence": 0.6, "reason": "follow_up_after_her_line"}


class Log:
    is_open = True
    call_id = "c-test"
    participants = {"4008": "Jaspie"}

    def event(self, what, **kw):
        pass


def _runtime(monkeypatch, *, draft="1", hang="0.6", replies=None, during=None):
    monkeypatch.setenv("ASTRA_VOICE_LATENCY_FIX", "1")
    monkeypatch.setenv("ASTRA_VOICE_EARLY_DRAFT", draft)
    monkeypatch.setenv("ASTRA_VOICE_HANG_S", hang)
    monkeypatch.setenv("ASTRA_VOICE_DROP_STALE", "1")
    monkeypatch.setenv("ASTRA_VOICE_LOWCONF_CONFIRM", "0")
    logs = []
    monkeypatch.setattr(rt, "_bridge_log", logs.append)
    r = rt.VoiceRuntime.__new__(rt.VoiceRuntime)
    r.epoch = 1
    r._queue = asyncio.Queue(maxsize=8)
    r._queued_by_speaker = collections.Counter()
    r.counters = collections.Counter()
    r.log = Log()
    r.vc = SimpleNamespace(channel=SimpleNamespace(id=22, guild=SimpleNamespace(id=11)))
    r._recent_call = collections.deque(maxlen=6)
    r._inflight_token = r._inflight_uid = None
    r.app_url, r.secret, r.session_id, r.error = "http://127.0.0.1:5000", "x", "s1", ""
    spoken, sent = [], []

    async def speak(epoch, text, to, **kw):
        spoken.append((text, time.monotonic()))
    r._speak = speak
    replies = list(replies or ["the answer"])

    def fake_turn(url, secret, body):
        sent.append((body["text"], time.monotonic()))
        if during:
            during(r, len(sent))
        return {"status": "answered", "spoken_reply": replies[min(len(sent), len(replies)) - 1]}
    monkeypatch.setattr(rt, "request_turn", fake_turn)
    return r, sent, spoken, logs


def _put(r, seq, text):
    row = {"user_id": "4008", "seq": seq, "name": "Jaspie", "t1": time.monotonic(), "text": text, "said_to": dict(SAID)}
    r._queue.put_nowait((1, row))
    r._queued_by_speaker["4008"] += 1


def _run(r, first="What do you think needs improving?", wait=2.5):
    async def go():
        t0 = time.monotonic()
        _put(r, 1, first)
        task = asyncio.create_task(r._conversation(1))
        await asyncio.sleep(wait)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        return t0
    return asyncio.run(go())


def test_thinking_starts_at_the_pause_and_playback_waits_for_the_buffer(monkeypatch):
    r, sent, spoken, logs = _runtime(monkeypatch, draft="1", hang="0.6")
    t0 = _run(r, wait=1.2)
    assert len(sent) == 1 and sent[0][1] - t0 < 0.2              # asked at once, not after the 0.6 s buffer
    assert len(spoken) == 1 and spoken[0][1] - t0 >= 0.55        # but spoken only once the buffer has passed
    assert any("[VOICE_DRAFT]" in line for line in logs)


def test_switch_off_waits_the_buffer_before_thinking(monkeypatch):
    r, sent, spoken, logs = _runtime(monkeypatch, draft="0", hang="0.6")
    t0 = _run(r, wait=1.5)
    assert len(sent) == 1 and sent[0][1] - t0 >= 0.55
    assert not any("[VOICE_DRAFT]" in line for line in logs)


def test_he_goes_on_within_the_buffer_so_the_reply_is_made_again_with_his_words(monkeypatch):
    def during(r, n):
        if n == 1:
            _put(r, 2, "And the blue one?")
    r, sent, spoken, logs = _runtime(monkeypatch, replies=["draft answer", "full answer"], during=during)
    _run(r, wait=2.5)
    assert [s[0] for s in sent] == ["What do you think needs improving?",
                                    "What do you think needs improving? And the blue one?"]
    assert [s[0] for s in spoken] == ["full answer"]


def test_a_nod_within_the_buffer_keeps_the_draft(monkeypatch):
    def during(r, n):
        if n == 1:
            _put(r, 2, "Okay.")
    r, sent, spoken, logs = _runtime(monkeypatch, replies=["draft answer", "other"], during=during)
    _run(r, wait=2.0)
    assert [s[0] for s in sent] == ["What do you think needs improving?"]
    assert [s[0] for s in spoken] == ["draft answer"]


def test_filler_never_cancels_the_reply_in_progress(monkeypatch):
    r, *_ = _runtime(monkeypatch)
    cancels = []
    monkeypatch.setattr(rt, "request_cancel", lambda url, secret, body: cancels.append(body) or {"accepted": True})
    r._inflight_token, r._inflight_uid = "s1:c-test:1:1", "4008"
    r._maybe_cancel_inflight({"user_id": "4008", "seq": 2, "text": "Yeah."})
    time.sleep(0.1)
    assert cancels == [] and r.counters["draft_kept_over_filler"] == 1
    r._maybe_cancel_inflight({"user_id": "4008", "seq": 3, "text": "No wait, the red one."})
    time.sleep(0.2)
    assert len(cancels) == 1


def test_filler_cancels_as_before_when_off(monkeypatch):
    r, *_ = _runtime(monkeypatch, draft="0")
    cancels = []
    monkeypatch.setattr(rt, "request_cancel", lambda url, secret, body: cancels.append(body) or {"accepted": True})
    r._inflight_token, r._inflight_uid = "s1:c-test:1:1", "4008"
    r._maybe_cancel_inflight({"user_id": "4008", "seq": 2, "text": "Yeah."})
    time.sleep(0.2)
    assert len(cancels) == 1


def test_voice_first_hold_is_sent_while_she_thinks(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_FIRST", "1")
    r, sent, spoken, logs = _runtime(monkeypatch)
    _run(r, wait=1.0)
    time.sleep(0.1)
    assert rt._test_holds and rt._test_holds[0] == {"session_id": "s1", "seconds": rt.VOICE_HOLD_S}


def test_no_hold_when_off(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_FIRST", "0")
    r, sent, spoken, logs = _runtime(monkeypatch)
    _run(r, wait=1.0)
    time.sleep(0.1)
    assert rt._test_holds == []


# ------------------------------------------------------------------ noise gate, on the 3 Dec 2026 rows
ROWS_1745 = [  # seq, avg_logprob, no_speech_prob, seconds, address confidence, text (c-2026-12-03-1745-2)
    (14, -0.23, 0.01, 8.84, 0.5, "Well, that gives me an awful good place to start"),
    (15, -0.87, 0.15, 1.18, 0.35, "Yes, Robin."),
    (18, -0.76, 0.24, 1.46, 0.35, "I'm just gonna put in here."),
    (19, -0.81, 0.14, 2.46, 0.35, "I don't think it's the key to seeing you all."),
    (24, -0.77, 0.01, 1.26, 0.35, "I have to sort of manage."),
    (31, -0.90, 0.28, 0.62, 0.6, "So what will you?"),
    (32, -0.87, 0.18, 2.20, 0.6, "So what do you..."),
    (36, -0.06, 0.01, 1.56, 0.6, "What do you think needs improving?"),
]


def _row(seq, lp, nsp, secs, conf, text):
    return ({"seq": seq, "avg_logprob": lp, "no_speech_prob": nsp, "t0": 100.0, "t1": 100.0 + secs, "text": text},
            {"who": "astra", "confidence": conf})


def test_noise_gate_holds_only_the_background_lines_of_17_49():
    gated = [seq for (seq, *rest) in ROWS_1745 if rt._noise_like(*_row(seq, *rest))]
    assert gated == [15, 18, 19]          # kids/TV; his unclear but real "So what will you?" (31, 32) still reach me


def test_noise_gate_switch(monkeypatch):
    monkeypatch.delenv("ASTRA_VOICE_NOISE_GATE", raising=False)
    assert rt.noise_gate_on()
    monkeypatch.setenv("ASTRA_VOICE_NOISE_GATE", "0")
    assert not rt.noise_gate_on()


def test_a_named_line_is_never_noise():
    row, said = _row(46, -0.81, 0.30, 2.3, 0.9, "Astra. Hey.")
    assert not rt._noise_like(row, said)


def _accepting(monkeypatch, gate):
    monkeypatch.setenv("ASTRA_VOICE_NOISE_GATE", gate)
    r, sent, spoken, logs = _runtime(monkeypatch)
    added = []

    class AddLog(Log):
        def add(self, transcript):
            added.append(transcript)
            return transcript
    r.log = AddLog()
    r._address_fallback = lambda row, said: row          # the attention window takes it, as it did at 17:49
    return r, logs


def _noisy():
    return {"user_id": "4008", "seq": 15, "name": "Jaspie", "t0": time.monotonic() - 1.2, "t1": time.monotonic(),
            "text": "Yes, Robin.", "avg_logprob": -0.873, "no_speech_prob": 0.15,
            "said_to": {"who": "astra", "confidence": 0.35, "reason": "follow_up_after_her_line"}}


def test_a_background_line_is_heard_but_not_a_turn(monkeypatch):
    r, logs = _accepting(monkeypatch, "1")
    asyncio.run(_accept_once(r, _noisy()))
    assert r._queue.qsize() == 0 and r.counters["noise_gated"] == 1
    assert any(line.startswith("[VOICE_NOISE] seq 15") for line in logs)
    assert list(r._recent_call) and r._recent_call[-1]["text"] == "Yes, Robin."     # still in her call lines


def test_gate_off_the_same_line_is_a_turn(monkeypatch):
    r, logs = _accepting(monkeypatch, "0")
    asyncio.run(_accept_once(r, _noisy()))
    assert r._queue.qsize() == 1 and r.counters["noise_gated"] == 0


async def _accept_once(r, row):
    r._accept(1, row)
