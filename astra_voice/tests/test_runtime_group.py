"""Group turn admission and session ownership, using fake cognition/transport only."""
import asyncio
import threading
import time
from types import SimpleNamespace

import numpy as np

from astra_voice import runtime as mod
from astra_voice.stt import Transcript
from astra_voice.tests.test_runtime import make_runtime


def say(runtime, uid, text):
    now = time.monotonic()
    runtime._accept(runtime.epoch, Transcript(uid, text, now, now, -.1, .01))


def test_three_accounts_keep_fifo_turns_and_later_speech_does_not_interrupt(tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    requests, played, stop = [], [], []
    def request(url, secret, body):
        requests.append(body)
        if len(requests) == 1:
            entered.set()
            assert release.wait(2)
        return {"status": "answered", "spoken_reply": body["text"]}
    monkeypatch.setattr(mod, "request_turn", request)
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        runtime.log.participant(44, "Morgan")
        runtime.log.participant(55, "Sam")
        runtime.source = SimpleNamespace(stop=lambda: stop.append("source"))
        async def speak(epoch, text, to, **kw): played.append((to, text))
        runtime._speak = speak
        say(runtime, 33, "Astra, first question?")
        runtime._worker = asyncio.create_task(runtime._conversation(runtime.epoch))
        try:
            assert await asyncio.to_thread(entered.wait, 1)
            say(runtime, 44, "Astra, second question?")
            say(runtime, 55, "Astra, third question?")
            assert not stop and runtime.vc.plays_stopped == 0
            assert runtime.stats()["turn_queue"]["by_speaker"] == {"44": 1, "55": 1}
            release.set()
            deadline = asyncio.get_running_loop().time() + 2
            while len(played) < 3 and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(.01)
            assert [body["user_id"] for body in requests] == ["33", "44", "55"]
            assert [to for to, _ in played] == ["33", "44", "55"]
            assert runtime.stats()["turn_queue"]["pending"] == 0
            assert runtime.stats()["turn_queue"]["by_speaker"] == {}
        finally:
            release.set()
            await runtime.leave()
    asyncio.run(run())


def test_full_addressed_queue_refuses_newcomer_and_records_exact_loss(tmp_path, monkeypatch):
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        for uid in range(100, 109):
            runtime.log.participant(uid, "speaker " + str(uid))
            say(runtime, uid, "Astra, question from " + str(uid) + "?")
        assert runtime._queue.qsize() == 8
        pending = []
        while not runtime._queue.empty():
            _, row = runtime._queue.get_nowait()
            runtime._taken(row)
            pending.append(row["user_id"])
        assert pending == [str(uid) for uid in range(100, 108)]
        losses = [r for r in runtime.log.read_call() if r.get("what") == "addressed_queue_full"]
        assert len(losses) == 1 and losses[0]["user_id"] == "108"
        assert losses[0]["turn_id"].endswith(":" + str(losses[0]["seq"]))
        assert "text" not in losses[0]
        assert runtime.counters["turn_queue_refusals"] == 1
        await runtime.leave()
    asyncio.run(run())


def test_one_accounts_burst_cannot_fill_the_room_queue(tmp_path, monkeypatch):
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        for uid in (33, 44, 55): runtime.log.participant(uid, "speaker " + str(uid))
        for index in range(6): say(runtime, 33, "Astra, question " + str(index) + "?")
        say(runtime, 44, "Astra, Morgan's question?")
        say(runtime, 55, "Astra, Sam's question?")
        stats = runtime.stats()["turn_queue"]
        assert stats["per_speaker_capacity"] == 2
        assert stats["pending"] == 4 and stats["by_speaker"] == {"33": 2, "44": 1, "55": 1}
        losses = [r for r in runtime.log.read_call() if r.get("what") == "addressed_speaker_queue_full"]
        assert len(losses) == 4 and all(r["user_id"] == "33" for r in losses)
        assert runtime.counters["speaker_queue_refusals"] == 4
        pending = []
        while not runtime._queue.empty():
            _, row = runtime._queue.get_nowait()
            runtime._taken(row)
            pending.append(row["user_id"])
        assert pending == ["33", "33", "44", "55"]
        await runtime.leave()
    asyncio.run(run())


def test_admitted_turns_survive_queue_and_model_latency(tmp_path, monkeypatch):
    requests, played = [], []
    def request(url, secret, body):
        requests.append(body["user_id"])
        time.sleep(.03)
        return {"status": "answered", "spoken_reply": "I can answer."}
    monkeypatch.setattr(mod, "request_turn", request)
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        async def speak(epoch, text, to, **kw): played.append(to)
        runtime._speak = speak
        say(runtime, 33, "Astra, first question?")
        say(runtime, 44, "Astra, second question?")
        # Admission has succeeded; now make the subsequent work exceed the bar.
        monkeypatch.setattr(mod, "MAX_TURN_AGE", .01)
        runtime._worker = asyncio.create_task(runtime._conversation(runtime.epoch))
        try:
            deadline = asyncio.get_running_loop().time() + 2
            while len(played) < 2 and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(.01)
            assert requests == played == ["33", "44"]
            assert not runtime.counters["stale_turns"]
        finally:
            await runtime.leave()
    asyncio.run(run())


def test_stop_cancels_all_waiting_people_and_late_cognition_cannot_speak(tmp_path, monkeypatch):
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    requests, played = [], []
    def request(url, secret, body):
        requests.append(body["user_id"])
        entered.set()
        assert release.wait(2)
        finished.set()
        return {"status": "answered", "spoken_reply": "Late answer."}
    monkeypatch.setattr(mod, "request_turn", request)
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        async def speak(*args, **kw): played.append(args)
        runtime._speak = speak
        for uid in (33, 44, 55): say(runtime, uid, "Astra, question?")
        old_epoch, old_session = runtime.epoch, runtime.session_id
        worker = asyncio.create_task(runtime._conversation(old_epoch))
        runtime._worker = worker
        try:
            assert await asyncio.to_thread(entered.wait, 1)
            await runtime.leave("owner stop")
            assert runtime.epoch != old_epoch and runtime.session_id != old_session
            assert runtime._queue.empty() and not runtime._queued_by_speaker
            assert runtime.counters["turns_cancelled"] == 2
            cancellations = [r for r in runtime.log.read_call() if r.get("what") == "turn_cancelled"]
            assert {r["user_id"] for r in cancellations} == {"44", "55"}
            release.set()
            assert await asyncio.to_thread(finished.wait, 1)
            await asyncio.sleep(.01)
            assert requests == ["33"] and not played
        finally:
            release.set()
            await asyncio.gather(worker, return_exceptions=True)
    asyncio.run(run())


def test_late_transcript_and_old_call_loss_report_are_explicitly_rejected(tmp_path, monkeypatch):
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        now = time.monotonic() - mod.MAX_TURN_AGE - 1
        runtime._accept(runtime.epoch, Transcript(33, "Astra, too late?", now, now, -.1, .01))
        assert runtime._queue.empty()
        assert any(r.get("what") == "turn_refused_late_transcript" for r in runtime.log.read_call())
        loss = {"user_id": "44", "start": 1., "end": 2., "reason": "queue_full_refused"}
        runtime._record_audio_loss(runtime.epoch, loss)
        assert runtime.counters["audio_queue_losses"] == 1
        epoch = runtime.epoch
        await runtime.leave()
        before = runtime.log.read_call()
        runtime._record_audio_loss(epoch, loss)
        assert runtime.log.read_call() == before
    asyncio.run(run())


def test_later_speaker_preserves_actual_pcm_completion_and_both_receipts(tmp_path, monkeypatch):
    from astra_voice.tts_source import PiperSource
    receipts, played = [], []
    monkeypatch.setattr(mod, "PiperSource", lambda text: PiperSource(text,
        chunks=lambda unused: iter([(24000, np.ones(2400, dtype=np.float32) * .1)])))
    monkeypatch.setattr(mod, "request_turn", lambda url, secret, body:
        {"status": "answered", "spoken_reply": "Reply for " + body["user_id"] + "."})
    monkeypatch.setattr(mod, "request_delivery", lambda url, secret, body:
        receipts.append(body) or {"accepted": True})
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        entered, release = asyncio.Event(), asyncio.Event()
        player_tasks = []
        def play(source, after, **kw):
            async def player():
                assert source.join(1)
                assert len(source.read()) == 3840
                played.append(source)
                if len(played) == 1:
                    entered.set()
                    await release.wait()
                while source.read(): pass
                after(None)
            player_tasks.append(asyncio.create_task(player()))
        runtime.vc.play = play
        say(runtime, 33, "Astra, first question?")
        runtime._worker = asyncio.create_task(runtime._conversation(runtime.epoch))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            say(runtime, 44, "Astra, second question?")
            assert runtime.vc.plays_stopped == 0
            release.set()
            deadline = asyncio.get_running_loop().time() + 2
            while len(receipts) < 2 and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(.01)
            assert [r["text"] for r in receipts] == ["Reply for 33.", "Reply for 44."]
            assert all(r["audio_frames"] == 5 and r["seconds"] == .1 for r in receipts)
            assert runtime.counters["playback_receipts"] == 2
            assert runtime.counters["incomplete_playback"] == 0
            assert all(r["playback_complete"] for r in runtime.log.read_call() if r["k"] == "her")
        finally:
            release.set()
            await runtime.leave()
            await asyncio.gather(*player_tasks)
    asyncio.run(run())


def test_stt_thread_loss_notification_reaches_current_log_only(tmp_path, monkeypatch):
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        loss = {"user_id": "44", "start": 1., "end": 2., "reason": "queue_full_refused"}
        await asyncio.to_thread(runtime._audio_loss, runtime.epoch, loss)
        await asyncio.sleep(0)
        events = [r for r in runtime.log.read_call() if r.get("what") == "audio_queue_loss"]
        assert len(events) == 1 and events[0]["user_id"] == "44"
        assert events[0]["reason"] == "queue_full_refused" and "text" not in events[0]
        epoch = runtime.epoch
        await runtime.leave()
        before = runtime.log.read_call()
        await asyncio.to_thread(runtime._audio_loss, epoch, loss)
        await asyncio.sleep(0)
        assert runtime.log.read_call() == before
    asyncio.run(run())
