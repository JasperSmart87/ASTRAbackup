import threading
from types import SimpleNamespace
from unittest.mock import Mock
import numpy as np
import process_audio
import watch_hear


def test_audio_target_stays_in_selected_tree():
    parents={20:10, 30:20, 40:20, 99:90}
    assert process_audio.audio_target(10, parents, [30,99]) == 30
    assert process_audio.audio_target(10, parents, [30,40,99]) == 20
    assert process_audio.audio_target(10, parents, [99]) == 10
    assert process_audio.audio_target(10, {20:30,30:20}, [20]) == 10


def test_isolated_audio_keeps_recording_while_astra_speaks(monkeypatch):
    monkeypatch.setattr(watch_hear, '_her_mouth_playing', lambda:True)
    monkeypatch.setattr(watch_hear, 'MAX_S', .2)
    emitted = Mock()
    monkeypatch.setattr(watch_hear, '_enqueue', emitted)
    for isolated in (True, False):
        stopped=threading.Event()
        calls=[]
        def read(*args, **kwargs):
            calls.append(1)
            if len(calls)>10:stopped.set()
            return np.full(1024, 5000, dtype=np.int16).tobytes()
        source={'mode':'selected_application','pid':30,'excludes_astra':isolated}
        watch_hear._capture(SimpleNamespace(read=read),16000,1,stopped,None,source)
        assert bool(emitted.call_count) is isolated
        if isolated:
            assert emitted.call_args.args[3] == source
            capture=emitted.call_args.args[4]
            assert capture['end']-capture['start'] == sum(p.size for p in emitted.call_args.args[0])
        emitted.reset_mock()


def test_capture_flushes_inflight_tail_when_stopped(monkeypatch):
    """Stopping or reconnecting must still submit the unfinished sentence."""
    monkeypatch.setattr(watch_hear, 'MAX_S', 20.0)
    emitted = Mock()
    monkeypatch.setattr(watch_hear, '_enqueue', emitted)
    stopped = threading.Event()
    calls = []

    def read(*args, **kwargs):
        calls.append(1)
        if len(calls) >= 10:
            stopped.set()
        return np.full(1024, 5000, dtype=np.int16).tobytes()

    watch_hear._capture(
        SimpleNamespace(read=read), 16000, 1, stopped, None,
        {'mode': 'selected_application', 'excludes_astra': True},
    )
    assert emitted.call_count == 1
    parts = emitted.call_args.args[0]
    assert sum(part.size for part in parts) == 10 * 1024


def test_failed_selected_capture_never_falls_back_to_global_audio(monkeypatch):
    stopped=threading.Event()
    states=[]
    def state(value,*args):
        states.append(value);stopped.set()
    monkeypatch.setattr(watch_hear, '_set_source', state)
    monkeypatch.setattr(process_audio, 'ProcessAudioStream', Mock(side_effect=OSError('target closed')))
    fallback=Mock()
    monkeypatch.setattr(watch_hear, '_loop', fallback)
    watch_hear._process_loop(None,stopped,None,123,'session')
    fallback.assert_not_called()
    assert states[-1]['status'] == 'unavailable'


def test_queue_preserves_audio_source_and_session(monkeypatch):
    import queue
    pending=queue.Queue()
    source={'mode':'selected_application','pid':30,'excludes_astra':True}
    capture={'id':'capture-a','rate':16000,'start':0,'end':100}
    watch_hear._enqueue([np.zeros(100)],16000,pending,source,capture)
    pending.put(None)
    flush=Mock()
    monkeypatch.setattr(watch_hear,'_flush',flush)
    watch_hear._stt_worker(None,threading.Event(),pending,'session-a')
    assert flush.call_args.kwargs['source'] == source
    assert flush.call_args.kwargs['session_id'] == 'session-a'
    assert flush.call_args.kwargs['capture'] == capture
