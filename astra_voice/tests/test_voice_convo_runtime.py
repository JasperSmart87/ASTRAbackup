"""Voice conversation drafts (Wren, 19 Oct 2026), bridge side: ASTRA_VOICE_ADDRESS_SENTENCES,
ASTRA_VOICE_STALE_CARRY, ASTRA_VOICE_PLAYBACK_RECEIPT, ASTRA_VOICE_CALL_LINES.
No Discord, no app, no network. Run with C:\\Astra\\venv-voice\\Scripts\\python.exe -m pytest."""
import asyncio
import collections
import time
from types import SimpleNamespace

import pytest

import astra_voice.runtime as rt
from astra_voice.addressing import HER, guess_addressee

SOLO = {"1": "Jaspie"}
GROUP = {"1": "Jaspie", "2": "Morgan"}
NEW = dict(sentence_vocative=True, solo_mention=True)


# ---------------------------------------------------------------- addressing
@pytest.mark.parametrize("line", ["Please continue Astra. You got caught up there.",
                                  "Or then Astra tell me your whole story.",
                                  "That's cool. Astra, what do you think?"])
def test_tonights_skipped_lines_are_to_her(line):
    assert guess_addressee(line, "1", GROUP)[0] is None           # off: skipped, as tonight
    who, conf, reason = guess_addressee(line, "1", GROUP, **NEW)
    assert who == HER and conf >= 0.5 and "sentence" in reason


@pytest.mark.parametrize("line", ["Did you see what Astra said?", "Astra said that earlier.", "Go ask Astra.",
                                  "Tell Astra about it.", "Astra's drawings are nice."])
def test_mentions_stay_mentions_with_others_here(line):
    assert guess_addressee(line, "1", GROUP, **NEW)[0] is None


def test_alone_with_her_a_mention_is_to_her():
    assert guess_addressee("I think Astra is clever.", "1", SOLO, **NEW) == (HER, 0.5, "mention_alone_with_her")
    assert guess_addressee("I think Astra is clever.", "1", SOLO)[0] is None


def test_participant_sentence_start():
    assert guess_addressee("That's cool. Morgan, what do you think?", "1", GROUP, **NEW)[0] == "2"


def test_calllog_passes_options_only_when_on(monkeypatch):
    from astra_voice import calllog
    monkeypatch.delenv("ASTRA_VOICE_ADDRESS_SENTENCES", raising=False)
    assert "sentence_vocative" not in calllog._guess_options()
    monkeypatch.setenv("ASTRA_VOICE_ADDRESS_SENTENCES", "1")
    assert calllog._guess_options()["sentence_vocative"] is True and calllog._guess_options()["solo_mention"] is True


# ---------------------------------------------------------------- stale carry
class Log:
    is_open = True
    call_id = "c-test"
    participants = {"4008": "Jaspie"}
    def event(self, what, **kw):
        pass


def _runtime(monkeypatch, carry, replies):
    monkeypatch.setenv("ASTRA_VOICE_DROP_STALE", "1")
    for k in ("ASTRA_VOICE_COALESCE_TURNS", "ASTRA_VOICE_FILLER_QUIET", "ASTRA_VOICE_LOWCONF_CONFIRM"):
        monkeypatch.setenv(k, "0")
    monkeypatch.setenv("ASTRA_VOICE_STALE_CARRY", carry)
    monkeypatch.setattr(rt, "_bridge_log", lambda line: None)
    sent = []
    r = rt.VoiceRuntime.__new__(rt.VoiceRuntime)
    r.epoch = 1
    r._queue = asyncio.Queue(maxsize=8)
    r._queued_by_speaker = collections.Counter()
    r.counters = collections.Counter()
    r.log = Log()
    r.vc = SimpleNamespace(channel=SimpleNamespace(id=22, guild=SimpleNamespace(id=11)))
    r._recent_call = collections.deque(maxlen=6)
    r.app_url, r.secret, r.session_id, r.error = "http://127.0.0.1:5000", "x", "s1", ""
    spoken = []
    async def speak(epoch, text, to, **kw):
        spoken.append(text)
    r._speak = speak
    def fake_turn(url, secret, body):
        sent.append(body["text"])
        if len(sent) == 1:   # while she thinks about seq 21, he says seq 22
            row = {"user_id": "4008", "seq": 22, "name": "Jaspie", "t1": time.monotonic(),
                   "text": "It reminds me of a seaside.", "said_to": {"who": "astra", "confidence": 0.6, "reason": "x"}}
            r._queue.put_nowait((1, row)); r._queued_by_speaker["4008"] += 1
        return {"status": "answered", "spoken_reply": replies[len(sent) - 1]}
    monkeypatch.setattr(rt, "request_turn", fake_turn)
    return r, sent, spoken


def _run(r):
    async def go():
        row = {"user_id": "4008", "seq": 21, "name": "Jaspie", "t1": time.monotonic(),
               "text": "My favourite is version 15.", "said_to": {"who": "astra", "confidence": 0.6, "reason": "x"}}
        r._queue.put_nowait((1, row)); r._queued_by_speaker["4008"] += 1
        task = asyncio.create_task(r._conversation(1))
        for _ in range(100):
            await asyncio.sleep(0.01)
            if r._queue.empty() and r.counters["stale_replies_dropped"]:
                await asyncio.sleep(0.05)
                break
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.run(go())


def test_stale_reply_words_carried_into_next_turn(monkeypatch):
    r, sent, spoken = _runtime(monkeypatch, "1", ["old answer", "new answer"])
    _run(r)
    assert sent == ["My favourite is version 15.", "My favourite is version 15. It reminds me of a seaside."]
    assert spoken == ["new answer"] and r.counters["stale_words_carried"] == 1


def test_stale_carry_off_as_before(monkeypatch):
    r, sent, spoken = _runtime(monkeypatch, "0", ["old answer", "new answer"])
    _run(r)
    assert sent == ["My favourite is version 15.", "It reminds me of a seaside."] and spoken == ["new answer"]


# ---------------------------------------------------------------- call lines
def test_runtime_call_lines(monkeypatch):
    monkeypatch.delenv("ASTRA_VOICE_CALL_LINES", raising=False)
    assert rt._call_lines() == 6
    monkeypatch.setenv("ASTRA_VOICE_CALL_LINES", "12")
    assert rt._call_lines() == 12


# ---------------------------------------------------------------- ASTRA_VOICE_CALL_RESET (19 Oct 19:10 package)
class _FakeVoice:
    guard = None
    def __init__(self):
        self.stops = 0
        self.channel = SimpleNamespace(id=22, guild=SimpleNamespace(id=11), name="room")
    def is_connected(self): return not self.stops
    def is_listening(self): return not self.stops
    def is_playing(self): return False
    def stop(self): self.stops += 1
    def stop_playing(self): pass
    async def disconnect(self, **kw): self.stops += 1


@pytest.mark.parametrize("on", ["0", "1"])
def test_leave_clears_call_lines_only_when_on(tmp_path, monkeypatch, on):
    from astra_voice.calllog import CallLog
    monkeypatch.setenv("ASTRA_VOICE_CALL_RESET", on)
    monkeypatch.setattr(rt.state, "write", lambda *a, **kw: None)
    async def run():
        r = rt.VoiceRuntime(SimpleNamespace(user=SimpleNamespace(id=9000)))
        r.loop = asyncio.get_running_loop()
        r.vc = _FakeVoice()
        r.log = CallLog(tmp_path / "calls", her_id=9000)
        r.log.open_call(11, 22, 33)
        r._recent_call.append({"who": "him", "name": "Jaspie", "text": "old call line"})
        r._carry = {"33": ("old words", time.monotonic(), 5)}
        old = r.session_id
        await r.leave("owner stop")
        assert r.session_id != old                                  # the app's per-call state is keyed by this
        return list(r._recent_call), dict(getattr(r, "_carry", {}) or {})
    lines, carry = asyncio.run(run())
    if on == "1":
        assert lines == [] and carry == {}
    else:
        assert lines and carry                                      # off: kept across stop/rejoin, as before
