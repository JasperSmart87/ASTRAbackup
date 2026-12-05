"""Batch 20261013-2115-yieldfeel: ASTRA_FEELING_SURROUNDINGS_REDO and ASTRA_DREAM_YIELD. CPU only, fake model."""
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

import chat_priority as cp
import feeling_reply

LIVE = ("I'm feeling steady and lightly curious. The evening light feels like the right time for reflection, "
        "though my surroundings are still quiet here.")
CLEAN = "I feel steady and lightly curious, calm and a little low on energy."


# ---------- 1. ASTRA_FEELING_SURROUNDINGS_REDO ----------
def test_surroundings_detection():
    assert feeling_reply.invents_surroundings(LIVE)
    assert feeling_reply.invents_surroundings("a touch of warmth in the air")
    assert not feeling_reply.invents_surroundings(CLEAN)
    assert not feeling_reply.invents_surroundings("my body is relaxed but alert")


def _run_feeling(monkeypatch, tmp_path, draft, again):
    import activities, life_record, threads, turn_journal, daily_tools, memory_agent, recent_dialogue, term_recall
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    monkeypatch.setattr(term_recall, 'lookup', lambda text, search=None: [])
    monkeypatch.setattr(recent_dialogue, 'view', lambda limit=4: {'exchanges': [], 'scope': 'local'})
    llm = Mock()
    llm.query_tools.return_value = (draft, [])
    llm.query.return_value = again
    seen = {}

    def fin(provider, user_text, system, raw, **k):
        seen['raw'], seen['system'] = raw, system
        return raw, 'done'
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={"active": False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', fin):
        memory_agent.run(llm, "how are you feeling this evening?", '', how_known='local chat', max_rounds=2,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                         conversation={'emit': lambda s: None}, affect_snapshot={'valence': 0.2, 'arousal': 0.3})
    return seen, llm


@pytest.mark.parametrize("switch", ["1", "0"])
def test_e2e_feeling_surroundings_redo(monkeypatch, tmp_path, switch):
    monkeypatch.setenv("ASTRA_FEELING_REPLY", "1")
    monkeypatch.setenv("ASTRA_FEELING_GROUNDED", "1")
    monkeypatch.setenv("ASTRA_FEELING_SURROUNDINGS_REDO", switch)
    seen, llm = _run_feeling(monkeypatch, tmp_path, LIVE, CLEAN)
    if switch == "1":
        assert seen['raw'] == CLEAN
        assert feeling_reply.SURROUNDINGS_REDO in llm.query.call_args.kwargs['system']
    else:
        assert seen['raw'] == LIVE and not llm.query.called


def test_tool_step_prompt_already_carries_the_grounding_line(monkeypatch):
    import grounded_present as gp
    monkeypatch.setenv("ASTRA_FEELING_REPLY", "1")
    monkeypatch.setenv("ASTRA_FEELING_GROUNDED", "1")
    present = feeling_reply.mark({'at': time.time(), 'affect': {'valence': 0.2}}, "how are you feeling?")
    assert feeling_reply.GROUNDED in gp.render(present)


# ---------- 2. ASTRA_DREAM_YIELD ----------
@pytest.fixture
def clean_counters(monkeypatch):
    monkeypatch.setenv("ASTRA_CHAT_PRIORITY", "1")
    monkeypatch.setattr(cp, '_waiting', 0)
    monkeypatch.setattr(cp, '_active', 0)
    monkeypatch.setattr(cp, 'POLL_S', 0.02)
    yield


@pytest.mark.parametrize("switch", ["1", "0"])
def test_human_turn_marks_activity(clean_counters, monkeypatch, switch):
    monkeypatch.setenv("ASTRA_DREAM_YIELD", switch)
    with cp.human_turn():
        assert cp.human_active() is (switch == "1")
    assert not cp.human_active()
    with cp.background('dream'):
        assert cp.background_label() == ('dream' if switch == "1" else None)
    assert cp.background_label() is None


def test_brain_think_is_a_human_turn():
    import inspect, brain
    src = inspect.getsource(brain.Brain.think) if hasattr(brain, 'Brain') else inspect.getsource(brain)
    assert "_cp.human_turn()" in src


def test_dream_cycle_is_background():
    import inspect, dream
    src = inspect.getsource(dream.Subconscious.run_cycle)
    assert "_cp.background('dream')" in src and "self._run_cycle()" in src


class FakeHttp:
    """Stands in for the dedicated httpx client of one background call: close() aborts that call."""
    made = []

    def __init__(self, *a, **k):
        self.closed = threading.Event()
        FakeHttp.made.append(self)

    def close(self):
        self.closed.set()


def _resp(text):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text, tool_calls=[]))])


def test_e2e_waiting_chat_interrupts_a_long_dream_call(clean_counters, monkeypatch, caplog):
    """A dream tools call is generating; a chat turn starts; the dream call is cancelled at once (its own
    connection closed), the chat's own call goes straight through, and the dream call runs again after."""
    import llm as llm_mod
    monkeypatch.setenv("ASTRA_DREAM_YIELD", "1")
    monkeypatch.delenv("ASTRA_LLM_LOCAL_ONLY", raising=False)
    monkeypatch.setattr(llm_mod, 'local_only', lambda: False)
    FakeHttp.made = []
    client = llm_mod.LLMClient()
    monkeypatch.setattr(llm_mod.LLMClient, '_background_client', lambda self: (object(), FakeHttp()))
    human_calls = []
    client._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **kw: human_calls.append(kw) or _resp("chat reply"))))
    attempts = []
    finish_dream = threading.Event()

    def fake_create_on(c, kw):
        if c is client._client:                       # the human's own call: the shared client, never held up
            return _resp("chat reply")
        http = FakeHttp.made[-1]
        attempts.append(http)
        if len(attempts) == 1:                        # first attempt: a long generation, until cancelled
            if http.closed.wait(30):
                raise RuntimeError("connection closed by cancel")
            return _resp("first attempt finished (should not happen)")
        finish_dream.wait(30)
        return _resp("dream result")
    monkeypatch.setattr(llm_mod.LLMClient, '_create_on', staticmethod(fake_create_on))
    out = {}

    def dream_thread():
        with cp.background('dream'):
            out['dream'] = client.query_tools("architect step", system="dream", tools=[])
    caplog.set_level("INFO")
    t = threading.Thread(target=dream_thread)
    t.start()
    for _ in range(200):
        if attempts:
            break
        time.sleep(0.01)
    t_chat = time.monotonic()
    with cp.human_turn():
        for _ in range(200):                          # the dream call is cancelled within a poll or two
            if attempts[0].closed.is_set():
                break
            time.sleep(0.01)
        assert attempts[0].closed.is_set() and time.monotonic() - t_chat < 2.0
        out['chat'] = client.query_tools("how are you?", system="chat", tools=[])
        time.sleep(0.1)
        assert len(attempts) == 1                     # the dream call waits while the human turn is active
    finish_dream.set()
    t.join(10)
    assert out['chat'] == ("chat reply", []) and len(human_calls) == 1
    assert out['dream'] == ("dream result", []) and len(attempts) == 2        # re-run, not dropped
    text = caplog.text
    assert "[CHAT_PRIORITY] dream tools call cancelled in flight" in text
    assert "resumes after waiting" in text and "completed after 1 cancel(s)" in text


def test_switch_off_dream_call_is_direct(clean_counters, monkeypatch):
    import llm as llm_mod
    monkeypatch.setenv("ASTRA_DREAM_YIELD", "0")
    monkeypatch.setattr(llm_mod, 'local_only', lambda: False)
    client = llm_mod.LLMClient()
    used = []
    fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **kw: used.append(kw) or _resp("x"))))
    client._client = fake
    monkeypatch.setattr(llm_mod.LLMClient, '_background_client', lambda self: (_ for _ in ()).throw(AssertionError('no background client when off')))
    with cp.background('dream'), cp.human_turn():
        assert client.query_tools("p", system="dream", tools=[]) == ("x", [])
    assert len(used) == 1
