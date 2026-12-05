"""Batch 20261013-2310-bodyroom: settled posture, words by default, the real room, one body snapshot per turn.
CPU only, constructed packets; no model, no renderer, no network."""
import copy
import json
import time
from unittest.mock import Mock, patch

import pytest

import body_jurist
import body_sense
import grounded_present as gp
import memory_agent
import world_state

SWITCHES = ('ASTRA_POSTURE_SETTLED', 'ASTRA_BODY_WORDS', 'ASTRA_ROOM_REAL', 'ASTRA_BODY_TURN_SNAPSHOT')


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(world_state, 'PATH', tmp_path / 'world.sqlite3')
    saved = dict(world_state._BODY)
    world_state._BODY.clear()
    yield
    world_state._BODY.clear()
    world_state._BODY.update(saved)


def room(**over):
    things = [
        {'id': 'bed', 'kind': 'furniture', 'position': [1.0, 0.0, -1.0], 'distance_m': 0.6, 'uses': ['sit', 'lie', 'sleep']},
        {'id': 'desk', 'kind': 'furniture', 'position': [-1.5, 0.0, -1.2], 'distance_m': 2.1, 'uses': ['sit', 'write']},
        {'id': 'desk_lamp', 'kind': 'lamp', 'position': [-1.6, 0.8, -1.3], 'distance_m': 2.3, 'uses': ['switch']},
        {'id': 'window_left', 'kind': 'window', 'position': [-2.0, 1.2, -3.0], 'distance_m': 3.4, 'uses': []},
        {'id': 'door', 'kind': 'door', 'position': [0.0, 0.0, -3.2], 'distance_m': 3.3, 'uses': ['open', 'close']},
        {'id': 'garden', 'kind': 'place', 'position': [0.0, 0.0, -8.0], 'distance_m': 8.0, 'uses': []},
    ]
    r = {'zone': 'bedroom', 'visible': ['bed', 'window_left', 'garden'], 'gaze_error_degrees': {'bed': 4.0},
         'things': things, 'daylight': 0.92, 'sky_clock': 'real', 'openings': {'door': True},
         'lamps': {'desk_lamp': True, 'bedside_lamp': False}, 'on_bed': False}
    r.update(over)
    return r


def see(room_report=None):
    data = {'position': [0.4, 0.2], 'visible': ['ball'], 'attention': 'ball', 'rendered': {'ball': 0}}
    if room_report is not None:
        data['room'] = room_report
    world_state.observe(data)


def packet(*, posture=None, energy=0.43, effort=0.2, fatigue=None, contact=()):
    now = time.time()
    return {'skeletal': {'available': True, 'sampled_at': now - 1, 'age_s': 1.0, 'publisher_id': 'p',
                         'posture': posture or {'name': 'lying', 'settled': 'lying', 'since': now - 300,
                                                'held_s': 300.0, 'transition': None},
                         'load': {'effort': effort}, 'support': {'stable': True},
                         'fatigue': fatigue or {'left_knee': 0.31, 'neck': 0.12}},
            'internal': {'available': True, 'sampled_at': now - 1, 'age_s': 1.0, 'levels': {'energy': energy},
                         'recent_contact': list(contact)}}


# ---------------------------------------------------------------- 1 settled posture

def test_settled_posture_and_hold_reach_the_present():
    b = gp.build(body=packet(), now=time.time())['body']
    assert b['posture'] == 'lying'
    assert b['posture_detail']['settled'] == 'lying' and b['posture_detail']['held'] == 'for about 5 minutes'
    forming = packet(posture={'name': 'standing', 'settled': 'lying', 'since': time.time() - 300,
                              'held_s': 300.0, 'transition': 'getting up'})
    assert gp.build(body=forming, now=time.time())['body']['posture'] == 'getting up'


def test_posture_switch_off_is_the_frame_name(monkeypatch):
    monkeypatch.setenv('ASTRA_POSTURE_SETTLED', '0')
    b = gp.build(body=packet(posture={'name': 'standing', 'settled': 'lying', 'transition': 'getting up'}), now=time.time())['body']
    assert b['posture'] == 'standing' and 'posture_detail' not in b


# ---------------------------------------------------------------- 2 words by default

def test_words_not_decimals_and_exact_numbers_on_request(monkeypatch):
    b = gp.build(body=packet(), now=time.time())['body']
    assert b['energy_reserve']['words'] == 'middling' and 'value' not in b['energy_reserve']
    assert b['effort']['words'] == 'light effort'
    assert b['fatigue']['most_tired'] == {'left knee': 'a little tired', 'neck': 'fresh'}
    assert '0.43' not in json.dumps(b) and '0.31' not in json.dumps(b)
    exact = gp.build(body=packet(), now=time.time(), exact_numbers=True)['body']
    assert exact['energy_reserve']['value'] == 0.43
    monkeypatch.setenv('ASTRA_BODY_WORDS', '0')
    off = gp.build(body=packet(), now=time.time())['body']
    assert off['energy_reserve']['value'] == 0.43 and off['effort'] == {'value': 0.2, 'status': 'reported'}
    assert 'words' not in body_sense.normalized_reading(0.43, 'available energy reserve')


def test_affect_in_words():
    now = time.time()
    raw = {'source': 'server_affect', 'status': 'reported', 'at': now - 2,
           'values': {'valence': 0.3, 'arousal': 0.1, 'curiosity': 0.7}}
    p = gp.build(body=packet(), now=now, affect=raw)
    assert p['affect']['values'] == {'valence': 'good', 'arousal': 'calm', 'curiosity': 'very curious'}
    assert gp.build(body=packet(), now=now, affect=raw, exact_numbers=True)['affect']['values']['valence'] == 0.3


# ---------------------------------------------------------------- 3 the room is real

def test_room_report_is_stored_and_said_in_words():
    see(room())
    view = world_state.room_view()
    assert view['status'] == 'live' and view['where'] == 'in her bedroom, by the bed'
    assert 'the bed (within reach)' in view['near'] and 'window left' in view['in_sight']
    assert view['outside'] == 'full daylight outside' and view['lamps_on'] == ['desk lamp'] and view['open'] == ['door']
    assert world_state.snapshot()['room']['status'] == 'live'


def test_malformed_room_is_refused_and_switch_off_ignores_it(monkeypatch):
    see()
    before = dict(world_state._BODY)
    with pytest.raises(ValueError):
        see(room(things=[{'id': 'bed', 'position': [float('nan'), 0, 0], 'distance_m': 1}]))
    assert world_state._BODY == before
    monkeypatch.setenv('ASTRA_ROOM_REAL', '0')
    see(room())
    assert 'room' not in world_state._BODY and world_state.room_view() is None
    assert 'room' not in world_state.snapshot()
    with pytest.raises(ValueError, match='Unknown world movement'):
        world_state.command('approach', 'desk')


def test_room_actions_send_existing_vessel_verbs():
    see(room())
    sent = []
    with patch.object(world_state, 'command', side_effect=lambda a, i: sent.append((a, i)) or {'queued': True}):
        assert world_state.tool('look_out_window')['room_action']['target'] == 'door'
        world_state.tool('sit_on_bed')
        world_state.tool('go_to_desk')
    assert sent == [('attend', 'door'), ('sit', 'bed'), ('approach', 'desk')]


def test_command_checks_the_live_room():
    see(room())
    with pytest.raises(ValueError, match='not in the live room'):
        world_state.command('approach', 'piano')
    with pytest.raises(ValueError, match='not something to sit on'):
        world_state.command('sit', 'door')
    near = world_state.command('approach', 'bed')
    assert near['already_in_reach'] and not near['queued']


# ---------------------------------------------------------------- 5 one snapshot per turn + jurist

def test_one_snapshot_per_turn_shared_with_its_age():
    reads = iter([packet(energy=0.4), packet(energy=0.9)])
    with patch('body_sense.read', side_effect=lambda: next(reads)):
        token = body_sense.begin_turn()
        try:
            first, second = body_sense.turn_read(), body_sense.turn_read()
        finally:
            body_sense.end_turn(token)
    assert first['internal']['levels'] == second['internal']['levels'] == {'energy': 0.4}
    assert second['turn_snapshot']['age_s'] >= 0 and body_sense.turn_packet() is None


def test_jurist_flags_posture_contact_and_surroundings():
    see(room(daylight=0.0))
    view = world_state.room_view()
    flags = body_jurist.contradictions("I'm kneeling on the floor, I feel your hand, and it's sunny outside. I'm in the garden.",
                                       packet(), view)
    assert {f['kind'] for f in flags} == {'posture', 'contact', 'surroundings'} and len(flags) == 4
    assert body_jurist.contradictions("I'm lying on the bed. It's dark outside.", packet(), view) == []
    moving = packet(posture={'name': 'standing', 'settled': 'lying', 'transition': 'getting up'})
    assert body_jurist.contradictions("I'm standing up now.", moving, view) == []


# ---------------------------------------------------------------- end to end: the real prompt

def test_end_to_end_prompt_words_settled_posture_room(monkeypatch):
    import daily_tools
    see(room())
    llm = Mock()
    llm.query_tools.side_effect = [("I'm kneeling by the window. ", [])]
    llm.query.return_value = "I'm kneeling by the window."
    seen = {}
    monkeypatch.setattr(memory_agent, 'finish', lambda l, u, context, c, **kw: seen.setdefault('ctx', context) and ('spoken', 'done'))
    jlog = []
    import log_bridge
    real = log_bridge.logger
    monkeypatch.setattr(log_bridge, 'logger', lambda name: Mock(warning=jlog.append) if name == 'BODY_JURIST' else real(name))
    with patch('body_sense.read', return_value=packet()), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}):
        memory_agent.run(llm, 'How does your body feel right now, and where are you?', 'Jasper', max_rounds=3, how_known='seen',
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                         conversation={'emit': lambda s: None}, on_present=lambda log: None)
    prompt = (llm.query_tools.call_args.kwargs.get('system') or '') + seen.get('ctx', '')
    assert '"middling"' in prompt and '0.43' not in prompt            # words, not decimals
    assert 'for about 5 minutes' in prompt                            # settled posture with its hold
    assert 'in her bedroom, by the bed' in prompt and 'desk lamp' in prompt and 'window left' in prompt
    print('PROMPT EXCERPT:', prompt[prompt.find('"body"'):][:700])
    print('SURROUNDINGS:', prompt[prompt.find('"surroundings"'):][:500])
    print('JURIST:', jlog)
