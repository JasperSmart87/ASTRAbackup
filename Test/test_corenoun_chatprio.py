"""corenoun-chatprio batch (2026-10-13): ASTRA_TOKEN_CORE_NOUN and ASTRA_CHAT_PRIORITY."""
import json
from pathlib import Path
import pytest

LIVE_LOOK = ("Based on the visible evidence from the image provided:\n\n- There is a single metallic key placed "
             "horizontally on what appears to be a wooden surface.\n- Directly behind and slightly above the key, "
             "there is part of an object that resembles a white plastic or foam container with a rounded top.")
KEEPER = ["old silver key", "silver key with round head", "round-headed silver key",
          "metal key with round bow", "old metal key", "key stamped 88"]


@pytest.fixture
def book(monkeypatch, tmp_path):
    import people, dialogue_context
    path = tmp_path / 'people.json'
    monkeypatch.setattr(people, 'STATE_PATH', str(path))
    for k in ('ASTRA_TOKEN_CORE_NOUN', 'ASTRA_TOKEN_HEDGED_OK'):
        monkeypatch.delenv(k, raising=False)
    with dialogue_context.use({'kind': 'local'}):
        import person_memory
        rec = person_memory.introduce_agent('Astra Keeper')
        person_memory.set_agent_representation(rec['person_id'], KEEPER)
        yield people, (lambda who='Astra Keeper': json.loads(path.read_text())[who].get('token') or {})


def test_keeper_has_all_phrases(book):
    people, _ = book
    assert {p for p, who in people.token_phrases().items() if who == 'Astra Keeper'} >= {'old silver key', 'key stamped 88'}


def test_live_metallic_key_is_tentative_keeper(book):
    people, token = book
    assert people.notice_tokens(LIVE_LOOK, detail=True) == [{'agent': 'Astra Keeper', 'confidence': 'tentative'}]
    assert people.notice_tokens(LIVE_LOOK) == []                 # never a clear sighting
    assert token().get('tentative_seen') == 2 and not token().get('seen')


def test_shared_noun_never_matches(book):
    people, token = book
    import person_memory
    person_memory.set_agent_representation(person_memory.introduce_agent('Sol')['person_id'], ['brass key'])
    assert people.notice_tokens('A single metallic key lies on the desk.', detail=True) == []
    assert not token().get('tentative_seen') and not token('Sol').get('tentative_seen')


@pytest.mark.parametrize('desc', ['There is no key on the desk.', 'The key is not visible.',
                                  'The key is missing from the desk.', "I don't see a key."])
def test_negated_mention_never_matches(book, desc):
    people, token = book
    assert people.notice_tokens(desc, detail=True) == []
    assert not token().get('tentative_seen')


def test_switch_off_is_old_behaviour(book, monkeypatch):
    people, token = book
    monkeypatch.setenv('ASTRA_TOKEN_CORE_NOUN', '0')
    assert people.notice_tokens(LIVE_LOOK, detail=True) == []
    assert 'tentative_seen' not in token()
    assert people.notice_tokens('An old metal key lies on the desk.') == ['Astra Keeper']


def test_full_phrase_still_clear_not_doubled(book):
    people, token = book
    assert people.notice_tokens('An old silver key lies on the desk.', detail=True) == [
        {'agent': 'Astra Keeper', 'confidence': 'clear'}]
    assert token().get('seen') == 1 and not token().get('tentative_seen')


# ---- ASTRA_CHAT_PRIORITY ----
@pytest.fixture
def prio(monkeypatch):
    import chat_priority
    monkeypatch.setattr(chat_priority, '_waiting', 0)
    monkeypatch.delenv('ASTRA_CHAT_PRIORITY', raising=False)
    return chat_priority


def test_waiting_human_blocks_autonomy_until_admitted(prio):
    counted = prio.arrive()
    assert counted and prio.waiting()
    prio.admitted(counted)
    assert not prio.waiting()


def test_two_waiting_chats_do_not_clear_each_other(prio):
    a, b = prio.arrive(), prio.arrive()
    prio.admitted(a)
    assert prio.waiting()
    prio.admitted(b)
    assert not prio.waiting()


def test_chat_priority_switch_off(prio, monkeypatch):
    monkeypatch.setenv('ASTRA_CHAT_PRIORITY', '0')
    assert prio.arrive() is False and not prio.waiting()
    prio.admitted(False)
    assert prio._waiting == 0


APP = Path(__file__).resolve().parents[1] / 'app.py'


def _available_src():
    src = APP.read_text(encoding='utf-8')
    i = src.index('    def available():')
    return src[i:src.index('\n    result = activity_review.run(', i)]


def test_available_returns_false_while_a_human_waits(prio, monkeypatch):
    """Run the real available() source with every other gate open; only the chat gate varies."""
    import types, threading
    src = _available_src()
    ns = {'_bounded_autonomy_allowed': lambda: True, '_discord_voice_busy': lambda: False,
          '_voice_gate_log_on': lambda: False, '_impulse_cfg': lambda k, d: d,
          '_in_conversation': lambda m: False, '_shutting_down': False, 'brain': object(),
          '_sitting_in_progress': lambda: False, 'watch_status': lambda: {'on': False},
          '_MIC_OPEN': [False], '_voice_owner_idle_min': lambda: 1.0, '_VOICE_GATE_LOG_AT': [0.0],
          '_astra_silent_note': lambda *a, **k: None, 'log': types.SimpleNamespace(info=print, warning=print),
          'time': __import__('time'),
          'commissioning': types.SimpleNamespace(allowed=lambda k: True),
          'waking_mind': types.SimpleNamespace(is_asleep=lambda: False),
          'discord_voice_choice': types.SimpleNamespace(
              owner_invite_on=lambda: False, view=lambda: {}, ChoiceStateError=Exception)}
    import textwrap, sys
    monkeypatch.setitem(sys.modules, 'gpu_slot', types.SimpleNamespace(free_vram_gb=lambda: 99.0))
    exec(textwrap.dedent(src), ns)
    available = ns['available']
    assert available() is True
    counted = prio.arrive()
    assert available() is False
    prio.admitted(counted)
    assert available() is True


def test_chat_route_arrives_before_lock_and_admits_inside():
    src = APP.read_text(encoding='utf-8')
    i = src.index('    _prio_counted = _chat_prio.arrive()')
    block = src[i:i + 600]
    assert block.index('_chat_prio.arrive()') < block.index('    with cognitive_lock:') < block.index(
        '_chat_prio.admitted(_prio_counted)')
