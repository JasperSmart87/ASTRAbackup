"""ASTRA_VOICE_ROSTER_RENAME (2026-10-19): reproduces the self._roster collision and checks the renamed path.
Drives VoiceRuntime._conversation with a stub request_turn: no Discord, no app, no network, no her data.
Run with C:\\Astra\\venv-voice\\Scripts\\python.exe -m pytest (the astra_voice package needs that venv)."""
import asyncio
import collections
import time
from types import SimpleNamespace

import pytest

import astra_voice.runtime as rt


class Log:
    is_open = True
    call_id = 'c-test'
    participants = {'4008': 'Jaspie', '33': 'Morgan'}
    def __init__(self):
        self.events = []
    def event(self, what, **kw):
        self.events.append(what)


def _runtime(monkeypatch, switch, sent):
    monkeypatch.setenv('ASTRA_GROUP_ROSTER', '1')
    monkeypatch.delenv('ASTRA_VOICE_LEAN_PROMPT', raising=False)       # default on, as live
    for k in ('ASTRA_VOICE_COALESCE_TURNS', 'ASTRA_VOICE_FILLER_QUIET', 'ASTRA_VOICE_LOWCONF_CONFIRM', 'ASTRA_VOICE_DROP_STALE'):
        monkeypatch.setenv(k, '0')
    if switch is None:
        monkeypatch.delenv('ASTRA_VOICE_ROSTER_RENAME', raising=False)
    else:
        monkeypatch.setenv('ASTRA_VOICE_ROSTER_RENAME', switch)
    def fake_turn(url, secret, body):
        sent.append(body)
        return {'status': 'answered', 'spoken_reply': 'hi'}
    monkeypatch.setattr(rt, 'request_turn', fake_turn)
    monkeypatch.setattr(rt, '_bridge_log', lambda line: None)
    r = rt.VoiceRuntime.__new__(rt.VoiceRuntime)
    r.epoch = 1
    r._queue = asyncio.Queue(maxsize=8)
    r._queued_by_speaker = collections.Counter()
    r.counters = collections.Counter()
    r.log = Log()
    r.vc = SimpleNamespace(channel=SimpleNamespace(id=22, guild=SimpleNamespace(id=11)))
    r._recent_call = collections.deque(maxlen=12)
    r.app_url, r.secret, r.session_id, r.error = 'http://127.0.0.1:5000', 'x', 's1', ''
    spoken = []
    async def speak(epoch, text, to, **kw):
        spoken.append(text)
    r._speak = speak
    r._roster = {4008, 33}          # exactly what join() does: the member-id set, hiding the method
    return r, spoken


def _run_one_turn(r):
    async def go():
        row = {'user_id': '4008', 'seq': 1, 'name': 'Jaspie', 'text': 'Hello Astra. You there?',
               'said_to': {'who': 'astra', 'confidence': 0.9, 'reason': 'name_in_first_words'}, 't1': time.monotonic()}
        r._queue.put_nowait((1, row)); r._queued_by_speaker['4008'] += 1
        task = asyncio.create_task(r._conversation(1))
        await asyncio.sleep(0.3)
        done = task.done()
        exc = task.exception() if done else None
        task.cancel()
        return done, exc
    return asyncio.run(go())


@pytest.mark.parametrize('switch', [None, '0'])
def test_switch_off_reproduces_the_collision(monkeypatch, switch):
    sent = []
    r, spoken = _runtime(monkeypatch, switch, sent)
    done, exc = _run_one_turn(r)
    assert done and isinstance(exc, TypeError) and 'not callable' in str(exc)   # the silent live failure
    assert sent == [] and spoken == [] and 'turn_failed' not in r.log.events


def test_switch_on_answers_with_the_roster(monkeypatch):
    sent = []
    r, spoken = _runtime(monkeypatch, '1', sent)
    done, exc = _run_one_turn(r)
    assert not done and exc is None                      # still listening for the next turn
    assert len(sent) == 1 and sent[0]['roster'] == ['Jaspie', 'Morgan']
    assert spoken == ['hi']


def test_roster_off_is_untouched_by_the_switch(monkeypatch):
    for switch in ('0', '1'):
        sent = []
        r, spoken = _runtime(monkeypatch, switch, sent)
        monkeypatch.setenv('ASTRA_GROUP_ROSTER', '0')
        done, exc = _run_one_turn(r)
        assert not done and 'roster' not in sent[0] and spoken == ['hi']


def test_names_method_and_old_name(monkeypatch):
    r = rt.VoiceRuntime.__new__(rt.VoiceRuntime); r.log = Log()
    assert r._roster() == r._roster_names() == ['Jaspie', 'Morgan']   # before join: same method under both names
    assert rt.VoiceRuntime._roster is rt.VoiceRuntime._roster_names


def test_running_from_staged_copy():
    assert 'ASTRA-main' not in rt.__file__
