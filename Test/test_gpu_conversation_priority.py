import threading
import time
import pytest
import gpu_slot
from local_architect import LocalArchitect


def test_background_generation_yields_and_discards_partial_output():
    started=threading.Event()
    results=[]
    model=object.__new__(LocalArchitect)
    def generate(messages, **kwargs):
        started.set()
        deadline=time.monotonic()+2
        while not kwargs['cancelled']() and time.monotonic()<deadline:
            time.sleep(.002)
        return '[TOOL_CALLS]unfinished'
    model._generate_locked=generate
    worker=threading.Thread(target=lambda:results.append(model.generate([])))
    worker.start()
    try:
        assert started.wait(2)
        with gpu_slot.foreground():
            with gpu_slot.hold('architect',timeout_s=2) as acquired:
                assert acquired
        worker.join(2)
        assert not worker.is_alive() and results==[None]
    finally:
        worker.join(3)
    assert not gpu_slot.foreground_requested()


def test_foreground_generation_is_not_preempted_by_its_own_request():
    model=object.__new__(LocalArchitect)
    def generate(messages,**kwargs):
        assert not kwargs['cancelled']()
        return 'complete'
    model._generate_locked=generate
    with gpu_slot.foreground():
        assert model.generate([])=='complete'


def test_nested_slot_preserves_holder_and_priority_scope_cleans_up():
    with pytest.raises(RuntimeError):
        with gpu_slot.foreground():
            with gpu_slot.hold('architect') as outer:
                with gpu_slot.hold('architect') as inner:
                    assert outer and inner
                assert gpu_slot.holder()=='architect'
                raise RuntimeError('test')
    assert gpu_slot.holder() is None and not gpu_slot.foreground_requested()


def test_generation_deadline_discards_partial_and_releases_slot(monkeypatch):
    monkeypatch.setenv('ASTRA_GENERATION_TIMEOUT_S','10')
    clock=[100.0]
    monkeypatch.setattr(time,'monotonic',lambda:clock[0])
    model=object.__new__(LocalArchitect)
    def generate(messages,**kwargs):
        assert not kwargs['cancelled']()
        clock[0]=111.0
        assert kwargs['cancelled']()
        return 'unfinished output'
    model._generate_locked=generate
    assert model.generate([]) is None
    assert gpu_slot.holder() is None
    from local_architect import last_call_status
    assert last_call_status() == 'timed_out'
    clock[0] = 120.0
    model._generate_locked = lambda *args, **kwargs: 'next answer'
    assert model.generate([]) == 'next answer'
    assert last_call_status() == 'ok'


@pytest.mark.parametrize('status,expected', [('timed_out', True), ('preempted', True),
                                         ('busy', True), ('failed', False)])
def test_request_interruption_does_not_disable_client(monkeypatch, status, expected):
    import llm
    import local_architect as la
    from types import SimpleNamespace
    client = object.__new__(llm.LLMClient)
    client.cfg = SimpleNamespace(llm=SimpleNamespace(max_tokens=192))
    client._online = True
    client._cache = {}
    monkeypatch.setattr(llm, 'local_only', lambda: True)
    monkeypatch.setattr(la, 'generate', lambda *a, **k: None)
    monkeypatch.setattr(la, 'last_call_status', lambda: status)
    assert client.query('A fresh question', system='Test', max_tokens=192) == llm.OFFLINE_REPLY
    assert client.online is expected
