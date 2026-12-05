"""WAK-44: the call's ears in VoiceRuntime -- percepts and arrivals ride the next turn; a remember request sends that
voice's audio from memory; the attention window is not taken by another voice on the same mic. Stub app, no Discord."""
import asyncio
import collections
import time
from types import SimpleNamespace

import astra_voice.runtime as rt


class Log:
    is_open = True
    call_id = 'c-test'
    participants = {'4008': 'Jaspie'}
    def __init__(self):
        self.events = []
    def event(self, what, **kw):
        self.events.append(what)


class Ears:
    def __init__(self):
        self.notes, self.asked = [], []
    def take_percepts(self):
        return ['a doorbell, on Jaspie\'s mic (2 s ago; confidence 0.80)']
    def take_arrivals(self):
        return ['Chrissy']
    def wav_for(self, voice):
        self.asked.append(voice)
        return b'RIFFfake'
    def note(self, text, confidence=1.0):
        self.notes.append(text)


def _runtime(monkeypatch, reply):
    for k in ('ASTRA_VOICE_COALESCE_TURNS', 'ASTRA_VOICE_FILLER_QUIET', 'ASTRA_VOICE_LOWCONF_CONFIRM', 'ASTRA_VOICE_DROP_STALE',
              'ASTRA_VOICE_LATENCY_FIX', 'ASTRA_VOICE_EARLY_DRAFT'):
        monkeypatch.setenv(k, '0')
    sent = []
    def fake_turn(url, secret, body):
        sent.append(dict(body))
        return reply
    monkeypatch.setattr(rt, 'request_turn', fake_turn)
    monkeypatch.setattr(rt, '_bridge_log', lambda line: None)
    r = rt.VoiceRuntime.__new__(rt.VoiceRuntime)
    r.epoch = 1
    r._queue = asyncio.Queue(maxsize=8)
    r._queued_by_speaker = collections.Counter()
    r.counters = collections.Counter()
    r.log = Log()
    r.vc = SimpleNamespace(channel=SimpleNamespace(id=22, guild=SimpleNamespace(id=11)))
    r._recent_call = collections.deque(maxlen=6)
    r.app_url, r.secret, r.session_id, r.error = 'http://127.0.0.1:5000', 'x', 's1', ''
    r._ears = Ears()
    async def speak(epoch, text, to, **kw):
        pass
    r._speak = speak
    return r, sent


def _one_turn(r, row_extra=None):
    async def go():
        row = {'user_id': '4008', 'seq': 1, 'name': 'Jaspie', 'text': 'Hello Astra.',
               'said_to': {'who': 'astra', 'confidence': 0.9, 'reason': 'name_in_first_words'}, 't1': time.monotonic()}
        row.update(row_extra or {})
        r._queue.put_nowait((1, row)); r._queued_by_speaker['4008'] += 1
        task = asyncio.create_task(r._conversation(1))
        await asyncio.sleep(0.4)
        task.cancel()
    asyncio.run(go())


def test_percepts_and_arrivals_ride_the_turn(monkeypatch):
    r, sent = _runtime(monkeypatch, {'status': 'answered', 'spoken_reply': 'hi'})
    _one_turn(r, {'heard_as': 'owner'})
    assert sent and sent[0]['heard'][0].startswith('a doorbell') and sent[0]['arrived'] == ['Chrissy']
    assert sent[0]['heard_as'] == 'owner'


def test_switch_off_sends_nothing_extra(monkeypatch):
    monkeypatch.setenv('ASTRA_VOICE_ID', '0')
    r, sent = _runtime(monkeypatch, {'status': 'answered', 'spoken_reply': 'hi'})
    r._ears = None
    _one_turn(r, {'heard_as': 'other'})
    assert sent and 'heard' not in sent[0] and 'arrived' not in sent[0] and 'heard_as' not in sent[0]


def test_remember_request_sends_that_voice_from_memory(monkeypatch):
    calls = []
    monkeypatch.setattr(rt, 'request_remember', lambda url, secret, body: calls.append(body) or {'status': 'saved', 'name': 'Rory'})
    r, sent = _runtime(monkeypatch, {'status': 'answered', 'spoken_reply': 'ok',
                                     'remember': [{'voice': 'voice 1', 'ticket': 'abcdefgh1234'}]})
    ears = r._ears
    _one_turn(r)
    time.sleep(0.2)
    assert ears.asked == ['voice 1']
    assert calls and calls[0]['voice'] == 'voice 1' and calls[0]['ticket'] == 'abcdefgh1234' and calls[0]['wav_b64']
    assert any('saved Rory' in n for n in ears.notes)


def test_bad_remember_request_is_ignored(monkeypatch):
    calls = []
    monkeypatch.setattr(rt, 'request_remember', lambda *a: calls.append(a) or {})
    r, sent = _runtime(monkeypatch, {'status': 'answered', 'spoken_reply': 'ok',
                                     'remember': [{'voice': '../etc', 'ticket': 'x'}]})
    _one_turn(r)
    time.sleep(0.1)
    assert calls == [] and r._ears.asked == []


def test_attention_window_is_not_taken_by_another_voice(monkeypatch):
    monkeypatch.setattr(rt, '_bridge_log', lambda line: None)
    monkeypatch.setenv('ASTRA_ATTENTION_YIELD', '0')
    r = rt.VoiceRuntime.__new__(rt.VoiceRuntime)
    r.counters = collections.Counter()
    r._attention = {'4008': time.monotonic() + 30}
    said = {'who': None, 'confidence': 0.2, 'reason': 'other_voice_on_mic'}
    row = {'user_id': '4008', 'seq': 3, 'name': 'Jaspie', 'text': 'can I have a biscuit', 'heard_as': 'other'}
    skipped = []
    monkeypatch.setattr(rt, '_skip_log', lambda row, why: skipped.append(why))
    assert r._address_fallback(row, said) is None
    assert skipped and 'different voice' in skipped[0]
    row2 = dict(row, heard_as='owner')
    out = r._address_fallback(row2, said)
    assert out is not None and out['said_to']['reason'] == 'attention_window'
