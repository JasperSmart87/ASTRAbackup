"""Real arrivals and departures from a camera that flickers (2026-09-30).

In 22 days the camera logged 17,888 presence changes (10,423 of them identity flips seconds apart) and she reacted to none of the 36 arrivals of 30+
minutes. presence_episodes turns the flapping into episodes: ANY face is the signal, an arrival needs an empty room she actually WATCHED, a departure
needs 10 quiet minutes with the camera lit, and state survives her ~36 restarts a day. Isolated: temp state files; synthetic polls at 3 s."""
import ast
import os

import pytest

import presence_episodes as pe

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
T0 = 1_790_000_000.0


@pytest.fixture
def det(tmp_path):
    return pe.Presence(root=str(tmp_path))


def feed(d, start, seconds, names, step=3.0, lit=True):
    """Poll every `step` seconds for `seconds`; return every edge produced."""
    edges = []
    t = start
    while t < start + seconds:
        edges += d.observe(names, now=t, lit=lit)
        t += step
    return edges


def test_an_empty_room_watched_then_a_face_is_one_arrival(det):
    assert feed(det, T0, 120, []) == []
    edges = feed(det, T0 + 120, 30, ['Jasper'])
    assert [e['edge'] for e in edges] == ['arrived'] and edges[0]['names'] == ['Jasper']
    assert edges[0]['at'] == pytest.approx(T0 + 120) and edges[0]['absence_s'] is None          # never seen before: no absence to state


def test_a_face_that_flaps_between_names_and_none_is_still_one_stay_and_never_a_departure(det):
    feed(det, T0, 120, [])
    edges = feed(det, T0 + 120, 30, ['Jasper'])
    for k in range(200):                                                                          # ten minutes of 3-second identity flips and dropouts
        names = [['Jasper'], ['someone unfamiliar'], [], ['Jasper'], [], []][k % 6]
        edges += det.observe(names, now=T0 + 150 + k * 3)
    assert [e['edge'] for e in edges] == ['arrived']                                             # one arrival, no left, no second arrival


def test_a_brief_glance_of_a_face_is_not_an_arrival(det):
    feed(det, T0, 120, [])
    assert det.observe(['Jasper'], now=T0 + 120) == [] and det.observe([], now=T0 + 123) == [] and det.observe(['Jasper'], now=T0 + 126) == []
    assert det.episode_start is None


def test_a_face_already_there_when_she_starts_watching_is_not_an_arrival(det):
    edges = feed(det, T0, 60, ['Jasper'])                                                         # the process began with him in view: no witnessed empty room
    assert edges == [] and det.episode_start is None


def test_ten_quiet_minutes_is_a_departure_and_the_next_return_carries_its_absence(det):
    feed(det, T0, 120, [])
    feed(det, T0 + 120, 300, ['Jasper'])
    left = feed(det, T0 + 420, 660, [])
    assert [e['edge'] for e in left] == ['left'] and left[0]['stay_s'] == pytest.approx(297, abs=4)
    back = feed(det, T0 + 1200, 30, ['Jasper'])
    assert [e['edge'] for e in back] == ['arrived'] and 770 < back[0]['absence_s'] < 800          # from his last face (about T0+417) to T0+1200


def test_a_dark_camera_is_unknown_not_absent(det):
    feed(det, T0, 120, [])
    feed(det, T0 + 120, 60, ['Jasper'])
    assert feed(det, T0 + 180, 3600, [], lit=False) == []                                        # an hour of dark: no departure
    assert det.episode_start is not None


def test_a_relaunch_inside_a_stay_is_no_new_arrival_and_state_persists(tmp_path):
    a = pe.Presence(root=str(tmp_path))
    feed(a, T0, 120, [])
    feed(a, T0 + 120, 300, ['Jasper'])
    assert a.episode_start is not None
    b = pe.Presence(root=str(tmp_path))                                                           # she restarts; he is still there
    edges = feed(b, T0 + 430, 120, ['Jasper'])
    assert edges == [] and b.episode_start == pytest.approx(T0 + 120)


def test_a_relaunch_after_he_left_closes_the_stay_and_needs_a_witnessed_room_for_the_next_arrival(tmp_path):
    a = pe.Presence(root=str(tmp_path))
    feed(a, T0, 120, [])
    feed(a, T0 + 120, 300, ['Jasper'])
    b = pe.Presence(root=str(tmp_path))
    edges = feed(b, T0 + 420 + 3 * 3600, 30, [])                                                  # hours later, empty room watched only 30 s so far
    assert [e['edge'] for e in edges] == ['left']
    assert feed(b, T0 + 420 + 3 * 3600 + 30, 30, ['Jasper']) == []                                # 30 s of witness is not 60: not an arrival yet
    assert b.episode_start is None


def test_the_ledger_records_the_edges(tmp_path):
    d = pe.Presence(root=str(tmp_path))
    feed(d, T0, 120, [])
    feed(d, T0 + 120, 300, ['Jasper'])
    feed(d, T0 + 420, 660, [])
    rows = [__import__('json').loads(l) for l in open(tmp_path / pe.LEDGER_FILE, encoding='utf-8')]
    assert [r['edge'] for r in rows] == ['arrived', 'left'] and rows[0]['names'] == ['Jasper']


def test_the_module_stays_pure():
    tree = ast.parse(open(os.path.join(ROOT, 'presence_episodes.py'), encoding='utf-8').read())
    imports = {n.names[0].name.split('.')[0] for n in ast.walk(tree) if isinstance(n, ast.Import)}
    assert imports <= {'json', 'os', 'time'}


def test_a_stay_left_open_across_an_outage_is_over_even_when_the_next_poll_shows_a_face(tmp_path):
    a = pe.Presence(root=str(tmp_path))
    feed(a, T0, 120, [])
    feed(a, T0 + 120, 300, ['Jasper'])                                                           # the process ends with him in view
    b = pe.Presence(root=str(tmp_path))
    edges = b.observe(['Jasper'], now=T0 + 420 + 6 * 86400)                                       # six days later, the first poll shows a face
    assert [e['edge'] for e in edges] == ['left'] and edges[0]['stay_s'] < 400                    # the stay was minutes, not six days
    assert b.episode_start is None                                                                # and no arrival: the room was not watched empty


# --- the wiring: a real arrival lands the sighting silently; a gaze is a look, not a touch ---------------------------------------------

def test_a_gaze_contact_is_described_as_a_look_and_a_touch_still_as_a_touch(monkeypatch):
    import time as _time
    import interoception
    now = _time.time()
    monkeypatch.setattr(interoception, 'read', lambda: {'contacts': [{'kind': 'gaze', 'at': now - 5}]}, raising=False)
    src = open(os.path.join(ROOT, 'interoception.py'), encoding='utf-8').read()
    body = src.split('# Being touched leads.', 1)[1].split('urge = state.get("urge")', 1)[0]
    assert 'Someone looked at me, {_when}.' in body and 'Someone touched me{_where}, {_when}.' in body
    assert body.index('"gaze"') < body.index('Someone touched me')


def test_the_sighting_path_can_be_silent_and_never_enrols_someone_unfamiliar():
    src = open(os.path.join(ROOT, 'artificer.py'), encoding='utf-8').read()
    body = src.split('def _land_being_seen', 1)[1].split('def look_at_room', 1)[0]
    assert 'def' not in body.split('"""', 2)[0] and 'greet: bool = True' in src
    assert "if 'unfamiliar' in str(_n).lower():" in body and 'continue' in body.split("if 'unfamiliar' in str(_n).lower():", 1)[1][:200]
    assert 'if _arrived and greet:' in body                                                    # the default still greets for an explicit look; presence passes greet=False


def test_the_watcher_feeds_the_detector_and_lands_only_arrivals_without_speech():
    src = open(os.path.join(ROOT, 'app.py'), encoding='utf-8').read()
    step = src.split('def _presence_step', 1)[1].split('\ndef ', 1)[0]
    assert "os.environ.get('ASTRA_PRESENCE', '1') == '0'" in step and 'greet=False' in step
    assert "edge.get('edge') != 'arrived'" in step and "env_snapshot().get('dark')" in step
    watcher = src.split("globals()['last_face_seen'] = presence", 1)[1][:200]
    assert '_presence_step(presence)' in watcher


def test_a_relaunch_with_him_in_view_lands_nothing_through_the_real_step(tmp_path, monkeypatch):
    import app
    import presence_episodes
    monkeypatch.setattr(presence_episodes, '_default', presence_episodes.Presence(root=str(tmp_path)))
    landed = []

    class Artificer:
        def _land_being_seen(self, faces, greet=True):
            landed.append((faces, greet))

    monkeypatch.setattr(app, 'brain', type('B', (), {'artificer': Artificer()})(), raising=False)
    for k in range(40):                                                                          # she starts with him already in view: 2 minutes of polls
        app._presence_step({'names': ['Jasper'], 'looking_names': ['Jasper'], 'at': T0 + k * 3.0})
    assert landed == []
    for k in range(40):                                                                          # he leaves for good, the room is watched empty, then he returns
        app._presence_step({'names': [], 'looking_names': [], 'at': T0 + 120 + k * 3.0})
    for k in range(700):
        app._presence_step({'names': [], 'looking_names': [], 'at': T0 + 240 + k * 3.0})
    for k in range(6):
        app._presence_step({'names': ['Jasper'], 'looking_names': ['Jasper'], 'at': T0 + 240 + 700 * 3.0 + k * 3.0})
    assert landed == [([('Jasper', True)], False)]                                               # exactly one arrival, and it is silent (greet=False)
