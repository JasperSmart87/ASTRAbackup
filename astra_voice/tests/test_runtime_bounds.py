"""Resource bounds under stalled workers, using real source code and fake audio."""
import asyncio
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from astra_voice.tests.test_runtime import make_runtime


def test_active_speakers_cannot_exceed_segmenter_capacity():
    from astra_voice.segment import Segmenter
    now = [100.0]
    notices = []
    seg = Segmenter(lambda item: None, lambda: now[0], max_users=2,
                    reject_tonal=False, reject_steady=False,
                    on_refusal=notices.append)
    mono = np.random.default_rng(11).integers(-10000, 10000, 960, dtype=np.int16)
    frame = np.repeat(mono[:, None], 2, axis=1).tobytes()
    for uid in (11, 22):
        seg.speaking(uid, True)
        seg.feed(uid, frame)
    assert all(user['active'] for user in seg.stats()['users'].values())
    for _ in range(3):
        seg.feed(33, frame)
        seg.speaking(33, True)
    stats = seg.stats()
    assert stats['tracked_users'] == 2 and set(stats['users']) == {11, 22}
    assert stats['user_limit_refusals'] == 6 and stats['refused_users'] == {'33': 6}
    assert notices == [{'user_id': '33', 'reason': 'user_capacity', 'capacity': 2}]
    # An idle slot can be reclaimed without cutting an active person's audio.
    seg.flush(11)
    seg.feed(33, frame)
    assert set(seg.stats()['users']) == {22, 33}
    seg.close()


def test_segmenter_refusal_callback_is_outside_lock_and_failure_is_counted():
    from astra_voice.segment import Segmenter
    seen = []
    def refused(loss):
        thread = threading.Thread(target=lambda: seen.append(seg.stats()['tracked_users']))
        thread.start()
        thread.join(1)
        assert not thread.is_alive(), 'callback held the segmenter state lock'
        raise ValueError('fixture refusal reporter failure')
    seg = Segmenter(lambda item: None, max_users=1, on_refusal=refused)
    seg.speaking(11, True)
    seg._users[11].active = True  # only admission is exercised, not an audio decision
    seg.speaking(22, True)
    assert seen == [1]
    assert seg.stats()['refusal_callback_errors'] == 1
    assert seg.stats()['tracked_users'] == 1


def test_unfinished_piper_worker_blocks_another_synth_and_survives_leave(tmp_path, monkeypatch):
    from astra_voice import runtime as mod
    from astra_voice.tts_source import PiperSource
    entered, release = threading.Event(), threading.Event()
    made = []
    def blocked_chunks(text):
        entered.set()
        assert release.wait(3)
        yield 24000, np.ones(2400, dtype=np.float32) * .1
    def source_factory(text):
        source = PiperSource(text, chunks=blocked_chunks)
        source.wait_ready = lambda timeout: False
        made.append(source)
        return source
    monkeypatch.setattr(mod, 'PiperSource', source_factory)
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        try:
            await runtime._speak(runtime.epoch, 'First reply.', 33)
            assert await asyncio.to_thread(entered.wait, 1)
            assert not made[0].join(0)
            with pytest.raises(RuntimeError, match='synthesizer'):
                await runtime._speak(runtime.epoch, 'Second reply.', 44)
            assert len(made) == 1 and runtime.counters['synthesis_worker_refusals'] == 1
            await asyncio.wait_for(runtime.leave(), 1)
            assert runtime._synthesis_busy(), 'leave lost the still-running native worker'
            assert runtime.source is None
            release.set()
            assert await asyncio.to_thread(made[0].join, 1)
            assert not runtime._synthesis_busy()
        finally:
            release.set()
            for source in made:
                source.stop()
                assert await asyncio.to_thread(source.join, 1)
    asyncio.run(run())


def test_stop_during_native_preparation_is_bounded_and_rejoin_is_refused(tmp_path, monkeypatch):
    from astra_voice import runtime as mod
    from astra_voice.recv import apicheck
    import psutil
    entered, release = threading.Event(), threading.Event()
    monkeypatch.setattr(mod, 'PREPARATION_STOP_TIMEOUT', .01)
    monkeypatch.setattr(psutil, 'virtual_memory', lambda: SimpleNamespace(available=10**12))
    monkeypatch.setattr(apicheck, 'check_private_apis', lambda: {'ok': True})
    warmed = []
    monkeypatch.setattr(mod, 'warm', lambda: warmed.append(True))
    decoders = []
    class Decoder:
        def __init__(self, **kw): decoders.append(self)
        def start(self):
            entered.set()
            assert release.wait(3)
        def stop(self, timeout=10): return True
        def stats(self): return {}
    monkeypatch.setattr(mod, 'Transcriber', Decoder)
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        runtime.vc = None
        notices, connections = [], []
        async def notice(channel, text): notices.append(text)
        runtime._send = notice
        class Channel:
            members = []
            async def connect(self, **kw): connections.append(kw)
        channel = Channel()
        owner = SimpleNamespace(display_name='owner')
        preparing = asyncio.create_task(runtime.join(channel, object(), owner))
        try:
            assert await asyncio.to_thread(entered.wait, 1)
            session = runtime.session_id
            await asyncio.wait_for(runtime.leave('owner stop'), .5)
            assert runtime.session_id != session and runtime.phase == 'failed'
            assert runtime.counters['preparation_stop_timeouts'] == 1
            await asyncio.wait_for(runtime.join(channel, object(), owner), .5)
            assert len(decoders) == 1 and connections == []
            assert runtime.counters['preparation_join_refusals'] == 1
            release.set()
            await asyncio.wait_for(preparing, 1)
            assert connections == [] and warmed == []
            await runtime.leave()
            assert runtime.phase == 'idle'
        finally:
            release.set()
            await preparing
    asyncio.run(run())


def test_segmenter_refusal_metadata_belongs_to_current_call_only(tmp_path, monkeypatch):
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        loss = {'user_id': '44', 'reason': 'user_capacity', 'capacity': 2}
        runtime._record_segment_refusal(runtime.epoch, loss)
        events = [row for row in runtime.log.read_call() if row.get('what') == 'segmenter_user_limit']
        assert len(events) == 1 and events[0]['user_id'] == '44'
        epoch = runtime.epoch
        await runtime.leave()
        runtime._record_segment_refusal(epoch, loss)
        assert runtime.counters['segmenter_user_refusal_notices'] == 1
    asyncio.run(run())


def test_cancelled_preparation_retains_daemon_and_cannot_reenter_executor(tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    def blocked_load():
        entered.set()
        assert release.wait(3)
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        task = asyncio.create_task(runtime._prepare_native(blocked_load))
        try:
            while not entered.is_set():
                await asyncio.sleep(0)
            assert runtime._preparation_worker.daemon
            assert asyncio.get_running_loop()._default_executor is None
            task.cancel()
            with pytest.raises(asyncio.CancelledError): await task
            with pytest.raises(RuntimeError, match='previous voice preparation'):
                await runtime._prepare_native(lambda: None)
            assert runtime._preparation_busy()
            release.set()
            while runtime._preparation_busy():
                await asyncio.sleep(0)
            assert await runtime._prepare_native(lambda: 'ready') == 'ready'
            assert not runtime._preparation_busy()
            assert asyncio.get_running_loop()._default_executor is None
        finally:
            release.set()
            if not task.done():
                task.cancel()
                with pytest.raises(asyncio.CancelledError): await task
    asyncio.run(run())


def test_shutdown_prevents_any_new_preparation_or_join(tmp_path, monkeypatch):
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        await runtime.shutdown()
        async def unexpected(*args):
            raise AssertionError('shutdown attempted to reopen voice')
        runtime._prepare_native = unexpected
        runtime._send = unexpected
        await runtime.join(object(), object(), object())
        assert runtime.counters['shutdown_join_refusals'] == 1
        assert runtime.phase == 'offline'
    asyncio.run(run())


def test_durable_completed_turn_is_not_replayed_or_reported_as_failure(tmp_path, monkeypatch):
    from astra_voice import runtime as mod
    from astra_voice.stt import Transcript
    monkeypatch.setattr(mod, 'request_turn', lambda *args:
        {'status': 'already_delivered', 'reply': '', 'spoken_reply': '', 'turn_id': 'fixture:1'})
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        async def unexpected(*args, **kwargs):
            raise AssertionError('completed speech was played again')
        runtime._speak = unexpected
        now = time.monotonic()
        runtime._accept(runtime.epoch, Transcript(33, 'Astra, hello?', now, now, -.1, .01))
        runtime._worker = asyncio.create_task(runtime._conversation(runtime.epoch))
        try:
            deadline = time.monotonic() + 1
            while not runtime.counters['duplicate_completed_turns'] and time.monotonic() < deadline:
                await asyncio.sleep(.001)
            assert runtime.counters['duplicate_completed_turns'] == 1
            assert runtime.counters['unspoken_turns'] == runtime.counters['turn_errors'] == 0
            assert any(row.get('what') == 'turn_already_delivered' for row in runtime.log.read_call())
        finally:
            await runtime.leave()
    asyncio.run(run())


def test_cancelled_cold_start_cannot_create_an_unowned_decoder_after_cleanup(tmp_path, monkeypatch):
    from astra_voice import runtime as mod
    from astra_voice.stt import Transcriber
    from astra_voice.recv import apicheck
    import psutil
    entered, release = threading.Event(), threading.Event()
    decoders = []
    monkeypatch.setattr(psutil, 'virtual_memory', lambda: SimpleNamespace(available=10**12))
    monkeypatch.setattr(apicheck, 'check_private_apis', lambda: {'ok': True})
    def factory(**kwargs):
        decoder = Transcriber(model=SimpleNamespace(), **kwargs)
        actual_start = decoder.start
        def delayed_start():
            entered.set()
            assert release.wait(3)
            actual_start()
        decoder.start = delayed_start
        decoders.append(decoder)
        return decoder
    monkeypatch.setattr(mod, 'Transcriber', factory)
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        runtime.vc = None
        task = asyncio.create_task(runtime.join(object(), object(), object()))
        try:
            while not entered.is_set():
                await asyncio.sleep(0)
            task.cancel()
            with pytest.raises(asyncio.CancelledError): await task
            decoder = decoders[0]
            assert decoder._stopping and runtime.transcriber is None
            release.set()
            deadline = time.monotonic() + .5
            while (runtime._preparation_busy() or (decoder._thread and decoder._thread.is_alive())) and time.monotonic() < deadline:
                await asyncio.sleep(.001)
            assert decoder._thread is not None, 'the native start never ran'
            assert decoder._stopping and not decoder._thread.is_alive()
            assert decoder in runtime._retiring, 'discarded decoder ownership was lost'
        finally:
            release.set()
            for decoder in decoders:
                decoder.stop(timeout=1)
            if not task.done():
                task.cancel()
                with pytest.raises(asyncio.CancelledError): await task
    asyncio.run(run())


def test_cancel_after_native_completion_cleans_decoder_once(tmp_path, monkeypatch):
    from astra_voice.stt import Transcriber
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        decoder = Transcriber(model=SimpleNamespace())
        loop = asyncio.get_running_loop()
        dispatch = loop.call_soon_threadsafe
        scheduled, stopped = [], []
        def cleanup():
            stopped.append(True)
            decoder.stop(timeout=0)
        # Hold only native completion dispatch, reproducing cancellation after
        # native start ends but before the waiting coroutine resumes.
        loop.call_soon_threadsafe = lambda callback, *args: scheduled.append((callback, args))
        task = asyncio.create_task(runtime._prepare_native(decoder.start,
            on_cancelled_complete=cleanup))
        try:
            while not scheduled or runtime._preparation_busy():
                await asyncio.sleep(0)
            assert decoder._thread.is_alive() and not decoder._stopping
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            for callback, args in scheduled:
                callback(*args)
            assert stopped == [True]
            assert decoder.stop(timeout=1)
            assert decoder._stopping and not decoder._thread.is_alive()
        finally:
            loop.call_soon_threadsafe = dispatch
            decoder.stop(timeout=1)
    asyncio.run(run())
