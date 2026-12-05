"""Batch 20261013-2345-animroom, server side: room routing beside the camera (7), the room zone and refused-report
warnings (8). CPU only; constructed reports; no model, no camera, no renderer."""
import time
from unittest.mock import Mock, patch

import pytest

import memory_agent
import world_state

SWITCHES = ('ASTRA_ROOM_VIEW_FRESH_10S', 'ASTRA_ROOM_ROUTING', 'ASTRA_ROOM_ZONE_FIX', 'ASTRA_WORLD_REFUSAL_WARN', 'ASTRA_ROOM_REAL',
            'ASTRA_BODY_TURN_SNAPSHOT')


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    for name in SWITCHES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(world_state, 'PATH', tmp_path / 'world.sqlite3')
    saved = dict(world_state._BODY)
    world_state._BODY.clear()
    world_state._REFUSAL.update(at=0.0, suppressed=0)
    yield
    world_state._BODY.clear()
    world_state._BODY.update(saved)


def room(zone='bedroom'):
    things = [
        {'id': 'bed', 'kind': 'furniture', 'position': [1.0, 0.0, -1.0], 'distance_m': 0.6 if zone == 'bedroom' else 5.2, 'uses': ['sit']},
        {'id': 'desk', 'kind': 'furniture', 'position': [-1.5, 0.0, -1.2], 'distance_m': 2.1 if zone == 'bedroom' else 6.0, 'uses': []},
        {'id': 'flowers_left', 'kind': 'plants', 'position': [-2.8, 0.0, -4.0], 'distance_m': 1.0 if zone != 'bedroom' else 4.0, 'uses': []},
    ]
    return {'zone': zone, 'visible': ['bed'], 'gaze_error_degrees': {}, 'things': things, 'daylight': 0.0,
            'sky_clock': 'real', 'openings': {'door': True}, 'lamps': {'desk_lamp': True}, 'on_bed': False}


def see(r):
    world_state.observe({'position': [0.4, 0.2], 'visible': ['ball'], 'attention': 'ball', 'rendered': {'ball': 0}, 'room': r})


# ---------------------------------------------------------------- 7 room routing

def camera_turn(text, monkeypatch):
    seen = {}
    def fake_reply(llm, user_text, context, statements, receipts, conversation, **kw):
        seen['context'] = dict(context)
        return 'answered'
    monkeypatch.setattr(memory_agent, 'reply', fake_reply)
    daily = {'schema': [], 'execute': lambda name, args, brain=None: {'source': 'physical camera', 'description': 'shelves and a person'}}
    with patch('watch_memory.conversation_evidence', return_value={'active': False}):
        memory_agent.run(Mock(), text, 'Jasper', how_known='seen', daily=daily, conversation={'emit': lambda s: None})
    return seen['context']


def test_where_question_gets_both_views_separated(monkeypatch):
    see(room())
    ctx = camera_turn('where are you right now and what can you see around you?', monkeypatch)
    assert ctx['own_room']['status'] == 'live' and ctx['own_room']['where'] == 'in her bedroom, by the bed'
    assert ctx['own_room']['label'] == 'WITH MY OWN EYES (my own space)'
    assert ctx['camera_view_label'] == 'THROUGH MY CAMERA (the real world)'
    assert "'With my own eyes, ...'" in ctx['answer_both'] and "'Through my camera, ...'" in ctx['answer_both']
    assert 'Never mix the two' in ctx['answer_both']
    assert ctx['own_room']['seen_with'] == 'my own eyes (my own space)' and 'camera' not in ctx['own_room']['label'].lower()


def test_not_live_room_is_said_and_switch_off_is_camera_only(monkeypatch):
    ctx = camera_turn('what can you see around you?', monkeypatch)
    assert ctx['own_room']['status'].startswith('not live')
    see(room())
    monkeypatch.setenv('ASTRA_ROOM_ROUTING', '0')
    ctx = camera_turn('where are you right now and what can you see around you?', monkeypatch)
    assert 'own_room' not in ctx and 'answer_both' not in ctx


def test_a_plain_camera_request_is_unchanged(monkeypatch):
    see(room())
    ctx = camera_turn('Use the camera and look at my face.', monkeypatch)
    assert 'own_room' not in ctx


# ---------------------------------------------------------------- 8 zone and refusals

def test_doorway_and_garden_are_named_truly():
    see(room('doorway'))
    assert world_state.room_view()['where'] == 'in the doorway between her bedroom and the garden'
    see(room('garden'))
    v = world_state.room_view()
    assert v['where'] == 'in the garden' and 'the flowers left (a few steps away)' in v['near']
    assert 'the bed (back inside the bedroom, about 5 m away)' in v['near']
    assert not any('across the room' in n for n in v['near'])


def test_zone_switch_off_is_the_old_wording(monkeypatch):
    monkeypatch.setenv('ASTRA_ROOM_ZONE_FIX', '0')
    see(room('garden'))
    assert 'the bed (across the room)' in world_state.room_view()['near']


def test_refused_reports_warn_once_a_minute_without_the_report(monkeypatch):
    lines = []
    import log_bridge
    monkeypatch.setattr(log_bridge, 'logger', lambda name: Mock(warning=lines.append))
    for _ in range(3):
        try:
            world_state.observe({'position': [0.4, 0.2], 'room': {'zone': 'attic', 'secret_value': 'xyz'}})
        except ValueError as error:
            world_state.refusal_warn(error, now=1000.0)
    assert len(lines) == 1 and lines[0] == '[WORLD] renderer world report refused: ValueError: Invalid room zone.'
    assert world_state.refusal_warn(ValueError('Invalid room zone.'), now=1061.0)
    assert '(2 more since the last warning)' in lines[1] and 'xyz' not in ''.join(lines)
    monkeypatch.setenv('ASTRA_WORLD_REFUSAL_WARN', '0')
    assert not world_state.refusal_warn(ValueError('x'), now=5000.0) and len(lines) == 2


def test_own_space_is_own_eyes_in_present_and_world_tool_and_never_camera(monkeypatch):
    import daily_tools
    import grounded_present as gp
    see(room())
    view = world_state.room_view()
    assert view['seen_with'] == 'my own eyes (my own space)' and 'my own eyes' in view['meaning']
    present = gp.build(body=None, now=time.time(), surroundings=view)
    assert present['surroundings']['seen_with'] == 'my own eyes (my own space)'
    assert world_state.snapshot()['room']['seen_with'] == 'my own eyes (my own space)'
    own_text = ' '.join(str(v) for k, v in view.items() if k != 'meaning')
    assert 'camera' not in own_text.lower()
    world = next(s for s in daily_tools.SCHEMA if s['function']['name'] == 'world')['function']['description']
    assert 'my own eyes' in world
    monkeypatch.setenv('ASTRA_ROOM_ROUTING', '0')
    assert 'seen_with' not in world_state.room_view()


def test_room_view_stays_live_for_ten_seconds_and_switch_off_is_five(monkeypatch):
    see(room())
    at = world_state._BODY['at']
    with patch('world_state.time.time', return_value=at + 7):
        assert world_state.room_view()['status'] == 'live'
        monkeypatch.setenv('ASTRA_ROOM_VIEW_FRESH_10S', '0')
        assert world_state.room_view()['status'].startswith('not live')
    monkeypatch.delenv('ASTRA_ROOM_VIEW_FRESH_10S')
    with patch('world_state.time.time', return_value=at + 10.5):
        assert world_state.room_view()['status'].startswith('not live')
