"""ASTRA_ACTIVITY_ID_FIX and ASTRA_PAINT_NEUTRAL_EXAMPLES (Wren, 20 Oct 2026; package 20261020-2250-activity-id-fix).
A temp activities database only; never the live one. Nothing here touches her activities or notebooks."""
import os, sys, re, uuid, importlib.util
import pytest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TITLE = 'Testing Subtle Green\u2192Blue Gradient Thresholds'
HER_ID = 'b9dc296d-1d1f-4992-a43f-229856305940'


class _FirstIds:
    """uuid stand-in: the first activity created gets HER_ID (as at 22:16), everything else is random."""
    def __init__(self, first):
        self.first = list(first)
    def uuid4(self):
        return self.first.pop(0) if self.first else uuid.uuid4()


@pytest.fixture
def env(monkeypatch, tmp_path):
    import activities, daily_tools
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    for k in ('ASTRA_ACTIVITY_ID_FIX', 'ASTRA_ACTIVITY_TITLE_CHOICES', 'ASTRA_TASK_CAP', 'ASTRA_TIMELINE_TASKS', 'ASTRA_LESSON_TASKS',
              'ASTRA_ACTIVITY_CHECK', 'ASTRA_FINISH_FIELDS', 'ASTRA_COMPLETED_ACTIVITY_FACTS', 'ASTRA_ACTIVITY_PARK'):
        monkeypatch.delenv(k, raising=False)
    return activities, daily_tools


def test_her_2216_pause_by_short_id_now_resolves(env, monkeypatch):
    activities, dt = env
    monkeypatch.setattr(activities, 'uuid', _FirstIds([HER_ID]))
    a = activities.create(TITLE, 'mine', notebook='v9')
    assert a['id'] == HER_ID
    with pytest.raises(ValueError):   # switch off: as at 22:16
        dt.execute('update_activity', {'identity': 'b9dc296d', 'revision': 1, 'action': 'pause'}, '')
    monkeypatch.setenv('ASTRA_ACTIVITY_ID_FIX', '1')
    r = dt.execute('update_activity', {'identity': 'b9dc296d', 'revision': 1, 'action': 'pause'}, '')
    assert r['id'] == HER_ID and r['state'] == 'paused' and activities.get(HER_ID)['state'] == 'paused'


def test_short_prefix_under_8_not_accepted(env, monkeypatch):
    activities, dt = env
    monkeypatch.setattr(activities, 'uuid', _FirstIds([HER_ID]))
    activities.create(TITLE, 'mine')
    monkeypatch.setenv('ASTRA_ACTIVITY_ID_FIX', '1')
    with pytest.raises(ValueError):
        dt.execute('read_activity', {'identity': 'b9dc296'}, '')


def test_ambiguous_title_lists_ids_revisions_states(env, monkeypatch):
    activities, dt = env
    monkeypatch.setenv('ASTRA_ACTIVITY_TITLE_CHOICES', '1')   # live: on
    a = activities.create(TITLE, 'one', notebook='x')
    b = activities.create(TITLE, 'two', notebook='y')
    activities.change(b['id'], 1, 'pause')
    monkeypatch.setenv('ASTRA_ACTIVITY_ID_FIX', '1')
    with pytest.raises(ValueError) as e:
        dt.execute('read_activity', {'identity': TITLE}, '')
    m = str(e.value)
    assert a['id'] in m and b['id'] in m and 'revision' in m and 'state' in m
    assert 'active' in m and 'paused' in m and 'nothing was read or changed' in m
    assert activities.get(a['id'])['revision'] == 1 and activities.get(b['id'])['revision'] == 2


def test_completed_excluded_from_title_matching(env, monkeypatch):
    activities, dt = env
    done = activities.create(TITLE, 'old', notebook='finished work')
    activities.change(done['id'], 1, 'finish', outcome='done')
    live = activities.create(TITLE, 'new', notebook='open work')
    with pytest.raises(ValueError):   # switch off: both count, so the title names two
        dt.execute('read_activity', {'identity': TITLE}, '')
    monkeypatch.setenv('ASTRA_ACTIVITY_ID_FIX', '1')
    assert dt.execute('read_activity', {'identity': TITLE}, '')['id'] == live['id']
    assert dt.execute('read_activity', {'identity': done['id']}, '')['id'] == done['id']   # full id still reaches it
    again = activities.create(TITLE, 'third', notebook='more')
    monkeypatch.setenv('ASTRA_ACTIVITY_TITLE_CHOICES', '1')
    with pytest.raises(ValueError) as e:
        dt.execute('read_activity', {'identity': TITLE}, '')
    assert live['id'] in str(e.value) and again['id'] in str(e.value) and '1 completed activity with this title not counted' in str(e.value)


def test_cadence_prompt_contains_ids(monkeypatch):
    import solo_choice
    item = {'id': HER_ID, 'title': TITLE, 'revision': 20, 'next_step': 'save v10', 'participants': [], 'state': 'active'}
    other = {'id': '11111111-2222-4333-8444-555555555555', 'title': 'Koch snowflake depth study', 'revision': 3,
             'participants': [], 'state': 'paused'}
    parked = [{'id': '99999999-2222-4333-8444-555555555555', 'title': 'Parked one'}]
    monkeypatch.delenv('ASTRA_ACTIVITY_ID_FIX', raising=False)
    off = solo_choice.cadence_prompt([item], {}, 'test', now=1.0, items=[item, other], parked=parked)
    assert HER_ID not in off
    monkeypatch.setenv('ASTRA_ACTIVITY_ID_FIX', '1')
    p = solo_choice.cadence_prompt([item], {}, 'test', now=1.0, items=[item, other], parked=parked)
    assert HER_ID in p and parked[0]['id'] in p


def _css_names():
    from PIL import ImageColor
    return set(ImageColor.colormap)


def test_paint_help_names_no_real_colour(monkeypatch):
    import brush_plus
    from astra_tools import brush
    css = _css_names()
    monkeypatch.setenv('ASTRA_PAINT_NEUTRAL_EXAMPLES', '1')
    text = brush_plus.forms() + brush._plus_forms() + brush_plus._own_colours() + brush_plus._custom_example()
    assert not (set(re.findall(r'[a-z]+', text.lower())) & css), set(re.findall(r'[a-z]+', text.lower())) & css
    assert brush_plus._example('gradient').startswith('gradient 0 0 400 100 <colour1> <colour2>')
    assert '#00ff00' not in brush_plus._own_colours()
    with pytest.raises(ValueError) as e:
        brush.parse_open_args(['big', 'canvas'])
    assert '<title>' in str(e.value) and 'Evening field' not in str(e.value)
    import solo_notes_facts
    assert solo_notes_facts.tool_form('gradient needs two or more colours, e.g. ' + brush_plus._example('gradient')) == \
        'gradient 0 0 400 100 <colour1> <colour2>'


def test_paint_help_is_neutral_with_the_old_switch_off(monkeypatch):
    # 22 Oct 2026 (Jasper asked 15:46 BST): her own brush's help is fixed directly; the old switch no longer brings
    # back the green/blue and 'Rhythm test' examples. FORMS and OPEN_EXAMPLE are kept for reference only.
    import brush_plus
    from astra_tools import brush
    monkeypatch.delenv('ASTRA_PAINT_NEUTRAL_EXAMPLES', raising=False)
    monkeypatch.delenv('ASTRA_WASH_FORMS', raising=False)   # wash_forms_pkg: its runnable help is tested in test_wash_forms.py
    assert brush_plus.forms() is brush_plus.FORMS_NEUTRAL and 'green blue' not in brush_plus.forms()
    assert brush_plus._own_colours() != 'green blue or #00ff00 #0000ff'
    assert brush._open_example() == brush.OPEN_EXAMPLE_NEUTRAL


def _load_dt(monkeypatch, **env):
    for k in ('ASTRA_PAINT_STROKES_PLUS', 'ASTRA_PAINT_FORMS', 'ASTRA_PAINT_NEUTRAL_EXAMPLES'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv('ASTRA_PAINT_PLACEHOLDER_MARKS', '0')   # 22 Oct 2026: pins the unmarked forms; test_paint_fixes_p2 covers on
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    spec = importlib.util.spec_from_file_location('wren_dt_probe', os.path.join(ROOT, 'daily_tools.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)   # a separate module object; the real daily_tools is untouched
    return next(t['function']['description'] for t in mod.SCHEMA if t['function']['name'] == 'paint')


def test_paint_schema_descriptions(monkeypatch):
    on = _load_dt(monkeypatch, ASTRA_PAINT_STROKES_PLUS='1', ASTRA_PAINT_NEUTRAL_EXAMPLES='1')
    assert 'x1 y1 x2 y2 <colour1> <colour2> [vertical' in on and 'green blue' not in on
    off = _load_dt(monkeypatch, ASTRA_PAINT_STROKES_PLUS='1')
    assert 'green blue' not in off   # 22 Oct 2026: her tool's help is neutral with the old switch off too
    on2 = _load_dt(monkeypatch, ASTRA_PAINT_FORMS='1', ASTRA_PAINT_NEUTRAL_EXAMPLES='1')
    assert 'open 800 600 <title>' in on2 and 'Rhythm' not in on2
    off2 = _load_dt(monkeypatch, ASTRA_PAINT_FORMS='1')
    assert 'Rhythm' not in off2 and 'open 800 600 <title>' in off2
