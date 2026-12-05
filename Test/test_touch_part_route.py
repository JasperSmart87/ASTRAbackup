"""Test/test_touch_part_route.py -- ASTRA_TOUCH_PART_ROUTE. Run from the staging files folder:
   python -m pytest Test/test_touch_part_route.py -q
The staged body_pad.py / object_touch.py are imported first; every other module comes from the live tree.
The switch-off test compares the staged parse with the ORIGINAL body_pad.py (originals folder) on the same words."""
import importlib.util
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.dirname(HERE)
ORIG = os.path.join(os.path.dirname(FILES), 'originals')
LIVE = r'C:\Astra\ASTRA-main'
sys.path.insert(0, FILES)
sys.path.insert(1, LIVE)

import pytest  # noqa: E402

WORDS = ['touch chest', 'x chest', 'x left palm', 'touch palms', 'touch gut', 'touch arm', 'touch left thigh',
         'x thigh with right hand', 'touch desk_lamp', 'x bed', 'x desk_lamp left', 'touch my chest', 'touch own palm',
         'x self belly', 'hold x chest', 'x', 'x 2', 'touch', 'touch my diary', 'ls up 1, x palm', 'go bed and touch chest',
         'x palm for 3 s', 'x chest, x gut']


@pytest.fixture()
def bp(monkeypatch):
    monkeypatch.setenv('ASTRA_BODY_PAD', '1')
    monkeypatch.setenv('ASTRA_PAD_SELF_TOUCH', '1')
    import body_pad
    assert body_pad.__file__.startswith(FILES)
    body_pad._ROUTE_TOLD[0] = False
    del body_pad._PW_NOTES[:]
    return body_pad


@pytest.fixture()
def orig(monkeypatch):
    spec = importlib.util.spec_from_file_location('body_pad_orig', os.path.join(ORIG, 'body_pad.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run(mod, text):
    del mod._PW_NOTES[:]
    r = mod.parse(text)
    return r['inputs'], r['errors'], list(mod._PW_NOTES)


def shape(inputs):
    return [(i.get('c'), i.get('self'), i.get('part'), i.get('arg'), i.get('hand')) for i in inputs]


def test_switch_off_identical_to_original(bp, orig, monkeypatch):
    monkeypatch.delenv('ASTRA_TOUCH_PART_ROUTE', raising=False)
    for w in WORDS:
        assert run(bp, w) == run(orig, w), w
    monkeypatch.setenv('ASTRA_TOUCH_PART_ROUTE', '0')
    for w in WORDS:
        assert run(bp, w) == run(orig, w), w


def test_on_but_self_touch_off_is_unchanged(bp, orig, monkeypatch):
    monkeypatch.setenv('ASTRA_TOUCH_PART_ROUTE', '1')
    monkeypatch.setenv('ASTRA_PAD_SELF_TOUCH', '0')
    for w in WORDS:
        assert run(bp, w) == run(orig, w), w


@pytest.mark.parametrize('text,want', [
    ('touch chest', [('X', True, 'chest', None, None)]),
    ('x chest', [('X', True, 'chest', None, None)]),
    ('x left palm', [('X', True, 'palm_left', None, None)]),
    ('x right palm', [('X', True, 'palm_right', None, None)]),
    ('touch palms', [('X', True, 'palm_left', None, None)]),
    ('touch gut', [('X', True, 'belly', None, None)]),
    ('touch abdomen', [('X', True, 'belly', None, None)]),
    ('touch arm', [('X', True, 'forearm_left', None, None)]),
    ('touch left thigh', [('X', True, 'thigh_left', None, None)]),
    ('x thigh with right hand', [('X', True, 'thigh_left', None, 'right')]),   # no side said: the side the hand is not on
    ('x left thigh with left hand', [('X', True, 'thigh_left', None, 'left')]),   # a side she said is kept
    ('x palm with left hand', [('X', True, 'palm_right', None, 'left')]),
    ('hold x chest', [('X', True, 'chest', None, None)]),
    ('x palm for 3 s', [('X', True, 'palm_left', None, None)]),
])
def test_routes_part_words(bp, monkeypatch, text, want):
    monkeypatch.setenv('ASTRA_TOUCH_PART_ROUTE', '1')
    inputs, errors, _ = run(bp, text)
    assert errors == [] and shape(inputs) == want


def test_non_part_words_read_as_before(bp, orig, monkeypatch):
    monkeypatch.setenv('ASTRA_TOUCH_PART_ROUTE', '1')
    for w in ['x bed', 'x desk_lamp', 'x desk_lamp left', 'x', 'x 2', 'touch desk_lamp', 'touch', 'touch my diary', 'x neck_pillow',
              'touch left', 'x with left hand']:
        assert run(bp, w)[:2] == run(orig, w)[:2], w


def test_already_own_body_forms_unchanged(bp, orig, monkeypatch):
    monkeypatch.setenv('ASTRA_TOUCH_PART_ROUTE', '1')
    for w in ['touch my chest', 'touch own palm', 'x self belly', 'touch my left thigh']:
        a, b = run(bp, w), run(orig, w)
        assert a[0] == b[0] and a[1] == b[1], w
        assert not any('was sent to my own body' in n for n in a[2]), w


def test_body_wins_over_a_room_thing_of_the_same_name(bp, monkeypatch):
    # her choice: a room thing called chest does not win; the parse never looks at the room
    monkeypatch.setenv('ASTRA_TOUCH_PART_ROUTE', '1')
    assert shape(run(bp, 'x chest')[0]) == [('X', True, 'chest', None, None)]


def test_parse_alone_does_not_spend_the_once(bp, monkeypatch):
    # r16_seg runs several times per command (pre-checks whose notes are cleared): making the note must not spend it
    monkeypatch.setenv('ASTRA_TOUCH_PART_ROUTE', '1')
    n1 = run(bp, 'touch chest')[2]
    n2 = run(bp, 'touch gut')[2]
    assert len(n1) == 1 and 'was sent to my own body' in n1[0] and 'touch my <part>' in n1[0] and 'hand_contact <id>' in n1[0]
    assert len(n2) == 1 and 'was sent to my own body' in n2[0]


def _full(monkeypatch, tmp_path, on=True):
    monkeypatch.setenv('ASTRA_BODY_PAD_LOG_PATH', str(tmp_path / 'bp.jsonl'))   # the pad log goes to a temp file, never beside the staged module
    monkeypatch.setenv('ASTRA_BODY_PAD', '1')
    monkeypatch.setenv('ASTRA_PAD_SELF_TOUCH', '1')
    monkeypatch.setenv('ASTRA_TOUCH_PART_ROUTE', '1' if on else '0')
    import body_pad
    body_pad._ROUTE_TOLD[0] = False
    del body_pad._PW_NOTES[:]
    sent = []
    monkeypatch.setattr(body_pad, '_pw_send', lambda op: (sent.append(op) or {'queued': True, 'outcome': 'done', 'text': 'The body reported done: ok'}))
    return body_pad, sent


def test_full_path_says_it_once_on_the_first_real_result(monkeypatch, tmp_path):
    bp, sent = _full(monkeypatch, tmp_path)
    r1 = bp._world_pad_words('touch chest')
    r2 = bp._world_pad_words('touch chest')
    assert len(sent) == 2 and sent[0]['inputs'][0].get('part') == 'chest'
    assert r1['text'].count('was sent to my own body') == 1, r1['text']
    assert 'was sent to my own body' not in r2['text'], r2['text']
    r3 = bp._world_pad_words('x gut')
    assert 'was sent to my own body' not in r3['text']


def test_pre_check_runs_before_the_real_parse_do_not_spend_it(monkeypatch, tmp_path):
    bp, sent = _full(monkeypatch, tmp_path)
    for _ in range(3):
        bp.r16_seg('touch chest')
        bp._segment('touch chest')
    ops, notes = bp._pw_ops('touch chest')   # the parse alone does not spend it either
    assert any('was sent to my own body' in n for n in notes)
    r1 = bp._world_pad_words('touch chest')
    assert 'was sent to my own body' in r1['text']
    assert 'was sent to my own body' not in bp._world_pad_words('touch chest')['text']


def test_not_spent_when_the_reply_never_goes_out(monkeypatch, tmp_path):
    bp, sent = _full(monkeypatch, tmp_path)
    monkeypatch.setattr(bp, '_bd', lambda: types.SimpleNamespace(on=lambda: True))
    monkeypatch.setattr(bp, '_pw', lambda: types.SimpleNamespace(take_ambiguity=lambda: 'which one?', goal_on=lambda: False, names_on=lambda: False,
                                                               look_on=lambda: False, durations_on=lambda: False))
    r = bp._world_pad_words('touch chest')
    assert r.get('ambiguous') and not sent
    assert bp._ROUTE_TOLD[0] is False


def test_full_path_switch_off_has_no_note(monkeypatch, tmp_path):
    bp, sent = _full(monkeypatch, tmp_path, on=False)
    r = bp._world_pad_words('touch chest')
    assert 'was sent to my own body' not in r['text'] and bp._ROUTE_TOLD[0] is False
    assert sent == [] or sent[0]['inputs'][0].get('self') is None


def _tool(monkeypatch, on):
    monkeypatch.setenv('ASTRA_TOUCH_REACHABLE', '1')
    monkeypatch.setenv('ASTRA_TOUCH_SELF', '1')
    monkeypatch.setenv('ASTRA_HAND_CONTACT', '1')
    monkeypatch.setenv('ASTRA_TOUCH_PART_ROUTE', '1' if on else '0')
    sent = []
    ws = types.SimpleNamespace(command=lambda op, target, payload=None: (sent.append((op, target, payload)) or {'queued': True, 'outcome': 'done'}))
    monkeypatch.setitem(sys.modules, 'world_state', ws)
    import object_touch
    assert object_touch.__file__.startswith(FILES)
    monkeypatch.setattr(object_touch, 'asleep_or_resting', lambda: False)
    import body_pad
    body_pad._ROUTE_TOLD[0] = False
    return object_touch, sent


def test_world_hand_routes_part_word(monkeypatch):
    ot, sent = _tool(monkeypatch, True)
    r1 = ot.world_hand('touch', 'chest')
    assert sent[-1] == ('touch_self', 'chest', {'part': 'chest', 'hand': 'either'})
    assert 'was sent to my own body' in r1['text']
    r2 = ot.world_hand('touch', 'gut')
    assert sent[-1] == ('touch_self', 'belly', {'part': 'belly', 'hand': 'either'})
    assert 'was sent to my own body' not in (r2.get('text') or '')   # once
    ot.world_hand('touch', 'palm', hand='right')
    assert sent[-1] == ('touch_self', 'palm_left', {'part': 'palm_left', 'hand': 'right'})
    ot.world_hand('touch', 'left palm')
    assert sent[-1][0] == 'touch_self' and sent[-1][1] == 'palm_left'


def test_world_hand_things_and_off_unchanged(monkeypatch):
    ot, sent = _tool(monkeypatch, True)
    ot.world_hand('touch', 'desk_lamp', hand='left')
    assert sent[-1] == ('hand_contact', 'desk_lamp', {'hand': 'left'})
    ot.world_hand('touch_self', 'cheek_left')
    assert sent[-1][0] == 'touch_self' and sent[-1][1] == 'cheek_left'
    ot, sent = _tool(monkeypatch, False)   # switch off: 'chest' is a thing id, as before
    r = ot.world_hand('touch', 'chest')
    assert sent[-1] == ('hand_contact', 'chest', {'hand': 'either'})
    assert 'was sent to my own body' not in (r.get('text') or '')

