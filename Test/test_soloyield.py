"""Batch 20261013-2230-soloyield: ASTRA_SOLO_YIELD and ASTRA_DREAM_CANCEL_PER_TURN. CPU only, fake model."""
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

import chat_priority as cp


@pytest.fixture
def clean(monkeypatch):
    monkeypatch.setenv("ASTRA_CHAT_PRIORITY", "1")
    monkeypatch.setenv("ASTRA_SOLO_YIELD", "1")
    monkeypatch.setenv("ASTRA_DREAM_YIELD", "1")
    monkeypatch.setenv("ASTRA_DREAM_CANCEL_PER_TURN", "1")
    # 20261020-2000: ASTRA_CHAT_FULL_YIELD (default 1, later) replaces the per-turn/per-call counts these tests pin;
    # pinned off here so they test the MAX_CANCELS rules they were written for.
    monkeypatch.setenv("ASTRA_CHAT_FULL_YIELD", "0")
    monkeypatch.setattr(cp, '_waiting', 0)
    monkeypatch.setattr(cp, '_active', 0)
    monkeypatch.setattr(cp, '_turn_seq', 0)
    monkeypatch.setattr(cp, 'POLL_S', 0.02)
    yield


@pytest.fixture
def dbs(monkeypatch):
    import activities, turn_journal, waking_mind
    with tempfile.TemporaryDirectory() as d:
        monkeypatch.setattr(activities, 'PATH', Path(d) / 'a.sqlite3')
        monkeypatch.setattr(turn_journal, 'PATH', Path(d) / 't.sqlite3')
        monkeypatch.setattr(waking_mind, 'is_asleep', lambda: False)
        yield


class FakeHttp:
    made = []

    def __init__(self):
        self.closed = threading.Event()
        FakeHttp.made.append(self)

    def close(self):
        self.closed.set()


def _resp(text, calls=()):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text, tool_calls=list(calls)))])


def _client(monkeypatch, own_calls):
    import llm as llm_mod
    monkeypatch.setattr(llm_mod, 'local_only', lambda: False)
    client = llm_mod.LLMClient()
    monkeypatch.setattr(llm_mod.LLMClient, '_background_client', lambda self: (object(), FakeHttp()))
    client._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **kw: own_calls.append(kw) or _resp("chat reply"))))
    return llm_mod, client


# ---------- 1. ASTRA_SOLO_YIELD ----------
def test_e2e_waiting_chat_makes_a_long_solo_turn_release_the_lock(clean, dbs, monkeypatch, caplog):
    """A real solo turn (activity_review -> daily_agenda.step -> memory_agent.run -> LLMClient.query_tools)
    holds cognitive_lock while its model call generates. A chat arrives and waits for the lock; the solo
    call is cancelled (own connection closed), the turn ends as yielded, the lock is free within seconds,
    and the next solo turn resumes the same activity once the chat is answered."""
    import activities, activity_review, daily_agenda, turn_journal
    FakeHttp.made = []
    human_calls = []
    llm_mod, client = _client(monkeypatch, human_calls)
    attempts = []

    def fake_create_on(c, kw):
        if c is client._client:
            return _resp("chat reply")
        http = FakeHttp.made[-1]
        attempts.append(http)
        if len(attempts) == 1:                     # the first solo call: a long generation until cancelled
            if http.closed.wait(60):
                raise RuntimeError("connection closed by cancel")
            return _resp("should not finish")
        return _resp("I choose no further action.")
    monkeypatch.setattr(llm_mod.LLMClient, '_create_on', staticmethod(fake_create_on))
    item = activities.create('Colour loop', 'Explore')
    activities.change(item['id'], 1, 'save', next_step='Log approach 11')
    lock = threading.Lock()
    brain = SimpleNamespace(llm=client)
    available = lambda: not cp.waiting()
    out = {}
    caplog.set_level("INFO")
    t = threading.Thread(target=lambda: out.setdefault('first', activity_review.run(
        lock=lock, available=available, brain=brain)))
    t.start()
    for _ in range(1500):
        if attempts:
            break
        time.sleep(0.01)
    assert attempts and lock.locked()
    t0 = time.monotonic()
    counted = cp.arrive()                          # /chat: arrive, then wait for the lock
    assert lock.acquire(timeout=10)
    released_after = time.monotonic() - t0
    cp.admitted(counted)
    try:
        assert released_after < 3.0, released_after
        assert attempts[0].closed.is_set()
        with cp.human_turn():
            assert client.query_tools("how are you?", system="chat", tools=[]) == ("chat reply", [])
    finally:
        lock.release()
    t.join(10)
    first = out['first']
    assert first['end_reason'] == 'opportunity_withdrawn'
    assert turn_journal.recent()[0]['end_reason'] == 'opportunity_withdrawn'
    assert activities.get(item['id'])['state'] == item['state'] or activities.get(item['id'])  # not dropped
    text = caplog.text
    assert "[CHAT_PRIORITY] solo tools call cancelled in flight" in text
    assert "gave way to a waiting person" in text and "resumes in 60 s" in text
    # requeued for SOLO_RESUME_S, not the usual 300 s: the next review is due within about a minute
    with activities.database() as db:
        next_at = db.execute("SELECT next_at FROM agenda WHERE name='daily'").fetchone()[0]
    assert next_at - time.time() <= cp.SOLO_RESUME_S + 5
    # resume: the agenda is due again; the same activity is presented and the call now completes
    with activities.database() as db:
        db.execute("UPDATE agenda SET next_at=0 WHERE name='daily'")
    second = activity_review.run(lock=lock, available=available, brain=brain)
    assert second is not None and second['end_reason'] != 'opportunity_withdrawn'
    assert len(attempts) >= 2 and not lock.locked()


def test_solo_call_is_not_started_while_someone_waits(clean, monkeypatch):
    FakeHttp.made = []
    _, client = _client(monkeypatch, [])
    cp._waiting = 1
    t0 = time.monotonic()
    with cp.solo_turn() as st:
        assert client.query_tools("p", system="solo", tools=[]) == ("", [])
    assert st['yielded'] and FakeHttp.made == [] and time.monotonic() - t0 < 1.0   # never blocks (no deadlock)


def test_solo_query_text_path_yields_empty(clean, monkeypatch):
    import llm as llm_mod
    _, client = _client(monkeypatch, [])
    monkeypatch.setattr(llm_mod.LLMClient, '_create', lambda self, what, **kw: (_ for _ in ()).throw(cp.SoloYielded(what)))
    with cp.solo_turn():
        assert client.query("think", system="s", allow_type_fallback=False) == ''


def test_memory_agent_ends_turn_when_a_solo_call_gave_way(clean, dbs, monkeypatch):
    """Even if the person was already admitted (interrupted() is False again), the empty result of a call
    that gave way is not treated as her answer and is not retried."""
    import memory_agent
    llm = Mock()

    def gave_way(*a, **k):
        cp._solo_mark('solo tools call')
        return '', []
    llm.query_tools.side_effect = gave_way
    with cp.solo_turn():
        answer, receipts = memory_agent.run(llm, 'quiet time', max_rounds=4,
            daily={'schema': [], 'execute': lambda n, a: {}, 'interrupted': lambda: False,
                   'selective_tools': True, 'autonomous': True, 'turn_id': 't1'})
    assert 'This opportunity ended. Saved work is retained.' in answer
    assert llm.query_tools.call_count == 1


def test_daily_agenda_requeues_and_logs(clean, dbs, monkeypatch, caplog):
    import activities, daily_agenda
    item = activities.create('Notebook', 'Explore')
    activities.change(item['id'], 1, 'save', next_step='Inspect')

    def run(*a, **k):
        cp._solo_mark('solo tools call')
        return 'This opportunity ended. Saved work is retained.', []
    caplog.set_level("INFO")
    with patch.object(daily_agenda.memory_agent, 'run', side_effect=run):
        result = daily_agenda.step(Mock(), now=1000)
    assert result['end_reason'] == 'opportunity_withdrawn'
    with activities.database() as db:
        assert db.execute("SELECT next_at FROM agenda WHERE name='daily'").fetchone()[0] < 1000 + 300
    assert "[CHAT_PRIORITY] solo turn" in caplog.text and "resumes in 60 s" in caplog.text


@pytest.mark.parametrize("module", ["memory_agent", "daily_agenda", "llm"])
def test_switch_off_is_old_behaviour(clean, dbs, monkeypatch, module):
    monkeypatch.setenv("ASTRA_SOLO_YIELD", "0")
    if module == "llm":
        own = []
        _, client = _client(monkeypatch, own)
        import llm as llm_mod
        monkeypatch.setattr(llm_mod.LLMClient, '_background_client',
                            lambda self: (_ for _ in ()).throw(AssertionError('no own client when off')))
        cp._waiting = 1
        with cp.solo_turn():
            assert client.query_tools("p", system="solo", tools=[]) == ("chat reply", [])
        assert len(own) == 1
    elif module == "memory_agent":
        import memory_agent
        with cp.solo_turn():
            cp._solo_mark('x')
            assert memory_agent._solo_gave_way() is False
    else:
        import activities, daily_agenda
        item = activities.create('Notebook', 'Explore')
        activities.change(item['id'], 1, 'save', next_step='Inspect')

        def run(*a, **k):
            cp._solo_mark('x')
            return 'I choose no action.', []
        with patch.object(daily_agenda.memory_agent, 'run', side_effect=run):
            result = daily_agenda.step(Mock(), now=1000)
        assert result['end_reason'] != 'opportunity_withdrawn'
        with activities.database() as db:
            assert db.execute("SELECT next_at FROM agenda WHERE name='daily'").fetchone()[0] >= 1300


# ---------- 2. ASTRA_DREAM_CANCEL_PER_TURN ----------
def _dream_burst(monkeypatch, caplog, turns):
    """A dream call is generating whenever a human turn starts; returns (result, cancels logged)."""
    FakeHttp.made = []
    _, client = _client(monkeypatch, [])
    import llm as llm_mod
    attempts = []
    finish = threading.Event()

    def fake_create_on(c, kw):
        http = FakeHttp.made[-1]
        attempts.append(http)
        while not http.closed.wait(0.02):
            if finish.is_set():
                return _resp("dream result")
        raise RuntimeError("closed")
    monkeypatch.setattr(llm_mod.LLMClient, '_create_on', staticmethod(fake_create_on))
    out = {}
    t = threading.Thread(target=lambda: out.setdefault('r', _bg(client)))
    t.start()
    for _ in range(turns):
        n = len(attempts)
        for _ in range(500):                       # wait for a fresh attempt to be generating
            if len(attempts) > n or (attempts and n == 0):
                break
            time.sleep(0.01)
        with cp.human_turn():
            time.sleep(0.15)
        time.sleep(0.1)
    finish.set()
    t.join(15)
    return out.get('r'), caplog.text.count("cancelled in flight for a human turn")


def _bg(client):
    with cp.background('dream'):
        return client.query_tools("architect step", system="dream", tools=[])


def test_cancels_reset_per_human_turn(clean, monkeypatch, caplog):
    caplog.set_level("INFO")
    result, cancels = _dream_burst(monkeypatch, caplog, turns=5)
    assert result == ("dream result", [])           # never dropped
    assert cancels == 5                              # one cancel per turn, past the old limit of 3
    assert "for this turn" in caplog.text


def test_cancel_per_turn_off_keeps_three_per_call(clean, monkeypatch, caplog):
    caplog.set_level("INFO")
    monkeypatch.setenv("ASTRA_DREAM_CANCEL_PER_TURN", "0")
    result, cancels = _dream_burst(monkeypatch, caplog, turns=5)
    assert result == ("dream result", []) and cancels == 3


def test_total_cap_still_applies(clean, monkeypatch, caplog):
    monkeypatch.setattr(cp, 'WAIT_MAX_S', 0.2)
    caplog.set_level("INFO")
    result, cancels = _dream_burst(monkeypatch, caplog, turns=4)
    assert result == ("dream result", []) and cancels < 4
    assert "cap); it now runs to the end" in caplog.text
