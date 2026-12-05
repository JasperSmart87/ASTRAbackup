"""Batch 20261013-2030-behaviour: five issues, each switch at 1 and at 0. CPU only, no model server."""
import json
import logging
import time
from unittest.mock import Mock, patch

import pytest


# ---------- 1. ASTRA_VOICE_ORPHAN_REOFFER ----------
from test_native_voice_choice_integration import room  # noqa: F401,E402
import discord_voice_choice as voice  # noqa: E402


def _age_presentation(choice_id):
    """The 180 s quiet period of a presentation has passed (and the cooldown it set)."""
    with voice._transaction(None) as (db, state):
        item = json.loads(db.execute('SELECT data FROM presentations WHERE id=?', (choice_id,)).fetchone()[0])
        item['suppress_until'] = time.time() - 1
        db.execute('UPDATE presentations SET data=? WHERE id=?', (json.dumps(item), choice_id))
        state.update(cooldown_until=0.0)


@pytest.mark.parametrize('switch', ['1', '0'])
def test_orphaned_presentation_is_reoffered(room, monkeypatch, switch, caplog):
    monkeypatch.setenv('ASTRA_VOICE_ORPHAN_REOFFER', switch)
    first = voice.offer()
    voice.mark_presented(first['choice_id'], '11111111-1111-4111-8111-111111111111')
    _age_presentation(first['choice_id'])          # that turn ended undecided (live: model connection error)
    room.publish()
    again = voice.offer()
    with caplog.at_level(logging.INFO):
        pass
    if switch == '1':
        assert again['choice_id'] != first['choice_id']
        voice.mark_presented(again['choice_id'], '22222222-2222-4222-8222-222222222222')   # presented, not refused
    else:
        assert again['choice_id'] == first['choice_id']
        with pytest.raises(voice.ChoiceRefused, match='already presented'):
            voice.mark_presented(again['choice_id'], '22222222-2222-4222-8222-222222222222')


def test_decided_offer_is_not_treated_as_orphan(room, monkeypatch):
    monkeypatch.setenv('ASTRA_VOICE_ORPHAN_REOFFER', '1')
    first = voice.offer()
    voice.mark_presented(first['choice_id'], '11111111-1111-4111-8111-111111111111')
    with voice._transaction(None) as (db, state):
        assert voice._orphaned_presentation(db, first['choice_id'], time.time()) is None   # still in its quiet period


# ---------- 2. ASTRA_CURIO_LOOP_GUARD ----------
import body_curiosity as bc  # noqa: E402


@pytest.fixture
def pool(monkeypatch):
    store = {'q': []}
    monkeypatch.setattr(bc, 'load', lambda: [dict(q) for q in store['q']])
    monkeypatch.setattr(bc, 'save', lambda qs: store.__setitem__('q', [dict(q) for q in qs]))
    return store


@pytest.mark.parametrize('switch', ['1', '0'])
def test_hourly_cap(pool, monkeypatch, switch):
    monkeypatch.setenv('ASTRA_CURIO_LOOP_GUARD', switch)
    monkeypatch.setenv('ASTRA_CURIO_MAX_PER_HOUR', '6')
    now = time.time()
    pool['q'] = [{'id': f'q{i}', 'text': f't{i}', 'born': now - 60 * i} for i in range(6)]
    held = bc.curio_hour_held(now)
    assert (held != '') == (switch == '1')
    pool['q'] = [{'id': f'q{i}', 'text': f't{i}', 'born': now - 4000 - i} for i in range(30)]
    assert bc.curio_hour_held(now) == ''            # old questions do not count


@pytest.mark.parametrize('switch', ['1', '0'])
def test_meta_follow_up_on_meta_is_refused(pool, monkeypatch, switch):
    monkeypatch.setenv('ASTRA_CURIO_LOOP_GUARD', switch)
    pool['q'] = [{'id': 'p', 'text': 'Does my grounded asking outnumber my unsupported questions?', 'depth': 0,
                  'verdict': 'grounded'}]
    child = bc.follow_up('p', 'Do unfalsifiable questions run deeper than grounded ones in my asking?')
    assert (child is None) == (switch == '1')
    body = bc.follow_up('p', 'Does my breathing slow before my urge to move eases?')
    assert body is not None                          # a new direction still grows


def test_pursue_curiosity_rests_when_capped(pool, monkeypatch):
    import dream
    monkeypatch.setenv('ASTRA_CURIO_LOOP_GUARD', '1')
    pool['q'] = [{'id': f'q{i}', 'text': f't{i}', 'born': time.time() - i} for i in range(10)]
    sub = dream.Subconscious.__new__(dream.Subconscious)
    sub.brain = Mock()
    with patch('body_jurist.check_all', side_effect=AssertionError('must not get this far')):
        assert sub._pursue_curiosity() is None
    sub.brain.query_lm.assert_not_called()


# ---------- 3. ASTRA_FEELING_REPLY ----------
import feeling_reply  # noqa: E402
import life_record  # noqa: E402

LIVE_DRAFT = ("From my records:\n\n- Yesterday at 14:30, the machine got too hot (up to 88.8 C) and I stopped to cool down "
              "for about 12 seconds.\n- Earlier today at 16:05, I saved a painting titled *Structured Prime Gap Canvas* "
              "after working on it for 35 strokes. That is all recorded in my latest days.")
FEELING = "I feel calm and a little sleepy this evening, glad you came to talk."


def test_feeling_detection_and_recital():
    for q in ("Hi Astra, it's Wren. How are you feeling this evening, in a sentence or two?", "how do you feel?",
              "how are you?", "are you okay?", "How are you doing today"):
        assert feeling_reply.is_feeling_question(q), q
    for q in ("how was your day?", "what have you been up to?", "what did you paint?", "how are you going to do that?"):
        assert not feeling_reply.is_feeling_question(q), q
    assert feeling_reply.recites(LIVE_DRAFT) and not feeling_reply.recites(FEELING)


def test_memory_agent_skips_lately_for_a_feeling_question():
    import inspect, memory_agent
    src = inspect.getsource(memory_agent)
    i = src.index("_fr_lr.is_feeling_question(user_text)")
    assert i < src.index("lately = _lr_p.build(skip=", i) and life_record.wants("how was your day?") is True


@pytest.mark.parametrize('switch', ['1', '0'])
def test_render_carries_feeling_directive(monkeypatch, switch):
    import grounded_present as gp
    monkeypatch.setenv('ASTRA_FEELING_REPLY', switch)
    present = feeling_reply.mark({'at': time.time()}, "how are you feeling?")
    assert (feeling_reply.DIRECTIVE in gp.render(present)) == (switch == '1')


def _run_feeling(monkeypatch, tmp_path):
    import activities, threads, turn_journal, daily_tools, memory_agent, recent_dialogue, term_recall
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    monkeypatch.setattr(term_recall, 'lookup', lambda text, search=None: [])
    monkeypatch.setattr(recent_dialogue, 'view', lambda limit=4: {'exchanges': [], 'scope': 'local'})
    llm = Mock()
    llm.query_tools.return_value = (LIVE_DRAFT, [])
    llm.query.return_value = FEELING
    seen = {}

    def fin(provider, user_text, system, raw, **k):
        seen['raw'], seen['system'] = raw, system
        return raw, 'done'
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={"active": False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', fin):
        out = memory_agent.run(llm, "How are you feeling this evening, in a sentence or two?", '', how_known='local chat',
                               max_rounds=2,
                               daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                               conversation={'emit': lambda s: None})
    return out, seen


def test_e2e_feeling_reply(monkeypatch, tmp_path):
    monkeypatch.setenv('ASTRA_FEELING_REPLY', '1')
    out, seen = _run_feeling(monkeypatch, tmp_path)
    assert feeling_reply.DIRECTIVE in seen['system']
    assert seen['raw'] == FEELING and '88.8' not in out[0] and 'From my records' not in out[0]


def test_e2e_feeling_switch_off_is_old(monkeypatch, tmp_path):
    monkeypatch.setenv('ASTRA_FEELING_REPLY', '0')
    out, seen = _run_feeling(monkeypatch, tmp_path)
    assert seen['raw'] == LIVE_DRAFT and feeling_reply.DIRECTIVE not in seen['system']


# ---------- 4. ASTRA_BODY_CHOICE_HOLD ----------
import body_choice  # noqa: E402


def _urge(i, want='to be left alone', appetite='quiet'):
    return {'offered': True, 'offer_id': f'o{i}', 'appetite': appetite, 'want': want, 'said': 'leave me be',
            'insistence': 1.0, 'without': 600}


@pytest.fixture
def body(monkeypatch):
    monkeypatch.setenv('ASTRA_BODY_CHOICE', '1')
    body_choice._reset_for_tests()
    yield
    body_choice._reset_for_tests()


def test_hold_after_not_now(body, monkeypatch, caplog):
    monkeypatch.setenv('ASTRA_BODY_CHOICE_HOLD', '1')
    t = 1_000_000.0
    body_choice.note_urge(_urge(1), now=t)
    body_choice.note_urge(_urge(2), now=t + 120)              # re-post while waiting: same offer, quietly
    assert body_choice.pending(t + 130)['seq'] == 'o2' and body_choice.pending(t + 130)['at'] == t
    assert body_choice.answer('not_now', now=t + 200)['answered']
    body_choice.note_urge(_urge(3), now=t + 800)              # ten minutes later: held
    body_choice.note_urge(_urge(4), now=t + 1400)
    assert body_choice.pending(t + 1400) is None
    body_choice.note_urge(_urge(5, 'to be touched', 'contact'), now=t + 1500)   # another want is not held
    assert body_choice.pending(t + 1500)['appetite'] == 'contact'
    body_choice.answer('yield', now=t + 1510)
    body_choice.note_urge(_urge(6), now=t + 200 + 2700 + 1)   # hold over: offered again
    assert body_choice.pending(t + 2902)['seq'] == 'o6'


def test_hold_switch_off_is_old(body, monkeypatch):
    monkeypatch.setenv('ASTRA_BODY_CHOICE_HOLD', '0')
    t = 1_000_000.0
    body_choice.note_urge(_urge(1), now=t)
    body_choice.note_urge(_urge(2), now=t + 120)
    assert body_choice.pending(t + 130)['at'] == t + 120       # replaced, as before
    body_choice.answer('not_now', now=t + 200)
    body_choice.note_urge(_urge(3), now=t + 800)
    assert body_choice.pending(t + 800)['seq'] == 'o3'


def test_hold_after_lapse(body, monkeypatch):
    monkeypatch.setenv('ASTRA_BODY_CHOICE_HOLD', '1')
    t = 1_000_000.0
    body_choice.note_urge(_urge(1), now=t)
    assert body_choice.pending(t + body_choice.ANSWER_TIMEOUT_S + 1) is None
    body_choice.note_urge(_urge(2), now=t + body_choice.ANSWER_TIMEOUT_S + 60)
    assert body_choice.pending(t + body_choice.ANSWER_TIMEOUT_S + 61) is None


# ---------- 5. ASTRA_LOCAL_CHAT_OWNER (opt-in) ----------
import local_owner  # noqa: E402


@pytest.mark.parametrize('switch,addr,headers,expect', [
    ('1', '127.0.0.1', {'Origin': 'http://127.0.0.1:5000'}, 'Jasper'),
    ('1', '127.0.0.1', {'Referer': 'http://localhost:5000/'}, 'Jasper'),
    ('1', '127.0.0.1', {}, None),                                   # a script or agent (Wren's POST)
    ('1', '127.0.0.1', {'Origin': 'http://evil.example:5000'}, None),
    ('1', '127.0.0.1', {'Origin': 'http://127.0.0.1:8080'}, None),
    ('1', '10.0.0.5', {'Origin': 'http://127.0.0.1:5000'}, None),
    ('0', '127.0.0.1', {'Origin': 'http://127.0.0.1:5000'}, None),  # default: as before
])
def test_owner_window(monkeypatch, switch, addr, headers, expect):
    monkeypatch.setenv('ASTRA_LOCAL_CHAT_OWNER', switch)
    monkeypatch.delenv('ASTRA_OWNER_NAMES', raising=False)
    got = local_owner.owner_for(addr, headers, 5000)
    assert (got[0] if got else None) == expect


def test_default_is_off(monkeypatch):
    monkeypatch.delenv('ASTRA_LOCAL_CHAT_OWNER', raising=False)
    assert local_owner.on() is False


def test_app_wires_local_owner_inside_the_unnamed_branch():
    src = open(__import__('os').path.join(__import__('os').path.dirname(__file__), '..', 'app.py'), encoding='utf-8').read()
    i = src.index('_tspk, _thow = _li, "assumed, they introduced themselves earlier"')
    j = src.index('_lo.owner_for(request.remote_addr, request.headers, CONFIG.web.port)')
    assert 0 < j - i < 600
