"""ASTRA_ACTIVITY_TITLE_CHOICES tests (Wren, 20 Oct 2026). A temp activities database only; never the live one."""
import os, sys, importlib
import pytest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TITLE = 'Testing Subtle Green\u2192Blue Gradient Thresholds'


@pytest.fixture
def env(monkeypatch, tmp_path):
    import activities, daily_tools
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    monkeypatch.delenv('ASTRA_ACTIVITY_TITLE_CHOICES', raising=False)
    for k in ('ASTRA_TASK_CAP', 'ASTRA_TIMELINE_TASKS', 'ASTRA_LESSON_TASKS'):
        monkeypatch.delenv(k, raising=False)
    a = activities.create(TITLE, 'first', notebook='Opened an 800x400 canvas.\n\nThe 30% band looked distinct.')
    b = activities.create(TITLE, 'second', notebook='')
    c = activities.create('Other notebook', 'x')
    return activities, daily_tools, a, b, c


def test_off_message_unchanged(env):
    activities, dt, a, b, c = env
    with pytest.raises(ValueError, match='^List activities and choose an ID. A title must match exactly one notebook.$'):
        dt.execute('read_activity', {'identity': TITLE}, '')


def test_on_lists_every_match_with_facts(env, monkeypatch):
    activities, dt, a, b, c = env
    monkeypatch.setenv('ASTRA_ACTIVITY_TITLE_CHOICES', '1')
    for name, args in (('read_activity', {'identity': TITLE}),
                       ('read_activity_history', {'identity': TITLE, 'revision': 1}),
                       ('update_activity', {'identity': TITLE, 'revision': 1, 'action': 'append', 'notebook': 'x'}),
                       ('set_activity_review', {'identity': TITLE, 'revision': 1, 'minutes': 5})):
        with pytest.raises(ValueError) as e:
            dt.execute(name, args, '')
        m = str(e.value)
        assert m.startswith('2 saved activities are titled'), name
        assert a['id'] in m and b['id'] in m and c['id'] not in m
        assert 'The 30% band looked distinct.' in m and 'notebook empty' in m
        assert 'nothing was read or changed' in m and 'exactly one' in m
        assert m.index(a['id']) < m.index(b['id'])   # oldest first
        assert len(m) < 1500
    assert activities.get(a['id'])['revision'] == 1 and activities.get(b['id'])['revision'] == 1   # nothing changed


def test_on_id_and_unique_title_still_work(env, monkeypatch):
    activities, dt, a, b, c = env
    monkeypatch.setenv('ASTRA_ACTIVITY_TITLE_CHOICES', '1')
    assert dt.execute('read_activity', {'identity': a['id']}, '')['id'] == a['id']
    assert dt.execute('read_activity', {'identity': 'other notebook'}, '')['id'] == c['id']
    with pytest.raises(ValueError, match='A title must match exactly one notebook'):
        dt.execute('read_activity', {'identity': 'no such title'}, '')


def test_snippets_capped(env, monkeypatch):
    activities, dt, a, b, c = env
    monkeypatch.setenv('ASTRA_ACTIVITY_TITLE_CHOICES', '1')
    for _ in range(8):
        activities.create(TITLE, 'more', notebook='word ' * 400)
    with pytest.raises(ValueError) as e:
        dt.execute('read_activity', {'identity': TITLE}, '')
    m = str(e.value)
    assert m.startswith('10 saved activities') and 'and 4 more with this title' in m and len(m) < 2200


def test_create_still_creates_and_says_so(env, monkeypatch):
    activities, dt, a, b, c = env
    off = dt.execute('create_activity', {'title': TITLE, 'purpose': 'p', 'scope': 'solo'}, '')
    assert 'note' not in off and 'same_title_existing' not in off
    monkeypatch.setenv('ASTRA_ACTIVITY_TITLE_CHOICES', '1')
    on = dt.execute('create_activity', {'title': TITLE, 'purpose': 'p', 'scope': 'solo'}, '')
    assert on['id'] and on['title'] == TITLE
    assert set(on['same_title_existing']) == {a['id'], b['id'], off['id']}
    assert on['note'].startswith('3 other saved activities already had this exact title')
    fresh = dt.execute('create_activity', {'title': 'Brand new', 'purpose': 'p', 'scope': 'solo'}, '')
    assert 'note' not in fresh
