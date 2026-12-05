"""Integrated call ownership/teardown with fake transport and no models/network."""
import asyncio
import time
from types import SimpleNamespace

import pytest

from astra_voice.calllog import CallLog
from astra_voice.runtime import CallVoiceClient, VoiceRuntime, local_app_url
from astra_voice.stt import Transcript


class FakeVoice:
    guard = None
    def __init__(self):
        self.stops = self.plays_stopped = 0
        self.channel = SimpleNamespace(id=22, guild=SimpleNamespace(id=11), name="room")
    def is_connected(self): return not self.stops
    def is_listening(self): return not self.stops
    def is_playing(self): return False
    def stop(self): self.stops += 1
    def stop_playing(self): self.plays_stopped += 1
    async def disconnect(self, **kw): self.stops += 1


def make_runtime(tmp_path, monkeypatch):
    from astra_voice import runtime as mod
    monkeypatch.setattr(mod.state, "write", lambda *a, **kw: None)
    runtime = VoiceRuntime(SimpleNamespace(user=SimpleNamespace(id=9000)))
    runtime.loop = asyncio.get_running_loop()
    runtime.vc = FakeVoice()
    runtime.log = CallLog(tmp_path / "calls", her_id=9000)
    runtime.log.open_call(11, 22, 33)
    runtime.log.participant(33, "listener")
    return runtime


@pytest.mark.parametrize("url", ["http://example.org", "http://127.0.0.1@evil.invalid", "file:///tmp", "http://127.0.0.1/path", "http://127.0.0.1?token=x"])
def test_cognition_endpoint_cannot_be_remote(url):
    with pytest.raises(ValueError): local_app_url(url)


def test_account_transcript_reaches_only_addressed_queue_and_old_epoch_is_rejected(tmp_path, monkeypatch):
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        now = time.monotonic()
        runtime._accept(runtime.epoch, Transcript(33, "Tell Sam about it.", now, now + 1, -0.1, 0.01))
        assert runtime._queue.empty()
        runtime._accept(runtime.epoch, Transcript(33, "Astra, how are you?", now + 2, now + 3, -0.1, 0.01))
        assert runtime._queue.qsize() == 1
        epoch = runtime.epoch
        await runtime.leave()
        rows = runtime.log.read_call()
        runtime._accept(epoch, Transcript(33, "Astra, later?", now + 4, now + 5, -0.1, 0.01))
        assert runtime._queue.empty()
        assert runtime.log.read_call() == rows
        assert runtime.counters["late_transcripts"] == 1
    asyncio.run(run())


def test_stop_stops_transport_before_waiting_for_decoder(tmp_path, monkeypatch):
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        vc = runtime.vc
        checks = []
        class Decoder:
            def stats(self): return {}
            def stop(self, timeout=10):
                checks.append(vc.stops)
                return True
        runtime.transcriber = Decoder()
        epoch, session = runtime.epoch, runtime.session_id
        await runtime.leave()
        assert checks and checks[0] > 0
        assert runtime.epoch != epoch and runtime.session_id != session
        assert not runtime.vc and not runtime.log.is_open
    asyncio.run(run())


def test_interruption_retains_incomplete_playback_evidence(tmp_path):
    log = CallLog(tmp_path)
    log.open_call(1, 2, 3)
    row = log.her_line("Partly played sentence.", 10, 10.2, 3, complete=False, audio_frames=10)
    assert row["playback_complete"] is False
    assert row["audio_frames_read"] == 10


def packet_client(session, version=1):
    return SimpleNamespace(_connection=SimpleNamespace(dave_protocol_version=version,dave_session=session),
        sequence=7,timestamp=960,ssrc=123,mode='fixture',_encrypt_fixture=lambda header,data:(bytes(header),data))


def test_dave_readiness_loss_does_not_send_plaintext_opus():
    import discord
    calls=[]
    session=SimpleNamespace(ready=True,encrypt_opus=lambda data:calls.append(data) or b'encrypted:'+data)
    client=packet_client(session)
    header,payload=CallVoiceClient._get_voice_packet(client,b'opus')
    assert payload==b'encrypted:opus' and calls==[b'opus']
    assert header==bytes.fromhex('80780007000003c00000007b')
    session.ready=False
    with pytest.raises(discord.ClientException,match='encryption'):
        CallVoiceClient._get_voice_packet(client,b'next-opus')
    assert calls==[b'opus']


def test_dave_session_disappearing_is_a_playback_failure():
    import discord
    with pytest.raises(discord.ClientException):
        CallVoiceClient._get_voice_packet(packet_client(None),b'opus')


def test_cancel_during_first_frame_preparation_stops_owned_source(tmp_path, monkeypatch):
    import threading
    from astra_voice import runtime as mod
    entered, stopped = threading.Event(), threading.Event()
    class Source:
        frames_read = frames_made = 0
        finished = False
        error = None
        def __init__(self, text): pass
        def wait_ready(self, timeout):
            entered.set()
            stopped.wait(timeout)
            return False
        def stop(self): stopped.set()
        def join(self, timeout): return stopped.is_set()
    monkeypatch.setattr(mod, "PiperSource", Source)
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        task = asyncio.create_task(runtime._speak(runtime.epoch, "Hello.", 33))
        assert await asyncio.to_thread(entered.wait, 1)
        assert isinstance(runtime.source, Source)
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task
        assert stopped.is_set() and runtime.source is None
    asyncio.run(run())


@pytest.mark.parametrize("failure", ["exception", "timeout"])
def test_failed_disconnect_is_bounded_truthful_and_retryable(tmp_path, monkeypatch, failure):
    from astra_voice import runtime as mod
    monkeypatch.setattr(mod, "DISCONNECT_TIMEOUT", 0.01)
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        vc = runtime.vc
        async def bad(**kw):
            if failure == "timeout": await asyncio.Event().wait()
            raise OSError("transport failed")
        vc.disconnect = bad
        await asyncio.wait_for(runtime.leave(), 1)
        assert runtime.phase == "failed" and runtime.vc is vc
        assert runtime.counters["disconnect_errors"] == 1
        assert not runtime.log.is_open
        async def good(**kw): pass
        vc.disconnect = good
        await runtime.leave()
        assert runtime.phase == "idle" and runtime.vc is None
    asyncio.run(run())


def test_later_addressed_utterance_preserves_both_fifo_replies(tmp_path, monkeypatch):
    import threading
    from astra_voice import runtime as mod
    entered, release = threading.Event(), threading.Event()
    requests, spoken = [], []
    def request(url, secret, body):
        requests.append(body["text"])
        if len(requests) == 1:
            entered.set()
            assert release.wait(2)
        return {"status": "answered", "reply": body["text"]}
    monkeypatch.setattr(mod, "request_turn", request)
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        async def speak(*args, **kw): spoken.append(args[1])
        runtime._speak = speak
        now = time.monotonic()
        runtime._accept(runtime.epoch, Transcript(33, "Astra, first?", now, now, -0.1, 0.01))
        runtime._worker = asyncio.create_task(runtime._conversation(runtime.epoch))
        try:
            assert await asyncio.to_thread(entered.wait, 1)
            runtime._accept(runtime.epoch, Transcript(33, "Astra, actually second?", now, now, -0.1, 0.01))
            release.set()
            deadline = asyncio.get_running_loop().time() + 1
            while len(spoken) < 2 and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.01)
            assert len(requests) == 2 and len(spoken) == 2
            assert "first" in spoken[0] and "second" in spoken[1]
            assert runtime.counters["unspoken_turns"] == 0
        finally:
            release.set()
            await runtime.leave()
    asyncio.run(run())


def test_cancelled_disconnect_retains_transport_and_failure_state(tmp_path, monkeypatch):
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        vc = runtime.vc
        entered = asyncio.Event()
        async def blocked(**kw):
            entered.set()
            await asyncio.Event().wait()
        vc.disconnect = blocked
        task = asyncio.create_task(runtime.leave())
        await asyncio.wait_for(entered.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError): await task
        assert runtime.vc is vc and runtime.phase == "failed"
        assert runtime.error == "disconnect: cancelled"
    asyncio.run(run())
